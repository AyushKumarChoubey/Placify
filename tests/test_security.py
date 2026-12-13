import os
import unittest

os.environ.setdefault(
    "SECRET_KEY",
    "test-only-secret-key-that-is-at-least-32-bytes-long",
)

from jose import jwt

from backend.config import settings
from backend.services.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


class SecurityServiceTests(unittest.TestCase):
    def test_password_hash_verifies_without_storing_plaintext(self):
        password = "a-long-test-password-123"
        password_hash = hash_password(password)

        self.assertNotEqual(password_hash, password)
        self.assertTrue(verify_password(password, password_hash))
        self.assertFalse(verify_password("incorrect-password", password_hash))

    def test_access_token_contains_required_claims(self):
        token = create_access_token(42, "seeker")
        payload = decode_access_token(token)

        self.assertIsNotNone(payload)
        self.assertEqual(payload["sub"], "42")
        self.assertEqual(payload["role"], "seeker")
        self.assertEqual(len(payload["jti"]), 32)
        self.assertIn("exp", payload)
        self.assertIn("iat", payload)

    def test_tampered_token_is_rejected(self):
        token = create_access_token(42, "seeker")
        header, body, signature = token.split(".")
        replacement = "A" if signature[0] != "A" else "B"
        tampered = f"{header}.{body}.{replacement}{signature[1:]}"

        self.assertIsNone(decode_access_token(tampered))

    def test_token_without_jti_is_rejected(self):
        token = jwt.encode(
            {"sub": "42", "role": "seeker", "exp": 4102444800},
            settings.secret_key.get_secret_value(),
            algorithm=settings.algorithm,
        )

        self.assertIsNone(decode_access_token(token))


if __name__ == "__main__":
    unittest.main()
