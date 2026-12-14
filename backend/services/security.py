import math
import re
from datetime import datetime, timezone
from typing import Optional
from uuid import uuid4

from jose import JWTError, jwt
from passlib.context import CryptContext

from backend.config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
JWT_ALGORITHM = "HS256"
JWT_CLOCK_SKEW_SECONDS = 30
VALID_ROLES = frozenset({"seeker", "recruiter"})
JTI_PATTERN = re.compile(r"^[0-9a-f]{32}$")


def hash_password(password: str) -> str:
    try:
        byte_length = len(password.encode("utf-8"))
    except UnicodeEncodeError:
        raise ValueError("Password must contain valid UTF-8 characters.") from None
    if byte_length > 72:
        raise ValueError("Password must be at most 72 UTF-8 bytes.")
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


def create_access_token(user_id: int, role: str) -> str:
    issued_at = int(datetime.now(timezone.utc).timestamp())
    expire = issued_at + settings.access_token_expire_minutes * 60
    payload = {
        "sub": str(user_id),
        "role": role,
        "iat": issued_at,
        "exp": expire,
        "jti": uuid4().hex,
    }
    return jwt.encode(
        payload,
        settings.secret_key.get_secret_value(),
        algorithm=JWT_ALGORITHM,
    )


def decode_access_token(token: str) -> Optional[dict]:
    try:
        payload = jwt.decode(
            token,
            settings.secret_key.get_secret_value(),
            algorithms=[JWT_ALGORITHM],
            options={
                "require_exp": True,
                "require_iat": True,
                "require_jti": True,
                "require_sub": True,
                "verify_iat": True,
            },
        )
    except (JWTError, TypeError, ValueError, OverflowError):
        return None

    if not isinstance(payload, dict):
        return None

    subject = payload.get("sub")
    if not isinstance(subject, str) or not subject.isdecimal():
        return None
    try:
        if int(subject) <= 0 or str(int(subject)) != subject:
            return None
    except ValueError:
        return None

    if payload.get("role") not in VALID_ROLES:
        return None

    jti = payload.get("jti")
    if not isinstance(jti, str) or JTI_PATTERN.fullmatch(jti) is None:
        return None

    issued_at = payload.get("iat")
    expires_at = payload.get("exp")
    if not _is_numeric_date(issued_at) or not _is_numeric_date(expires_at):
        return None
    current_timestamp = datetime.now(timezone.utc).timestamp()
    if issued_at > current_timestamp + JWT_CLOCK_SKEW_SECONDS:
        return None
    if expires_at <= issued_at:
        return None

    return payload


def _is_numeric_date(value: object) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except (TypeError, OverflowError):
        return False
