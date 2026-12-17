import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from jose import JWTError, jwt
from passlib.context import CryptContext

from backend.config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# Pre-computed dummy hash for timing-safe password verification on nonexistent users
# This prevents user enumeration via timing side-channels
DUMMY_PASSWORD_HASH = pwd_context.hash("__dummy__nonexistent_user__")


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return pwd_context.verify(plain, hashed)
    except Exception:
        return False


def timing_safe_compare(a: str | bytes, b: str | bytes) -> bool:
    if isinstance(a, str):
        a = a.encode()
    if isinstance(b, str):
        b = b.encode()
    return hmac.compare_digest(a, b)


def generate_nonce() -> str:
    return secrets.token_hex(16)


def verify_pow_challenge(challenge: str, nonce: str, difficulty: int) -> bool:
    import hashlib
    combined = f"{challenge}{nonce}"
    hash_result = hashlib.sha256(combined.encode()).hexdigest()
    return hash_result.startswith("0" * difficulty)


def create_access_token(user_id: int, role: str) -> str:
    expire = datetime.now(timezone.utc) + timedelta(
        minutes=settings.access_token_expire_minutes
    )
    payload = {"sub": str(user_id), "role": role, "exp": expire}
    return jwt.encode(
        payload, settings.secret_key, algorithm=settings.algorithm
    )


def decode_access_token(token: str) -> Optional[dict]:
    try:
        return jwt.decode(
            token, settings.secret_key, algorithms=[settings.algorithm]
        )
    except JWTError:
        return None


__all__ = [
    "hash_password",
    "verify_password",
    "timing_safe_compare",
    "generate_nonce",
    "verify_pow_challenge",
    "create_access_token",
    "decode_access_token",
    "pwd_context",
    "DUMMY_PASSWORD_HASH",
]