"""Registered, immutable database migrations."""

from core.database.migrations.v001_legacy_baseline import MIGRATION


class MigrationRegistryError(RuntimeError):
    """The registered migration sequence is invalid or ambiguous."""


def validate_migrations(migrations):
    """Validate and return an ascending, contiguous migration sequence."""
    entries = tuple(migrations)
    if not entries:
        raise MigrationRegistryError("At least one baseline migration must be registered")
    versions = []
    identifiers = []
    for entry in entries:
        version = getattr(entry, "version", None)
        identifier = getattr(entry, "migration_id", None)
        if isinstance(version, bool) or not isinstance(version, int) or version <= 0:
            raise MigrationRegistryError(
                f"Migration versions must be positive integers: {version!r}"
            )
        if not isinstance(identifier, str) or not identifier.strip():
            raise MigrationRegistryError(
                f"Migration {version} must have a non-empty string identifier"
            )
        if version in versions:
            raise MigrationRegistryError(f"Duplicate registered migration version: {version}")
        if identifier in identifiers:
            raise MigrationRegistryError(
                f"Duplicate registered migration identifier: {identifier!r}"
            )
        checksum = getattr(entry, "checksum", None)
        calculator = getattr(entry, "calculated_checksum", None)
        definition_validator = getattr(entry, "validate_definition", None)
        try:
            if not callable(definition_validator):
                raise MigrationRegistryError(
                    f"Migration {identifier!r} lacks canonical-definition validation"
                )
            definition_validator()
            calculated_checksum = calculator() if callable(calculator) else None
        except MigrationRegistryError:
            raise
        except Exception as exc:
            raise MigrationRegistryError(
                f"Migration {identifier!r} failed canonical-definition/checksum "
                f"validation: {exc}"
            ) from exc
        if (
            not isinstance(checksum, str)
            or len(checksum) != 64
            or checksum != calculated_checksum
            or not callable(getattr(entry, "validate_schema", None))
        ):
            raise MigrationRegistryError(
                f"Migration {identifier!r} has an invalid checksum or schema validator"
            )
        statements = getattr(entry, "schema_statements", None)
        if not isinstance(statements, tuple) or not all(
            isinstance(statement, str) and statement.strip()
            for statement in statements
        ):
            raise MigrationRegistryError(
                f"Migration {identifier!r} must define a tuple of SQL statements"
            )
        versions.append(version)
        identifiers.append(identifier)

    ordered = tuple(sorted(entries, key=lambda entry: entry.version))
    expected = list(range(1, len(ordered) + 1))
    actual = [entry.version for entry in ordered]
    if actual != expected:
        raise MigrationRegistryError(
            f"Registered migration versions must be contiguous from 1; got {actual}"
        )
    return ordered


MIGRATIONS = validate_migrations((MIGRATION,))

__all__ = ["MIGRATIONS", "MigrationRegistryError", "validate_migrations"]
