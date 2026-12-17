import os
import tempfile
import unittest
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateIndex, CreateTable

from backend.db_base import Base
from backend.models import (
    DemoResume,
    LegacyResumeQuarantine,
    Resume,
    ResumeAccessEvent,
    ResumeConsentEvent,
    User,
)
from backend.services.resume_consent import (
    CURRENT_RESUME_SEARCH_POLICY_VERSION,
    CURRENT_RESUME_SEARCH_PURPOSE,
)
from backend.sqlite_support import enable_sqlite_foreign_keys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS_DIR = PROJECT_ROOT / "migrations"


def setUpModule():
    """Import route modules from an isolated cwd without reading project .env."""
    global candidate_routes, HTTPException

    temp_cwd = tempfile.TemporaryDirectory(prefix="placify-resume-tests-")
    previous_cwd = os.getcwd()
    setting_names = ("SECRET_KEY", "DATABASE_URL")
    previous_settings = {name: os.environ.get(name) for name in setting_names}
    os.environ["SECRET_KEY"] = "test-only-resume-key"
    os.environ["DATABASE_URL"] = "sqlite://"
    try:
        os.chdir(temp_cwd.name)
        from fastapi import HTTPException as http_exception
        from backend.routers import candidates as candidate_router

        HTTPException = http_exception
        candidate_routes = candidate_router
    finally:
        os.chdir(previous_cwd)
        for name, value in previous_settings.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        temp_cwd.cleanup()


def migration_config(database_url: str) -> Config:
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    config.set_main_option("sqlalchemy.url", database_url)
    return config


def sqlite_engine(path: Path):
    engine = create_engine(f"sqlite:///{path}")
    enable_sqlite_foreign_keys(engine)
    return engine


def upgrade_to(path: Path, revision: str = "head") -> Config:
    config = migration_config(f"sqlite:///{path}")
    command.upgrade(config, revision)
    return config


class ResumePrivacyMigrationTests(unittest.TestCase):
    def test_access_audit_schema_contains_metadata_only(self):
        self.assertNotIn("text", ResumeAccessEvent.__table__.columns)
        self.assertEqual(
            set(ResumeAccessEvent.__table__.columns.keys()),
            {"id", "recruiter_id", "resume_id", "action", "accessed_at"},
        )

    def test_quarantine_index_name_matches_migration(self):
        self.assertEqual(
            {index.name for index in LegacyResumeQuarantine.__table__.indexes},
            {"ix_legacy_resume_quarantine_user"},
        )

    def test_historical_timestamp_columns_are_non_nullable(self):
        db_path = Path(tempfile.mktemp(prefix="placify-historical-nullability-", suffix=".db"))
        try:
            upgrade_to(db_path)
            engine = sqlite_engine(db_path)
            expected = {
                "users": "created_at",
                "jobs": "created_at",
                "applications": "applied_at",
                "analysis_history": "created_at",
            }
            with engine.connect() as connection:
                for table, column in expected.items():
                    columns = {
                        row[1]: row
                        for row in connection.execute(text(f"PRAGMA table_info({table})"))
                    }
                    self.assertEqual(columns[column][3], 1, (table, column))
            engine.dispose()
        finally:
            db_path.unlink(missing_ok=True)

    def test_upgrade_classifies_legacy_rows_and_preserves_accounts(self):
        db_path = Path(tempfile.mktemp(prefix="placify-legacy-", suffix=".db"))
        try:
            config = upgrade_to(db_path, "20261213_0001")
            engine = sqlite_engine(db_path)
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO users (id,email,password_hash,role) "
                        "VALUES (11,'seeker@example.test','hash-s','seeker'), "
                        "(22,'recruiter@example.test','hash-r','recruiter')"
                    )
                )
                connection.execute(
                    text("INSERT INTO seeker_profiles (user_id,name,headline,skills,location) "
                         "VALUES (11,'S','H','','')")
                )
                connection.execute(
                    text("INSERT INTO recruiter_profiles (user_id,company,contact,website) "
                         "VALUES (22,'C','R','')")
                )
                connection.execute(
                    text(
                        "INSERT INTO resumes "
                        "(id,user_id,external_id,category,text,source,consent_to_search) "
                        "VALUES "
                        "(101,NULL,'demo-1','demo','demo text','dataset',1), "
                        "(102,11,'upload-1','engineering','candidate text','uploaded',1), "
                        "(103,NULL,'upload-2','unknown','orphan upload','uploaded',1), "
                        "(104,11,'mismatch-1','unknown','owned demo','dataset',1), "
                        "(105,NULL,'legacy-1','unknown','legacy text','legacy',1), "
                        "(106,22,'recruiter-upload','unknown','recruiter owned','uploaded',1)"
                    )
                )
            engine.dispose()

            command.upgrade(config, "head")
            engine = sqlite_engine(db_path)
            with engine.connect() as connection:
                users = connection.execute(
                    text("SELECT id, email, password_hash, role FROM users ORDER BY id")
                ).all()
                self.assertEqual(
                    users,
                    [
                        (11, "seeker@example.test", "hash-s", "seeker"),
                        (22, "recruiter@example.test", "hash-r", "recruiter"),
                    ],
                )
                self.assertEqual(
                    connection.execute(
                        text("SELECT user_id FROM seeker_profiles WHERE user_id=11")
                    ).scalar(),
                    11,
                )
                self.assertEqual(
                    connection.execute(
                        text("SELECT user_id FROM recruiter_profiles WHERE user_id=22")
                    ).scalar(),
                    22,
                )
                self.assertEqual(
                    connection.execute(
                        text("SELECT id, text FROM demo_resumes")
                    ).all(),
                    [(101, "demo text")],
                )
                self.assertEqual(
                    connection.execute(
                        text("SELECT id, user_id, search_enabled FROM resumes")
                    ).all(),
                    [(102, 11, 0)],
                )
                quarantine = connection.execute(
                    text(
                        "SELECT legacy_resume_id, legacy_consent_value, quarantine_reason "
                        "FROM legacy_resume_quarantine ORDER BY legacy_resume_id"
                    )
                ).all()
                self.assertEqual(
                    [row[0] for row in quarantine], [103, 104, 105, 106]
                )
                self.assertTrue(all(row[1] for row in quarantine))
                self.assertEqual(
                    [row[2] for row in quarantine],
                    [
                        "uploaded_missing_owner",
                        "dataset_has_owner",
                        "unknown_source",
                        "uploaded_non_candidate_owner",
                    ],
                )
                self.assertEqual(
                    connection.execute(text("PRAGMA foreign_keys")).scalar(), 1
                )
                self.assertEqual(
                    connection.execute(text("PRAGMA foreign_key_check")).all(), []
                )
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO resumes (user_id,category,text) "
                        "VALUES (11,'engineering','new upload')"
                    )
                )
                self.assertGreater(
                    connection.execute(
                        text("SELECT MAX(id) FROM resumes")
                    ).scalar(),
                    106,
                )
            engine.dispose()
        finally:
            db_path.unlink(missing_ok=True)

    def test_new_resume_database_default_and_ownership_constraints(self):
        db_path = Path(tempfile.mktemp(prefix="placify-defaults-", suffix=".db"))
        try:
            upgrade_to(db_path)
            engine = sqlite_engine(db_path)
            with engine.begin() as connection:
                connection.execute(
                    text("INSERT INTO users (id,email,password_hash,role) "
                         "VALUES (1,'owner@example.test','hash','seeker'), "
                         "(2,'other@example.test','hash','seeker'), "
                         "(3,'recruiter@example.test','hash','recruiter')")
                )
                connection.execute(
                    text("INSERT INTO resumes (id,user_id,category,text) "
                         "VALUES (10,1,'engineering','private resume')")
                )
                self.assertFalse(
                    connection.execute(
                        text("SELECT search_enabled FROM resumes WHERE id=10")
                    ).scalar()
                )

            with engine.begin() as connection:
                with self.assertRaises(IntegrityError):
                    connection.execute(
                        text("INSERT INTO resumes (id,category,text) VALUES (11,'x','x')")
                    )

            with engine.begin() as connection:
                with self.assertRaises(IntegrityError):
                    connection.execute(
                        text(
                            "INSERT INTO resumes (id,user_id,category,text,search_enabled,deleted_at) "
                            "VALUES (12,1,'x','x',1,CURRENT_TIMESTAMP)"
                        )
                    )

            with engine.begin() as connection:
                with self.assertRaises(IntegrityError):
                    connection.execute(
                        text(
                            "INSERT INTO resume_consent_events "
                            "(candidate_id,resume_id,event_type,purpose,policy_version) "
                            "VALUES (2,10,'granted','recruiter_search','v1')"
                        )
                    )

            with engine.begin() as connection:
                with self.assertRaises(IntegrityError):
                    connection.execute(
                        text(
                            "INSERT INTO resumes (id,user_id,category,text) "
                            "VALUES (13,3,'x','recruiter must not own a candidate resume')"
                        )
                    )

            with engine.begin() as connection:
                with self.assertRaises(IntegrityError):
                    connection.execute(
                        text("UPDATE users SET role='recruiter' WHERE id=1")
                    )

            with engine.begin() as connection:
                with self.assertRaises(IntegrityError):
                    connection.execute(
                        text(
                            "INSERT INTO resume_access_events "
                            "(recruiter_id,resume_id,action) VALUES (1,10,'detail_view')"
                        )
                    )
            engine.dispose()
        finally:
            db_path.unlink(missing_ok=True)

    def test_recruiter_lifecycle_migration_preserves_legacy_jobs_and_applications(self):
        db_path = Path(tempfile.mktemp(prefix="placify-job-lifecycle-", suffix=".db"))
        try:
            config = upgrade_to(db_path, "20261213_0002")
            engine = sqlite_engine(db_path)
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO users (id,email,password_hash,role) VALUES "
                        "(1,'seeker@example.test','synthetic','seeker'), "
                        "(2,'recruiter@example.test','synthetic','recruiter')"
                    )
                )
                connection.execute(
                    text(
                        "INSERT INTO jobs (id,recruiter_id,source,title,company,location,skills,description) "
                        "VALUES (31,2,'posted','Legacy listing','Company','Remote','Python','Synthetic')"
                    )
                )
                connection.execute(
                    text(
                        "INSERT INTO applications (id,seeker_id,job_id,status) "
                        "VALUES (41,1,31,'Under review')"
                    )
                )
            engine.dispose()

            command.upgrade(config, "head")
            engine = sqlite_engine(db_path)
            with engine.connect() as connection:
                job = connection.execute(
                    text("SELECT status FROM jobs WHERE id=31")
                ).one()
                self.assertEqual(job.status, "Published")
                self.assertEqual(
                    connection.execute(
                        text("SELECT status FROM applications WHERE id=41")
                    ).scalar(),
                    "Under review",
                )
                self.assertEqual(
                    connection.execute(
                        text("SELECT COUNT(*) FROM application_status_events")
                    ).scalar(),
                    0,
                    "Legacy state must not be represented as invented history.",
                )
                self.assertEqual(
                    connection.execute(text("PRAGMA foreign_key_check")).all(), []
                )

            with engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO jobs "
                        "(id,recruiter_id,source,title,company,location,skills,description) "
                        "VALUES (32,2,'posted','New default listing','Company','Remote','','')"
                    )
                )
                self.assertEqual(
                    connection.execute(
                        text("SELECT status FROM jobs WHERE id=32")
                    ).scalar(),
                    "Published",
                )
            with engine.begin() as connection:
                with self.assertRaises(IntegrityError):
                    connection.execute(
                        text(
                            "INSERT INTO jobs "
                            "(id,recruiter_id,source,title,company,location,skills,description,status) "
                            "VALUES (33,2,'posted','Invalid','Company','Remote','','','Hidden')"
                        )
                    )
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO application_status_events "
                        "(application_id,from_status,to_status,actor_user_id,actor_role) "
                        "VALUES (41,'Under review','Interview',2,'recruiter')"
                    )
                )
                event_id = connection.execute(
                    text("SELECT MAX(id) FROM application_status_events")
                ).scalar()
            with engine.begin() as connection:
                with self.assertRaises(IntegrityError):
                    connection.execute(
                        text(
                            "UPDATE application_status_events SET to_status='Offer' WHERE id=:id"
                        ),
                        {"id": event_id},
                    )
            with engine.begin() as connection:
                with self.assertRaises(IntegrityError):
                    connection.execute(
                        text("DELETE FROM application_status_events WHERE id=:id"),
                        {"id": event_id},
                    )
            engine.dispose()
        finally:
            db_path.unlink(missing_ok=True)

    def test_recruiter_lifecycle_downgrade_refuses_to_drop_status_history(self):
        db_path = Path(tempfile.mktemp(prefix="placify-history-downgrade-", suffix=".db"))
        try:
            config = upgrade_to(db_path)
            engine = sqlite_engine(db_path)
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO users (id,email,password_hash,role) VALUES "
                        "(1,'seeker@example.test','synthetic','seeker'), "
                        "(2,'recruiter@example.test','synthetic','recruiter')"
                    )
                )
                connection.execute(
                    text(
                        "INSERT INTO jobs "
                        "(id,recruiter_id,source,title,company,location,skills,description) "
                        "VALUES (1,2,'posted','Role','Company','Remote','','')"
                    )
                )
                connection.execute(
                    text(
                        "INSERT INTO applications (id,seeker_id,job_id,status) "
                        "VALUES (1,1,1,'Applied')"
                    )
                )
                connection.execute(
                    text(
                        "INSERT INTO application_status_events "
                        "(application_id,to_status,actor_user_id,actor_role) "
                        "VALUES (1,'Applied',1,'seeker')"
                    )
                )
            with self.assertRaisesRegex(RuntimeError, "application status history exists"):
                command.downgrade(config, "20261213_0002")
            with engine.connect() as connection:
                self.assertEqual(
                    connection.execute(
                        text("SELECT COUNT(*) FROM application_status_events")
                    ).scalar(),
                    1,
                )
                self.assertEqual(
                    connection.execute(
                        text("SELECT status FROM jobs WHERE id=1")
                    ).scalar(),
                    "Published",
                )
            engine.dispose()
        finally:
            db_path.unlink(missing_ok=True)

    def test_recruiter_lifecycle_tables_compile_for_postgresql(self):
        from backend.models import ApplicationStatusEvent, Job

        dialect = postgresql.dialect()
        job_ddl = str(CreateTable(Job.__table__).compile(dialect=dialect))
        history_ddl = str(
            CreateTable(ApplicationStatusEvent.__table__).compile(dialect=dialect)
        )
        history_index_model = next(
            index for index in ApplicationStatusEvent.__table__.indexes
            if index.name == "ix_application_status_events_application_time"
        )
        history_index = str(CreateIndex(history_index_model).compile(dialect=dialect))

        self.assertIn("ck_jobs_status", job_ddl)
        self.assertIn("DEFAULT 'Published'", job_ddl)
        self.assertIn("ON DELETE RESTRICT", history_ddl)
        self.assertIn("ON DELETE SET NULL", history_ddl)
        self.assertIn(
            "CREATE INDEX ix_application_status_events_application_time",
            history_index,
        )

    def test_append_only_audits_and_downgrade_guard(self):
        db_path = Path(tempfile.mktemp(prefix="placify-audits-", suffix=".db"))
        try:
            config = upgrade_to(db_path)
            engine = sqlite_engine(db_path)
            with engine.begin() as connection:
                connection.execute(
                    text("INSERT INTO users (id,email,password_hash,role) "
                         "VALUES (1,'candidate@example.test','hash','seeker'), "
                         "(2,'recruiter@example.test','hash','recruiter')")
                )
                connection.execute(
                    text("INSERT INTO resumes (id,user_id,category,text) "
                         "VALUES (10,1,'engineering','resume text')")
                )
                connection.execute(
                    text(
                        "INSERT INTO resume_consent_events "
                        "(candidate_id,resume_id,event_type,purpose,policy_version,actor_user_id) "
                        "VALUES (1,10,'granted','recruiter_search','v1',1)"
                    )
                )
                connection.execute(
                    text(
                        "INSERT INTO resume_access_events "
                        "(recruiter_id,resume_id,action) VALUES (2,10,'detail_view')"
                    )
                )

            with engine.begin() as connection:
                with self.assertRaises(IntegrityError):
                    connection.execute(
                        text("UPDATE resume_consent_events SET purpose='changed' WHERE id=1")
                    )
            with engine.begin() as connection:
                with self.assertRaises(IntegrityError):
                    connection.execute(
                        text("DELETE FROM resume_access_events WHERE id=1")
                    )
            engine.dispose()

            with self.assertRaises(RuntimeError):
                command.downgrade(config, "20261213_0001")

            engine = sqlite_engine(db_path)
            with engine.connect() as connection:
                self.assertEqual(
                    connection.execute(
                        text("SELECT COUNT(*) FROM resume_consent_events")
                    ).scalar(),
                    1,
                )
            engine.dispose()
        finally:
            db_path.unlink(missing_ok=True)

    def test_rollback_preserves_rows_without_restoring_legacy_consent(self):
        db_path = Path(tempfile.mktemp(prefix="placify-rollback-", suffix=".db"))
        try:
            config = upgrade_to(db_path, "20261213_0001")
            engine = sqlite_engine(db_path)
            with engine.begin() as connection:
                connection.execute(
                    text("INSERT INTO users (id,email,password_hash,role) "
                         "VALUES (1,'owner@example.test','hash','seeker')")
                )
                connection.execute(
                    text(
                        "INSERT INTO resumes "
                        "(id,user_id,external_id,category,text,source,consent_to_search) "
                        "VALUES (10,NULL,'d1','demo','demo text','dataset',1), "
                        "(11,1,'u1','engineering','candidate text','uploaded',1), "
                        "(12,NULL,'x1','unknown','quarantine text','unknown',1)"
                    )
                )
            engine.dispose()
            command.upgrade(config, "head")
            command.downgrade(config, "20261213_0001")

            engine = sqlite_engine(db_path)
            with engine.connect() as connection:
                restored = connection.execute(
                    text(
                        "SELECT id,source,consent_to_search FROM resumes ORDER BY id"
                    )
                ).all()
                self.assertEqual(
                    restored,
                    [(10, "dataset", 0), (11, "uploaded", 0), (12, "unknown", 0)],
                )
            engine.dispose()
        finally:
            db_path.unlink(missing_ok=True)

    def test_real_and_demo_search_paths_are_separate(self):
        db_path = Path(tempfile.mktemp(prefix="placify-search-", suffix=".db"))
        engine = sqlite_engine(db_path)
        try:
            Base.metadata.create_all(engine)
            with Session(engine) as db:
                recruiter = User(
                    email="recruiter@example.test",
                    password_hash="hash",
                    role="recruiter",
                )
                seeker = User(
                    email="candidate@example.test",
                    password_hash="hash",
                    role="seeker",
                )
                db.add_all([recruiter, seeker])
                db.flush()
                consented_resume = Resume(
                    user_id=seeker.id,
                    category="engineering",
                    text="consented python resume",
                    search_enabled=True,
                )
                db.add_all(
                    [
                        consented_resume,
                        Resume(
                            user_id=seeker.id,
                            category="engineering",
                            text="nonconsented secret resume",
                        ),
                        DemoResume(category="sample", text="demo sql resume"),
                    ]
                )
                db.flush()
                db.add(
                    ResumeConsentEvent(
                        candidate_id=seeker.id,
                        resume_id=consented_resume.id,
                        event_type="granted",
                        purpose=CURRENT_RESUME_SEARCH_PURPOSE,
                        policy_version=CURRENT_RESUME_SEARCH_POLICY_VERSION,
                        actor_user_id=seeker.id,
                    )
                )
                db.commit()

                real_result = candidate_routes.search_candidates(
                    q="", category="", page=1, limit=20, user=recruiter, db=db
                )
                demo_result = candidate_routes.search_demo_resumes(
                    q="", category="", page=1, limit=20, user=recruiter, db=db
                )
                self.assertEqual(len(real_result.items), 1)
                self.assertFalse(hasattr(real_result.items[0], "snippet"))
                self.assertEqual(len(demo_result.items), 1)
                self.assertFalse(hasattr(demo_result.items[0], "snippet"))
                self.assertEqual(
                    db.query(ResumeAccessEvent.action).all(),
                    [("search_result",)],
                )

                disabled = db.query(Resume).filter(Resume.search_enabled.is_(False)).one()
                with self.assertRaises(HTTPException) as error:
                    candidate_routes.candidate_detail(
                        disabled.id, user=recruiter, db=db
                    )
                self.assertEqual(error.exception.status_code, 404)

                visible = db.query(Resume).filter(Resume.search_enabled.is_(True)).one()
                detail = candidate_routes.candidate_detail(
                    visible.id, user=recruiter, db=db
                )
                self.assertEqual(detail.text, "consented python resume")
                self.assertEqual(
                    db.query(ResumeAccessEvent.action).order_by(ResumeAccessEvent.id).all(),
                    [("search_result",), ("detail_view",)],
                )
        finally:
            engine.dispose()
            db_path.unlink(missing_ok=True)

    def test_sqlite_foreign_keys_are_enabled_by_engine_helper(self):
        db_path = Path(tempfile.mktemp(prefix="placify-fk-", suffix=".db"))
        engine = sqlite_engine(db_path)
        try:
            with engine.connect() as connection:
                self.assertEqual(
                    connection.execute(text("PRAGMA foreign_keys")).scalar(), 1
                )
        finally:
            engine.dispose()
            db_path.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
