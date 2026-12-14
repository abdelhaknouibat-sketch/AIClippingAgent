"""Explicit database preparation and application pipeline construction."""

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from core.database import (
    DatabaseConnections,
    adopt_existing_legacy_database,
    create_new_database,
    run_registered_migrations,
    verify_existing_migration_ledger,
)
from core.orchestration.campaign_pipeline import CampaignPipelineRunner


class StartupMode(str, Enum):
    """Explicit database lifecycle choice required at application startup."""

    NEW_DATABASE = "new"
    LEGACY_DATABASE = "legacy"
    EXISTING_VERSIONED_DATABASE = "existing"


@dataclass(frozen=True)
class BootstrappedApplication:
    """Application components created after database preparation succeeds."""

    database_path: Path
    database: DatabaseConnections
    pipeline: CampaignPipelineRunner


def bootstrap_application(database_path, *, startup_mode):
    """Prepare the explicitly selected database, then construct the pipeline.

    This function does not create parent directories, select a default database
    path, or run campaign workflows. ``startup_mode`` must be ``new``,
    ``legacy``, or ``existing``; choosing a mode is an explicit caller decision.
    """
    if database_path is None or not str(database_path).strip():
        raise ValueError("An explicit database path is required")

    try:
        mode = StartupMode(startup_mode)
    except (TypeError, ValueError) as exc:
        valid_modes = ", ".join(item.value for item in StartupMode)
        raise ValueError(
            f"startup_mode must be one of: {valid_modes}"
        ) from exc

    canonical_path = Path(database_path).expanduser().resolve(strict=False)

    if mode is StartupMode.NEW_DATABASE:
        # The foundation refuses an existing target and does not create parents.
        create_new_database(canonical_path)
        run_registered_migrations(canonical_path)
    elif mode is StartupMode.LEGACY_DATABASE:
        # Legacy adoption is reached only through this explicit mode.
        adopt_existing_legacy_database(canonical_path)
        run_registered_migrations(canonical_path)
    else:
        # Verify first for a clear error, then let the runner recheck the ledger
        # before applying each migration. The runner never performs adoption.
        verify_existing_migration_ledger(canonical_path)
        run_registered_migrations(canonical_path)

    # Construct the single runtime factory after explicit preparation, then
    # pass this exact instance through the application composition path.
    database = DatabaseConnections(canonical_path)
    canonical_path = database.path
    pipeline = CampaignPipelineRunner(database_connections=database)
    return BootstrappedApplication(
        database_path=canonical_path,
        database=database,
        pipeline=pipeline,
    )


__all__ = [
    "BootstrappedApplication",
    "StartupMode",
    "bootstrap_application",
]
