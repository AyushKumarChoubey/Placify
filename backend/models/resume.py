from typing import Optional

from sqlalchemy import Boolean, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base


class Resume(Base):
    __tablename__ = "resumes"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id"), index=True
    )
    external_id: Mapped[Optional[str]] = mapped_column(String(100))
    category: Mapped[str] = mapped_column(String(100), default="", index=True)
    text: Mapped[str] = mapped_column(Text, default="")

    # "dataset" (Resume.csv sample data) or "uploaded" (real user)
    source: Mapped[str] = mapped_column(String(20), default="dataset")

    # Recruiters only ever see rows where this is True
    consent_to_search: Mapped[bool] = mapped_column(Boolean, default=False)