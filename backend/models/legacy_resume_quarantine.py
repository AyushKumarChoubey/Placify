from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from backend.db_base import Base


class LegacyResumeQuarantine(Base):
    """Unclassified legacy resume data; never queried by candidate routes."""

    __tablename__ = "legacy_resume_quarantine"
    __table_args__ = (
        Index("ix_legacy_resume_quarantine_user", "legacy_user_id"),
    )

    legacy_resume_id: Mapped[int] = mapped_column(primary_key=True)
    legacy_user_id: Mapped[Optional[int]] = mapped_column(Integer)
    legacy_source: Mapped[Optional[str]] = mapped_column(String(20))
    external_id: Mapped[Optional[str]] = mapped_column(String(100))
    category: Mapped[Optional[str]] = mapped_column(String(100))
    text: Mapped[Optional[str]] = mapped_column(Text)
    legacy_consent_value: Mapped[Optional[bool]] = mapped_column(Boolean)
    quarantine_reason: Mapped[str] = mapped_column(String(100), nullable=False)
    quarantined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
