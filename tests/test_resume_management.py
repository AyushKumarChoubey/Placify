import asyncio
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from urllib.parse import urlencode
from unittest.mock import patch

from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from fastapi.routing import APIRoute
from pydantic import ValidationError
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from backend.models import (
    DemoResume,
    Resume,
    ResumeAccessEvent,
    ResumeConsentEvent,
    User,
)
from backend.sqlite_support import enable_sqlite_foreign_keys


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def setUpModule():
    """Import app dependencies in an isolated cwd; never read project .env."""
    global resume_routes, candidate_routes, recruiter_routes
    global api_app
    global require_seeker, require_recruiter
    global database_get_db, create_access_token
    temp_cwd = tempfile.TemporaryDirectory(prefix="placify-resume-api-import-")
    previous_cwd = os.getcwd()
    setting_names = ("SECRET_KEY", "DATABASE_URL")
    previous_settings = {name: os.environ.get(name) for name in setting_names}
    os.environ["SECRET_KEY"] = "synthetic-resume-api-key"
    os.environ["DATABASE_URL"] = "sqlite://"
    try:
        os.chdir(temp_cwd.name)
        from backend.database import get_db as database_dependency
        from backend.dependencies import require_recruiter as recruiter_dependency
        from backend.dependencies import require_seeker as seeker_dependency
        from backend.routers import candidates as candidate_router
        from backend.routers import recruiter as recruiter_router
        from backend.routers import resumes as resume_router
        from backend.main import app as placify_app
        from backend.services.security import create_access_token as token_creator

        require_seeker = seeker_dependency
        require_recruiter = recruiter_dependency
        database_get_db = database_dependency
        create_access_token = token_creator
        candidate_routes = candidate_router
        recruiter_routes = recruiter_router
        resume_routes = resume_router
        api_app = placify_app
    finally:
        os.chdir(previous_cwd)
        for name, value in previous_settings.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        temp_cwd.cleanup()


class ResumeManagementApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="placify-resume-api-")
        self.db_path = Path(self.temp_dir.name) / "synthetic.sqlite3"
        config = Config(str(PROJECT_ROOT / "alembic.ini"))
        config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
        config.set_main_option("sqlalchemy.url", f"sqlite:///{self.db_path}")
        command.upgrade(config, "head")

        self.engine = create_engine(f"sqlite:///{self.db_path}")
        enable_sqlite_foreign_keys(self.engine)
        self.SessionFactory = sessionmaker(
            bind=self.engine,
            autoflush=False,
            expire_on_commit=False,
        )
        with self.SessionFactory() as db:
            self.seeker = User(
                email="seeker-one@example.test",
                password_hash="synthetic-hash-one",
                role="seeker",
            )
            self.other_seeker = User(
                email="seeker-two@example.test",
                password_hash="synthetic-hash-two",
                role="seeker",
            )
            self.recruiter = User(
                email="recruiter@example.test",
                password_hash="synthetic-recruiter-hash",
                role="recruiter",
            )
            db.add_all([self.seeker, self.other_seeker, self.recruiter])
            db.commit()
            self.seeker_user = SimpleNamespace(id=self.seeker.id, role="seeker")
            self.other_seeker_user = SimpleNamespace(
                id=self.other_seeker.id, role="seeker"
            )
            self.recruiter_user = SimpleNamespace(
                id=self.recruiter.id, role="recruiter"
            )

    def tearDown(self):
        api_app.dependency_overrides.clear()
        self.engine.dispose()
        self.temp_dir.cleanup()

    def override_get_db(self):
        with self.SessionFactory() as db:
            yield db

    def http_request(
        self, method, path, *, headers=None, json_body=None, params=None
    ):
        body = b"" if json_body is None else json.dumps(json_body).encode("utf-8")
        request_headers = [(b"host", b"testserver")]
        if json_body is not None:
            request_headers.extend(
                [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ]
            )
        if headers:
            request_headers.extend(
                (key.lower().encode("latin-1"), value.encode("latin-1"))
                for key, value in headers.items()
            )

        messages = []
        received_body = False

        async def receive():
            nonlocal received_body
            if not received_body:
                received_body = True
                return {
                    "type": "http.request",
                    "body": body,
                    "more_body": False,
                }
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
            "query_string": urlencode(params or {}, doseq=True).encode("ascii"),
            "root_path": "",
            "headers": request_headers,
            "client": ("testclient", 50000),
            "server": ("testserver", 80),
        }

        api_app.dependency_overrides[database_get_db] = self.override_get_db
        try:
            try:
                asyncio.run(api_app(scope, receive, send))
            except Exception:
                if not any(message["type"] == "http.response.start" for message in messages):
                    raise
        finally:
            api_app.dependency_overrides.clear()

        start = next(
            message for message in messages if message["type"] == "http.response.start"
        )
        response_body = b"".join(
            message.get("body", b"")
            for message in messages
            if message["type"] == "http.response.body"
        )
        return SimpleNamespace(
            status_code=start["status"],
            headers=dict(start.get("headers", [])),
            text=response_body.decode("utf-8", errors="replace"),
        )

    def auth_headers(self, user_id, role):
        token = create_access_token(user_id, role)
        return {"Authorization": f"Bearer {token}"}

    def create_resume(self, user=None, text_value="private synthetic resume"):
        user = user or self.seeker_user
        from backend.schemas.resume import ResumeCreate

        with self.SessionFactory() as db:
            return resume_routes.create_resume(
                ResumeCreate(category="engineering", text=text_value),
                user=user,
                db=db,
            )

    def grant(self, resume_id, user=None, policy_version=None):
        from backend.schemas.resume import ResumeConsentGrant
        from backend.services import resume_consent

        user = user or self.seeker_user
        policy_version = policy_version or (
            resume_consent.CURRENT_RESUME_SEARCH_POLICY_VERSION
        )
        with self.SessionFactory() as db:
            return resume_routes.grant_resume_search_consent(
                resume_id,
                ResumeConsentGrant(confirmed=True, policy_version=policy_version),
                user=user,
                db=db,
            )

    def test_all_resume_routes_require_seeker_authorization(self):
        routes = [route for route in resume_routes.router.routes if isinstance(route, APIRoute)]
        self.assertTrue(routes)
        for route in routes:
            with self.subTest(path=route.path, method=route.methods):
                self.assertIn(
                    require_seeker,
                    [dependency.call for dependency in route.dependant.dependencies],
                )

        with self.assertRaises(HTTPException) as error:
            require_seeker(user=self.recruiter_user)
        self.assertEqual(error.exception.status_code, 403)

        registered = {
            (route.path, method)
            for route in api_app.routes
            if isinstance(route, APIRoute)
            for method in route.methods
        }
        self.assertTrue(
            {
                ("/resumes", "POST"),
                ("/resumes", "GET"),
                ("/resumes/consent-policy", "GET"),
                ("/resumes/{resume_id}", "GET"),
                ("/resumes/{resume_id}", "DELETE"),
                ("/resumes/{resume_id}/consent/grant", "POST"),
                ("/resumes/{resume_id}/consent/revoke", "POST"),
                ("/resumes/{resume_id}/consent-events", "GET"),
            }
            <= registered
        )

    def test_http_resume_routes_reject_unauthenticated_requests(self):
        created = self.create_resume()
        requests = (
            ("GET", "/resumes", None),
            ("GET", "/resumes/consent-policy", None),
            ("POST", "/resumes", {"text": "private HTTP test resume"}),
            ("GET", f"/resumes/{created.id}", None),
            ("POST", f"/resumes/{created.id}/consent/grant", {
                "confirmed": True,
                "policy_version": "resume-search-v2",
            }),
            ("POST", f"/resumes/{created.id}/consent/revoke", None),
            ("GET", f"/resumes/{created.id}/consent-events", None),
            ("DELETE", f"/resumes/{created.id}", None),
        )
        for method, path, payload in requests:
            with self.subTest(method=method, path=path):
                response = self.http_request(method, path, json_body=payload)
                self.assertEqual(response.status_code, 401)

    def test_http_resume_routes_reject_recruiters_and_recruiter_routes_reject_seekers(self):
        created = self.create_resume()
        recruiter_headers = self.auth_headers(self.recruiter.id, "recruiter")
        seeker_headers = self.auth_headers(self.seeker.id, "seeker")
        recruiter_requests = (
            ("GET", "/resumes", None),
            ("GET", "/resumes/consent-policy", None),
            ("POST", "/resumes", {"text": "private HTTP test resume"}),
            ("GET", f"/resumes/{created.id}", None),
            ("POST", f"/resumes/{created.id}/consent/grant", {
                "confirmed": True,
                "policy_version": "resume-search-v2",
            }),
            ("POST", f"/resumes/{created.id}/consent/revoke", None),
            ("GET", f"/resumes/{created.id}/consent-events", None),
            ("DELETE", f"/resumes/{created.id}", None),
        )
        for method, path, payload in recruiter_requests:
            with self.subTest(role="recruiter", method=method, path=path):
                response = self.http_request(
                    method, path, json_body=payload, headers=recruiter_headers
                )
                self.assertEqual(response.status_code, 403)

        for path in (
            "/candidates/categories",
            "/candidates",
            f"/candidates/{created.id}",
        ):
            with self.subTest(role="seeker", path=path):
                response = self.http_request("GET", path, headers=seeker_headers)
                self.assertEqual(response.status_code, 403)

    def test_create_derives_owner_and_defaults_to_unsearchable(self):
        from backend.schemas.resume import ResumeCreate

        with self.assertRaises(ValidationError):
            ResumeCreate.model_validate(
                {
                    "category": "engineering",
                    "text": "private text",
                    "user_id": self.other_seeker.id,
                    "search_enabled": True,
                }
            )

        created = self.create_resume()
        self.assertFalse(created.search_enabled)
        self.assertEqual(created.text, "private synthetic resume")
        with self.SessionFactory() as db:
            own_detail = resume_routes.get_resume(
                created.id, user=self.seeker_user, db=db
            )
            self.assertEqual(own_detail.text, "private synthetic resume")
            self.assertFalse(own_detail.search_enabled)
            stored = db.get(Resume, created.id)
            self.assertEqual(stored.user_id, self.seeker_user.id)
            self.assertFalse(stored.search_enabled)

    def test_list_hides_text_and_is_scoped_to_authenticated_seeker(self):
        first = self.create_resume()
        second = self.create_resume(user=self.other_seeker_user, text_value="other private")

        with self.SessionFactory() as db:
            rows = resume_routes.list_resumes(user=self.seeker_user, db=db)
        self.assertEqual([row.id for row in rows], [first.id])
        self.assertFalse(hasattr(rows[0], "text"))
        self.assertNotIn("text", rows[0].model_dump())
        self.assertNotIn(second.id, {row.id for row in rows})

    def test_individual_resume_operations_do_not_allow_idor(self):
        from backend.schemas.resume import ResumeConsentGrant
        from backend.services import resume_consent

        created = self.create_resume()
        grant_payload = ResumeConsentGrant(
            confirmed=True,
            policy_version=resume_consent.CURRENT_RESUME_SEARCH_POLICY_VERSION,
        )
        operations = (
            lambda db: resume_routes.get_resume(
                created.id, user=self.other_seeker_user, db=db
            ),
            lambda db: resume_routes.grant_resume_search_consent(
                created.id, grant_payload, user=self.other_seeker_user, db=db
            ),
            lambda db: resume_routes.revoke_resume_search_consent(
                created.id, user=self.other_seeker_user, db=db
            ),
            lambda db: resume_routes.list_resume_consent_events(
                created.id, user=self.other_seeker_user, db=db
            ),
            lambda db: resume_routes.deactivate_resume(
                created.id, user=self.other_seeker_user, db=db
            ),
        )
        for operation in operations:
            with self.subTest(operation=operation), self.assertRaises(HTTPException) as error:
                with self.SessionFactory() as db:
                    operation(db)
            self.assertEqual(error.exception.status_code, 404)

    def test_grant_revoke_idempotence_audit_and_immediate_recruiter_block(self):
        created = self.create_resume()
        policy = resume_routes.consent_policy(user=self.seeker_user)
        self.assertEqual(policy.purpose, "recruiter_search")
        self.assertIn("authorized before revocation may finish", policy.notice)
        self.assertIn("cannot be recalled", policy.notice)

        granted = self.grant(created.id, policy_version=policy.policy_version)
        repeated_grant = self.grant(created.id, policy_version=policy.policy_version)
        self.assertTrue(granted.search_enabled)
        self.assertTrue(granted.changed)
        self.assertFalse(repeated_grant.changed)

        with self.SessionFactory() as db:
            real_candidates = candidate_routes.search_candidates(
                q="", category="", page=1, limit=20,
                user=self.recruiter_user, db=db,
            )
            self.assertEqual(real_candidates.total, 1)
            detail = candidate_routes.candidate_detail(
                created.id, user=self.recruiter_user, db=db
            )
            self.assertEqual(detail.text, "private synthetic resume")

        with self.SessionFactory() as db:
            revoked = resume_routes.revoke_resume_search_consent(
                created.id, user=self.seeker_user, db=db
            )
        self.assertFalse(revoked.search_enabled)
        self.assertTrue(revoked.changed)
        repeated_revoke = self.revoke_in_session(created.id)
        self.assertFalse(repeated_revoke.changed)

        with self.SessionFactory() as db:
            self.assertEqual(
                candidate_routes.search_candidates(
                    q="", category="", page=1, limit=20,
                    user=self.recruiter_user, db=db,
                ).total,
                0,
            )
            with self.assertRaises(HTTPException) as error:
                candidate_routes.candidate_detail(
                    created.id, user=self.recruiter_user, db=db
                )
            self.assertEqual(error.exception.status_code, 404)
            self.assertEqual(
                recruiter_routes.stats(user=self.recruiter_user, db=db)[
                    "searchable_resumes"
                ],
                0,
            )

        with self.SessionFactory() as db:
            events = resume_routes.list_resume_consent_events(
                created.id, user=self.seeker_user, db=db
            )
            self.assertEqual([event.event_type for event in events], ["granted", "revoked"])
            self.assertTrue(all(event.actor_user_id == self.seeker_user.id for event in events))
            self.assertTrue(all(event.purpose == "recruiter_search" for event in events))
            self.assertTrue(all(event.occurred_at is not None for event in events))
            self.assertEqual(
                db.scalars(select(ResumeAccessEvent.action).order_by(ResumeAccessEvent.id)).all(),
                ["search_result", "detail_view"],
            )

    def test_recruiter_detail_http_returns_synthetic_text_only_with_current_consent(self):
        resume_text = (
            "SYNTHETIC HTTP DETAIL: Ada Lovelace\n"
            "Python, SQL, and systems design"
        )
        created = self.create_resume(text_value=resume_text)
        self.grant(created.id)
        recruiter_headers = self.auth_headers(self.recruiter.id, "recruiter")

        response = self.http_request(
            "GET", f"/candidates/{created.id}", headers=recruiter_headers
        )

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.text)
        self.assertEqual(payload["text"], resume_text)
        self.assertTrue(payload["text"].strip())

        self.revoke_in_session(created.id)
        revoked_response = self.http_request(
            "GET", f"/candidates/{created.id}", headers=recruiter_headers
        )
        self.assertEqual(revoked_response.status_code, 404)
        self.assertNotIn(resume_text, revoked_response.text)

    def revoke_in_session(self, resume_id):
        with self.SessionFactory() as db:
            return resume_routes.revoke_resume_search_consent(
                resume_id, user=self.seeker_user, db=db
            )

    def test_outdated_policy_cannot_grant_or_authorize_recruiter_access(self):
        from backend.schemas.resume import ResumeConsentGrant
        from backend.services import resume_consent

        created = self.create_resume()
        old_policy = resume_consent.CURRENT_RESUME_SEARCH_POLICY_VERSION
        self.grant(created.id, policy_version=old_policy)

        with patch.object(
            resume_consent,
            "CURRENT_RESUME_SEARCH_POLICY_VERSION",
            "resume-search-v3",
        ):
            with self.SessionFactory() as db:
                summary = resume_routes.list_resumes(user=self.seeker_user, db=db)[0]
                self.assertFalse(summary.search_enabled)
                self.assertEqual(
                    candidate_routes.search_candidates(
                        q="", category="", page=1, limit=20,
                        user=self.recruiter_user, db=db,
                    ).total,
                    0,
                )
                with self.assertRaises(HTTPException) as error:
                    candidate_routes.candidate_detail(
                        created.id, user=self.recruiter_user, db=db
                    )
                self.assertEqual(error.exception.status_code, 404)

            with self.assertRaises(HTTPException) as error:
                self.grant(created.id, policy_version=old_policy)
            self.assertEqual(error.exception.status_code, 409)

            renewed = self.grant(created.id, policy_version="resume-search-v3")
            self.assertTrue(renewed.search_enabled)
            self.assertTrue(renewed.changed)

    def test_grant_and_revoke_roll_back_if_audit_insert_fails(self):
        created = self.create_resume()
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    "CREATE TRIGGER fail_consent_audit_insert "
                    "BEFORE INSERT ON resume_consent_events "
                    "BEGIN SELECT RAISE(ABORT, 'synthetic audit failure'); END"
                )
            )

        with self.assertRaises(IntegrityError):
            self.grant(created.id)
        with self.SessionFactory() as db:
            stored = db.get(Resume, created.id)
            self.assertFalse(stored.search_enabled)
            self.assertEqual(
                db.scalar(
                    select(ResumeConsentEvent.id).where(
                        ResumeConsentEvent.resume_id == created.id
                    )
                ),
                None,
            )
            db.execute(text("DROP TRIGGER fail_consent_audit_insert"))
            db.commit()

        self.grant(created.id)
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    "CREATE TRIGGER fail_revoke_audit_insert "
                    "BEFORE INSERT ON resume_consent_events "
                    "WHEN NEW.event_type='revoked' "
                    "BEGIN SELECT RAISE(ABORT, 'synthetic revoke failure'); END"
                )
            )
        with self.assertRaises(IntegrityError):
            self.revoke_in_session(created.id)
        with self.SessionFactory() as db:
            stored = db.get(Resume, created.id)
            self.assertTrue(stored.search_enabled)
            self.assertEqual(
                db.scalar(
                    select(ResumeConsentEvent.event_type).where(
                        ResumeConsentEvent.resume_id == created.id
                    )
                ),
                "granted",
            )

    def test_deactivation_is_soft_atomic_and_preserves_consent_history(self):
        created = self.create_resume()
        self.grant(created.id)

        with self.SessionFactory() as db:
            response = resume_routes.deactivate_resume(
                created.id, user=self.seeker_user, db=db
            )
            self.assertEqual(response.status_code, 204)
        with self.SessionFactory() as db:
            stored = db.get(Resume, created.id)
            self.assertIsNotNone(stored)
            self.assertIsNotNone(stored.deleted_at)
            self.assertFalse(stored.search_enabled)
            history = resume_routes.list_resume_consent_events(
                created.id, user=self.seeker_user, db=db
            )
            self.assertEqual([event.event_type for event in history], ["granted", "revoked"])
            self.assertEqual(
                candidate_routes.search_candidates(
                    q="", category="", page=1, limit=20,
                    user=self.recruiter_user, db=db,
                ).total,
                0,
            )

        with self.SessionFactory() as db:
            repeated = resume_routes.deactivate_resume(
                created.id, user=self.seeker_user, db=db
            )
            self.assertEqual(repeated.status_code, 204)
            history = resume_routes.list_resume_consent_events(
                created.id, user=self.seeker_user, db=db
            )
            self.assertEqual([event.event_type for event in history], ["granted", "revoked"])
            with self.assertRaises(HTTPException):
                resume_routes.get_resume(created.id, user=self.seeker_user, db=db)
            with self.assertRaises(HTTPException):
                self.grant(created.id)

    def test_deactivation_rolls_back_when_revocation_audit_insert_fails(self):
        created = self.create_resume()
        self.grant(created.id)
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    "CREATE TRIGGER fail_deactivation_audit_insert "
                    "BEFORE INSERT ON resume_consent_events "
                    "WHEN NEW.event_type='revoked' "
                    "BEGIN SELECT RAISE(ABORT, 'synthetic deactivation failure'); END"
                )
            )

        with self.assertRaises(IntegrityError):
            with self.SessionFactory() as db:
                resume_routes.deactivate_resume(
                    created.id, user=self.seeker_user, db=db
                )

        with self.SessionFactory() as db:
            stored = db.get(Resume, created.id)
            self.assertIsNone(stored.deleted_at)
            self.assertTrue(stored.search_enabled)
            self.assertEqual(
                db.scalars(
                    select(ResumeConsentEvent.event_type)
                    .where(ResumeConsentEvent.resume_id == created.id)
                    .order_by(ResumeConsentEvent.id)
                ).all(),
                ["granted"],
            )

    def test_concurrent_duplicate_grants_create_one_event(self):
        created = self.create_resume()
        barrier = Barrier(2)

        def run_grant():
            barrier.wait()
            return self.grant(created.id)

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: run_grant(), range(2)))

        self.assertEqual(sorted(result.changed for result in results), [False, True])
        with self.SessionFactory() as db:
            self.assertTrue(db.get(Resume, created.id).search_enabled)
            events = db.scalars(
                select(ResumeConsentEvent).where(
                    ResumeConsentEvent.resume_id == created.id
                )
            ).all()
            self.assertEqual([event.event_type for event in events], ["granted"])

    def test_file_backed_sqlite_lock_contention_retries_consent_transition(self):
        from backend.services import resume_consent

        created = self.create_resume()
        lock_engine = create_engine(
            f"sqlite:///{self.db_path}", connect_args={"timeout": 0.05}
        )
        enable_sqlite_foreign_keys(lock_engine)
        LockSessionFactory = sessionmaker(
            bind=lock_engine,
            autoflush=False,
            expire_on_commit=False,
        )
        blocker = lock_engine.connect()
        blocker.exec_driver_sql("BEGIN IMMEDIATE")
        try:
            with patch.object(
                resume_consent,
                "_retry_delay",
                side_effect=lambda _attempt: blocker.rollback(),
            ) as retry_delay:
                from backend.schemas.resume import ResumeConsentGrant

                with LockSessionFactory() as db:
                    granted = resume_routes.grant_resume_search_consent(
                        created.id,
                        ResumeConsentGrant(
                            confirmed=True,
                            policy_version=(
                                resume_consent.CURRENT_RESUME_SEARCH_POLICY_VERSION
                            ),
                        ),
                        user=self.seeker_user,
                        db=db,
                    )

            self.assertTrue(granted.changed)
            self.assertEqual(retry_delay.call_count, 1)
            with self.SessionFactory() as db:
                self.assertTrue(db.get(Resume, created.id).search_enabled)
                events = db.scalars(
                    select(ResumeConsentEvent).where(
                        ResumeConsentEvent.resume_id == created.id
                    )
                ).all()
                self.assertEqual([event.event_type for event in events], ["granted"])
        finally:
            blocker.close()
            lock_engine.dispose()

    def test_failed_resume_access_audit_fails_closed_over_http(self):
        created = self.create_resume()
        self.grant(created.id)
        full_text = "private synthetic resume"
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    "CREATE TRIGGER fail_resume_access_insert "
                    "BEFORE INSERT ON resume_access_events "
                    "BEGIN SELECT RAISE(ABORT, 'synthetic access audit failure'); END"
                )
            )

        recruiter_headers = self.auth_headers(self.recruiter.id, "recruiter")
        detail_response = self.http_request(
            "GET", f"/candidates/{created.id}", headers=recruiter_headers
        )
        search_response = self.http_request(
            "GET", "/candidates", headers=recruiter_headers
        )

        for response in (detail_response, search_response):
            self.assertEqual(response.status_code, 503)
            self.assertNotIn(full_text, response.text)
            self.assertIn("access was denied", response.text)

        with self.SessionFactory() as db:
            self.assertEqual(
                db.scalar(
                    select(ResumeAccessEvent.id).where(
                        ResumeAccessEvent.resume_id == created.id
                    )
                ),
                None,
            )

    def test_resume_access_audit_batches_page_rows_in_one_insert(self):
        from backend.services.resume_access import record_resume_access

        resumes = [
            self.create_resume(text_value=f"Synthetic resume {index}")
            for index in range(3)
        ]
        inserts = []

        def count_access_insert(_conn, _cursor, statement, _params, _context, executemany):
            if "INSERT INTO resume_access_events" in statement:
                inserts.append(executemany)

        event.listen(self.engine, "before_cursor_execute", count_access_insert)
        try:
            with self.SessionFactory() as db:
                record_resume_access(db, self.recruiter.id, resumes, "detail_view")
        finally:
            event.remove(self.engine, "before_cursor_execute", count_access_insert)

        self.assertEqual(inserts, [True])
        with self.SessionFactory() as db:
            rows = db.scalars(
                select(ResumeAccessEvent).order_by(ResumeAccessEvent.id)
            ).all()
        self.assertEqual(len(rows), 3)
        self.assertEqual({row.action for row in rows}, {"detail_view"})
        self.assertEqual({row.recruiter_id for row in rows}, {self.recruiter.id})

    def test_concurrent_grant_and_revoke_leave_consistent_latest_state(self):
        created = self.create_resume()
        barrier = Barrier(2)

        def run_grant():
            barrier.wait()
            return self.grant(created.id)

        def run_revoke():
            barrier.wait()
            return self.revoke_in_session(created.id)

        with ThreadPoolExecutor(max_workers=2) as executor:
            grant_future = executor.submit(run_grant)
            revoke_future = executor.submit(run_revoke)
            grant_future.result()
            revoke_future.result()

        with self.SessionFactory() as db:
            stored = db.get(Resume, created.id)
            events = db.scalars(
                select(ResumeConsentEvent)
                .where(ResumeConsentEvent.resume_id == created.id)
                .order_by(ResumeConsentEvent.id)
            ).all()
            self.assertIn(len(events), (1, 2))
            self.assertEqual(events[0].event_type, "granted")
            if len(events) == 1:
                self.assertTrue(stored.search_enabled)
            else:
                self.assertEqual([event.event_type for event in events], ["granted", "revoked"])
                self.assertFalse(stored.search_enabled)

    def test_candidate_search_filters_single_and_multiple_skills(self):
        both = self.create_resume(text_value="Python and SQL engineer")
        python_only = self.create_resume(text_value="Python developer")
        sql_only = self.create_resume(text_value="SQL analyst")
        javascript_only = self.create_resume(text_value="JavaScript engineer")
        for resume in (both, python_only, sql_only, javascript_only):
            self.grant(resume.id)

        with self.SessionFactory() as db:
            single = candidate_routes.search_candidates(
                q="",
                category="",
                page=1,
                limit=20,
                skills=["PYTHON"],
                skill_match="all",
                sort="relevance",
                user=self.recruiter_user,
                db=db,
            )
            all_skills = candidate_routes.search_candidates(
                q="",
                category="",
                page=1,
                limit=20,
                skills=["python", "SQL"],
                skill_match="all",
                sort="relevance",
                user=self.recruiter_user,
                db=db,
            )
            any_skill = candidate_routes.search_candidates(
                q="",
                category="",
                page=1,
                limit=20,
                skills=["python", "SQL"],
                skill_match="any",
                sort="relevance",
                user=self.recruiter_user,
                db=db,
            )

        self.assertEqual(
            {item.id for item in single.items}, {both.id, python_only.id}
        )
        self.assertNotIn(javascript_only.id, {item.id for item in single.items})
        self.assertEqual([item.id for item in all_skills.items], [both.id])
        self.assertEqual(
            {item.id for item in any_skill.items},
            {both.id, python_only.id, sql_only.id},
        )
        self.assertEqual(any_skill.total, 3)

    def test_candidate_search_relevance_newest_and_filtered_pagination(self):
        python_sql = self.create_resume(text_value="Python SQL engineer")
        python_only = self.create_resume(text_value="Python developer")
        sql_only = self.create_resume(text_value="SQL analyst")
        for resume in (python_sql, python_only, sql_only):
            self.grant(resume.id)

        created_dates = {
            python_sql.id: datetime(2024, 1, 1, tzinfo=timezone.utc),
            python_only.id: datetime(2025, 1, 1, tzinfo=timezone.utc),
            sql_only.id: datetime(2026, 1, 1, tzinfo=timezone.utc),
        }
        with self.SessionFactory() as db:
            for resume_id, created_at in created_dates.items():
                db.get(Resume, resume_id).created_at = created_at
            db.commit()

            relevant = candidate_routes.search_candidates(
                q="",
                category="",
                page=1,
                limit=20,
                skills=["python", "sql"],
                skill_match="any",
                sort="relevance",
                user=self.recruiter_user,
                db=db,
            )
            newest_page = candidate_routes.search_candidates(
                q="",
                category="",
                page=2,
                limit=1,
                skills=["python", "sql"],
                skill_match="any",
                sort="newest",
                user=self.recruiter_user,
                db=db,
            )
            audited_ids = db.scalars(
                select(ResumeAccessEvent.resume_id).order_by(ResumeAccessEvent.id)
            ).all()

        self.assertEqual(
            [item.id for item in relevant.items],
            [python_sql.id, sql_only.id, python_only.id],
        )
        self.assertEqual(newest_page.total, 3)
        self.assertEqual(newest_page.page, 2)
        self.assertEqual([item.id for item in newest_page.items], [python_only.id])
        self.assertEqual(
            audited_ids,
            [python_sql.id, sql_only.id, python_only.id, python_only.id],
        )

    def test_candidate_search_rejects_invalid_filters_without_audit(self):
        self.create_resume(text_value="Python developer")
        invalid_filters = (
            {"skills": ["skill-not-in-vocabulary"]},
            {"skill_match": "xor"},
            {"sort": "random"},
            {
                "skills": [
                    "python", "java", "c++", "c programming", "sql", "mysql",
                    "html", "css", "javascript", "react", "machine learning",
                ]
            },
        )
        for filters in invalid_filters:
            with self.subTest(filters=filters):
                with self.SessionFactory() as db:
                    with self.assertRaises(HTTPException) as error:
                        candidate_routes.search_candidates(
                            q="",
                            category="",
                            page=1,
                            limit=20,
                            user=self.recruiter_user,
                            db=db,
                            **filters,
                        )
                    self.assertEqual(error.exception.status_code, 422)
                    self.assertEqual(db.scalar(select(ResumeAccessEvent.id)), None)

    def test_candidate_search_http_query_filters_and_recruiter_authorization(self):
        python_sql = self.create_resume(text_value="Python SQL engineer")
        python_only = self.create_resume(text_value="Python developer")
        self.grant(python_sql.id)
        self.grant(python_only.id)
        recruiter_headers = self.auth_headers(self.recruiter.id, "recruiter")
        seeker_headers = self.auth_headers(self.seeker.id, "seeker")
        filters = {
            "skills": ["python", "sql"],
            "skill_match": "all",
            "sort": "relevance",
            "page": 1,
            "limit": 20,
        }

        response = self.http_request(
            "GET", "/candidates", headers=recruiter_headers, params=filters
        )
        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.text)
        self.assertEqual(payload["total"], 1)
        self.assertEqual([item["id"] for item in payload["items"]], [python_sql.id])
        self.assertNotIn("snippet", payload["items"][0])
        self.assertNotIn("text", payload["items"][0])

        invalid = self.http_request(
            "GET",
            "/candidates",
            headers=recruiter_headers,
            params={**filters, "skills": ["skill-not-in-vocabulary"]},
        )
        self.assertEqual(invalid.status_code, 422)

        unauthorized = self.http_request(
            "GET", "/candidates", headers=seeker_headers, params=filters
        )
        self.assertEqual(unauthorized.status_code, 403)

        with self.SessionFactory() as db:
            events = db.scalars(
                select(ResumeAccessEvent.resume_id).order_by(ResumeAccessEvent.id)
            ).all()
        self.assertEqual(events, [python_sql.id])

    def test_candidate_search_hides_revoked_resumes_and_keeps_demo_separate(self):
        real = self.create_resume(text_value="Python real candidate")
        self.grant(real.id)
        with self.SessionFactory() as db:
            demo = DemoResume(
                id=100,
                category="engineering",
                text="Python demo record",
            )
            db.add(demo)
            db.commit()
            db.refresh(demo)
            demo_id = demo.id

            real_results = candidate_routes.search_candidates(
                q="",
                category="",
                page=1,
                limit=20,
                skills=["python"],
                user=self.recruiter_user,
                db=db,
            )
            demo_results = candidate_routes.search_demo_resumes(
                q="",
                category="",
                page=1,
                limit=20,
                skills=["python"],
                user=self.recruiter_user,
                db=db,
            )
            audit_count = db.scalar(select(ResumeAccessEvent.id))

        self.assertEqual([item.id for item in real_results.items], [real.id])
        self.assertEqual([item.id for item in demo_results.items], [demo_id])
        self.assertEqual(audit_count, 1)

        with self.SessionFactory() as db:
            resume_routes.revoke_resume_search_consent(real.id, user=self.seeker_user, db=db)
        with self.SessionFactory() as db:
            revoked_results = candidate_routes.search_candidates(
                q="",
                category="",
                page=1,
                limit=20,
                skills=["python"],
                user=self.recruiter_user,
                db=db,
            )
            audit_count = db.scalar(select(ResumeAccessEvent.id))
        self.assertEqual(revoked_results.total, 0)
        self.assertEqual(audit_count, 1)


if __name__ == "__main__":
    unittest.main()
