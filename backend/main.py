from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

import backend.models  # noqa: F401  (registers all tables)
from backend.config import settings
from backend.routers import (
    analysis,
    applications,
    auth,
    candidates,
    jobs,
    profiles,
    recruiter,
    resumes,
)
from backend.rate_limit import rate_limiter
from backend.services.session_management import session_manager
from backend.services.csrf import csrf_protection


@asynccontextmanager
async def lifespan(app: FastAPI):
    await rate_limiter.initialize()
    await session_manager.initialize()
    yield
    await rate_limiter.close()
    await session_manager.close()


app = FastAPI(
    title="Placify API",
    version="0.1.0",
    lifespan=lifespan,
    description="""
Placify API - AI-Powered Resume Platform

## Authentication & Rate Limiting

The API implements rate limiting on authentication endpoints to prevent abuse:

- **Login** (`POST /auth/login`): 5 requests per minute per IP
- **Registration** (`POST /auth/register`): 3 requests per minute per IP
- **Challenge** (`POST /auth/challenge`): 10 requests per minute per IP

When rate limited, responses include:
- `429 Too Many Requests` status code
- `Retry-After` header indicating seconds until retry

## Proof-of-Work Challenges

For additional protection, clients can request a proof-of-work challenge:
1. Request a challenge: `POST /auth/challenge`
2. Solve the challenge (find nonce where SHA256(challenge + nonce) has required leading zeros)
3. Login with challenge: `POST /auth/login/challenge`

## Security Headers

All authentication responses include security headers:
- `WWW-Authenticate: Bearer` on 401 responses
- `Retry-After` on 429 responses
- Rate limit headers on auth endpoints
""",
    contact={
        "name": "Placify API",
    },
    license_info={
        "name": "MIT",
    },
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=settings.cors_allow_credentials,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*", "X-CSRF-Token"],
    expose_headers=["X-CSRF-Token"],
)


@app.middleware("http")
async def csrf_middleware(request: Request, call_next):
    """Add CSRF token to response for cookie-authenticated requests."""
    # Only apply CSRF for state-changing methods on auth endpoints
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        # Skip CSRF for endpoints that use token auth (bearer) rather than cookie auth
        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            # This is likely a cookie-based request, add CSRF token
            csrf_token = csrf_protection.generate_token()
            # Store token in request state for use in endpoint
            request.state.csrf_token = csrf_token

    response = await call_next(request)

    # If we generated a CSRF token, set it as a cookie
    if hasattr(request.state, "csrf_token"):
        csrf_protection.set_cookie(response, request.state.csrf_token)

    return response


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    """Add security headers to all responses."""
    response = await call_next(request)

    # Security headers
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"

    # CSP for API responses
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
    )

    # HSTS (only in production with HTTPS)
    if settings.secure_cookies:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"

    return response


@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    if request.url.path in ("/auth/login", "/auth/register") and request.method == "POST":
        if request.url.path == "/auth/login":
            allowed, error = await rate_limiter.check_login_rate_limit(request)
        else:
            allowed, error = await rate_limiter.check_register_rate_limit(request)

        if not allowed:
            return Response(
                content=error,
                status_code=429,
                media_type="text/plain",
                headers={"Retry-After": str(settings.rate_limit_window_seconds)},
            )

    response = await call_next(request)
    return response


app.include_router(auth.router)
app.include_router(profiles.router)
app.include_router(jobs.router)
app.include_router(applications.router)
app.include_router(candidates.router)
app.include_router(analysis.router)
app.include_router(recruiter.router)
app.include_router(resumes.router)


@app.get("/health", tags=["system"], summary="Health Check")
def health_check():
    """
    Basic health check endpoint.

    Returns:
        dict: Status of the API service
    """
    return {"status": "ok"}


@app.get("/health/rate-limiter", tags=["system"], summary="Rate Limiter Health")
async def rate_limiter_health():
    """
    Check rate limiter and Redis connectivity status.

    Returns:
        dict: Rate limiter status including Redis connectivity
    """
    return {
        "enabled": await rate_limiter.is_enabled(),
        "redis_connected": await rate_limiter.is_redis_connected(),
        "storage_type": "redis" if await rate_limiter.is_redis_connected() else "memory",
    }
