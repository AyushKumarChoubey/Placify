"""Store revoked JWT identifiers.

Revision ID: 20261214_0003
Revises: 20261213_0002
"""

from alembic import op
import sqlalchemy as sa


revision = "20261214_0003"
down_revision = "20261213_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "revoked_tokens",
        sa.Column("jti", sa.String(length=32), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "revoked_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("jti"),
    )
    op.create_index(
        "ix_revoked_tokens_expires_at",
        "revoked_tokens",
        ["expires_at"],
        unique=False,
    )


def downgrade() -> None:
    bind = op.get_bind()
    revoked_tokens = sa.table(
        "revoked_tokens",
        sa.column("expires_at", sa.DateTime(timezone=True)),
    )
    active_revocations = bind.execute(
        sa.select(sa.func.count())
        .select_from(revoked_tokens)
        .where(revoked_tokens.c.expires_at > sa.func.now())
    ).scalar_one()
    if active_revocations:
        raise RuntimeError(
            "Cannot downgrade while unexpired revoked-token records exist; "
            "dropping them can "
            "make previously revoked JWTs usable until expiry."
        )

    op.drop_index("ix_revoked_tokens_expires_at", table_name="revoked_tokens")
    op.drop_table("revoked_tokens")
