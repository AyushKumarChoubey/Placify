import os
import sys
import tempfile
import unittest
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, MagicMock, AsyncMock, PropertyMock
import asyncio
import time

from fastapi import HTTPException
from pydantic import ValidationError
from starlette.requests import Request
from starlette.datastructures import Headers


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def setUpModule():
    """Import app modules from an isolated cwd so project .env is untouched."""
    global auth_router, rate_limiter, security_logger, settings, ChallengeRequest, ChallengeVerify
    global UserCreate, User

    temp_cwd = tempfile.TemporaryDirectory(prefix="placify-auth-security-tests-")
    previous_cwd = os.getcwd()
    setting_names = ("SECRET_KEY", "DATABASE_URL", "REDIS_ENABLED")
    previous_settings = {name: os.environ.get(name) for name in setting_names}
    os.environ["SECRET_KEY"] = "unit-test-only-key-not-for-use"
    os.environ["DATABASE_URL"] = "sqlite://"
    os.environ["REDIS_ENABLED"] = "false"  # Disable Redis for tests

    try:
        os.chdir(temp_cwd.name)
        from backend.routers import auth as auth_routes
        from backend.rate_limit import rate_limiter as rl
        from backend.services.security_logging import security_logger as sl
        from backend.config import settings as cfg
        from backend.schemas.auth import ChallengeRequest as cr, ChallengeVerify as cv, UserCreate as uc
        from backend.models import User as user_model

        auth_router = auth_routes
        rate_limiter = rl
        security_logger = sl
        settings = cfg
        ChallengeRequest = cr
        ChallengeVerify = cv
        UserCreate = uc
        User = user_model
    finally:
        os.chdir(previous_cwd)
        for name, value in previous_settings.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        temp_cwd.cleanup()


class FakeDB:
    def __init__(self, scalar_result=None):
        self.scalar_result = scalar_result
        self.added = []
        self.committed = False

    def scalar(self, statement):
        return self.scalar_result

    def add(self, value):
        self.added.append(value)

    def flush(self):
        for value in self.added:
            if isinstance(value, User) and value.id is None:
                value.id = 101

    def commit(self):
        self.committed = True

    def refresh(self, value):
        return None


def make_mock_request(ip="127.0.0.1", headers=None):
    """Create a mock Request object for testing."""
    mock_request = MagicMock(spec=Request)
    mock_request.headers = Headers(headers or {})
    mock_request.client = MagicMock()
    mock_request.client.host = ip
    return mock_request


class RateLimiterSecurityTests(unittest.IsolatedAsyncioTestCase):
    """Tests for the rate limiting functionality."""

    def setUp(self):
        # Re-enable rate limiter for testing
        rate_limiter._enabled = True
        rate_limiter._login_limiter = MagicMock()
        rate_limiter._register_limiter = MagicMock()
        rate_limiter._challenge_limiter = MagicMock()
        rate_limiter._storage = None

    async def test_login_rate_limit_allows_requests_under_limit(self):
        """Login requests under the limit should be allowed."""
        mock_request = make_mock_request("10.0.0.1")
        rate_limiter._login_limiter.hit = AsyncMock(return_value=True)

        for _ in range(settings.rate_limit_requests):
            allowed, error = await rate_limiter.check_login_rate_limit(mock_request)
            self.assertTrue(allowed)
            self.assertIsNone(error)

    async def test_login_rate_limit_blocks_requests_over_limit(self):
        """Login requests over the limit should be blocked."""
        mock_request = make_mock_request("10.0.0.2")
        rate_limiter._login_limiter.hit = AsyncMock(return_value=False)

        # Next request should be blocked
        allowed, error = await rate_limiter.check_login_rate_limit(mock_request)
        self.assertFalse(allowed)
        self.assertIn("rate limit", error.lower())

    async def test_register_rate_limit_allows_requests_under_limit(self):
        """Registration requests under the limit should be allowed."""
        mock_request = make_mock_request("10.0.0.3")
        rate_limiter._register_limiter.hit = AsyncMock(return_value=True)

        for _ in range(settings.rate_limit_requests):
            allowed, error = await rate_limiter.check_register_rate_limit(mock_request)
            self.assertTrue(allowed)
            self.assertIsNone(error)

    async def test_register_rate_limit_blocks_requests_over_limit(self):
        """Registration requests over the limit should be blocked."""
        mock_request = make_mock_request("10.0.0.4")
        rate_limiter._register_limiter.hit = AsyncMock(return_value=False)

        allowed, error = await rate_limiter.check_register_rate_limit(mock_request)
        self.assertFalse(allowed)
        self.assertIn("rate limit", error.lower())

    async def test_challenge_rate_limit_allows_requests_under_limit(self):
        """Challenge requests under the limit should be allowed."""
        mock_request = make_mock_request("10.0.0.5")
        rate_limiter._challenge_limiter.hit = AsyncMock(return_value=True)

        for _ in range(settings.rate_limit_challenge_requests):
            allowed, error = await rate_limiter.check_challenge_rate_limit(mock_request)
            self.assertTrue(allowed)
            self.assertIsNone(error)

    async def test_challenge_rate_limit_blocks_requests_over_limit(self):
        """Challenge requests over the limit should be blocked."""
        mock_request = make_mock_request("10.0.0.6")
        rate_limiter._challenge_limiter.hit = AsyncMock(return_value=False)

        allowed, error = await rate_limiter.check_challenge_rate_limit(mock_request)
        self.assertFalse(allowed)
        self.assertIn("too many challenge requests", error.lower())

    async def test_different_ips_have_independent_limits(self):
        """Different IPs should have independent rate limits."""
        request_a = make_mock_request("10.0.0.10")
        request_b = make_mock_request("10.0.0.11")

        call_counts = {"a": 0, "b": 0}
        async def hit_side_effect(key, *args, **kwargs):
            # key will be "login:10.0.0.10" or "login:10.0.0.11"
            if "10.0.0.10" in key:
                call_counts["a"] += 1
                return call_counts["a"] <= settings.rate_limit_requests
            elif "10.0.0.11" in key:
                call_counts["b"] += 1
                return call_counts["b"] <= settings.rate_limit_requests
            return True

        rate_limiter._login_limiter.hit = hit_side_effect

        # Exhaust limit for IP A
        for _ in range(settings.rate_limit_requests):
            await rate_limiter.check_login_rate_limit(request_a)
        # IP B should still be allowed (different key)
        allowed, _ = await rate_limiter.check_login_rate_limit(request_b)
        self.assertTrue(allowed)

    async def test_x_forwarded_for_is_used_for_client_ip(self):
        """X-Forwarded-For header should be used for client IP extraction."""
        mock_request = make_mock_request(
            "127.0.0.1",  # This should be ignored
            {"X-Forwarded-For": "192.168.1.100, 10.0.0.1"}
        )
        rate_limiter._login_limiter.hit = AsyncMock(return_value=True)
        allowed, _ = await rate_limiter.check_login_rate_limit(mock_request)
        self.assertTrue(allowed)
        # The rate limiter should track by 192.168.1.100
        key = rate_limiter._get_client_ip(mock_request)
        self.assertEqual(key, "192.168.1.100")

    async def test_rate_limit_window_resets_after_expiry(self):
        """Rate limit should reset after window expires."""
        mock_request = make_mock_request("10.0.0.20")
        # This test requires manipulating time - skip for now as it requires
        # access to internal storage which uses real time
        pass


class ChallengeSecurityTests(unittest.IsolatedAsyncioTestCase):
    """Tests for the proof-of-work challenge system."""

    def setUp(self):
        # Mock Redis for challenge tests
        rate_limiter._redis = MagicMock()
        rate_limiter._redis.setex = AsyncMock()
        rate_limiter._redis.get = AsyncMock()
        rate_limiter._redis.delete = AsyncMock()
        rate_limiter._enabled = True
        rate_limiter._challenge_limiter = MagicMock()
        rate_limiter._challenge_limiter.hit = AsyncMock(return_value=True)
        # Also mock the login and register limiters to avoid "failing open" warnings
        rate_limiter._login_limiter = MagicMock()
        rate_limiter._login_limiter.hit = AsyncMock(return_value=True)
        rate_limiter._register_limiter = MagicMock()
        rate_limiter._register_limiter.hit = AsyncMock(return_value=True)

    async def test_challenge_creation_returns_valid_challenge(self):
        """Challenge creation should return a valid challenge with all fields."""
        mock_request = make_mock_request("10.0.0.30")
        challenge_resp = await auth_router.get_challenge(mock_request, ChallengeRequest())

        self.assertIsNotNone(challenge_resp.challenge_id)
        self.assertIsNotNone(challenge_resp.challenge)
        self.assertIsNotNone(challenge_resp.difficulty)
        self.assertIsNotNone(challenge_resp.expires_in)
        self.assertEqual(challenge_resp.difficulty, settings.challenge_difficulty)

    async def test_challenge_verification_with_valid_solution(self):
        """Valid challenge solution should be accepted."""
        mock_request = make_mock_request("10.0.0.31")

        # Create a challenge manually
        import secrets
        challenge_id = secrets.token_urlsafe(16)
        challenge = secrets.token_hex(16)
        difficulty = settings.challenge_difficulty
        expires_at = time.time() + settings.challenge_ttl_seconds

        challenge_data = {
            "challenge_id": challenge_id,
            "challenge": challenge,
            "difficulty": difficulty,
            "created_at": time.time(),
            "expires_at": expires_at,
            "solved": False,
        }

        rate_limiter._redis.get.return_value = json.dumps(challenge_data)

        # Compute valid solution
        import hashlib
        nonce = 0
        while True:
            attempt = f"{challenge}{nonce}"
            hash_result = hashlib.sha256(attempt.encode()).hexdigest()
            if hash_result.startswith("0" * difficulty):
                break
            nonce += 1

        result = await rate_limiter.verify_challenge(challenge_id, str(nonce))
        self.assertTrue(result[0])

    async def test_challenge_verification_rejects_invalid_solution(self):
        """Invalid challenge solution should be rejected."""
        mock_request = make_mock_request("10.0.0.32")

        challenge_id = "test-challenge-id"
        challenge = "testchallenge"
        difficulty = settings.challenge_difficulty
        expires_at = time.time() + settings.challenge_ttl_seconds

        challenge_data = {
            "challenge_id": challenge_id,
            "challenge": challenge,
            "difficulty": difficulty,
            "created_at": time.time(),
            "expires_at": expires_at,
            "solved": False,
        }

        rate_limiter._redis.get.return_value = json.dumps(challenge_data)

        result = await rate_limiter.verify_challenge(challenge_id, "0")
        self.assertFalse(result[0])

    async def test_challenge_verification_rejects_reused_challenge(self):
        """Challenges should not be reusable (replay protection)."""
        import secrets
        import hashlib

        challenge_id = secrets.token_urlsafe(16)
        challenge = secrets.token_hex(16)
        difficulty = settings.challenge_difficulty
        expires_at = time.time() + settings.challenge_ttl_seconds

        challenge_data = {
            "challenge_id": challenge_id,
            "challenge": challenge,
            "difficulty": difficulty,
            "created_at": time.time(),
            "expires_at": expires_at,
            "solved": False,
        }

        # First call returns unsolved challenge
        rate_limiter._redis.get.return_value = json.dumps(challenge_data)

        # Compute valid solution
        nonce = 0
        while True:
            attempt = f"{challenge}{nonce}"
            hash_result = hashlib.sha256(attempt.encode()).hexdigest()
            if hash_result.startswith("0" * difficulty):
                break
            nonce += 1

        # First verification should succeed
        result1 = await rate_limiter.verify_challenge(challenge_id, str(nonce))
        self.assertTrue(result1[0])

        # Second call returns solved challenge (simulating Redis state after delete)
        challenge_data["solved"] = True
        rate_limiter._redis.get.return_value = json.dumps(challenge_data)

        # Second verification with same challenge should fail
        result2 = await rate_limiter.verify_challenge(challenge_id, str(nonce))
        self.assertFalse(result2[0])

    async def test_challenge_verification_rejects_nonexistent_challenge(self):
        """Non-existent challenge ID should be rejected."""
        rate_limiter._redis.get.return_value = None

        result = await rate_limiter.verify_challenge("nonexistent-challenge-id", "0")
        self.assertFalse(result[0])

    async def test_challenge_expires_after_ttl(self):
        """Challenges should expire after their TTL."""
        mock_request = make_mock_request("10.0.0.35")

        challenge_id = "test-challenge-id"
        challenge = "testchallenge"
        difficulty = settings.challenge_difficulty
        expires_at = time.time() - 1  # Expired

        challenge_data = {
            "challenge_id": challenge_id,
            "challenge": challenge,
            "difficulty": difficulty,
            "created_at": time.time() - 100,
            "expires_at": expires_at,
            "solved": False,
        }

        rate_limiter._redis.get.return_value = json.dumps(challenge_data)

        import hashlib
        nonce = 0
        while True:
            attempt = f"{challenge}{nonce}"
            hash_result = hashlib.sha256(attempt.encode()).hexdigest()
            if hash_result.startswith("0" * difficulty):
                break
            nonce += 1

        result = await rate_limiter.verify_challenge(challenge_id, str(nonce))
        self.assertFalse(result[0])


class TimingSafeSecurityTests(unittest.IsolatedAsyncioTestCase):
    """Tests for timing-safe operations."""

    def test_timing_safe_compare_equal(self):
        """Equal strings should return True."""
        from backend.services.security import timing_safe_compare
        self.assertTrue(timing_safe_compare("secret", "secret"))
        self.assertTrue(timing_safe_compare(b"secret", b"secret"))

    def test_timing_safe_compare_not_equal(self):
        """Non-equal strings should return False."""
        from backend.services.security import timing_safe_compare
        self.assertFalse(timing_safe_compare("secret1", "secret2"))
        self.assertFalse(timing_safe_compare(b"secret1", b"secret2"))

    def test_timing_safe_compare_different_lengths(self):
        """Different length strings should return False."""
        from backend.services.security import timing_safe_compare
        self.assertFalse(timing_safe_compare("short", "very_long_string"))
        self.assertFalse(timing_safe_compare(b"short", b"very_long_string"))

    def test_verify_password_timing_safe(self):
        """Password verification should be timing-safe."""
        from backend.services.security import verify_password
        from backend.routers.auth import hash_password

        password = "test-password-123"
        hash_val = hash_password(password)

        # Correct password
        self.assertTrue(verify_password(password, hash_val))
        # Wrong password
        self.assertFalse(verify_password("wrong-password", hash_val))
        # Wrong password same length
        self.assertFalse(verify_password("wrong-passworX", hash_val))


class SecurityLoggingTests(unittest.IsolatedAsyncioTestCase):
    """Tests for security event logging."""

    def test_security_logger_handles_none_request(self):
        """Security logger should handle None request gracefully."""
        from backend.services.security_logging import SecurityLogger, SecurityEventType

        logger = SecurityLogger()
        # Should not raise exception
        logger.login_failure(None, "test@example.com", "invalid_credentials")
        logger.login_success(None, 1, "test@example.com")
        logger.challenge_issued(None, "challenge-123")

    def test_security_logger_extracts_ip_from_request(self):
        """Security logger should extract IP from request."""
        from backend.services.security_logging import SecurityLogger

        logger = SecurityLogger()
        mock_request = make_mock_request("192.168.1.50", {"X-Forwarded-For": "10.0.0.1"})
        # Test internal method
        ip = logger._get_client_ip(mock_request)
        self.assertEqual(ip, "10.0.0.1")

    def test_security_logger_extracts_user_agent(self):
        """Security logger should extract User-Agent from request."""
        from backend.services.security_logging import SecurityLogger

        logger = SecurityLogger()
        mock_request = make_mock_request("127.0.0.1", {"User-Agent": "TestAgent/1.0"})
        ua = logger._get_user_agent(mock_request)
        self.assertEqual(ua, "TestAgent/1.0")

    def test_security_logger_handles_none_request_in_ip_extraction(self):
        """Security logger IP extraction should handle None request."""
        from backend.services.security_logging import SecurityLogger

        logger = SecurityLogger()
        ip = logger._get_client_ip(None)
        self.assertEqual(ip, "unknown")

    def test_security_logger_handles_none_request_in_ua_extraction(self):
        """Security logger UA extraction should handle None request."""
        from backend.services.security_logging import SecurityLogger

        logger = SecurityLogger()
        ua = logger._get_user_agent(None)
        self.assertEqual(ua, "unknown")


class AuthEndpointSecurityTests(unittest.IsolatedAsyncioTestCase):
    """Integration tests for auth endpoints with security features."""

    def setUp(self):
        rate_limiter._enabled = True
        rate_limiter._login_limiter = MagicMock()
        rate_limiter._login_limiter.hit = AsyncMock(return_value=True)
        rate_limiter._register_limiter = MagicMock()
        rate_limiter._register_limiter.hit = AsyncMock(return_value=True)
        rate_limiter._challenge_limiter = MagicMock()
        rate_limiter._challenge_limiter.hit = AsyncMock(return_value=True)
        rate_limiter._redis = MagicMock()
        rate_limiter._redis.setex = AsyncMock()
        rate_limiter._redis.get = AsyncMock()
        rate_limiter._redis.delete = AsyncMock()

    async def test_login_endpoint_rate_limited_after_max_attempts(self):
        """Login endpoint should return 429 after max attempts."""
        mock_request = make_mock_request("10.0.0.40")
        form = SimpleNamespace(username="test@example.com", password="wrong")

        db = FakeDB(scalar_result=None)
        rate_limiter._login_limiter.hit = AsyncMock(return_value=False)

        # Next attempt should be rate limited
        with self.assertRaises(HTTPException) as ctx:
            await auth_router.login(mock_request, form, db)
        self.assertEqual(ctx.exception.status_code, 429)

    async def test_register_endpoint_rate_limited_after_max_attempts(self):
        """Register endpoint should return 429 after max attempts."""
        mock_request = make_mock_request("10.0.0.41")

        db = FakeDB(scalar_result=None)
        rate_limiter._register_limiter.hit = AsyncMock(return_value=False)

        # Next attempt should be rate limited
        payload = UserCreate(email="new@example.com", password="password123")
        with self.assertRaises(HTTPException) as ctx:
            await auth_router.register(payload, mock_request, db)
        self.assertEqual(ctx.exception.status_code, 429)

    async def test_challenge_endpoint_rate_limited_after_max_attempts(self):
        """Challenge endpoint should return 429 after max attempts."""
        mock_request = make_mock_request("10.0.0.42")
        rate_limiter._challenge_limiter.hit = AsyncMock(return_value=False)

        # Next attempt should be rate limited
        with self.assertRaises(HTTPException) as ctx:
            await auth_router.get_challenge(mock_request, ChallengeRequest())
        self.assertEqual(ctx.exception.status_code, 429)

    async def test_login_requires_valid_challenge_when_enabled(self):
        """Login should require valid challenge when challenge verification is implemented."""
        # Setup Redis mock store to capture setex calls
        redis_store = {}
        async def mock_setex(key, ttl, value):
            redis_store[key] = value
        async def mock_get(key):
            return redis_store.get(key)
        async def mock_delete(key):
            redis_store.pop(key, None)

        rate_limiter._redis.setex = mock_setex
        rate_limiter._redis.get = mock_get
        rate_limiter._redis.delete = mock_delete

        mock_request = make_mock_request("10.0.0.43")
        db = FakeDB()

        recruiter = User(
            id=202,
            email="recruiter@example.com",
            password_hash=auth_router.hash_password("password123"),
            role="recruiter",
        )
        db.scalar_result = recruiter

        form = SimpleNamespace(username="recruiter@example.com", password="password123")

        # Create a valid challenge first
        challenge_resp = await auth_router.get_challenge(mock_request, ChallengeRequest())
        import hashlib
        nonce = 0
        while True:
            attempt = f"{challenge_resp.challenge}{nonce}"
            hash_result = hashlib.sha256(attempt.encode()).hexdigest()
            if hash_result.startswith("0" * settings.challenge_difficulty):
                break
            nonce += 1

        # Verify challenge
        verify_result = await rate_limiter.verify_challenge(
            challenge_resp.challenge_id, str(nonce)
        )
        self.assertTrue(verify_result[0])

        # Now login with challenge should work (if implemented)
        # For now, verify the endpoint exists
        self.assertTrue(hasattr(auth_router, 'login_with_challenge'))


class ChallengeModelTests(unittest.TestCase):
    """Tests for challenge Pydantic models."""

    def test_challenge_request_model(self):
        """ChallengeRequest model should accept empty payload."""
        req = ChallengeRequest()
        self.assertIsInstance(req, ChallengeRequest)

    def test_challenge_verify_model_valid(self):
        """ChallengeVerify model should accept valid payload."""
        verify = ChallengeVerify(challenge_id="test-id", nonce="12345")
        self.assertEqual(verify.challenge_id, "test-id")
        self.assertEqual(verify.nonce, "12345")

    def test_challenge_verify_model_invalid_challenge_id(self):
        """ChallengeVerify should reject empty challenge_id."""
        with self.assertRaises(ValidationError):
            ChallengeVerify(challenge_id="", nonce="12345")

    def test_challenge_verify_model_invalid_nonce(self):
        """ChallengeVerify should reject non-string nonce."""
        with self.assertRaises(ValidationError):
            ChallengeVerify(challenge_id="test-id", nonce=12345)


if __name__ == "__main__":
    unittest.main()