"""Explicit creation, legacy adoption, and ordered migration operations."""

from datetime import datetime, timezone
import os
from pathlib import Path
import re
import sqlite3

from core.database.connection import (
    DatabaseConnections,
    DatabaseError,
    TransactionOutcome,
)
from core.database.migrations import (
    MIGRATIONS,
    MigrationRegistryError,
    validate_migrations,
)
from core.database.migrations.v001_legacy_baseline import (
    MIGRATION,
    SchemaCompatibilityError,
    _sql_tokens,
    _validate_ledger_columns,
    validate_legacy_schema,
    validate_queue_control_singleton,
)


class MigrationError(RuntimeError):
    """Raised when a database is not safe to create, adopt, or migrate."""


_UTC_TIMESTAMP_PATTERN = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$"
)


def _utc_timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )


def _validate_timestamp(value, migration_id):
    if not isinstance(value, str) or not _UTC_TIMESTAMP_PATTERN.fullmatch(value):
        raise MigrationError(
            f"Migration {migration_id} has an invalid UTC applied_at timestamp"
        )
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as exc:
        raise MigrationError(
            f"Migration {migration_id} has an invalid UTC applied_at timestamp"
        ) from exc
    if parsed.utcoffset() != timezone.utc.utcoffset(parsed):
        raise MigrationError(
            f"Migration {migration_id} applied_at timestamp is not UTC"
        )


def _validated_migrations():
    try:
        migrations = validate_migrations(MIGRATIONS)
    except MigrationRegistryError as exc:
        raise MigrationError(f"Invalid migration registry: {exc}") from exc
    for migration in migrations:
        checksum = getattr(migration, "checksum", None)
        calculator = getattr(migration, "calculated_checksum", None)
        if not callable(calculator) or checksum != calculator():
            raise MigrationError(
                f"Migration {getattr(migration, 'migration_id', '<unknown>')} "
                "checksum does not match its canonical specification"
            )
    return migrations


def _migration_by_version(migrations):
    # The registry validator rejects duplicates before this mapping is built.
    return {migration.version: migration for migration in migrations}


def _record_migration(connection, migration):
    connection.execute(
        "INSERT INTO schema_migrations "
        "(version, migration_id, applied_at, checksum) VALUES (?, ?, ?, ?)",
        (
            migration.version,
            migration.migration_id,
            _utc_timestamp(),
            migration.checksum,
        ),
    )


def _ledger_exists(connection):
    return connection.execute(
        "SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = ?",
        ("schema_migrations",),
    ).fetchone() is not None


def _validate_ledger_rows(connection, migrations):
    try:
        if not _ledger_exists(connection):
            raise MigrationError("Database has no migration ledger")
        ledger_sql = connection.execute(
            "SELECT sql FROM sqlite_schema WHERE type = 'table' "
            "AND name = 'schema_migrations'"
        ).fetchone()
        if ledger_sql is None:
            raise MigrationError("Migration ledger definition is missing")
        if _sql_tokens(ledger_sql["sql"]) != _sql_tokens(MIGRATION.ledger_statement):
            raise MigrationError("Migration ledger table definition is invalid")
        _validate_ledger_columns(connection)
        rows = connection.execute(
            "SELECT version, migration_id, applied_at, checksum "
            "FROM schema_migrations ORDER BY version"
        ).fetchall()
    except (sqlite3.Error, SchemaCompatibilityError) as exc:
        raise MigrationError(f"Migration ledger inspection failed: {exc}") from exc

    if not rows:
        raise MigrationError("Migration ledger is empty or incomplete")

    migrations_by_version = _migration_by_version(migrations)
    seen_ids = set()
    versions = []
    for row in rows:
        version = row["version"]
        migration_id = row["migration_id"]
        if isinstance(version, bool) or not isinstance(version, int) or version <= 0:
            raise MigrationError(f"Invalid migration version in ledger: {version!r}")
        if migration_id in seen_ids:
            raise MigrationError(f"Duplicate migration identifier in ledger: {migration_id!r}")
        seen_ids.add(migration_id)

        migration = migrations_by_version.get(version)
        if migration is None:
            if version > migrations[-1].version:
                raise MigrationError(
                    f"Database schema version {version} is newer than this application"
                )
            raise MigrationError(f"Unsupported migration version in ledger: {version}")
        if migration_id != migration.migration_id:
            raise MigrationError(
                f"Migration identifier mismatch at version {version}: {migration_id!r}"
            )
        if row["checksum"] != migration.checksum:
            raise MigrationError(
                f"Checksum mismatch for migration {migration.migration_id}; "
                "no historical checksum is automatically accepted or overwritten"
            )
        _validate_timestamp(row["applied_at"], migration.migration_id)
        versions.append(version)

    expected_versions = list(range(1, len(versions) + 1))
    if versions != expected_versions:
        raise MigrationError(
            f"Migration history has missing or out-of-order versions: {versions}"
        )

    latest = migrations_by_version[versions[-1]]
    try:
        latest.validate_schema(connection)
    except (sqlite3.Error, SchemaCompatibilityError) as exc:
        raise MigrationError(
            f"Post-migration schema validation failed for {latest.migration_id}: {exc}"
        ) from exc
    return tuple(dict(row) for row in rows)


def verify_existing_migration_ledger(database_path):
    """Read-only verification of ledger history and the currently applied schema."""
    migrations = _validated_migrations()
    connections = DatabaseConnections(database_path)
    try:
        with connections.read_transaction() as connection:
            rows = _validate_ledger_rows(connection, migrations)
            return {
                "database_path": str(connections.path),
                "version": rows[-1]["version"],
                "migration_id": rows[-1]["migration_id"],
                "applied_at": rows[-1]["applied_at"],
                "checksum": rows[-1]["checksum"],
            }
    except (DatabaseError, sqlite3.Error) as exc:
        raise MigrationError(f"Migration ledger verification failed: {exc}") from exc


def create_new_database(database_path):
    """Exclusively create a new database and apply the V1 baseline atomically."""
    _validated_migrations()
    path = Path(database_path).expanduser().resolve(strict=False)
    if path.exists():
        raise MigrationError(
            f"Refusing to create database because the target already exists: {path}"
        )
    if not path.parent.is_dir():
        raise MigrationError(f"Database parent directory does not exist: {path.parent}")

    try:
        file_descriptor = os.open(
            str(path), os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600
        )
    except OSError as exc:
        raise MigrationError(f"Could not exclusively create database file: {exc}") from exc

    try:
        created_stat = os.fstat(file_descriptor)
    except OSError as stat_error:
        try:
            os.close(file_descriptor)
        except OSError as close_error:
            raise MigrationError(
                "Could not inspect or close the exclusively created file descriptor; "
                f"the file was preserved for manual inspection ({close_error})"
            ) from stat_error
        raise MigrationError(
            "Could not verify the exclusively created file identity; the file was "
            "preserved for manual inspection"
        ) from stat_error

    created_identity = (created_stat.st_dev, created_stat.st_ino)
    try:
        os.close(file_descriptor)
    except OSError as close_error:
        try:
            os.close(file_descriptor)
        except OSError:
            pass
        raise MigrationError(
            "Could not close the exclusively created file descriptor; the database "
            f"file was preserved for manual inspection ({close_error})"
        ) from close_error

    factory = DatabaseConnections(path)
    outcome = TransactionOutcome()
    try:
        with factory.write_transaction(outcome=outcome) as connection:
            current_stat = path.stat()
            if (current_stat.st_dev, current_stat.st_ino) != created_identity:
                raise MigrationError(
                    "The exclusively created database path changed before initialization"
                )
            objects = connection.execute(
                "SELECT type, name FROM sqlite_schema "
                "WHERE lower(substr(name, 1, 7)) <> 'sqlite_'"
            ).fetchall()
            if objects:
                raise MigrationError(
                    "New database file was not empty when initialization began"
                )
            for statement in MIGRATION.schema_statements:
                connection.execute(statement)
            connection.execute(MIGRATION.ledger_statement)
            connection.execute(MIGRATION.creation_seed_statement)
            _record_migration(connection, MIGRATION)
            MIGRATION.validate_schema(connection)
            current_stat = path.stat()
            if (current_stat.st_dev, current_stat.st_ino) != created_identity:
                raise MigrationError(
                    "The database path changed before commit; transaction will be rolled back"
                )
        current_stat = path.stat()
        if (current_stat.st_dev, current_stat.st_ino) != created_identity:
            raise MigrationError(
                "Database committed but its target path was substituted; manual "
                "inspection is required"
            )
        return {
            "database_path": str(factory.path),
            "version": MIGRATION.version,
            "migration_id": MIGRATION.migration_id,
            "checksum": MIGRATION.checksum,
        }
    except BaseException as exc:
        if outcome.status == "committed":
            detail = (
                "transaction committed; database file was preserved. Verify its "
                "identity and schema manually before reuse"
            )
        elif outcome.status == "ambiguous":
            detail = (
                "transaction outcome is ambiguous; database file was preserved and "
                "manual inspection is required"
            )
        elif outcome.cleanup_failed or getattr(exc, "cleanup_failed", False):
            detail = (
                "connection cleanup failed; database file was preserved for manual "
                "inspection"
            )
        elif outcome.status == "rolled_back":
            detail = (
                "transaction rollback completed; newly created file was preserved "
                "for explicit operator cleanup"
            )
        else:
            detail = (
                "initialization did not commit; newly created file was preserved "
                "for explicit operator inspection"
            )
        raise MigrationError(
            f"New database creation failed: {exc}; {detail}"
        ) from exc


def adopt_existing_legacy_database(database_path):
    """Recognize and baseline an existing V1 database without changing its rows."""
    migrations = _validated_migrations()
    path = Path(database_path).expanduser().resolve(strict=False)
    if not path.is_file():
        raise MigrationError(
            f"Existing database path is missing or is not a file: {path}"
        )
    try:
        if path.stat().st_size == 0:
            raise MigrationError("Refusing to adopt an existing zero-byte file")
    except OSError as exc:
        raise MigrationError(f"Could not inspect database file metadata: {exc}") from exc

    factory = DatabaseConnections(path)
    try:
        with factory.write_transaction() as connection:
            if _ledger_exists(connection):
                rows = _validate_ledger_rows(connection, migrations)
                return {
                    "database_path": str(factory.path),
                    "version": rows[-1]["version"],
                    "migration_id": rows[-1]["migration_id"],
                    "already_adopted": True,
                }

            validate_legacy_schema(connection)
            validate_queue_control_singleton(connection)
            connection.execute(MIGRATION.ledger_statement)
            _record_migration(connection, MIGRATION)
            _validate_ledger_rows(connection, migrations)
            return {
                "database_path": str(factory.path),
                "version": MIGRATION.version,
                "migration_id": MIGRATION.migration_id,
                "already_adopted": False,
            }
    except Exception as exc:
        raise MigrationError(f"Legacy database adoption failed: {exc}") from exc


def run_registered_migrations(database_path):
    """Apply registered migrations after validating an existing ledger.

    New database creation remains an explicit create_new_database() operation.
    Legacy adoption remains an explicit adopt_existing_legacy_database()
    operation; this runner never adopts an unversioned database.
    Each future Migration must provide ordered schema_statements and a
    validate_schema(connection) callback for the complete resulting schema.
    """
    migrations = _validated_migrations()
    path = Path(database_path).expanduser().resolve(strict=False)
    if not path.is_file():
        raise MigrationError(
            f"Cannot run migrations because the database path is missing: {path}"
        )
    factory = DatabaseConnections(path)

    try:
        with factory.read_transaction() as connection:
            if not _ledger_exists(connection):
                raise MigrationError(
                    "Cannot run registered migrations without an existing valid "
                    "migration ledger; explicitly adopt a recognized legacy "
                    "database or create a new database first"
                )
            rows = _validate_ledger_rows(connection, migrations)
            latest_version = rows[-1]["version"]
    except (DatabaseError, sqlite3.Error) as exc:
        raise MigrationError(f"Could not inspect migration history: {exc}") from exc

    for migration in migrations:
        if migration.version <= latest_version:
            continue
        if migration.version != latest_version + 1:
            raise MigrationError(
                f"Pending migration sequence is incomplete after version {latest_version}; "
                f"next registered version is {migration.version}"
            )
        if migration.checksum != migration.calculated_checksum():
            raise MigrationError(
                f"Checksum mismatch in registered migration {migration.migration_id}"
            )

        outcome = TransactionOutcome()
        try:
            with factory.write_transaction(outcome=outcome) as connection:
                # Recheck the complete ledger under the write reservation. The
                # initial read may be stale, and absence here must fail closed.
                rows = _validate_ledger_rows(connection, migrations)
                current_version = rows[-1]["version"]
                if migration.version <= current_version:
                    latest_version = current_version
                    continue
                if migration.version != current_version + 1:
                    raise MigrationError(
                        f"Migration {migration.version} is not the next required version "
                        f"after {current_version}"
                    )
                for statement in migration.schema_statements:
                    connection.execute(statement)
                migration.validate_schema(connection)
                _record_migration(connection, migration)
                rows_after = _validate_ledger_rows(connection, migrations)
                if rows_after[-1]["version"] != migration.version:
                    raise MigrationError(
                        f"Migration {migration.migration_id} did not become the latest entry"
                    )
                latest_version = migration.version
        except Exception as exc:
            outcome_detail = (
                "manual database inspection is required"
                if outcome.status == "ambiguous" or outcome.cleanup_failed
                else f"transaction outcome: {outcome.status}"
            )
            raise MigrationError(
                f"Migration {migration.migration_id} failed: {exc}; {outcome_detail}"
            ) from exc

    return verify_existing_migration_ledger(path)
