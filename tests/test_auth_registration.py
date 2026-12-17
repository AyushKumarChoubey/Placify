import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, MagicMock
import asyncio

from fastapi import HTTPException
from fastapi.routing import APIRoute
from pydantic import ValidationError
from starlette.requests import Request
from starlette.datastructures import Headers


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def setUpModule():
    """Import app modules from an isolated cwd so project .env is untouched."""
    global User, SeekerProfile, auth_router, candidates_router
    global require_recruiter, UserCreate

    temp_cwd = tempfile.TemporaryDirectory(prefix="placify-auth-tests-")
    previous_cwd = os.getcwd()
    setting_names = ("SECRET_KEY", "DATABASE_URL")
    previous_settings = {name: os.environ.get(name) for name in setting_names}
    os.environ["SECRET_KEY"] = "unit-test-only-key-not-for-use"
    os.environ["DATABASE_URL"] = "sqlite://"

    try:
        os.chdir(temp_cwd.name)
        from backend.dependencies import require_recruiter as recruiter_dependency
        from backend.models import SeekerProfile as seeker_profile_model
        from backend.models import User as user_model
        from backend.routers import auth as auth_routes
        from backend.routers import candidates as candidate_routes
        from backend.schemas.auth import UserCreate as user_create_schema

        require_recruiter = recruiter_dependency
        SeekerProfile = seeker_profile_model
        User = user_model
        auth_router = auth_routes
        candidates_router = candidate_routes
        UserCreate = user_create_schema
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


class RegistrationSecurityTests(unittest.IsolatedAsyncioTestCase):
    async def test_public_registration_creates_seeker_and_profile(self):
        payload = UserCreate(
            email="new-seeker@example.com",
            password="a-long-test-password",
        )
        db = FakeDB()

        # Create a mock Request object for the async register endpoint
        mock_request = MagicMock(spec=Request)
        mock_request.headers = Headers({})
        mock_request.client = MagicMock()
        mock_request.client.host = "127.0.0.1"

        with patch.object(auth_router, "hash_password", return_value="hash"):
            created = await auth_router.register(payload, mock_request, db)

        self.assertEqual(created.role, "seeker")
        self.assertEqual(created.email, "new-seeker@example.com")
        self.assertTrue(any(isinstance(row, SeekerProfile) for row in db.added))
        self.assertTrue(db.committed)

    def test_public_registration_rejects_recruiter_role_input(self):
        with self.assertRaises(ValidationError):
            UserCreate.model_validate(
                {
                    "email": "self-appointed@example.com",
                    "password": "a-long-test-password",
                    "role": "recruiter",
                }
            )

    async def test_existing_recruiter_can_still_authenticate(self):
        password = "existing-recruiter-test-password"
        recruiter = User(
            id=202,
            email="recruiter@example.com",
            password_hash=auth_router.hash_password(password),
            role="recruiter",
        )
        db = FakeDB(scalar_result=recruiter)
        form = SimpleNamespace(
            username="recruiter@example.com",
            password=password,
        )

        # Create a mock Request object for the async login endpoint
        mock_request = MagicMock(spec=Request)
        mock_request.headers = Headers({})
        mock_request.client = MagicMock()
        mock_request.client.host = "127.0.0.1"
        # Add cookies dict for CSRF validation (no refresh token = skip CSRF)
        mock_request.cookies = {}

        with patch.object(
            auth_router, "create_access_token", return_value="test-signed-token"
        ):
            response = await auth_router.login(mock_request, form, db)

        # Response body contains the Token JSON
        import json
        token_data = json.loads(response.body)
        self.assertEqual(token_data["role"], "recruiter")
        self.assertEqual(token_data["access_token"], "test-signed-token")

    def test_candidate_routes_require_recruiter_authorization(self):
        candidate_routes = [
            route
            for route in candidates_router.router.routes
            if isinstance(route, APIRoute)
        ]
        self.assertTrue(candidate_routes)
        for route in candidate_routes:
            with self.subTest(path=route.path):
                self.assertIn(
                    require_recruiter,
                    [dependency.call for dependency in route.dependant.dependencies],
                )

        seeker = User(id=303, email="seeker@example.com", role="seeker")
        recruiter = User(id=404, email="recruiter@example.com", role="recruiter")
        with self.assertRaises(HTTPException) as error:
            require_recruiter(user=seeker)
        self.assertEqual(error.exception.status_code, 403)
        self.assertIs(require_recruiter(user=recruiter), recruiter)


if __name__ == "__main__":
    unittest.main()
