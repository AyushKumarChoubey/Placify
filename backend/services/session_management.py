import asyncio
import hashlib
import json
import logging
import secrets
import time
import uuid
from typing import Optional, Tuple, Dict, Set
from datetime import datetime, timezone, timedelta

import redis.asyncio as redis
from backend.config import settings
from backend.services.security_logging import security_logger

logger = logging.getLogger(__name__)


def hash_token(token: str) -> str:
    """Return SHA-256 hash of refresh token."""
    return hashlib.sha256(token.encode()).hexdigest()


class SessionManager:
    """Manages refresh tokens, family rotation, reuse detection, and session revocation."""

    def __init__(self):
        self._redis: Optional[redis.Redis] = None
        # Fallback in-memory storage:
        # _tokens: token_hash -> dict payload (active tokens)
        # _families: family_id -> set of token_hashes (active tokens in family)
        # _used_tokens: family_id -> set of used/revoked token_hashes (for reuse detection)
        # _user_families: user_id -> set of family_ids
        # _revoked_families: set of revoked family_ids
        self._tokens: Dict[str, dict] = {}
        self._families: Dict[str, Set[str]] = {}
        self._used_tokens: Dict[str, Set[str]] = {}  # family_id -> set of used token hashes
        self._user_families: Dict[int, Set[str]] = {}
        self._revoked_families: Set[str] = set()

    async def initialize(self):
        if settings.redis_enabled:
            try:
                self._redis = redis.from_url(
                    settings.redis_url,
                    encoding="utf-8",
                    decode_responses=True,
                    socket_connect_timeout=2,
                    socket_timeout=2,
                )
                await self._redis.ping()
                logger.info("SessionManager initialized with Redis")
            except Exception as e:
                logger.warning(f"Failed to connect Redis for SessionManager, using in-memory: {e}")
                self._redis = None

    async def close(self):
        if self._redis:
            await self._redis.close()

    async def create_session(self, user_id: int, role: str) -> Tuple[str, str]:
        """Create a new session family and issue initial refresh token.
        Returns: (raw_refresh_token, family_id)
        """
        family_id = str(uuid.uuid4())
        raw_token = secrets.token_urlsafe(32)
        token_h = hash_token(raw_token)
        ttl = settings.refresh_token_expire_days * 86400
        expires_at = time.time() + ttl

        payload = {
            "user_id": user_id,
            "role": role,
            "family_id": family_id,
            "expires_at": expires_at,
        }

        if self._redis:
            try:
                pipe = self._redis.pipeline()
                pipe.set(f"refresh_token:{token_h}", json.dumps(payload), ex=ttl)
                pipe.sadd(f"refresh_family:{family_id}", token_h)
                pipe.expire(f"refresh_family:{family_id}", ttl)
                pipe.sadd(f"user_families:{user_id}", family_id)
                await pipe.execute()
                return raw_token, family_id
            except Exception as e:
                logger.warning(f"Redis error in create_session, fallback to in-memory: {e}")

        # In-memory fallback
        self._tokens[token_h] = payload
        if family_id not in self._families:
            self._families[family_id] = set()
        self._families[family_id].add(token_h)

        if user_id not in self._user_families:
            self._user_families[user_id] = set()
        self._user_families[user_id].add(family_id)

        return raw_token, family_id

    async def rotate_refresh_token(self, raw_token: str, request=None) -> Tuple[Optional[str], Optional[str], Optional[dict], Optional[str]]:
        """Rotate a refresh token.
        Returns: (new_raw_refresh_token, new_family_id, payload_dict, error_message)
        If reuse is detected, revokes the entire family and logs a security alert.
        """
        token_h = hash_token(raw_token)
        now = time.time()

        if self._redis:
            try:
                # Retrieve token data
                data_str = await self._redis.get(f"refresh_token:{token_h}")
                if not data_str:
                    # Token not found - check if this token was previously used (reuse detection)
                    # Track used tokens in a set for reuse detection
                    used_data = await self._redis.get(f"used_token:{token_h}")
                    if used_data:
                        used_info = json.loads(used_data)
                        family_id = used_info.get("family_id")
                        user_id = used_info.get("user_id")
                        if family_id:
                            is_revoked = await self._redis.sismember("revoked_families", family_id)
                            if is_revoked:
                                security_logger.token_revocation_event(
                                    request, user_id=user_id, reason="attempted_use_of_revoked_family"
                                )
                                return None, None, None, "Session has been revoked."
                            else:
                                # Reuse detected! Token was used before but family not yet revoked
                                await self._revoke_family_redis(family_id, user_id)
                                security_logger.token_revocation_event(
                                    request, user_id=user_id, reason="refresh_token_reuse_detected"
                                )
                                return None, None, None, "Session has been revoked."

                    security_logger.token_revocation_event(
                        request, user_id=None, reason="invalid_or_reused_refresh_token"
                    )
                    return None, None, None, "Invalid or expired refresh token."

                payload = json.loads(data_str)
                family_id = payload["family_id"]
                user_id = payload["user_id"]
                role = payload["role"]
                expires_at = payload["expires_at"]

                if now > expires_at:
                    await self._revoke_token_redis(token_h, family_id)
                    return None, None, None, "Refresh token expired."

                # Check if family is marked revoked
                is_revoked = await self._redis.sismember("revoked_families", family_id)
                if is_revoked:
                    security_logger.token_revocation_event(
                        request, user_id=user_id, reason="attempted_use_of_revoked_family"
                    )
                    return None, None, None, "Session has been revoked."

                # Token is valid! Rotate it.
                new_raw_token = secrets.token_urlsafe(32)
                new_token_h = hash_token(new_raw_token)
                ttl = int(expires_at - now)
                if ttl <= 0:
                    ttl = settings.refresh_token_expire_days * 86400

                new_payload = {
                    "user_id": user_id,
                    "role": role,
                    "family_id": family_id,
                    "expires_at": expires_at,
                }

                # Atomic swap via pipeline - track used token for reuse detection
                pipe = self._redis.pipeline()
                pipe.delete(f"refresh_token:{token_h}")
                pipe.srem(f"refresh_family:{family_id}", token_h)
                pipe.set(f"refresh_token:{new_token_h}", json.dumps(new_payload), ex=ttl)
                pipe.sadd(f"refresh_family:{family_id}", new_token_h)
                # Track used token for reuse detection
                pipe.set(f"used_token:{token_h}", json.dumps({"family_id": family_id, "user_id": user_id}), ex=ttl)
                await pipe.execute()

                return new_raw_token, family_id, new_payload, None

            except Exception as e:
                logger.warning(f"Redis error in rotate_refresh_token, fallback to in-memory: {e}")

        # In-memory evaluation
        # Check if this token was previously used (reuse detection)
        if token_h not in self._tokens:
            # Check if this token hash was previously used in any family (reuse detection)
            for fid, used_hashes in self._used_tokens.items():
                if token_h in used_hashes:
                    if fid in self._revoked_families:
                        # Family already revoked (due to logout or previous reuse)
                        security_logger.token_revocation_event(
                            request, user_id=None, reason="attempted_use_of_revoked_family"
                        )
                        return None, None, None, "Session has been revoked."
                    else:
                        # This is a reuse attempt! Revoke the entire family
                        self.revoke_family_in_memory(fid)
                        security_logger.token_revocation_event(
                            request, user_id=None, reason="refresh_token_reuse_detected"
                        )
                        return None, None, None, "Session has been revoked."

            security_logger.token_revocation_event(
                request, user_id=None, reason="invalid_or_reused_refresh_token"
            )
            return None, None, None, "Invalid or expired refresh token."

        payload = self._tokens[token_h]
        family_id = payload["family_id"]
        user_id = payload["user_id"]
        role = payload["role"]
        expires_at = payload["expires_at"]

        if family_id in self._revoked_families:
            security_logger.token_revocation_event(
                request, user_id=user_id, reason="attempted_use_of_revoked_family"
            )
            return None, None, None, "Session has been revoked."

        if now > expires_at:
            del self._tokens[token_h]
            if family_id in self._families:
                self._families[family_id].discard(token_h)
            return None, None, None, "Refresh token expired."

        # Rotate token - mark old token as used
        del self._tokens[token_h]
        if family_id in self._families:
            self._families[family_id].discard(token_h)

        # Track used token for reuse detection
        if family_id not in self._used_tokens:
            self._used_tokens[family_id] = set()
        self._used_tokens[family_id].add(token_h)

        new_raw_token = secrets.token_urlsafe(32)
        new_token_h = hash_token(new_raw_token)
        new_payload = {
            "user_id": user_id,
            "role": role,
            "family_id": family_id,
            "expires_at": expires_at,
        }

        self._tokens[new_token_h] = new_payload
        if family_id not in self._families:
            self._families[family_id] = set()
        self._families[family_id].add(new_token_h)

        return new_raw_token, family_id, new_payload, None

    async def revoke_session(self, raw_token: str, request=None) -> bool:
        """Revoke a single session/token family by refresh token."""
        token_h = hash_token(raw_token)
        if self._redis:
            try:
                data_str = await self._redis.get(f"refresh_token:{token_h}")
                if data_str:
                    payload = json.loads(data_str)
                    family_id = payload["family_id"]
                    user_id = payload.get("user_id")
                    ttl = settings.refresh_token_expire_days * 86400
                    # Track the token being revoked for reuse detection
                    await self._redis.set(f"used_token:{token_h}", json.dumps({"family_id": family_id, "user_id": user_id}), ex=ttl)
                    await self._revoke_family_redis(family_id, user_id)
                    security_logger.token_revocation_event(request, user_id=user_id, reason="logout")
                    return True
                return False
            except Exception as e:
                logger.warning(f"Redis error in revoke_session: {e}")

        # In-memory fallback
        if token_h in self._tokens:
            payload = self._tokens[token_h]
            family_id = payload["family_id"]
            user_id = payload.get("user_id")
            self.revoke_family_in_memory(family_id, user_id)
            security_logger.token_revocation_event(request, user_id=user_id, reason="logout")
            return True
        return False

    async def revoke_all_user_sessions(self, user_id: int, request=None) -> int:
        """Revoke all session families for a given user. Returns count of revoked families."""
        revoked_count = 0
        if self._redis:
            try:
                family_ids = await self._redis.smembers(f"user_families:{user_id}")
                for family_id in family_ids:
                    await self._revoke_family_redis(family_id, user_id)
                    revoked_count += 1
                await self._redis.delete(f"user_families:{user_id}")
                security_logger.token_revocation_event(request, user_id=user_id, reason="logout_all")
                return revoked_count
            except Exception as e:
                logger.warning(f"Redis error in revoke_all_user_sessions: {e}")

        # In-memory fallback
        if user_id in self._user_families:
            family_ids = list(self._user_families[user_id])
            for family_id in family_ids:
                self.revoke_family_in_memory(family_id, user_id)
                revoked_count += 1
            del self._user_families[user_id]
        security_logger.token_revocation_event(request, user_id=user_id, reason="logout_all")
        return revoked_count

    async def _revoke_token_redis(self, token_h: str, family_id: str):
        pipe = self._redis.pipeline()
        pipe.delete(f"refresh_token:{token_h}")
        pipe.srem(f"refresh_family:{family_id}", token_h)
        await pipe.execute()

    async def _revoke_family_redis(self, family_id: str, user_id: Optional[int] = None):
        pipe = self._redis.pipeline()
        token_hashes = await self._redis.smembers(f"refresh_family:{family_id}")
        ttl = settings.refresh_token_expire_days * 86400
        for th in token_hashes:
            pipe.delete(f"refresh_token:{th}")
            # Track all tokens in the family as used for reuse detection
            pipe.set(f"used_token:{th}", json.dumps({"family_id": family_id, "user_id": user_id}), ex=ttl)
        pipe.delete(f"refresh_family:{family_id}")
        pipe.sadd("revoked_families", family_id)
        if user_id:
            pipe.srem(f"user_families:{user_id}", family_id)
        await pipe.execute()

    def revoke_family_in_memory(self, family_id: str, user_id: Optional[int] = None):
        self._revoked_families.add(family_id)
        if family_id in self._families:
            # Track used tokens for reuse detection
            if family_id not in self._used_tokens:
                self._used_tokens[family_id] = set()
            self._used_tokens[family_id].update(self._families[family_id])

            for th in self._families[family_id]:
                self._tokens.pop(th, None)
            del self._families[family_id]
        if user_id and user_id in self._user_families:
            self._user_families[user_id].discard(family_id)


session_manager = SessionManager()
