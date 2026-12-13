from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Index, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from backend.db_base import Base


class DemoResume(Base):
    """Imported example resume, stored separately from candidate records."""

    __tablename__ = "demo_resumes"
    __table_args__ = (Index("ix_demo_resumes_category", "category"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_name: Mapped[str] = mapped_column(
        String(100), default="resume_sample", nullable=False
    )
    external_id: Mapped[Optional[str]] = mapped_column(String(100))
    category: Mapped[str] = mapped_column(String(100), default="", nullable=False)
    text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
