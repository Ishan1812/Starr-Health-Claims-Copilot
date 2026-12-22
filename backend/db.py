import threading

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import get_settings


class Base(DeclarativeBase):
    pass


def normalized_database_url(url: str) -> str:
    for prefix, target in (
        ("mysql://", "mysql+pymysql://"),
        ("postgresql://", "postgresql+psycopg://"),
        ("postgres://", "postgresql+psycopg://"),
    ):
        if url.startswith(prefix):
            url = target + url.removeprefix(prefix)
    if url.startswith("postgresql+psycopg://") and "?" in url:
        # Hosted databases add their own markers (such as supa=...) that the driver refuses.
        base, query = url.split("?", 1)
        kept = [item for item in query.split("&") if item.split("=")[0] in {"sslmode", "channel_binding", "options", "application_name"}]
        url = base + ("?" + "&".join(kept) if kept else "")
    return url


settings = get_settings()
_url = normalized_database_url(settings.database_url)
if _url.startswith("sqlite"):
    engine = create_engine(_url, connect_args={"check_same_thread": False, "timeout": 30})
else:
    # Transaction poolers used with serverless databases do not support prepared statements.
    extra = {"connect_args": {"prepare_threshold": None}} if "psycopg" in _url else {}
    engine = create_engine(_url, pool_pre_ping=True, pool_recycle=280, pool_size=5, max_overflow=5, **extra)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
_schema_ready = False
_schema_lock = threading.Lock()


def create_schema() -> None:
    """Create missing tables and add columns introduced since the database was first created."""
    from . import models  # noqa: F401

    Base.metadata.create_all(engine)
    inspector = inspect(engine)
    with engine.begin() as connection:
        for table in Base.metadata.sorted_tables:
            present = {column["name"] for column in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in present:
                    continue
                default = " DEFAULT 0" if column.server_default is not None and column.name == "attempts" else ""
                kind = column.type.compile(dialect=engine.dialect)
                connection.execute(text(f"ALTER TABLE {table.name} ADD COLUMN {column.name} {kind}{default}"))


def ensure_schema() -> None:
    global _schema_ready
    if _schema_ready:
        return
    with _schema_lock:
        if not _schema_ready:
            create_schema()
            _schema_ready = True


def get_session():
    ensure_schema()
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
