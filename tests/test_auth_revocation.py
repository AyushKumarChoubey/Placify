import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlencode

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def setUpModule():
    """Import the API with synthetic settings from a cwd without project .env."""
    global api_app, database_get_db, User, RevokedToken
    global create_access_token, hash_password

    temp_cwd = tempfile.TemporaryDirectory(prefix="placify-auth-import-")
    previous_cwd = os.getcwd()
    setting_names = ("SECRET_KEY", "DATABASE_URL")
    previous_settings = {name: os.environ.get(name) for name in setting_names}
    os.environ["SECRET_KEY"] = "synthetic-auth-revocation-key-for-tests-only"
    os.environ["DATABASE_URL"] = "sqlite://"
    try:
        os.chdir(temp_cwd.name)
        from backend.database import get_db as get_database
        from backend.main import app
        from backend.models import RevokedToken as revoked_token_model
        from backend.models import User as user_model
        from backend.services.security import create_access_token as make_token
        from backend.services.security import hash_password as make_password_hash

        api_app = app
        database_get_db = get_database
        User = user_model
        RevokedToken = revoked_token_model
        create_access_token = make_token
        hash_password = make_password_hash
    finally:
        os.chdir(previous_cwd)
        for name, value in previous_settings.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        temp_cwd.cleanup()


class AuthRevocationHttpTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="placify-auth-db-")
        self.db_path = Path(self.temp_dir.name) / "auth.sqlite3"
        config = Config(str(PROJECT_ROOT / "alembic.ini"))
        config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
        config.set_main_option("sqlalchemy.url", f"sqlite:///{self.db_path}")
        command.upgrade(config, "head")

        self.engine = create_engine(f"sqlite:///{self.db_path}")
        self.SessionFactory = sessionmaker(
            bind=self.engine,
            autoflush=False,
            expire_on_commit=False,
        )
        with self.SessionFactory() as db:
            self.seeker = User(
                email="seeker@example.test",
                password_hash=hash_password("Legacy12345"),
                role="seeker",
            )
            self.recruiter = User(
                email="recruiter@example.test",
                password_hash=hash_password("Legacy12345"),
                role="recruiter",
            )
            db.add_all([self.seeker, self.recruiter])
            db.commit()
            self.seeker_id = self.seeker.id
            self.recruiter_id = self.recruiter.id

        api_app.dependency_overrides[database_get_db] = self.override_get_db

    def tearDown(self):
        api_app.dependency_overrides.clear()
        self.engine.dispose()
        self.temp_dir.cleanup()

    def override_get_db(self):
        with self.SessionFactory() as db:
            yield db

    def request(self, method, path, *, headers=None, body=b"", content_type=None):
        request_headers = [(b"host", b"testserver")]
        if content_type:
            request_headers.extend(
                [
                    (b"content-type", content_type.encode("ascii")),
                    (b"content-length", str(len(body)).encode("ascii")),
                ]
            )
        if headers:
            request_headers.extend(
                (name.lower().encode("latin-1"), value.encode("latin-1"))
                for name, value in headers.items()
            )

        messages = []
        received_body = False

        async def receive():
            nonlocal received_body
            if not received_body:
                received_body = True
                return {"type": "http.request", "body": body, "more_body": False}
            return {"type": "http.disconnect"}

        async def send(message):
            messages.append(message)

        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": method.upper(),
            "scheme": "http",
            "path": path,
            "raw_path": path.encode("ascii"),
            "query_string": b"",
            "root_path": "",
            "headers": request_headers,
            "client": ("testclient", 50000),
            "server": ("testserver", 80),
        }
        asyncio.run(api_app(scope, receive, send))
        start = next(message for message in messages if message["type"] == "http.response.start")
        response_body = b"".join(
            message.get("body", b"")
            for message in messages
            if message["type"] == "http.response.body"
        )
        return start["status"], response_body.decode("utf-8", errors="replace")

    def login(self, email, password):
        body = urlencode({"username": email, "password": password}).encode("utf-8")
        status_code, response = self.request(
            "POST",
            "/auth/login",
            body=body,
            content_type="application/x-www-form-urlencoded",
        )
        self.assertEqual(status_code, 200, response)
        return json.loads(response)

    def test_existing_recruiter_login_and_role_claim_are_preserved(self):
        result = self.login("recruiter@example.test", "Legacy12345")
        self.assertEqual(result["role"], "recruiter")

        status_code, response = self.request(
            "GET",
            "/auth/me",
            headers={"Authorization": f"Bearer {result['access_token']}"},
        )
        self.assertEqual(status_code, 200, response)
        self.assertEqual(json.loads(response)["role"], "recruiter")

    def test_logout_revokes_token_and_repeated_logout_returns_204(self):
        result = self.login("seeker@example.test", "Legacy12345")
        headers = {"Authorization": f"Bearer {result['access_token']}"}

        self.assertEqual(self.request("GET", "/auth/me", headers=headers)[0], 200)
        self.assertEqual(self.request("POST", "/auth/logout", headers=headers)[0], 204)
        self.assertEqual(self.request("POST", "/auth/logout", headers=headers)[0], 204)
        self.assertEqual(self.request("GET", "/auth/me", headers=headers)[0], 401)

        with self.SessionFactory() as db:
            self.assertEqual(
                db.scalar(select(func.count()).select_from(RevokedToken)),
                1,
            )

    def test_logout_requires_a_valid_bearer_token(self):
        self.assertEqual(self.request("POST", "/auth/logout")[0], 401)

    def test_registration_validation_does_not_echo_password_or_accept_recruiter(self):
        password = "synthetic-password-that-must-not-appear-in-errors"
        status_code, response = self.request(
            "POST",
            "/auth/register",
            body=json.dumps(
                {"email": "public@example.com", "password": "too-short"}
            ).encode("utf-8"),
            content_type="application/json",
        )
        self.assertEqual(status_code, 422)
        self.assertNotIn("too-short", response)

        status_code, response = self.request(
            "POST",
            "/auth/register",
            body=json.dumps(
                {
                    "email": "self-appointed@example.com",
                    "password": password,
                    "role": "recruiter",
                    "invitation_code": "synthetic-invite",
                }
            ).encode("utf-8"),
            content_type="application/json",
        )
        self.assertEqual(status_code, 422)
        self.assertNotIn(password, response)
        self.assertNotIn("synthetic-invite", response)

    def test_revocation_storage_failure_fails_closed_without_detail_leak(self):
        token = create_access_token(self.seeker_id, "seeker")
        headers = {"Authorization": f"Bearer {token}"}

        class UnavailableDB:
            def get(self, model, _key):
                if model is User:
                    return self_user
                raise SQLAlchemyError("PRIVATE_SYNTHETIC_DATABASE_DIAGNOSTIC")

            def execute(self, _statement):
                raise SQLAlchemyError("PRIVATE_SYNTHETIC_DATABASE_DIAGNOSTIC")

            def add(self, _row):
                pass

            def commit(self):
                raise SQLAlchemyError("PRIVATE_SYNTHETIC_DATABASE_DIAGNOSTIC")

            def rollback(self):
                pass

        with self.SessionFactory() as db:
            self_user = db.get(User, self.seeker_id)

        def unavailable_db():
            yield UnavailableDB()

        api_app.dependency_overrides[database_get_db] = unavailable_db
        for method, path in (("GET", "/auth/me"), ("POST", "/auth/logout")):
            with self.subTest(method=method, path=path):
                status_code, response = self.request(method, path, headers=headers)
                self.assertEqual(status_code, 503, response)
                self.assertNotIn("PRIVATE_SYNTHETIC_DATABASE_DIAGNOSTIC", response)
                self.assertIn("temporarily unavailable", response)

    def test_revocation_commit_failure_fails_closed(self):
        token = create_access_token(self.seeker_id, "seeker")
        headers = {"Authorization": f"Bearer {token}"}

        class CommitUnavailableDB:
            def get(self, model, _key):
                if model is User:
                    return self_user
                return None

            def execute(self, _statement):
                return None

            def add(self, _row):
                pass

            def commit(self):
                raise SQLAlchemyError("PRIVATE_SYNTHETIC_DATABASE_DIAGNOSTIC")

            def rollback(self):
                pass

        with self.SessionFactory() as db:
            self_user = db.get(User, self.seeker_id)

        def commit_unavailable_db():
            yield CommitUnavailableDB()

        api_app.dependency_overrides[database_get_db] = commit_unavailable_db
        status_code, response = self.request("POST", "/auth/logout", headers=headers)
        self.assertEqual(status_code, 503, response)
        self.assertNotIn("PRIVATE_SYNTHETIC_DATABASE_DIAGNOSTIC", response)


if __name__ == "__main__":
    unittest.main()
