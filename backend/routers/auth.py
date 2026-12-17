from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.dependencies import get_current_user
from backend.models import SeekerProfile, User
from backend.schemas.auth import (
    ChallengeRequest,
    ChallengeResponse,
    ChallengeVerify,
    Token,
    UserCreate,
    UserOut,
)
from backend.config import settings
from backend.services.security import (
    create_access_token,
    DUMMY_PASSWORD_HASH,
    generate_nonce,
    hash_password,
    verify_password,
    verify_pow_challenge,
)
from backend.services.security_logging import security_logger, SecurityEventType
from backend.rate_limit import rate_limiter
from backend.services.session_management import session_manager
from backend.services.csrf import csrf_protection

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/challenge", response_model=ChallengeResponse)
async def get_challenge(request: Request, payload: ChallengeRequest):
    challenge = await rate_limiter.create_challenge(request)
    if not challenge:
        security_logger.challenge_rate_limited(request)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many challenge requests. Try again later.",
        )

    security_logger.challenge_issued(request, challenge.challenge_id)

    return ChallengeResponse(
        challenge_id=challenge.challenge_id,
        challenge=challenge.challenge,
        difficulty=challenge.difficulty,
        expires_in=settings.challenge_ttl_seconds,
    )


@router.post("/register", response_model=UserOut, status_code=201)
async def register(
    payload: UserCreate,
    request: Request,
    db: Session = Depends(get_db),
):
    email = payload.email.lower()

    # Check rate limit
    allowed, error = await rate_limiter.check_register_rate_limit(request)
    if not allowed:
        security_logger.register_rate_limited(request, email)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=error,
            headers={"Retry-After": str(settings.rate_limit_window_seconds)},
        )

    if db.scalar(select(User).where(User.email == email)):
        security_logger.register_failure(request, email, "email_exists")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        role="seeker",
    )
    db.add(user)
    db.flush()  # assigns user.id without committing yet
    db.add(SeekerProfile(user_id=user.id))

    db.commit()
    db.refresh(user)

    security_logger.register_success(request, user.id, email)
    return user


@router.post("/login", response_model=Token)
async def login(
    request: Request,
    form: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    # Check rate limit
    allowed, error = await rate_limiter.check_login_rate_limit(request)
    if not allowed:
        security_logger.login_rate_limited(request, form.username.lower())
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=error,
            headers={"Retry-After": str(settings.rate_limit_window_seconds)},
        )

    # CSRF protection for cookie-based login
    csrf_protection.require_csrf(request)

    # OAuth2 forms call the field "username"; we use it for the email.
    email = form.username.lower()
    user = db.scalar(select(User).where(User.email == email))

    # Timing-safe verification: always call verify_password to prevent user enumeration
    # Use a pre-computed dummy hash for nonexistent users to maintain constant-time behavior
    password_valid = user and verify_password(form.password, user.password_hash)
    # Always perform verification to prevent timing attacks
    _ = verify_password(form.password, DUMMY_PASSWORD_HASH)

    if not password_valid:
        security_logger.login_failure(request, email)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    security_logger.login_success(request, user.id, email)

    refresh_token, family_id = await session_manager.create_session(user.id, user.role)
    token_resp = Token(
        access_token=create_access_token(user.id, user.role),
        role=user.role,
        refresh_token=refresh_token,
    )
    response = Response(
        content=token_resp.model_dump_json(),
        media_type="application/json",
    )
    response.set_cookie(
        key=settings.refresh_token_cookie_name,
        value=refresh_token,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="lax",
        max_age=settings.refresh_token_expire_days * 86400,
    )
    return response


@router.post("/login/challenge", response_model=Token)
async def login_with_challenge(
    request: Request,
    challenge_verify: ChallengeVerify,
    form: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    # Check rate limit
    allowed, error = await rate_limiter.check_login_rate_limit(request)
    if not allowed:
        security_logger.login_rate_limited(request, form.username.lower())
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=error,
            headers={"Retry-After": str(settings.rate_limit_window_seconds)},
        )

    # CSRF protection for cookie-based login
    csrf_protection.require_csrf(request)

    # Verify challenge
    valid, error = await rate_limiter.verify_challenge(
        challenge_verify.challenge_id, challenge_verify.nonce
    )
    if not valid:
        security_logger.challenge_failed(request, challenge_verify.challenge_id, error or "unknown")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error,
        )

    security_logger.challenge_verified(request, challenge_verify.challenge_id)

    # OAuth2 forms call the field "username"; we use it for the email.
    email = form.username.lower()
    user = db.scalar(select(User).where(User.email == email))

    # Timing-safe verification: always call verify_password to prevent user enumeration
    # Use a pre-computed dummy hash for nonexistent users to maintain constant-time behavior
    password_valid = user and verify_password(form.password, user.password_hash)
    # Always perform verification to prevent timing attacks
    _ = verify_password(form.password, DUMMY_PASSWORD_HASH)

    if not password_valid:
        security_logger.login_failure(request, email)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    security_logger.login_success(request, user.id, email)

    refresh_token, family_id = await session_manager.create_session(user.id, user.role)
    token_resp = Token(
        access_token=create_access_token(user.id, user.role),
        role=user.role,
        refresh_token=refresh_token,
    )
    response = Response(
        content=token_resp.model_dump_json(),
        media_type="application/json",
    )
    response.set_cookie(
        key=settings.refresh_token_cookie_name,
        value=refresh_token,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="lax",
        max_age=settings.refresh_token_expire_days * 86400,
    )
    return response


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


@router.post("/refresh", response_model=Token)
async def refresh_token(request: Request, response: Response):
    # Retrieve refresh token from cookie or header/body
    token = request.cookies.get(settings.refresh_token_cookie_name)
    if not token:
        # Check authorization header or body if cookie not present
        auth_header = request.headers.get("Authorization")
        if auth_header and auth_header.startswith("Bearer "):
            token = auth_header.split(" ", 1)[1]

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token missing.",
        )

    # CSRF protection for cookie-based refresh
    if token == request.cookies.get(settings.refresh_token_cookie_name):
        csrf_protection.require_csrf(request)

    new_token, new_family_id, payload, error = await session_manager.rotate_refresh_token(
        token, request=request
    )
    if error:
        response.delete_cookie(settings.refresh_token_cookie_name)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=error,
        )

    user_id = payload["user_id"]
    role = payload["role"]
    new_access_token = create_access_token(user_id, role)

    token_resp = Token(
        access_token=new_access_token,
        role=role,
        refresh_token=new_token,
    )

    res = Response(
        content=token_resp.model_dump_json(),
        media_type="application/json",
    )
    res.set_cookie(
        key=settings.refresh_token_cookie_name,
        value=new_token,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="lax",
        max_age=settings.refresh_token_expire_days * 86400,
    )
    return res


@router.post("/logout")
async def logout(request: Request, response: Response):
    token = request.cookies.get(settings.refresh_token_cookie_name)
    if not token:
        auth_header = request.headers.get("Authorization")
        if auth_header and auth_header.startswith("Bearer "):
            token = auth_header.split(" ", 1)[1]

    if token:
        await session_manager.revoke_session(token, request=request)

    res = Response(
        content='{"detail": "Logged out successfully."}',
        media_type="application/json",
    )
    res.delete_cookie(
        settings.refresh_token_cookie_name,
        secure=settings.secure_cookies,
        samesite="lax",
    )
    return res


@router.post("/logout-all")
async def logout_all(
    request: Request,
    response: Response,
    user: User = Depends(get_current_user),
):
    await session_manager.revoke_all_user_sessions(user.id, request=request)

    res = Response(
        content='{"detail": "Logged out of all sessions successfully."}',
        media_type="application/json",
    )
    res.delete_cookie(
        settings.refresh_token_cookie_name,
        secure=settings.secure_cookies,
        samesite="lax",
    )
    return res
