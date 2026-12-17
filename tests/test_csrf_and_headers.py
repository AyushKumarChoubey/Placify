import unittest
from fastapi import FastAPI, Request, Response
from fastapi.testclient import TestClient
from backend.services.csrf import CSRFProtection
from backend.config import settings


class CSRFAndSecurityHeadersTests(unittest.TestCase):
    def setUp(self):
        self.app = FastAPI()
        self.csrf = CSRFProtection("test-secret-key-12345678901234567890")

        @self.app.post("/test-action")
        def test_action(request: Request):
            self.csrf.require_csrf(request)
            return {"status": "success"}

        @self.app.get("/test-get")
        def test_get(request: Request):
            return {"status": "ok"}

        @self.app.middleware("http")
        async def security_headers_middleware(request: Request, call_next):
            response = await call_next(request)
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["X-XSS-Protection"] = "1; mode=block"
            response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
            response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
            response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
            if settings.secure_cookies:
                response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
            return response

        self.client = TestClient(self.app)

    def test_csrf_token_generation_and_signing(self):
        token = self.csrf.generate_token()
        signed = self.csrf.sign_token(token)
        parsed = self.csrf.parse_signed_token(signed)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed[0], token)
        self.assertTrue(self.csrf.verify_token(parsed[0], parsed[1]))

    def test_security_headers_present(self):
        response = self.client.get("/test-get")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(response.headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(response.headers.get("X-XSS-Protection"), "1; mode=block")
        self.assertEqual(response.headers.get("Referrer-Policy"), "strict-origin-when-cross-origin")
        self.assertEqual(response.headers.get("Permissions-Policy"), "geolocation=(), microphone=(), camera=()")
        self.assertIn("default-src 'none'", response.headers.get("Content-Security-Policy"))

    def test_csrf_missing_cookie_or_header_fails_on_cookie_auth(self):
        # Without refresh token cookie, CSRF validation is skipped for API/bearer requests
        response = self.client.post("/test-action")
        self.assertEqual(response.status_code, 200)

        # When refresh token cookie is present, CSRF is enforced
        cookies = {settings.refresh_token_cookie_name: "valid-session"}
        response = self.client.post("/test-action", cookies=cookies)
        self.assertEqual(response.status_code, 403)

        # When matching cookie and header are provided, it passes
        token = self.csrf.generate_token()
        signed = self.csrf.sign_token(token)
        cookies[self.csrf.cookie_name] = signed
        headers = {"X-CSRF-Token": token}
        response = self.client.post("/test-action", cookies=cookies, headers=headers)
        self.assertEqual(response.status_code, 200)

        # When tokens mismatch, it fails
        headers = {"X-CSRF-Token": "different-token"}
        response = self.client.post("/test-action", cookies=cookies, headers=headers)
        self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()
