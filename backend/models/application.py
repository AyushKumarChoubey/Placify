from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint, func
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
