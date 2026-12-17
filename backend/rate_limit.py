import asyncio
import hashlib
import secrets
import time
import json
import logging
from typing import Optional, Tuple
from dataclasses import dataclass

import redis.asyncio as redis
from limits import RateLimitItemPerMinute, RateLimitItemPerSecond
from limits.storage import RedisStorage, MemoryStorage
from limits.strategies import MovingWindowRateLimiter

from backend.config import settings

logger = logging.getLogger(__name__)


@dataclass
class Challenge:
    challenge_id: str
    challenge: str
    difficulty: int
    created_at: float
    expires_at: float
    solved: bool = False


class RateLimiter:
    def __init__(self):
        self._redis: Optional[redis.Redis] = None
        self._storage = None
        self._login_limiter: Optional[MovingWindowRateLimiter] = None
        self._register_limiter: Optional[MovingWindowRateLimiter] = None
        self._challenge_limiter: Optional[MovingWindowRateLimiter] = None
        self._enabled = settings.redis_enabled
        self._use_redis = settings.redis_enabled

    async def initialize(self):
        # Try Redis first if enabled
        if self._use_redis:
            try:
                self._redis = redis.from_url(
                    settings.redis_url,
                    encoding="utf-8",
                    decode_responses=True,
                    socket_connect_timeout=2,
                    socket_timeout=2,
                )
                await self._redis.ping()

                self._storage = RedisStorage(self._redis)
                logger.info("Rate limiter initialized with Redis")
            except Exception as e:
                logger.warning(f"Failed to initialize Redis rate limiter, falling back to in-memory: {e}")
                self._redis = None
                self._storage = MemoryStorage()
        else:
            self._storage = MemoryStorage()

        # Always initialize limiters (with Redis or in-memory storage)
        self._login_limiter = MovingWindowRateLimiter(self._storage)
        self._register_limiter = MovingWindowRateLimiter(self._storage)
        self._challenge_limiter = MovingWindowRateLimiter(self._storage)
        self._enabled = True  # Rate limiting is always enabled (Redis or in-memory)

    async def close(self):
        if self._redis:
            await self._redis.close()

    def _get_client_ip(self, request) -> str:
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            return forwarded.split(",")[0].strip()
        return request.client.host if request.client else "unknown"

    async def check_login_rate_limit(self, request) -> Tuple[bool, Optional[str]]:
        if not self._enabled or not self._login_limiter:
            return True, None

        client_ip = self._get_client_ip(request)
        key = f"login:{client_ip}"

        try:
            item = RateLimitItemPerMinute(settings.rate_limit_requests)
            result = self._login_limiter.hit(item, key)
            # Handle both sync and async hit methods (for tests)
            if asyncio.iscoroutine(result):
                allowed = await result
            else:
                allowed = result
            if not allowed:
                return False, f"Rate limit exceeded. Try again in {settings.rate_limit_window_seconds} seconds."
            return True, None
        except Exception as e:
            logger.warning(f"Rate limit check failed, failing open: {e}")
            return True, None

    async def check_register_rate_limit(self, request) -> Tuple[bool, Optional[str]]:
        if not self._enabled or not self._register_limiter:
            return True, None

        client_ip = self._get_client_ip(request)
        key = f"register:{client_ip}"

        try:
            item = RateLimitItemPerMinute(settings.rate_limit_requests)
            result = self._register_limiter.hit(item, key)
            if asyncio.iscoroutine(result):
                allowed = await result
            else:
                allowed = result
            if not allowed:
                return False, f"Rate limit exceeded. Try again in {settings.rate_limit_window_seconds} seconds."
            return True, None
        except Exception as e:
            logger.warning(f"Rate limit check failed, failing open: {e}")
            return True, None

    async def check_challenge_rate_limit(self, request) -> Tuple[bool, Optional[str]]:
        if not self._enabled or not self._challenge_limiter:
            return True, None

        client_ip = self._get_client_ip(request)
        key = f"challenge:{client_ip}"

        try:
            item = RateLimitItemPerMinute(settings.rate_limit_challenge_requests)
            result = self._challenge_limiter.hit(item, key)
            if asyncio.iscoroutine(result):
                allowed = await result
            else:
                allowed = result
            if not allowed:
                return False, f"Too many challenge requests. Try again in {settings.rate_limit_challenge_window_seconds} seconds."
            return True, None
        except Exception as e:
            logger.warning(f"Challenge rate limit check failed, failing open: {e}")
            return True, None

    async def create_challenge(self, request) -> Optional[Challenge]:
        allowed, error = await self.check_challenge_rate_limit(request)
        if not allowed:
            return None

        challenge_id = secrets.token_urlsafe(16)
        challenge = secrets.token_hex(16)
        difficulty = settings.challenge_difficulty
        created_at = time.time()
        expires_at = created_at + settings.challenge_ttl_seconds

        challenge_obj = Challenge(
            challenge_id=challenge_id,
            challenge=challenge,
            difficulty=difficulty,
            created_at=created_at,
            expires_at=expires_at,
        )

        try:
            data = {
                "challenge_id": challenge_id,
                "challenge": challenge,
                "difficulty": difficulty,
                "created_at": created_at,
                "expires_at": expires_at,
                "solved": False,
            }
            if self._redis:
                await self._redis.setex(
                    f"challenge:{challenge_id}",
                    settings.challenge_ttl_seconds,
                    json.dumps(data),
                )
            else:
                # Store in memory with expiration tracking
                self._storage.storage[f"challenge:{challenge_id}"] = json.dumps(data)
            return challenge_obj
        except Exception as e:
            logger.warning(f"Failed to create challenge: {e}")
            return None

    async def verify_challenge(self, challenge_id: str, nonce: str) -> Tuple[bool, Optional[str]]:
        try:
            if self._redis:
                data = await self._redis.get(f"challenge:{challenge_id}")
            else:
                data = self._storage.storage.get(f"challenge:{challenge_id}")

            if not data:
                return False, "Invalid or expired challenge"

            challenge_data = json.loads(data)

            if challenge_data.get("solved"):
                return False, "Challenge already used"

            if time.time() > challenge_data["expires_at"]:
                return False, "Challenge expired"

            difficulty = challenge_data["difficulty"]
            challenge = challenge_data["challenge"]

            combined = f"{challenge}{nonce}"
            hash_result = hashlib.sha256(combined.encode()).hexdigest()

            if not hash_result.startswith("0" * difficulty):
                return False, f"Invalid solution. Need {difficulty} leading zeros."

            if self._redis:
                await self._redis.delete(f"challenge:{challenge_id}")
            else:
                self._storage.storage.pop(f"challenge:{challenge_id}", None)

            return True, None

        except Exception as e:
            logger.warning(f"Challenge verification failed: {e}")
            return False, "Verification error"

    async def is_enabled(self) -> bool:
        return self._enabled

    async def is_redis_connected(self) -> bool:
        if not self._redis:
            return False
        try:
            await self._redis.ping()
            return True
        except Exception:
            return False


rate_limiter = RateLimiter()