import os

from alembic import context
from sqlalchemy import create_engine, pool

import backend.models  # noqa: F401
from backend.db_base import Base
from backend.sqlite_support import enable_sqlite_foreign_keys


config = context.config
target_metadata = Base.metadata


def _database_url() -> str:
    # No .env lookup or configured-database fallback: migrations require an
    # explicit URL from alembic.ini, the process environment, or test config.
    url = config.get_main_option("sqlalchemy.url") or os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError(
            "Set sqlalchemy.url in alembic.ini or DATABASE_URL before migrating."
        )
    return url


def run_migrations_offline() -> None:
    raise RuntimeError(
        "Offline migration generation is unsupported because revisions classify legacy rows."
    )


def run_migrations_online() -> None:
    connectable = create_engine(_database_url(), poolclass=pool.NullPool)
    enable_sqlite_foreign_keys(connectable)

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()

    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
