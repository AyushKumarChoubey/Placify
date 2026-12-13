"""Split demo resumes and migrate legacy rows into privacy-safe tables.

Revision ID: 20261213_0002
Revises: 20261213_0001
"""

from alembic import op
import sqlalchemy as sa


revision = "20261213_0002"
down_revision = "20261213_0001"
branch_labels = None
depends_on = None


def _create_demo_table() -> None:
    op.create_table(
        "demo_resumes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("dataset_name", sa.String(100), nullable=False),
        sa.Column("external_id", sa.String(100)),
        sa.Column("category", sa.String(100), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column(
            "imported_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_demo_resumes_category", "demo_resumes", ["category"])


def _create_quarantine_table() -> None:
    op.create_table(
        "legacy_resume_quarantine",
        sa.Column("legacy_resume_id", sa.Integer(), primary_key=True),
        sa.Column("legacy_user_id", sa.Integer()),
        sa.Column("legacy_source", sa.String(20)),
        sa.Column("external_id", sa.String(100)),
        sa.Column("category", sa.String(100)),
        sa.Column("text", sa.Text()),
        sa.Column("legacy_consent_value", sa.Boolean()),
        sa.Column("quarantine_reason", sa.String(100), nullable=False),
        sa.Column(
            "quarantined_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index(
        "ix_legacy_resume_quarantine_user",
        "legacy_resume_quarantine",
        ["legacy_user_id"],
    )


def _create_candidate_table() -> None:
    op.create_table(
        "resumes_new",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("external_id", sa.String(100)),
        sa.Column("category", sa.String(100), server_default="", nullable=False),
        sa.Column("text", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "search_enabled",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("id", "user_id", name="uq_resumes_id_user"),
        sa.CheckConstraint(
            "deleted_at IS NULL OR search_enabled = false",
            name="ck_resumes_deleted_not_searchable",
        ),
        sqlite_autoincrement=True,
    )


def _create_audit_tables() -> None:
    op.create_table(
        "resume_consent_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("candidate_id", sa.Integer(), nullable=False),
        sa.Column("resume_id", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(16), nullable=False),
        sa.Column("purpose", sa.String(100), nullable=False),
        sa.Column("policy_version", sa.String(64), nullable=False),
        sa.Column(
            "actor_user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.Column(
            "occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["resume_id", "candidate_id"],
            ["resumes.id", "resumes.user_id"],
            ondelete="RESTRICT",
            name="fk_resume_consent_owner",
        ),
        sa.CheckConstraint(
            "event_type IN ('granted', 'revoked')",
            name="ck_resume_consent_event_type",
        ),
    )
    op.create_index(
        "ix_resume_consent_events_candidate_id",
        "resume_consent_events",
        ["candidate_id"],
    )
    op.create_index(
        "ix_resume_consent_events_resume_id",
        "resume_consent_events",
        ["resume_id"],
    )
    op.create_index(
        "ix_resume_consent_resume_time",
        "resume_consent_events",
        ["resume_id", "occurred_at"],
    )

    op.create_table(
        "resume_access_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "recruiter_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "resume_id",
            sa.Integer(),
            sa.ForeignKey("resumes.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("action", sa.String(24), nullable=False),
        sa.Column(
            "accessed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "action IN ('search_result', 'detail_view')",
            name="ck_resume_access_action",
        ),
    )
    op.create_index(
        "ix_resume_access_events_recruiter_id",
        "resume_access_events",
        ["recruiter_id"],
    )
    op.create_index(
        "ix_resume_access_events_resume_id", "resume_access_events", ["resume_id"]
    )
    op.create_index(
        "ix_resume_access_resume_time",
        "resume_access_events",
        ["resume_id", "accessed_at"],
    )
    op.create_index(
        "ix_resume_access_recruiter_time",
        "resume_access_events",
        ["recruiter_id", "accessed_at"],
    )


def _install_append_only_triggers() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute(
            sa.text(
                "CREATE TRIGGER trg_resumes_owner_must_be_seeker "
                "BEFORE INSERT ON resumes WHEN NOT EXISTS "
                "(SELECT 1 FROM users WHERE id=NEW.user_id AND role='seeker') "
                "BEGIN SELECT RAISE(ABORT, 'resume owner must be a seeker'); END"
            )
        )
        op.execute(
            sa.text(
                "CREATE TRIGGER trg_resumes_update_owner_must_be_seeker "
                "BEFORE UPDATE OF user_id ON resumes WHEN NOT EXISTS "
                "(SELECT 1 FROM users WHERE id=NEW.user_id AND role='seeker') "
                "BEGIN SELECT RAISE(ABORT, 'resume owner must be a seeker'); END"
            )
        )
        op.execute(
            sa.text(
                "CREATE TRIGGER trg_users_preserve_resume_seeker_role "
                "BEFORE UPDATE OF role ON users WHEN NEW.role <> 'seeker' "
                "AND EXISTS (SELECT 1 FROM resumes WHERE user_id=OLD.id) "
                "BEGIN SELECT RAISE(ABORT, 'resume owner must remain a seeker'); END"
            )
        )
        op.execute(
            sa.text(
                "CREATE TRIGGER trg_resume_access_recruiter_must_be_recruiter "
                "BEFORE INSERT ON resume_access_events WHEN NOT EXISTS "
                "(SELECT 1 FROM users WHERE id=NEW.recruiter_id AND role='recruiter') "
                "BEGIN SELECT RAISE(ABORT, 'resume access actor must be a recruiter'); END"
            )
        )
        for table in ("resume_consent_events", "resume_access_events"):
            for action in ("UPDATE", "DELETE"):
                trigger = f"trg_{table}_no_{action.lower()}"
                op.execute(
                    sa.text(
                        f"CREATE TRIGGER {trigger} BEFORE {action} ON {table} "
                        "BEGIN SELECT RAISE(ABORT, 'audit events are append-only'); END"
                    )
                )
    elif bind.dialect.name == "postgresql":
        op.execute(
            sa.text(
                "CREATE FUNCTION enforce_resume_owner_is_seeker() RETURNS trigger "
                "LANGUAGE plpgsql AS $$ BEGIN "
                "IF NOT EXISTS (SELECT 1 FROM users WHERE id=NEW.user_id AND role='seeker') "
                "THEN RAISE EXCEPTION 'resume owner must be a seeker'; END IF; "
                "RETURN NEW; END; $$"
            )
        )
        op.execute(
            sa.text(
                "CREATE TRIGGER trg_resumes_owner_must_be_seeker "
                "BEFORE INSERT OR UPDATE ON resumes "
                "FOR EACH ROW EXECUTE FUNCTION enforce_resume_owner_is_seeker()"
            )
        )
        op.execute(
            sa.text(
                "CREATE FUNCTION preserve_resume_seeker_role() RETURNS trigger "
                "LANGUAGE plpgsql AS $$ BEGIN "
                "IF NEW.role <> 'seeker' AND EXISTS "
                "(SELECT 1 FROM resumes WHERE user_id=OLD.id) "
                "THEN RAISE EXCEPTION 'resume owner must remain a seeker'; END IF; "
                "RETURN NEW; END; $$"
            )
        )
        op.execute(
            sa.text(
                "CREATE TRIGGER trg_users_preserve_resume_seeker_role "
                "BEFORE UPDATE OF role ON users "
                "FOR EACH ROW EXECUTE FUNCTION preserve_resume_seeker_role()"
            )
        )
        op.execute(
            sa.text(
                "CREATE FUNCTION enforce_resume_access_recruiter() RETURNS trigger "
                "LANGUAGE plpgsql AS $$ BEGIN "
                "IF NOT EXISTS (SELECT 1 FROM users "
                "WHERE id=NEW.recruiter_id AND role='recruiter') "
                "THEN RAISE EXCEPTION 'resume access actor must be a recruiter'; END IF; "
                "RETURN NEW; END; $$"
            )
        )
        op.execute(
            sa.text(
                "CREATE TRIGGER trg_resume_access_recruiter_must_be_recruiter "
                "BEFORE INSERT ON resume_access_events "
                "FOR EACH ROW EXECUTE FUNCTION enforce_resume_access_recruiter()"
            )
        )
        op.execute(
            sa.text(
                "CREATE FUNCTION reject_resume_audit_mutation() RETURNS trigger "
                "LANGUAGE plpgsql AS $$ BEGIN "
                "RAISE EXCEPTION 'audit events are append-only'; "
                "RETURN NULL; END; $$"
            )
        )
        for table in ("resume_consent_events", "resume_access_events"):
            op.execute(
                sa.text(
                    f"CREATE TRIGGER trg_{table}_append_only "
                    f"BEFORE UPDATE OR DELETE ON {table} "
                    "FOR EACH ROW EXECUTE FUNCTION reject_resume_audit_mutation()"
                )
            )
    else:
        raise RuntimeError(f"Unsupported migration dialect: {bind.dialect.name}")


def _legacy_max_id(bind) -> int:
    return int(bind.execute(sa.text("SELECT COALESCE(MAX(id), 0) FROM resumes")).scalar() or 0)


def _advance_resume_sequence(bind, max_id: int) -> None:
    if bind.dialect.name == "sqlite":
        row = bind.execute(
            sa.text("SELECT seq FROM sqlite_sequence WHERE name='resumes'")
        ).first()
        if row:
            bind.execute(
                sa.text("UPDATE sqlite_sequence SET seq=:seq WHERE name='resumes'"),
                {"seq": max_id},
            )
        else:
            bind.execute(
                sa.text("INSERT INTO sqlite_sequence(name, seq) VALUES ('resumes', :seq)"),
                {"seq": max_id},
            )
    elif bind.dialect.name == "postgresql":
        bind.execute(
            sa.text(
                "SELECT setval(pg_get_serial_sequence('resumes', 'id'), "
                "GREATEST(:max_id, 1), :has_rows)"
            ),
            {"max_id": max_id, "has_rows": max_id > 0},
        )


def upgrade() -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("resumes"):
        raise RuntimeError(
            "Expected the legacy resumes table. Existing databases must be stamped "
            "at 20261213_0001 before upgrading."
        )

    max_legacy_id = _legacy_max_id(bind)
    _create_demo_table()
    _create_quarantine_table()
    _create_candidate_table()

    bind.execute(
        sa.text(
            "INSERT INTO demo_resumes "
            "(id, dataset_name, external_id, category, text, imported_at) "
            "SELECT id, 'resume_sample', external_id, COALESCE(category, ''), "
            "COALESCE(text, ''), CURRENT_TIMESTAMP FROM resumes "
            "WHERE source='dataset' AND user_id IS NULL"
        )
    )
    bind.execute(
        sa.text(
            "INSERT INTO resumes_new "
            "(id, user_id, external_id, category, text, search_enabled, deleted_at, created_at) "
            "SELECT r.id, r.user_id, r.external_id, COALESCE(r.category, ''), "
            "COALESCE(r.text, ''), FALSE, NULL, CURRENT_TIMESTAMP "
            "FROM resumes AS r WHERE r.source='uploaded' AND r.user_id IS NOT NULL "
            "AND EXISTS (SELECT 1 FROM users AS u WHERE u.id=r.user_id "
            "AND u.role='seeker')"
        )
    )
    bind.execute(
        sa.text(
            "INSERT INTO legacy_resume_quarantine "
            "(legacy_resume_id, legacy_user_id, legacy_source, external_id, category, "
            "text, legacy_consent_value, quarantine_reason, quarantined_at) "
            "SELECT r.id, r.user_id, r.source, r.external_id, r.category, r.text, "
            "r.consent_to_search, CASE "
            "WHEN r.source='dataset' AND r.user_id IS NOT NULL THEN 'dataset_has_owner' "
            "WHEN r.source='uploaded' AND r.user_id IS NULL THEN 'uploaded_missing_owner' "
            "WHEN r.source='uploaded' AND NOT EXISTS "
            "(SELECT 1 FROM users AS u WHERE u.id=r.user_id) THEN 'uploaded_owner_missing' "
            "WHEN r.source='uploaded' AND EXISTS "
            "(SELECT 1 FROM users AS u WHERE u.id=r.user_id AND u.role<>'seeker') "
            "THEN 'uploaded_non_candidate_owner' "
            "ELSE 'unknown_source' END, CURRENT_TIMESTAMP FROM resumes AS r "
            "WHERE NOT COALESCE((r.source='dataset' AND r.user_id IS NULL), FALSE) "
            "AND NOT COALESCE((r.source='uploaded' AND r.user_id IS NOT NULL "
            "AND EXISTS (SELECT 1 FROM users AS u WHERE u.id=r.user_id "
            "AND u.role='seeker')), FALSE)"
        )
    )

    op.drop_table("resumes")
    op.rename_table("resumes_new", "resumes")
    op.create_index("ix_resumes_user_id", "resumes", ["user_id"])
    op.create_index(
        "ix_resumes_search_enabled_deleted",
        "resumes",
        ["search_enabled", "deleted_at"],
    )
    _advance_resume_sequence(bind, max_legacy_id)

    _create_audit_tables()
    _install_append_only_triggers()


def _assert_no_audit_history(bind) -> None:
    for table in ("resume_consent_events", "resume_access_events"):
        count = bind.execute(sa.text(f"SELECT COUNT(*) FROM {table}")).scalar()
        if count:
            raise RuntimeError(
                f"Cannot downgrade while {table} contains audit records. "
                "Preserve the audit history and use a forward migration instead."
            )


def _assert_no_legacy_id_collisions(bind) -> None:
    collisions = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM ("
            "SELECT id AS legacy_id FROM resumes UNION ALL "
            "SELECT id AS legacy_id FROM demo_resumes UNION ALL "
            "SELECT legacy_resume_id AS legacy_id FROM legacy_resume_quarantine"
            ") AS all_ids GROUP BY legacy_id HAVING COUNT(*) > 1"
        )
    ).first()
    if collisions:
        raise RuntimeError(
            "Cannot downgrade because resume IDs from separate stores overlap. "
            "Keep the expanded schema and use a forward migration."
        )


def downgrade() -> None:
    bind = op.get_bind()
    _assert_no_audit_history(bind)
    _assert_no_legacy_id_collisions(bind)

    op.create_table(
        "resumes_legacy",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("external_id", sa.String(100)),
        sa.Column("category", sa.String(100), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("consent_to_search", sa.Boolean(), nullable=False),
    )
    bind.execute(
        sa.text(
            "INSERT INTO resumes_legacy "
            "(id, user_id, external_id, category, text, source, consent_to_search) "
            "SELECT id, user_id, external_id, category, text, 'uploaded', search_enabled "
            "FROM resumes"
        )
    )
    bind.execute(
        sa.text(
            "INSERT INTO resumes_legacy "
            "(id, user_id, external_id, category, text, source, consent_to_search) "
            "SELECT id, NULL, external_id, category, text, 'dataset', FALSE FROM demo_resumes"
        )
    )
    bind.execute(
        sa.text(
            "INSERT INTO resumes_legacy "
            "(id, user_id, external_id, category, text, source, consent_to_search) "
            "SELECT legacy_resume_id, legacy_user_id, external_id, COALESCE(category, ''), "
            "COALESCE(text, ''), COALESCE(legacy_source, 'quarantined'), FALSE "
            "FROM legacy_resume_quarantine"
        )
    )

    _drop_append_only_triggers(bind)
    op.drop_index("ix_resume_access_recruiter_time", table_name="resume_access_events")
    op.drop_index("ix_resume_access_resume_time", table_name="resume_access_events")
    op.drop_index("ix_resume_access_events_resume_id", table_name="resume_access_events")
    op.drop_index(
        "ix_resume_access_events_recruiter_id", table_name="resume_access_events"
    )
    op.drop_table("resume_access_events")
    op.drop_index("ix_resume_consent_resume_time", table_name="resume_consent_events")
    op.drop_index("ix_resume_consent_events_resume_id", table_name="resume_consent_events")
    op.drop_index(
        "ix_resume_consent_events_candidate_id", table_name="resume_consent_events"
    )
    op.drop_table("resume_consent_events")
    op.drop_index("ix_resumes_search_enabled_deleted", table_name="resumes")
    op.drop_index("ix_resumes_user_id", table_name="resumes")
    op.drop_table("resumes")
    op.drop_index(
        "ix_legacy_resume_quarantine_user", table_name="legacy_resume_quarantine"
    )
    op.drop_table("legacy_resume_quarantine")
    op.drop_index("ix_demo_resumes_category", table_name="demo_resumes")
    op.drop_table("demo_resumes")
    op.rename_table("resumes_legacy", "resumes")
    op.create_index("ix_resumes_user_id", "resumes", ["user_id"])
    op.create_index("ix_resumes_category", "resumes", ["category"])


def _drop_append_only_triggers(bind) -> None:
    if bind.dialect.name == "sqlite":
        for trigger in (
            "trg_resumes_owner_must_be_seeker",
            "trg_resumes_update_owner_must_be_seeker",
            "trg_users_preserve_resume_seeker_role",
            "trg_resume_access_recruiter_must_be_recruiter",
        ):
            op.execute(sa.text(f"DROP TRIGGER {trigger}"))
        for table in ("resume_consent_events", "resume_access_events"):
            for action in ("update", "delete"):
                op.execute(
                    sa.text(
                        f"DROP TRIGGER trg_{table}_no_{action}"
                    )
                )
    elif bind.dialect.name == "postgresql":
        op.execute(
            sa.text("DROP TRIGGER trg_resumes_owner_must_be_seeker ON resumes")
        )
        op.execute(
            sa.text("DROP TRIGGER trg_users_preserve_resume_seeker_role ON users")
        )
        op.execute(
            sa.text(
                "DROP TRIGGER trg_resume_access_recruiter_must_be_recruiter "
                "ON resume_access_events"
            )
        )
        op.execute(sa.text("DROP FUNCTION enforce_resume_owner_is_seeker()"))
        op.execute(sa.text("DROP FUNCTION preserve_resume_seeker_role()"))
        op.execute(sa.text("DROP FUNCTION enforce_resume_access_recruiter()"))
        for table in ("resume_consent_events", "resume_access_events"):
            op.execute(sa.text(f"DROP TRIGGER trg_{table}_append_only ON {table}"))
        op.execute(sa.text("DROP FUNCTION reject_resume_audit_mutation()"))
