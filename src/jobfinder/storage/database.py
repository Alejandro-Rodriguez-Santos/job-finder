"""Explicit initialization and compatibility checks, never schema migration."""

import os
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from sqlalchemy import URL, create_engine, event
from sqlalchemy.orm import Session

from jobfinder.storage.models import IMMUTABLE_TABLES, Base, SchemaInfo

SCHEMA_VERSION = 1
BUSY_TIMEOUT_MS = 5000


class StorageError(RuntimeError):
    pass


class IncompatibleSchema(StorageError):
    pass


class Conflict(StorageError):
    pass


def default_path():
    root = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    return (
        Path(os.environ.get("JOBFINDER_DATABASE", root / "jobfinder/jobfinder.sqlite3"))
        .expanduser()
        .absolute()
    )


def _private_parent(path):
    missing = []
    parent = path.parent
    while not parent.exists():
        missing.append(parent)
        parent = parent.parent
    for directory in reversed(missing):
        directory.mkdir(mode=0o700, exist_ok=True)


def _schema(connection):
    return sorted(
        connection.execute(
            "SELECT type, name, tbl_name, sql FROM sqlite_master "
            "WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name"
        ).fetchall()
    )


def _triggers(connection):
    for table in IMMUTABLE_TABLES:
        for operation in ("UPDATE", "DELETE"):
            connection.exec_driver_sql(
                f"CREATE TRIGGER immutable_{table}_{operation.lower()} BEFORE {operation} ON {table} "
                "BEGIN SELECT RAISE(ABORT, 'Immutable history cannot be changed'); END"
            )
    # Cross-table invariants that cannot be represented by a simple foreign key.
    checks = {
        "embedding_model": (
            "embeddings",
            "NOT EXISTS (SELECT 1 FROM model_specs m WHERE m.id = NEW.model_spec_id AND m.purpose = 'embedding' AND m.dimension = NEW.dimension)",
        ),
        "manifest_embedding": (
            "index_build_fragments",
            "NEW.embedding_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM embeddings e JOIN content_fragments f ON f.id = e.fragment_id JOIN index_builds b ON b.id = NEW.build_id WHERE e.id = NEW.embedding_id AND e.fragment_id = NEW.fragment_id AND e.model_spec_id = b.model_spec_id AND e.status = 'ready' AND (f.profile_id IS NULL OR f.profile_id = b.profile_id))",
        ),
        "manifest_profile": (
            "index_build_fragments",
            "EXISTS (SELECT 1 FROM content_fragments f JOIN index_builds b ON b.id = NEW.build_id WHERE f.id = NEW.fragment_id AND f.profile_id IS NOT NULL AND f.profile_id != b.profile_id)",
        ),
        "notification_job": (
            "notification_events",
            "NEW.job_version_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM job_versions v JOIN job_source_records r ON r.id = v.job_source_record_id WHERE v.id = NEW.job_version_id AND r.job_id = NEW.job_id)",
        ),
        "notification_evaluation": (
            "notification_events",
            "NEW.evaluation_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM evaluations e JOIN correction_sets c ON c.id = e.correction_set_id JOIN job_extraction_revisions x ON x.id = c.extraction_id JOIN job_versions v ON v.id = x.job_version_id JOIN job_source_records r ON r.id = v.job_source_record_id WHERE e.id = NEW.evaluation_id AND r.job_id = NEW.job_id AND (NEW.job_version_id IS NULL OR NEW.job_version_id = v.id))",
        ),
        "callback_binding": (
            "callback_receipts",
            "NOT EXISTS (SELECT 1 FROM notification_deliveries d JOIN notification_events e ON e.id = d.event_id WHERE d.id = NEW.delivery_id AND d.channel_id = NEW.channel_id AND e.profile_id = NEW.profile_id AND e.job_id = NEW.job_id)",
        ),
        "draft_input": (
            "drafts",
            "NOT EXISTS (SELECT 1 FROM evaluations e WHERE e.id = NEW.evaluation_id AND e.correction_set_id = NEW.correction_set_id)",
        ),
        "draft_evidence": (
            "draft_evidence",
            "NOT EXISTS (SELECT 1 FROM drafts d JOIN profile_version_evidence p ON p.profile_version_id = d.profile_version_id WHERE d.id = NEW.draft_id AND p.evidence_version_id = NEW.evidence_version_id)",
        ),
    }
    for name, (table, condition) in checks.items():
        for operation in ("INSERT", "UPDATE"):
            connection.exec_driver_sql(
                f"CREATE TRIGGER validate_{name}_{operation.lower()} BEFORE {operation} ON {table} "
                f"WHEN {condition} BEGIN SELECT RAISE(ABORT, 'Inconsistent relational provenance'); END"
            )
    connection.exec_driver_sql(
        "CREATE TRIGGER immutable_ready_embedding BEFORE UPDATE ON embeddings "
        "WHEN OLD.status = 'ready' BEGIN SELECT RAISE(ABORT, 'Ready vectors are immutable'); END"
    )
    # A complete immutable snapshot cannot acquire extra children after publication.
    for child, parent, key, limit in (
        ("profile_version_evidence", "profile_versions", "profile_version_id", "evidence_count"),
        ("evidence_support", "evidence_versions", "evidence_version_id", "support_count"),
        ("corrections", "correction_sets", "correction_set_id", "correction_count"),
        ("criterion_results", "evaluations", "evaluation_id", "criterion_count"),
        ("evaluation_evidence", "evaluations", "evaluation_id", "evidence_count"),
    ):
        connection.exec_driver_sql(
            f"CREATE TRIGGER seal_{child} BEFORE INSERT ON {child} "
            f"WHEN (SELECT count(*) FROM {child} WHERE {key} = NEW.{key}) >= "
            f"(SELECT {limit} FROM {parent} WHERE id = NEW.{key}) "
            "BEGIN SELECT RAISE(ABORT, 'Immutable snapshot membership is complete'); END"
        )


def _expected_schema():
    engine = create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            Base.metadata.create_all(connection)
            _triggers(connection)
            return _schema(connection.connection.driver_connection)
    finally:
        engine.dispose()


def inspect_database(path: Path):
    """Open read-only before touching journaling or schema in an existing file."""
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
            if _schema(connection) != _expected_schema():
                raise IncompatibleSchema(
                    "Unexpected schema; preserve this file and review an upgrade"
                )
            if connection.execute("SELECT version FROM schema_info").fetchall() != [
                (SCHEMA_VERSION,)
            ]:
                raise IncompatibleSchema(
                    "Unsupported schema version; no automatic upgrade is available"
                )
            if connection.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise StorageError("Database integrity check failed")
            if connection.execute("PRAGMA foreign_key_check").fetchall():
                raise StorageError("Database has invalid relational references")
    except sqlite3.DatabaseError as error:
        raise IncompatibleSchema("Unreadable or incompatible SQLite file") from error


class Database:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path is not None else default_path()
        self.path = self.path.expanduser().absolute()
        self._initialized = False
        self.engine = create_engine(
            URL.create("sqlite+pysqlite", database=str(self.path)), echo=False, hide_parameters=True
        )

        @event.listens_for(self.engine, "connect")
        def configure(dbapi_connection, _):
            dbapi_connection.isolation_level = None
            dbapi_connection.execute("PRAGMA foreign_keys=ON")
            dbapi_connection.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
            dbapi_connection.execute("PRAGMA synchronous=FULL")

        @event.listens_for(self.engine, "begin")
        def begin(connection):
            # Serializes short read-modify-write use cases across app/worker processes.
            connection.exec_driver_sql(
                "BEGIN IMMEDIATE" if connection.info.get("write_transaction") else "BEGIN"
            )

    def initialize(self):
        _private_parent(self.path)
        created = False
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            if self.path.is_symlink():
                raise StorageError("Database symlinks are not supported")
            if self.path.stat().st_size:
                inspect_database(self.path)
            else:
                created = True  # Explicitly empty files may be initialized.
        else:
            os.close(fd)
            created = True
        if self.path.stat().st_mode & 0o077:
            raise StorageError("Database permissions must be private; review and set mode 0600")
        with self.engine.connect() as connection:
            if (
                connection.connection.driver_connection.execute(
                    "PRAGMA journal_mode=WAL"
                ).fetchone()[0]
                != "wal"
            ):
                raise StorageError("WAL requires a writable local filesystem")
            if created:
                connection.info["write_transaction"] = True
                with connection.begin():
                    # Check again under the writer lock in case another initializer won.
                    if not _schema(connection.connection.driver_connection):
                        Base.metadata.create_all(connection)
                        _triggers(connection)
                        connection.execute(
                            SchemaInfo.__table__.insert().values(version=SCHEMA_VERSION)
                        )
                connection.info.pop("write_transaction", None)
        inspect_database(self.path)
        self._initialized = True
        return self

    @contextmanager
    def transaction(self, *, write=True):
        """One short unit of work. Exceptions always roll back; no implicit busy retries."""
        if not self._initialized:
            raise StorageError(
                "Call initialize() to validate the database before storage operations"
            )
        with self.engine.connect() as connection:
            connection.info["write_transaction"] = write
            try:
                with (
                    connection.begin(),
                    Session(bind=connection, expire_on_commit=False) as session,
                ):
                    yield session
                    session.flush()
            finally:
                connection.info.pop("write_transaction", None)

    def close(self):
        self.engine.dispose()


def backup(source: str | Path, destination: str | Path):
    """SQLite online backup includes committed WAL data; destination must not exist."""
    source, destination = Path(source).absolute(), Path(destination).absolute()
    inspect_database(source)
    _private_parent(destination)
    fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    try:
        with (
            closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src,
            closing(sqlite3.connect(destination)) as dst,
        ):
            src.backup(dst)
        inspect_database(destination)
    except Exception:
        destination.unlink()  # Only the new file created by this invocation.
        raise


def restore(source: str | Path, destination: str | Path):
    """Restore into a new destination; switching a running deployment is an operator task."""
    backup(source, destination)
