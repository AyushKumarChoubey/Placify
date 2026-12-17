"""CSRF protection for cookie-authenticated endpoints.

Implements double-submit cookie pattern with HMAC-signed tokens.
"""

import hmac
import hashlib
import secrets
import time
from typing import Optional

from fastapi import Request, Response, HTTPException, status
from backend.config import settings


class CSRFProtection:
    """CSRF token generation and validation using double-submit cookie pattern."""

    def __init__(self, secret_key: str, cookie_name: str = "csrf_token"):
        self.secret_key = secret_key.encode()
        self.cookie_name = cookie_name
        self.token_ttl = 3600  # 1 hour

    def generate_token(self) -> str:
        """Generate a new CSRF token."""
        return secrets.token_urlsafe(32)

    def sign_token(self, token: str) -> str:
        """Create HMAC signature for token."""
        message = f"{token}:{int(time.time())}".encode()
        signature = hmac.new(self.secret_key, message, hashlib.sha256).hexdigest()
        return f"{token}:{signature}"

    def verify_token(self, token: str, signature: str) -> bool:
        """Verify HMAC signature."""
        message = f"{token}:{int(time.time())}".encode()
        expected = hmac.new(self.secret_key, message, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature)

    def parse_signed_token(self, signed_token: str) -> Optional[tuple[str, str]]:
        """Parse token and signature from signed token string."""
        parts = signed_token.rsplit(":", 1)
        if len(parts) != 2:
            return None
        return parts[0], parts[1]

    def set_cookie(self, response: Response, token: str) -> None:
        """Set CSRF cookie on response."""
        signed = self.sign_token(token)
        response.set_cookie(
            key=self.cookie_name,
            value=signed,
            httponly=True,
            secure=settings.cors_origins and any(o.startswith("https://") for o in settings.cors_origins),
            samesite="lax",
            max_age=self.token_ttl,
        )

    def get_token_from_cookie(self, request: Request) -> Optional[str]:
        """Extract and validate CSRF token from cookie."""
        signed = request.cookies.get(self.cookie_name)
        if not signed:
            return None
        parsed = self.parse_signed_token(signed)
        if not parsed:
            return None
        token, signature = parsed
        if not self.verify_token(token, signature):
            return None
        return token

    def get_token_from_header(self, request: Request) -> Optional[str]:
        """Extract CSRF token from X-CSRF-Token header."""
        return request.headers.get("X-CSRF-Token")

    def validate_request(self, request: Request) -> bool:
        """Validate CSRF token for state-changing requests."""
        # Skip validation for safe methods
        if request.method in ("GET", "HEAD", "OPTIONS", "TRACE"):
            return True

        # Skip CSRF for bearer token authentication (API clients)
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            return True

        # Only validate CSRF for cookie-based authentication flows
        # Check if refresh token cookie is present (indicating cookie-based auth)
        from backend.config import settings
        refresh_cookie = request.cookies.get(settings.refresh_token_cookie_name)
        if not refresh_cookie:
            return True

        cookie_token = self.get_token_from_cookie(request)
        header_token = self.get_token_from_header(request)

        if not cookie_token or not header_token:
            return False

        return hmac.compare_digest(cookie_token, header_token)

    def require_csrf(self, request: Request) -> None:
        """Dependency that raises if CSRF validation fails."""
        if not self.validate_request(request):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="CSRF token validation failed",
            )


# Global instance
csrf_protection = CSRFProtection(settings.secret_key)