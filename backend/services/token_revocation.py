from datetime import datetime, timezone

from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from backend.models import RevokedToken


class RevocationStorageUnavailable(Exception):
    """Raised when token revocation state cannot be read or persisted."""


def _rollback_safely(db: Session) -> None:
    try:
        db.rollback()
    except SQLAlchemyError:
        pass


def is_token_revoked(db: Session, jti: str) -> bool:
    try:
        return db.get(RevokedToken, jti) is not None
    except SQLAlchemyError:
        _rollback_safely(db)
        raise RevocationStorageUnavailable from None


def revoke_token(db: Session, jti: str, expires_at: datetime) -> bool:
    """Persist revocation; return False when the token was already revoked."""
    try:
        if db.get(RevokedToken, jti) is not None:
            return False

        now = datetime.now(timezone.utc)
        db.execute(delete(RevokedToken).where(RevokedToken.expires_at <= now))
        db.add(RevokedToken(jti=jti, expires_at=expires_at))
        db.commit()
        return True
    except IntegrityError:
        _rollback_safely(db)
        try:
            if db.get(RevokedToken, jti) is not None:
                return False
        except SQLAlchemyError:
            _rollback_safely(db)
        raise RevocationStorageUnavailable from None
    except SQLAlchemyError:
        _rollback_safely(db)
        raise RevocationStorageUnavailable from None
