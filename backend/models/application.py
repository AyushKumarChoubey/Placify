from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.db_base import Base


class Application(Base):
    __tablename__ = "applications"
    __table_args__ = (
        # The database itself blocks duplicate applications
        UniqueConstraint("seeker_id", "job_id", name="uq_seeker_job"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    seeker_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), index=True
    )
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id"), index=True)
    status: Mapped[str] = mapped_column(String(30), default="Applied")
    applied_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now()
    )


class ApplicationStatusEvent(Base):
    """Append-only record of an application status transition."""

    __tablename__ = "application_status_events"
    __table_args__ = (
        CheckConstraint(
            "from_status IS NULL OR from_status IN "
            "('Applied', 'Under review', 'Interview', 'Rejected', 'Offer', 'Withdrawn')",
            name="ck_application_status_event_from",
        ),
        CheckConstraint(
            "to_status IN "
            "('Applied', 'Under review', 'Interview', 'Rejected', 'Offer', 'Withdrawn')",
            name="ck_application_status_event_to",
        ),
        CheckConstraint(
            "actor_role IN ('seeker', 'recruiter')", name="ck_application_status_event_actor_role"
        ),
        Index("ix_application_status_events_application_time", "application_id", "occurred_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(
        ForeignKey("applications.id", ondelete="RESTRICT"), nullable=False
    )
    from_status: Mapped[str | None] = mapped_column(String(30))
    to_status: Mapped[str] = mapped_column(String(30), nullable=False)
    actor_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    actor_role: Mapped[str] = mapped_column(String(20), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )
