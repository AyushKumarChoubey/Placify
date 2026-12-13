import hmac
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.config import settings
from backend.database import get_db
from backend.dependencies import get_current_user, oauth2_scheme
from backend.models import (
    RecruiterProfile,
    RevokedToken,
    SeekerProfile,
    User,
)
from backend.schemas.auth import Token, UserCreate, UserOut
from backend.services.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=UserOut, status_code=201)
def register(payload: UserCreate, db: Session = Depends(get_db)):
    # Recruiter accounts can access candidate data and hiring actions.
    # Require an out-of-band invitation code before granting that role.
    if payload.role == "recruiter":
        configured_code = settings.recruiter_signup_code
        supplied_code = (payload.recruiter_invite_code or "").encode("utf-8")
        expected_code = (
            configured_code.get_secret_value().encode("utf-8")
            if configured_code
            else b""
        )
        if not expected_code or not hmac.compare_digest(
            supplied_code, expected_code
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Recruiter registration requires a valid invitation code.",
            )

    email = str(payload.email).lower()

    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        role=payload.role,
    )
    db.add(user)
    db.flush()

    if payload.role == "seeker":
        db.add(SeekerProfile(user_id=user.id))
    else:
        db.add(RecruiterProfile(user_id=user.id))

    db.commit()
    db.refresh(user)
    return user


@router.post("/login", response_model=Token)
def login(
    form: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    # OAuth2PasswordRequestForm calls this field "username"; Placify uses email.
    email = form.username.strip().lower()
    user = db.scalar(select(User).where(User.email == email))

    if not user or not verify_password(form.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return Token(
        access_token=create_access_token(user.id, user.role),
        expires_in=settings.access_token_expire_minutes * 60,
        role=user.role,
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    token: str = Depends(oauth2_scheme),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    payload = decode_access_token(token)
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    expires_at = datetime.fromtimestamp(
        int(payload["exp"]), tz=timezone.utc
    )
    now = datetime.now(timezone.utc)

    # Prune expired entries opportunistically so the revocation table stays small.
    db.execute(
        delete(RevokedToken).where(RevokedToken.expires_at <= now)
    )
    db.add(RevokedToken(jti=payload["jti"], expires_at=expires_at))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user
