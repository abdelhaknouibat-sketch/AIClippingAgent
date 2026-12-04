import json
import sqlite3

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from core.contracts.production_coordinates import (
    ProductionCoordinatesContract
)


class ProductionCoordinatesStore:

    def __init__(self, db_path=None):

        project_root = Path(__file__).resolve().parents[1]

        if db_path is None:
            db_path = (
                project_root
                / "data"
                / "database"
                / "agent_tasks.sqlite3"
            )

        self.db_path = Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        self._initialize_database()

    @staticmethod
    def _now():

        return datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        )

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:

        connection = sqlite3.connect(
            str(self.db_path),
            timeout=15
        )

        connection.row_factory = sqlite3.Row

        try:

            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA busy_timeout = 15000")
            connection.execute("BEGIN IMMEDIATE")

            yield connection

            connection.commit()

        except Exception:

            connection.rollback()
            raise

        finally:

            connection.close()

    def _initialize_database(self):

        with self._connection() as connection:

            connection.execute("""

                CREATE TABLE IF NOT EXISTS production_coordinates (

                    campaign_id TEXT PRIMARY KEY,

                    version INTEGER NOT NULL,

                    status TEXT NOT NULL,

                    coordinates_json TEXT NOT NULL,

                    created_at TEXT NOT NULL,

                    updated_at TEXT NOT NULL,

                    FOREIGN KEY (campaign_id)
                        REFERENCES campaign_queue_items(campaign_id)

                )

            """)

            connection.execute("""

                CREATE TABLE IF NOT EXISTS production_coordinates_history (

                    id INTEGER PRIMARY KEY AUTOINCREMENT,

                    campaign_id TEXT NOT NULL,

                    version INTEGER NOT NULL,

                    status TEXT NOT NULL,

                    coordinates_json TEXT NOT NULL,

                    created_at TEXT NOT NULL,

                    created_by TEXT NOT NULL,

                    UNIQUE (campaign_id, version),

                    FOREIGN KEY (campaign_id)
                        REFERENCES campaign_queue_items(campaign_id)

                )

            """)

    def save(
        self,
        campaign_id,
        coordinates,
        created_by="campaign_analyst"
    ):

        ProductionCoordinatesContract.assert_valid(
            coordinates
        )

        status = coordinates["analysis"]["status"]

        coordinates_json = json.dumps(
            coordinates,
            ensure_ascii=False
        )

        now = self._now()

        with self._connection() as connection:

            campaign = connection.execute("""

                SELECT status

                FROM campaign_queue_items

                WHERE campaign_id = ?

            """, (campaign_id,)).fetchone()

            if campaign is None:

                raise ValueError(
                    "Campaign does not exist in the queue."
                )

            if campaign["status"] != "active":

                raise RuntimeError(
                    "Coordinates can only be saved for "
                    "the active campaign."
                )

            existing = connection.execute("""

                SELECT version, created_at

                FROM production_coordinates

                WHERE campaign_id = ?

            """, (campaign_id,)).fetchone()

            if existing:

                version = existing["version"] + 1
                created_at = existing["created_at"]

            else:

                version = 1
                created_at = now

            connection.execute("""

                INSERT INTO production_coordinates_history (

                    campaign_id,
                    version,
                    status,
                    coordinates_json,
                    created_at,
                    created_by

                )

                VALUES (?, ?, ?, ?, ?, ?)

            """, (

                campaign_id,
                version,
                status,
                coordinates_json,
                now,
                created_by

            ))

            connection.execute("""

                INSERT INTO production_coordinates (

                    campaign_id,
                    version,
                    status,
                    coordinates_json,
                    created_at,
                    updated_at

                )

                VALUES (?, ?, ?, ?, ?, ?)

                ON CONFLICT(campaign_id)

                DO UPDATE SET

                    version = excluded.version,
                    status = excluded.status,
                    coordinates_json = excluded.coordinates_json,
                    updated_at = excluded.updated_at

            """, (

                campaign_id,
                version,
                status,
                coordinates_json,
                created_at,
                now

            ))

        print(
            f"[COORDINATES] Saved {campaign_id}, version {version}."
        )

        return version

    def get_current(self, campaign_id):

        with self._connection() as connection:

            row = connection.execute("""

                SELECT *

                FROM production_coordinates

                WHERE campaign_id = ?

            """, (campaign_id,)).fetchone()

        if row is None:
            return None

        return {
            "campaign_id": row["campaign_id"],
            "version": row["version"],
            "status": row["status"],
            "coordinates": json.loads(
                row["coordinates_json"]
            ),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"]
        }

    def get_history(self, campaign_id):

        with self._connection() as connection:

            rows = connection.execute("""

                SELECT *

                FROM production_coordinates_history

                WHERE campaign_id = ?

                ORDER BY version ASC

            """, (campaign_id,)).fetchall()

        return [

            {
                "version": row["version"],
                "status": row["status"],
                "coordinates": json.loads(
                    row["coordinates_json"]
                ),
                "created_at": row["created_at"],
                "created_by": row["created_by"]
            }

            for row in rows

        ]