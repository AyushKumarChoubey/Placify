import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.orm import sessionmaker

from backend.models import (
    Application,
    ApplicationStatusEvent,
    DemoResume,
    Job,
    Resume,
    ResumeAccessEvent,
    ResumeConsentEvent,
    User,
)
from backend.sqlite_support import enable_sqlite_foreign_keys


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def setUpModule():
    """Import the app with synthetic settings from an empty temporary cwd."""
    global api_app, database_get_db, create_access_token
    temp_cwd = tempfile.TemporaryDirectory(prefix="placify-recruiter-import-")
    previous_cwd = os.getcwd()
    setting_names = ("SECRET_KEY", "DATABASE_URL")
    previous = {name: os.environ.get(name) for name in setting_names}
    os.environ["SECRET_KEY"] = "synthetic-recruiter-module-test-key"
    os.environ["DATABASE_URL"] = "sqlite://"
    try:
        os.chdir(temp_cwd.name)
        from backend.database import get_db
        from backend.main import app
        from backend.services.security import create_access_token as token_creator

        api_app = app
        database_get_db = get_db
        create_access_token = token_creator
    finally:
        os.chdir(previous_cwd)
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        temp_cwd.cleanup()


class RecruiterModuleApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="placify-recruiter-api-")
        self.db_path = Path(self.temp_dir.name) / "synthetic.sqlite3"
        config = Config(str(PROJECT_ROOT / "alembic.ini"))
        config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
        config.set_main_option("sqlalchemy.url", f"sqlite:///{self.db_path}")
        command.upgrade(config, "head")

        self.engine = create_engine(f"sqlite:///{self.db_path}")
        enable_sqlite_foreign_keys(self.engine)
        self.SessionFactory = sessionmaker(
            bind=self.engine, autoflush=False, expire_on_commit=False
        )
        with self.SessionFactory() as db:
            self.recruiter = User(
                email="recruiter@example.test",
                password_hash="synthetic-hash",
                role="recruiter",
            )
            self.other_recruiter = User(
                email="other-recruiter@example.test",
                password_hash="synthetic-hash",
                role="recruiter",
            )
            self.seeker = User(
                email="seeker@example.test",
                password_hash="synthetic-hash",
                role="seeker",
            )
            self.other_seeker = User(
                email="other-seeker@example.test",
                password_hash="synthetic-hash",
                role="seeker",
            )
            db.add_all([
                self.recruiter, self.other_recruiter, self.seeker, self.other_seeker
            ])
            db.commit()

    def tearDown(self):
        api_app.dependency_overrides.clear()
        self.engine.dispose()
        self.temp_dir.cleanup()

    def override_get_db(self):
        with self.SessionFactory() as db:
            yield db

    def request(self, method, path, *, user=None, role=None, body=None, params=None):
        payload = b"" if body is None else json.dumps(body).encode()
        headers = [(b"host", b"testserver")]
        if body is not None:
            headers.extend([
                (b"content-type", b"application/json"),
                (b"content-length", str(len(payload)).encode()),
            ])
        if user is not None:
            token = create_access_token(user.id, role or user.role)
            headers.append((b"authorization", f"Bearer {token}".encode()))

        messages = []
        received = False

        async def receive():
            nonlocal received
            if not received:
                received = True
                return {"type": "http.request", "body": payload, "more_body": False}
            return {"type": "http.disconnect"}

        async def send(message):
            messages.append(message)

        api_app.dependency_overrides[database_get_db] = self.override_get_db
        try:
            asyncio.run(api_app({
                "type": "http",
                "asgi": {"version": "3.0", "spec_version": "2.3"},
                "http_version": "1.1",
                "method": method.upper(),
                "scheme": "http",
                "path": path,
                "raw_path": path.encode(),
                "query_string": urlencode(params or {}, doseq=True).encode(),
                "root_path": "",
                "headers": headers,
                "client": ("testclient", 50000),
                "server": ("testserver", 80),
            }, receive, send))
        finally:
            api_app.dependency_overrides.clear()

        start = next(item for item in messages if item["type"] == "http.response.start")
        response_body = b"".join(
            item.get("body", b"")
            for item in messages if item["type"] == "http.response.body"
        )
        result = SimpleNamespace(
            status_code=start["status"],
            text=response_body.decode(errors="replace"),
        )
        result.json = lambda: json.loads(result.text) if result.text else None
        return result

    def create_job(self, *, status="Published", recruiter=None):
        return self.request(
            "POST",
            "/jobs",
            user=recruiter or self.recruiter,
            body={
                "title": "Synthetic backend role",
                "company": "Example test company",
                "location": "Remote",
                "job_type": "Full-time",
                "skills": "Python, SQL",
                "description": "Synthetic role description.",
                "status": status,
            },
        )

    def test_job_management_requires_recruiter_role_and_valid_lifecycle_values(self):
        self.assertEqual(self.request("GET", "/jobs/mine").status_code, 401)
        self.assertEqual(
            self.request("GET", "/jobs/mine", user=self.seeker).status_code, 403
        )
        self.assertEqual(
            self.request(
                "POST", "/jobs", user=self.seeker,
                body={
                    "title": "Synthetic role",
                    "company": "Company",
                    "location": "Remote",
                    "job_type": "Full-time",
                    "skills": "Python",
                    "description": "Synthetic description",
                },
            ).status_code,
            403,
        )
        self.assertEqual(
            self.request(
                "POST", "/jobs", user=self.recruiter,
                body={
                    "title": "Synthetic role",
                    "company": "Company",
                    "location": "Remote",
                    "job_type": "Full-time",
                    "skills": "Python",
                    "description": "Synthetic description",
                    "status": "Hidden",
                },
            ).status_code,
            422,
        )

    def test_job_lifecycle_hides_drafts_and_preserves_applications(self):
        draft = self.create_job(status="Draft")
        self.assertEqual(draft.status_code, 201, draft.text)
        job_id = draft.json()["id"]
        self.assertEqual(draft.json()["status"], "Draft")
        self.assertEqual(self.request("GET", f"/jobs/{job_id}").status_code, 404)
        search = self.request("GET", "/jobs")
        self.assertEqual(search.json()["total"], 0)

        denied = self.request(
            "PATCH", f"/jobs/{job_id}/status", user=self.other_recruiter,
            body={"status": "Published"},
        )
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(
            self.request(
                "PATCH", f"/jobs/{job_id}/status", user=self.recruiter,
                body={"status": "Closed"},
            ).status_code,
            409,
        )

        published = self.request(
            "PATCH", f"/jobs/{job_id}/status", user=self.recruiter,
            body={"status": "Published"},
        )
        self.assertEqual(published.status_code, 200, published.text)
        self.assertEqual(
            self.request("GET", "/jobs").json()["items"][0]["id"], job_id
        )
        applied = self.request("POST", f"/jobs/{job_id}/apply", user=self.seeker)
        self.assertEqual(applied.status_code, 201, applied.text)

        closed = self.request(
            "PATCH", f"/jobs/{job_id}/status", user=self.recruiter,
            body={"status": "Closed"},
        )
        self.assertEqual(closed.status_code, 200)
        self.assertEqual(self.request("GET", "/jobs").json()["total"], 0)
        self.assertEqual(
            self.request("POST", f"/jobs/{job_id}/apply", user=self.other_seeker).status_code,
            409,
        )
        self.assertEqual(
            self.request("DELETE", f"/jobs/{job_id}", user=self.recruiter).status_code,
            409,
        )
        self.assertEqual(
            self.request(
                "PATCH", f"/jobs/{job_id}/status", user=self.recruiter,
                body={"status": "Published"},
            ).status_code,
            200,
        )
        with self.SessionFactory() as db:
            self.assertEqual(db.scalar(select(Application).where(Application.job_id == job_id)).status, "Applied")

    def test_applicant_status_history_scoping_and_atomic_rollback(self):
        created = self.create_job()
        self.assertEqual(created.status_code, 201)
        job_id = created.json()["id"]
        applied = self.request("POST", f"/jobs/{job_id}/apply", user=self.seeker)
        self.assertEqual(applied.status_code, 201, applied.text)
        application_id = applied.json()["id"]
        self.assertEqual(applied.json()["status_history"][0]["to_status"], "Applied")

        no_auth = self.request("GET", f"/jobs/{job_id}/applicants")
        self.assertEqual(no_auth.status_code, 401)
        wrong_owner = self.request(
            "GET", f"/jobs/{job_id}/applicants", user=self.other_recruiter
        )
        self.assertEqual(wrong_owner.status_code, 403)

        applicants = self.request(
            "GET", f"/jobs/{job_id}/applicants", user=self.recruiter,
            params={"page": 1, "limit": 10},
        )
        self.assertEqual(applicants.status_code, 200, applicants.text)
        item = applicants.json()["items"][0]
        self.assertEqual(item["application_id"], application_id)
        self.assertNotIn("text", item)
        self.assertNotIn("resume_text", item)
        invalid_filter = self.request(
            "GET", f"/jobs/{job_id}/applicants", user=self.recruiter,
            params={"status": "Pending"},
        )
        self.assertEqual(invalid_filter.status_code, 422)

        under_review = self.request(
            "PATCH", f"/applications/{application_id}", user=self.recruiter,
            body={"status": "Under review"},
        )
        self.assertEqual(under_review.status_code, 200, under_review.text)
        self.assertEqual(len(under_review.json()["status_history"]), 2)
        repeated = self.request(
            "PATCH", f"/applications/{application_id}", user=self.recruiter,
            body={"status": "Under review"},
        )
        self.assertEqual(len(repeated.json()["status_history"]), 2)

        recruiter_withdraw = self.request(
            "PATCH", f"/applications/{application_id}", user=self.recruiter,
            body={"status": "Withdrawn"},
        )
        self.assertEqual(recruiter_withdraw.status_code, 409)
        another_seeker = self.request(
            "PATCH", f"/applications/{application_id}", user=self.other_seeker,
            body={"status": "Withdrawn"},
        )
        self.assertEqual(another_seeker.status_code, 403)

        with self.engine.begin() as connection:
            connection.execute(text(
                "CREATE TRIGGER fail_synthetic_status_event "
                "BEFORE INSERT ON application_status_events "
                "WHEN NEW.to_status='Interview' "
                "BEGIN SELECT RAISE(ABORT, 'synthetic audit failure'); END"
            ))
        failed_change = self.request(
            "PATCH", f"/applications/{application_id}", user=self.recruiter,
            body={"status": "Interview"},
        )
        self.assertEqual(failed_change.status_code, 503)
        with self.SessionFactory() as db:
            application = db.get(Application, application_id)
            history = db.scalars(
                select(ApplicationStatusEvent).where(
                    ApplicationStatusEvent.application_id == application_id
                )
            ).all()
            self.assertEqual(application.status, "Under review")
            self.assertEqual(len(history), 2)

        withdrawn = self.request(
            "PATCH", f"/applications/{application_id}", user=self.seeker,
            body={"status": "Withdrawn"},
        )
        self.assertEqual(withdrawn.status_code, 200, withdrawn.text)
        self.assertEqual(withdrawn.json()["status_history"][-1]["actor_role"], "seeker")

        filtered = self.request(
            "GET", f"/jobs/{job_id}/applicants", user=self.recruiter,
            params={"status": "Withdrawn", "page": 1, "limit": 10},
        )
        self.assertEqual(filtered.json()["total"], 1)
        self.assertEqual(filtered.json()["status_counts"]["Withdrawn"], 1)

    def test_applicant_pagination_counts_and_initial_audit_are_atomic(self):
        created = self.create_job()
        job_id = created.json()["id"]
        with self.engine.begin() as connection:
            connection.execute(text(
                "CREATE TRIGGER fail_initial_status_event "
                "BEFORE INSERT ON application_status_events "
                "WHEN NEW.from_status IS NULL "
                "BEGIN SELECT RAISE(ABORT, 'synthetic initial audit failure'); END"
            ))
        failed = self.request("POST", f"/jobs/{job_id}/apply", user=self.seeker)
        self.assertEqual(failed.status_code, 503)
        with self.SessionFactory() as db:
            self.assertEqual(
                db.scalar(select(Application).where(Application.job_id == job_id)), None
            )
            db.execute(text("DROP TRIGGER fail_initial_status_event"))
            db.commit()

        first = self.request("POST", f"/jobs/{job_id}/apply", user=self.seeker)
        second = self.request("POST", f"/jobs/{job_id}/apply", user=self.other_seeker)
        self.assertEqual((first.status_code, second.status_code), (201, 201))
        page_one = self.request(
            "GET", f"/jobs/{job_id}/applicants", user=self.recruiter,
            params={"page": 1, "limit": 1},
        ).json()
        page_two = self.request(
            "GET", f"/jobs/{job_id}/applicants", user=self.recruiter,
            params={"page": 2, "limit": 1},
        ).json()
        self.assertEqual((page_one["total"], page_one["page"], page_one["limit"]), (2, 1, 1))
        self.assertEqual((page_two["total"], page_two["page"], page_two["limit"]), (2, 2, 1))
        self.assertNotEqual(
            page_one["items"][0]["application_id"],
            page_two["items"][0]["application_id"],
        )

    def test_only_owner_can_edit_and_empty_closed_listing_can_be_deleted(self):
        created = self.create_job(status="Draft")
        job_id = created.json()["id"]
        denied = self.request(
            "PATCH", f"/jobs/{job_id}", user=self.other_recruiter,
            body={"title": "Attempted takeover"},
        )
        self.assertEqual(denied.status_code, 403)
        changed = self.request(
            "PATCH", f"/jobs/{job_id}", user=self.recruiter,
            body={"title": "Edited synthetic role"},
        )
        self.assertEqual(changed.status_code, 200)
        self.assertEqual(changed.json()["title"], "Edited synthetic role")
        self.assertEqual(
            self.request(
                "PATCH", f"/jobs/{job_id}/status", user=self.recruiter,
                body={"status": "Published"},
            ).status_code,
            200,
        )
        self.assertEqual(
            self.request(
                "PATCH", f"/jobs/{job_id}/status", user=self.recruiter,
                body={"status": "Closed"},
            ).status_code,
            200,
        )
        deleted = self.request("DELETE", f"/jobs/{job_id}", user=self.recruiter)
        self.assertEqual(deleted.status_code, 204, deleted.text)
        with self.SessionFactory() as db:
            self.assertIsNone(db.get(Job, job_id))

    def test_status_transition_graph_and_seeker_withdrawal_after_offer(self):
        job = self.create_job().json()
        application = self.request(
            "POST", f"/jobs/{job['id']}/apply", user=self.seeker
        ).json()
        application_id = application["id"]
        skipped = self.request(
            "PATCH", f"/applications/{application_id}", user=self.recruiter,
            body={"status": "Offer"},
        )
        self.assertEqual(skipped.status_code, 409)

        for status in ("Under review", "Offer"):
            response = self.request(
                "PATCH", f"/applications/{application_id}", user=self.recruiter,
                body={"status": status},
            )
            self.assertEqual(response.status_code, 200, response.text)

        terminal_change = self.request(
            "PATCH", f"/applications/{application_id}", user=self.recruiter,
            body={"status": "Rejected"},
        )
        self.assertEqual(terminal_change.status_code, 409)
        withdrawn = self.request(
            "PATCH", f"/applications/{application_id}", user=self.seeker,
            body={"status": "Withdrawn"},
        )
        self.assertEqual(withdrawn.status_code, 200)
        self.assertEqual(
            [event["to_status"] for event in withdrawn.json()["status_history"]],
            ["Applied", "Under review", "Offer", "Withdrawn"],
        )
        repeated = self.request(
            "PATCH", f"/applications/{application_id}", user=self.seeker,
            body={"status": "Withdrawn"},
        )
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(len(repeated.json()["status_history"]), 4)

    def create_consented_resume(self, user, text_value):
        from backend.services.resume_consent import (
            CURRENT_RESUME_SEARCH_POLICY_VERSION,
            CURRENT_RESUME_SEARCH_PURPOSE,
        )

        with self.SessionFactory() as db:
            resume = Resume(
                user_id=user.id,
                category="Engineering",
                text=text_value,
                search_enabled=True,
            )
            db.add(resume)
            db.flush()
            db.add(ResumeConsentEvent(
                candidate_id=user.id,
                resume_id=resume.id,
                event_type="granted",
                purpose=CURRENT_RESUME_SEARCH_PURPOSE,
                policy_version=CURRENT_RESUME_SEARCH_POLICY_VERSION,
                actor_user_id=user.id,
            ))
            db.commit()
            return resume.id

    def test_job_candidate_matches_are_owned_consented_audited_and_text_free(self):
        job_response = self.create_job()
        self.assertEqual(job_response.status_code, 201, job_response.text)
        job_id = job_response.json()["id"]
        resume_id = self.create_consented_resume(
            self.seeker,
            "SYNTHETIC_PRIVATE_RESUME_SENTINEL\nPython\nSQL\nExperience\n- 6 years experience",
        )
        partial_resume_id = self.create_consented_resume(
            self.other_seeker, "Synthetic partial candidate with Python only"
        )
        with self.SessionFactory() as db:
            db.add_all([
                Resume(
                    user_id=self.other_seeker.id,
                    category="Engineering",
                    text="Python SQL synthetic unconsented resume",
                ),
                DemoResume(
                    external_id="synthetic-demo-match",
                    category="Engineering",
                    text="Python SQL synthetic demo resume",
                ),
            ])
            db.commit()

        response = self.request(
            "GET", f"/jobs/{job_id}/candidate-matches", user=self.recruiter,
            params={"page": 1, "limit": 1},
        )
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual((data["total"], data["page"], data["limit"]), (2, 1, 1))
        self.assertEqual([item["id"] for item in data["items"]], [resume_id])
        self.assertEqual(data["items"][0]["required_skill_coverage"], 100)
        self.assertNotIn("text", data["items"][0])
        self.assertNotIn("SYNTHETIC_PRIVATE_RESUME_SENTINEL", response.text)
        page_two = self.request(
            "GET", f"/jobs/{job_id}/candidate-matches", user=self.recruiter,
            params={"page": 2, "limit": 1},
        )
        self.assertEqual(page_two.status_code, 200, page_two.text)
        self.assertEqual(
            (page_two.json()["total"], page_two.json()["page"], page_two.json()["limit"]),
            (2, 2, 1),
        )
        self.assertEqual(page_two.json()["items"][0]["id"], partial_resume_id)
        with self.SessionFactory() as db:
            self.assertEqual(
                db.scalars(select(ResumeAccessEvent.action)).all(),
                ["search_result", "search_result"],
            )

        self.assertEqual(
            self.request("GET", f"/jobs/{job_id}/candidate-matches").status_code,
            401,
        )
        self.assertEqual(
            self.request(
                "GET", f"/jobs/{job_id}/candidate-matches", user=self.seeker
            ).status_code,
            403,
        )
        self.assertEqual(
            self.request(
                "GET", f"/jobs/{job_id}/candidate-matches",
                user=self.other_recruiter,
            ).status_code,
            404,
        )

    def test_job_match_page_uses_bounded_queries_with_expiring_session(self):
        from backend.routers.jobs import match_candidates_to_job

        job_id = self.create_job().json()["id"]
        for index in range(5):
            self.create_consented_resume(
                self.seeker if index % 2 == 0 else self.other_seeker,
                f"Synthetic candidate {index} Python PostgreSQL REST API",
            )

        statements = []
        def record_statement(_conn, _cursor, statement, _params, _context, _executemany):
            statements.append(statement)

        event.listen(self.engine, "before_cursor_execute", record_statement)
        try:
            # The production SessionLocal uses SQLAlchemy's default
            # expire_on_commit=True, which exposed the prior N+1 refreshes.
            with sessionmaker(bind=self.engine, autoflush=False)() as db:
                result = match_candidates_to_job(
                    job_id=job_id,
                    page=1,
                    limit=5,
                    user=self.recruiter,
                    db=db,
                )
        finally:
            event.remove(self.engine, "before_cursor_execute", record_statement)

        self.assertEqual(result.total, 5)
        self.assertLessEqual(len(statements), 5)
        self.assertEqual(
            sum("INSERT INTO resume_access_events" in statement for statement in statements),
            1,
        )

    def test_job_match_drops_revoked_resumes_and_fails_closed_on_audit_error(self):
        job_id = self.create_job().json()["id"]
        resume_id = self.create_consented_resume(
            self.seeker, "SYNTHETIC_PRIVATE_RESUME_SENTINEL Python SQL"
        )
        with self.SessionFactory() as db:
            resume = db.get(Resume, resume_id)
            resume.search_enabled = False
            db.add(ResumeConsentEvent(
                candidate_id=self.seeker.id,
                resume_id=resume_id,
                event_type="revoked",
                purpose="recruiter_search",
                policy_version="resume-search-v2",
                actor_user_id=self.seeker.id,
            ))
            db.commit()
        revoked = self.request(
            "GET", f"/jobs/{job_id}/candidate-matches", user=self.recruiter,
        )
        self.assertEqual(revoked.status_code, 200, revoked.text)
        self.assertEqual(revoked.json()["total"], 0)

        self.create_consented_resume(
            self.other_seeker, "SYNTHETIC_PRIVATE_RESUME_SENTINEL Python SQL"
        )
        with self.engine.begin() as connection:
            connection.execute(text(
                "CREATE TRIGGER fail_resume_access_audit "
                "BEFORE INSERT ON resume_access_events BEGIN "
                "SELECT RAISE(ABORT, 'synthetic audit failure'); END"
            ))
        denied = self.request(
            "GET", f"/jobs/{job_id}/candidate-matches", user=self.recruiter,
        )
        self.assertEqual(denied.status_code, 503)
        self.assertNotIn("SYNTHETIC_PRIVATE_RESUME_SENTINEL", denied.text)

    def test_resume_analysis_api_returns_structured_evidence_with_legacy_fields(self):
        response = self.request(
            "POST",
            "/analysis/resume-job",
            user=self.seeker,
            body={
                "resume_text": (
                    "Python and AWS\nExperience\n- 5 years of experience\n"
                    "Education\n- Bachelor of Science"
                ),
                "job_text": (
                    "Required skills: Python, SQL\nPreferred skills: AWS\n"
                    "3 years experience required.\nResponsibilities:\n- Build APIs"
                ),
                "required_skills": "Python, SQL",
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertIn("score", data)
        self.assertIn("similarity", data)
        self.assertEqual(data["required_skill_coverage"], 50)
        self.assertEqual(data["preferred_skill_coverage"], 100)
        self.assertEqual(data["experience_status"], "meets")
        self.assertEqual(data["resume_profile"]["experience_years"], 5)
        self.assertEqual(data["job_profile"]["responsibilities"], ["Build APIs"])


if __name__ == "__main__":
    unittest.main()
