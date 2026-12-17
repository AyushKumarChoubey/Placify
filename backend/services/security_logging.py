import logging
import json
from datetime import datetime, timezone
from typing import Optional, Dict, Any
from enum import Enum


class SecurityEventType(str, Enum):
    LOGIN_SUCCESS = "login_success"
    LOGIN_FAILURE = "login_failure"
    LOGIN_RATE_LIMITED = "login_rate_limited"
    REGISTER_SUCCESS = "register_success"
    REGISTER_FAILURE = "register_failure"
    REGISTER_RATE_LIMITED = "register_rate_limited"
    CHALLENGE_ISSUED = "challenge_issued"
    CHALLENGE_VERIFIED = "challenge_verified"
    CHALLENGE_FAILED = "challenge_failed"
    CHALLENGE_RATE_LIMITED = "challenge_rate_limited"
    TOKEN_REFRESH = "token_refresh"
    UNAUTHORIZED_ACCESS = "unauthorized_access"
    TOKEN_REVOCATION = "token_revocation"


class SecurityLogger:
    def __init__(self):
        self.logger = logging.getLogger("security")
        self.logger.setLevel(logging.INFO)

        if not self.logger.handlers:
            handler = logging.StreamHandler()
            formatter = logging.Formatter(
                "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
            )
            handler.setFormatter(formatter)
            self.logger.addHandler(handler)
            self.logger.propagate = False

    def _get_client_ip(self, request) -> str:
        if request is None:
            return "unknown"
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            return forwarded.split(",")[0].strip()
        return request.client.host if request.client else "unknown"

    def _get_user_agent(self, request) -> str:
        if request is None:
            return "unknown"
        return request.headers.get("User-Agent", "unknown")

    def log_event(
        self,
        event_type: SecurityEventType,
        request,
        user_id: Optional[int] = None,
        email: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
        success: bool = True,
    ):
        client_ip = self._get_client_ip(request)
        user_agent = self._get_user_agent(request)

        event = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event_type": event_type.value,
            "client_ip": client_ip,
            "user_agent": user_agent,
            "user_id": user_id,
            "email": email,
            "success": success,
            "details": details or {},
        }

        if success:
            self.logger.info(json.dumps(event))
        else:
            self.logger.warning(json.dumps(event))

    def login_success(self, request, user_id: int, email: str):
        self.log_event(SecurityEventType.LOGIN_SUCCESS, request, user_id, email)

    def login_failure(self, request, email: str, reason: str = "invalid_credentials"):
        self.log_event(
            SecurityEventType.LOGIN_FAILURE,
            request,
            email=email,
            details={"reason": reason},
            success=False,
        )

    def login_rate_limited(self, request, email: Optional[str] = None):
        self.log_event(
            SecurityEventType.LOGIN_RATE_LIMITED,
            request,
            email=email,
            success=False,
        )

    def register_success(self, request, user_id: int, email: str):
        self.log_event(SecurityEventType.REGISTER_SUCCESS, request, user_id, email)

    def register_failure(self, request, email: str, reason: str):
        self.log_event(
            SecurityEventType.REGISTER_FAILURE,
            request,
            email=email,
            details={"reason": reason},
            success=False,
        )

    def register_rate_limited(self, request, email: Optional[str] = None):
        self.log_event(
            SecurityEventType.REGISTER_RATE_LIMITED,
            request,
            email=email,
            success=False,
        )

    def challenge_issued(self, request, challenge_id: str):
        self.log_event(
            SecurityEventType.CHALLENGE_ISSUED,
            request,
            details={"challenge_id": challenge_id},
        )

    def challenge_verified(self, request, challenge_id: str):
        self.log_event(
            SecurityEventType.CHALLENGE_VERIFIED,
            request,
            details={"challenge_id": challenge_id},
        )

    def challenge_failed(self, request, challenge_id: str, reason: str):
        self.log_event(
            SecurityEventType.CHALLENGE_FAILED,
            request,
            details={"challenge_id": challenge_id, "reason": reason},
            success=False,
        )

    def challenge_rate_limited(self, request):
        self.log_event(
            SecurityEventType.CHALLENGE_RATE_LIMITED,
            request,
            success=False,
        )

    def token_revocation_event(self, request, user_id: Optional[int] = None, reason: str = "logout"):
        self.log_event(
            SecurityEventType.TOKEN_REVOCATION,
            request,
            user_id=user_id,
            details={"reason": reason},
            success=True,
        )


security_logger = SecurityLogger()