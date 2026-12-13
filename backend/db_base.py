from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Base metadata without loading application settings."""

    pass
