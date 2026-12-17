"""Add recruiter job lifecycle and application status history.

Revision ID: 20261214_0001
Revises: 20261213_0002
"""

from alembic import op
import sqlalchemy as sa


revision = "20261214_0001"
down_revision = "20261213_0002"
branch_labels = None
depends_on = None


STATUSES = "'Applied', 'Under review', 'Interview', 'Rejected', 'Offer', 'Withdrawn'"


def _install_append_only(bind):
    if bind.dialect.name == "sqlite":
        for action in ("UPDATE", "DELETE"):
            op.execute(
                sa.text(
                    f"CREATE TRIGGER trg_application_status_events_no_{action.lower()} "
                    f"BEFORE {action} ON application_status_events "
                    "BEGIN SELECT RAISE(ABORT, 'application status history is append-only'); END"
                )
            )
    elif bind.dialect.name == "postgresql":
        op.execute(
            sa.text(
                "CREATE FUNCTION reject_application_status_event_mutation() RETURNS trigger "
                "LANGUAGE plpgsql AS $$ BEGIN "
                "RAISE EXCEPTION 'application status history is append-only'; "
                "END; $$"
            )
        )
        op.execute(
            sa.text(
                "CREATE TRIGGER trg_application_status_events_append_only "
                "BEFORE UPDATE OR DELETE ON application_status_events "
                "FOR EACH ROW EXECUTE FUNCTION reject_application_status_event_mutation()"
            )
        )
    else:
        raise RuntimeError(f"Unsupported migration dialect: {bind.dialect.name}")


def upgrade():
    bind = op.get_bind()
    # A server default keeps every pre-existing listing public and supports
    # older application writers during a rolling deployment.
    op.add_column(
        "jobs",
        sa.Column(
            "status",
            sa.String(20),
            sa.CheckConstraint(
                "status IN ('Draft', 'Published', 'Closed')", name="ck_jobs_status"
            ),
            nullable=False,
            server_default="Published",
        ),
    )
    op.create_index("ix_jobs_status", "jobs", ["status"])

    op.create_table(
        "application_status_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "application_id",
            sa.Integer(),
            sa.ForeignKey("applications.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("from_status", sa.String(30)),
        sa.Column("to_status", sa.String(30), nullable=False),
        sa.Column(
            "actor_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.Column("actor_role", sa.String(20), nullable=False),
        sa.Column("occurred_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            f"from_status IS NULL OR from_status IN ({STATUSES})",
            name="ck_application_status_event_from",
        ),
        sa.CheckConstraint(
            f"to_status IN ({STATUSES})", name="ck_application_status_event_to"
        ),
        sa.CheckConstraint(
            "actor_role IN ('seeker', 'recruiter')",
            name="ck_application_status_event_actor_role",
        ),
    )
    op.create_index(
        "ix_application_status_events_application_time",
        "application_status_events",
        ["application_id", "occurred_at"],
    )
    _install_append_only(bind)


def downgrade():
    bind = op.get_bind()
    count = bind.execute(sa.text("SELECT COUNT(*) FROM application_status_events")).scalar()
    if count:
        raise RuntimeError(
            "Cannot downgrade while application status history exists; preserve the audit "
            "records and use a forward migration."
        )
    if bind.dialect.name == "sqlite":
        op.execute(sa.text("DROP TRIGGER IF EXISTS trg_application_status_events_no_update"))
        op.execute(sa.text("DROP TRIGGER IF EXISTS trg_application_status_events_no_delete"))
    elif bind.dialect.name == "postgresql":
        op.execute(sa.text("DROP TRIGGER IF EXISTS trg_application_status_events_append_only ON application_status_events"))
        op.execute(sa.text("DROP FUNCTION IF EXISTS reject_application_status_event_mutation()"))
    op.drop_index(
        "ix_application_status_events_application_time", table_name="application_status_events"
    )
    op.drop_table("application_status_events")
    op.drop_index("ix_jobs_status", table_name="jobs")
    op.drop_column("jobs", "status")
