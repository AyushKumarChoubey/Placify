from datetime import datetime
from typing import Optional

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from backend.db_base import Base


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(primary_key=True)

    # NULL for jobs imported from the Naukri CSV
    recruiter_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id"), index=True
    )

    # "posted" (created by a recruiter) or "naukri_csv" (imported)
    source: Mapped[str] = mapped_column(
        String(20), default="posted", index=True
    )

    # uniq_id from the CSV; stops duplicate imports
    external_id: Mapped[Optional[str]] = mapped_column(
        String(100), unique=True
    )

    title: Mapped[str] = mapped_column(String(500), index=True)
    company: Mapped[str] = mapped_column(String(500), default="")
    location: Mapped[str] = mapped_column(Text, default="")
    job_type: Mapped[Optional[str]] = mapped_column(String(30))
    skills: Mapped[str] = mapped_column(Text, default="")
    description: Mapped[str] = mapped_column(Text, default="")

    # Existing and imported listings remain visible to job seekers after the
    # lifecycle migration. Recruiter-created drafts opt out of public search.
    status: Mapped[str] = mapped_column(
        String(20), default="Published", server_default="Published", nullable=False
    )

    experience: Mapped[Optional[str]] = mapped_column(Text)
    education: Mapped[Optional[str]] = mapped_column(Text)
    pay: Mapped[Optional[str]] = mapped_column(Text)
    industry: Mapped[Optional[str]] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now()
    )
    __table_args__ = (
        CheckConstraint(
            "status IN ('Draft', 'Published', 'Closed')", name="ck_jobs_status"
        ),
        Index("ix_jobs_status", "status"),
    )
