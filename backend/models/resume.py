from datetime import datetime
from typing import Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.db_base import Base


class Resume(Base):
    """A real resume owned by one Placify seeker."""

    __tablename__ = "resumes"
    __table_args__ = (
        UniqueConstraint("id", "user_id", name="uq_resumes_id_user"),
        CheckConstraint(
            "deleted_at IS NULL OR search_enabled = false",
            name="ck_resumes_deleted_not_searchable",
        ),
        Index("ix_resumes_search_enabled_deleted", "search_enabled", "deleted_at"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    external_id: Mapped[Optional[str]] = mapped_column(String(100))
    category: Mapped[str] = mapped_column(String(100), default="", nullable=False)

    # Encrypted resume content (Phase 3: Resume Encryption)
    # ciphertext = base64(DEK_nonce || ciphertext || tag)
    ciphertext: Mapped[Optional[str]] = mapped_column(Text)
    # wrapped_dek = base64(KEK_nonce || wrapped_dek || tag)
    wrapped_dek: Mapped[Optional[str]] = mapped_column(Text)
    # dek_nonce = base64(12 bytes) - for DEK encryption
    dek_nonce: Mapped[Optional[str]] = mapped_column(String(24))
    # kek_nonce = base64(12 bytes) - for KEK wrapping
    kek_nonce: Mapped[Optional[str]] = mapped_column(String(24))
    # kek_id = version identifier (e.g., "v1")
    kek_id: Mapped[Optional[str]] = mapped_column(String(16))
    # version = encryption format version (currently 1)
    version: Mapped[Optional[int]] = mapped_column(default=None)

    # Legacy plaintext field (for migration backfill and rollback)
    # Kept temporarily during migration; will be removed after verification
    text: Mapped[str] = mapped_column(Text, default="", nullable=False)

    search_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), nullable=False
    )
    deleted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True)
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ResumeConsentEvent(Base):
    """Append-only history of a candidate's resume-search consent."""

    __tablename__ = "resume_consent_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["resume_id", "candidate_id"],
            ["resumes.id", "resumes.user_id"],
            ondelete="RESTRICT",
            name="fk_resume_consent_owner",
        ),
        ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            ondelete="SET NULL",
            name="fk_resume_consent_actor",
        ),
        CheckConstraint(
            "event_type IN ('granted', 'revoked')",
            name="ck_resume_consent_event_type",
        ),
        Index("ix_resume_consent_resume_time", "resume_id", "occurred_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_id: Mapped[int] = mapped_column(nullable=False, index=True)
    resume_id: Mapped[int] = mapped_column(nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(16), nullable=False)
    purpose: Mapped[str] = mapped_column(String(100), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_user_id: Mapped[Optional[int]] = mapped_column()
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ResumeAccessEvent(Base):
    """Resume access metadata only; resume text is never stored here."""

    __tablename__ = "resume_access_events"
    __table_args__ = (
        CheckConstraint(
            "action IN ('search_result', 'detail_view')",
            name="ck_resume_access_action",
        ),
        Index("ix_resume_access_resume_time", "resume_id", "accessed_at"),
        Index("ix_resume_access_recruiter_time", "recruiter_id", "accessed_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    recruiter_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    resume_id: Mapped[int] = mapped_column(
        ForeignKey("resumes.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    action: Mapped[str] = mapped_column(String(24), nullable=False)
    accessed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
