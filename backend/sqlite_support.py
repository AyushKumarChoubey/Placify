from sqlalchemy import event


def enable_sqlite_foreign_keys(engine) -> None:
    """Enable SQLite FK enforcement on every pooled DB-API connection."""
    if engine.dialect.name != "sqlite":
        return

    @event.listens_for(engine, "connect")
    def _set_foreign_keys(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
