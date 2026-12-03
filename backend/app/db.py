from __future__ import annotations

import logging
import re
from collections.abc import Generator

from sqlalchemy import Integer, Select, column, create_engine, event, inspect, select, table, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings

logger = logging.getLogger(__name__)

FTS5_ENABLED = False
_FTS_TOKEN_RE = re.compile(r"[\w\u3040-\u30ff\u4e00-\u9fff]+", re.UNICODE)


class Base(DeclarativeBase):
    pass


def _make_engine():
    settings = get_settings()
    url = settings.resolved_database_url
    connect_args = {}
    if url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
        if "///" in url:
            from pathlib import Path

            raw = url.split("///", 1)[1]
            Path(raw).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(url, connect_args=connect_args, future=True)

    if url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_conn, _connection_record):  # type: ignore[no-untyped-def]
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=30000")
            cursor.close()

    return engine


engine = _make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def reserve_sqlite_writer(db: Session) -> None:
    """Take the SQLite writer lock before reading rows that will be changed."""
    if db.get_bind().dialect.name == "sqlite":
        connection = db.connection()
        if not connection.connection.driver_connection.in_transaction:
            connection.exec_driver_sql("BEGIN IMMEDIATE")


def _ensure_column(table: str, column: str, ddl_type: str, default_sql: str | None = None) -> None:
    insp = inspect(engine)
    if table not in insp.get_table_names():
        return
    cols = {c["name"] for c in insp.get_columns(table)}
    if column in cols:
        return
    clause = f"ALTER TABLE {table} ADD COLUMN {column} {ddl_type}"
    if default_sql is not None:
        clause += f" DEFAULT {default_sql}"
    logger.info("Migrating schema: %s", clause)
    with engine.begin() as conn:
        conn.execute(text(clause))


def _ensure_indexes(bind_engine) -> None:
    statements = [
        "CREATE INDEX IF NOT EXISTS ix_media_lib_created ON media_items (library_id, created_at, id)",
        "CREATE INDEX IF NOT EXISTS ix_media_release_date ON media_items (release_date)",
        "CREATE INDEX IF NOT EXISTS ix_media_scraped_at ON media_items (scraped_at)",
        "CREATE INDEX IF NOT EXISTS ix_media_subtitle_flag ON media_items (subtitle_flag)",
        "CREATE INDEX IF NOT EXISTS ix_media_studio ON media_items (studio)",
        "CREATE INDEX IF NOT EXISTS ix_media_file_identity ON media_items (library_id, file_identity)",
        "CREATE INDEX IF NOT EXISTS ix_progress_updated ON playback_progress (updated_at)",
        "CREATE INDEX IF NOT EXISTS ix_media_actor_actor_id ON media_actors (actor_id)",
    ]
    if bind_engine.dialect.name == "sqlite":
        statements.append(
            "CREATE INDEX IF NOT EXISTS ix_media_number_norm ON media_items (upper(trim(number)))"
        )
    with bind_engine.begin() as conn:
        for stmt in statements:
            conn.execute(text(stmt))


FTS_BUILT_KEY = "media_fts_built_v1"


def ensure_fts5(bind_engine=None, session_factory=None) -> bool:
    """Create external-content SQLite FTS5 index + sync triggers when available."""
    global FTS5_ENABLED
    bind_engine = bind_engine or engine
    session_factory = session_factory or SessionLocal
    if bind_engine.dialect.name != "sqlite":
        FTS5_ENABLED = False
        return False
    try:
        with bind_engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS media_fts USING fts5(
                        number,
                        title,
                        filename,
                        studio,
                        tags_json,
                        content='media_items',
                        content_rowid='id',
                        tokenize='unicode61'
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE TRIGGER IF NOT EXISTS media_items_fts_ai AFTER INSERT ON media_items BEGIN
                        INSERT INTO media_fts(rowid, number, title, filename, studio, tags_json)
                        VALUES (new.id, new.number, new.title, new.filename, new.studio, new.tags_json);
                    END
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE TRIGGER IF NOT EXISTS media_items_fts_ad AFTER DELETE ON media_items BEGIN
                        INSERT INTO media_fts(media_fts, rowid, number, title, filename, studio, tags_json)
                        VALUES ('delete', old.id, old.number, old.title, old.filename, old.studio, old.tags_json);
                    END
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE TRIGGER IF NOT EXISTS media_items_fts_au
                    AFTER UPDATE OF number, title, filename, studio, tags_json ON media_items BEGIN
                        INSERT INTO media_fts(media_fts, rowid, number, title, filename, studio, tags_json)
                        VALUES ('delete', old.id, old.number, old.title, old.filename, old.studio, old.tags_json);
                        INSERT INTO media_fts(rowid, number, title, filename, studio, tags_json)
                        VALUES (new.id, new.number, new.title, new.filename, new.studio, new.tags_json);
                    END
                    """
                )
            )
        from app.models import AppSetting

        with session_factory() as db:
            flag = db.get(AppSetting, FTS_BUILT_KEY)
            if not flag or flag.value != "1":
                db.execute(text("INSERT INTO media_fts(media_fts) VALUES('rebuild')"))
                db.merge(AppSetting(key=FTS_BUILT_KEY, value="1"))
                db.commit()
        FTS5_ENABLED = True
        return True
    except Exception:  # noqa: BLE001
        logger.warning("SQLite FTS5 unavailable; falling back to ILIKE search", exc_info=True)
        FTS5_ENABLED = False
        return False


def build_fts_match_query(raw: str) -> str | None:
    """Build a safe prefix-AND FTS5 query string from user search input."""
    tokens = _FTS_TOKEN_RE.findall((raw or "").strip())
    if not tokens:
        return None
    parts = [f'"{tok.replace(chr(34), "")}"*' for tok in tokens[:12] if tok]
    return " AND ".join(parts) if parts else None


def fts_media_id_query(db: Session, raw_query: str) -> Select[tuple[int]] | None:
    """Keep FTS matches in SQLite and preserve the substring fallback for zero hits."""
    if not FTS5_ENABLED or db.get_bind().dialect.name != "sqlite":
        return None
    match_expr = build_fts_match_query(raw_query)
    if not match_expr:
        return None
    media_fts = table("media_fts", column("rowid", Integer))
    matches = select(media_fts.c.rowid).where(
        text("media_fts MATCH :fts_query").bindparams(fts_query=match_expr)
    )
    try:
        if db.execute(matches.limit(1)).first() is not None:
            return matches
    except Exception:  # noqa: BLE001
        return None
    return None


def init_db() -> None:
    from app import models  # noqa: F401

    existing = inspect(engine)
    old_scan_policy = "libraries" in existing.get_table_names() and "scan_mode" not in {
        c["name"] for c in existing.get_columns("libraries")
    }
    Base.metadata.create_all(bind=engine)
    # Lightweight migrations for existing SQLite DBs
    _ensure_column("libraries", "auto_scan_enabled", "BOOLEAN", "0")
    _ensure_column("libraries", "sort_order", "INTEGER", "0")
    _ensure_column("libraries", "scan_interval_hours", "INTEGER", None)
    _ensure_column("libraries", "scan_interval_seconds", "INTEGER", None)
    _ensure_column("media_items", "title_original", "TEXT", None)
    _ensure_column("media_items", "plot_original", "TEXT", None)
    for column, ddl, default in (
        ("ts_policy", "VARCHAR(16)", "'auto'"),
        ("full_scan_interval_seconds", "INTEGER", "86400"),
        ("next_full_scan_at", "DATETIME", None),
        ("file_settle_seconds", "INTEGER", None),
        ("parent_fallback_depth", "INTEGER", None),
        ("ignore_dirs", "TEXT", None),
    ):
        _ensure_column("libraries", column, ddl, default)
    for column, ddl, default in (
        ("number_locked", "BOOLEAN", "0"),
        ("number_source", "VARCHAR(24)", None),
        ("recognition_notes", "TEXT", None),
        ("recognition_version", "VARCHAR(64)", None),
        ("file_mtime_ns", "VARCHAR(32)", None),
        ("file_identity", "VARCHAR(64)", None),
    ):
        _ensure_column("media_items", column, ddl, default)
    _ensure_column("background_jobs", "waiting", "INTEGER", "0")
    _ensure_column("background_jobs", "scan_manifest_json", "TEXT", "'{}'")
    _ensure_column("background_jobs", "prune_confirmation_count", "INTEGER NOT NULL", "0")
    _ensure_column("playback_progress", "hidden_from_continue_watching", "BOOLEAN NOT NULL", "0")
    if old_scan_policy:
        # Legacy auto_scan_enabled was unused: preserve the previously monitored libraries.
        with engine.begin() as conn:
            conn.execute(text("UPDATE libraries SET auto_scan_enabled=enabled"))
    # Add the migration marker last so an interrupted upgrade can run again.
    _ensure_column("libraries", "scan_mode", "VARCHAR(16)", "'native'")
    # Retain old columns for non-destructive upgrades, but retire every polling schedule.
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE libraries SET scan_mode='native', scan_interval_seconds=NULL, "
                "scan_interval_hours=NULL, next_full_scan_at=NULL "
                "WHERE scan_mode IS NULL OR scan_mode<>'native' OR scan_interval_seconds IS NOT NULL "
                "OR scan_interval_hours IS NOT NULL OR next_full_scan_at IS NOT NULL"
            )
        )

    _ensure_indexes(engine)
    ensure_fts5(engine, SessionLocal)
    _run_actor_dedupe_once()


ACTOR_DEDUPE_KEY = "actors_deduped_v1"


def _run_actor_dedupe_once() -> None:
    """One-shot merge of duplicate actors + orphan cleanup for existing DBs."""
    from app.models import AppSetting
    from app.services.actors import dedupe_actors, delete_orphan_actors

    db = SessionLocal()
    try:
        flag = db.get(AppSetting, ACTOR_DEDUPE_KEY)
        if flag and flag.value == "1":
            return
        merged = dedupe_actors(db)
        orphans = delete_orphan_actors(db)
        db.merge(AppSetting(key=ACTOR_DEDUPE_KEY, value="1"))
        db.commit()
        logger.info("Actor cleanup: merged=%s orphans_deleted=%s", merged, orphans)
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("Actor dedupe failed")
    finally:
        db.close()
