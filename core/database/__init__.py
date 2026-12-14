"""Standalone database foundation for AIClippingAgent.

Importing this package has no database side effects. Database creation,
legacy adoption, and migration verification are explicit operations.
"""

from core.database.connection import DatabaseConnections, DatabaseError
from core.database.bootstrap import (
    MigrationError,
    adopt_existing_legacy_database,
    create_new_database,
    run_registered_migrations,
    verify_existing_migration_ledger,
)

__all__ = [
    "DatabaseConnections",
    "DatabaseError",
    "MigrationError",
    "adopt_existing_legacy_database",
    "create_new_database",
    "run_registered_migrations",
    "verify_existing_migration_ledger",
]
