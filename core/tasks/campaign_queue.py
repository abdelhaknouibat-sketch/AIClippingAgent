import json
import sqlite3
import uuid

from datetime import datetime, timezone
from pathlib import Path
from contextlib import contextmanager
from typing import Iterator


class CampaignQueue:

    def __init__(self, db_path=None):

        project_root = Path(__file__).resolve().parents[2]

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
    def _transaction(self) -> Iterator[sqlite3.Connection]:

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

        with self._transaction() as connection:

            connection.executescript("""

                CREATE TABLE IF NOT EXISTS campaign_queue_items (

                    queue_number INTEGER PRIMARY KEY AUTOINCREMENT,

                    campaign_id TEXT NOT NULL UNIQUE,

                    campaign_key TEXT NOT NULL UNIQUE,

                    platform TEXT NOT NULL,

                    title TEXT NOT NULL,

                    campaign_url TEXT,

                    payload_json TEXT NOT NULL,

                    status TEXT NOT NULL CHECK (
                        status IN (
                            'queued',
                            'active',
                            'paused',
                            'failed',
                            'completed',
                            'cancelled'
                        )
                    ),

                    resolution_note TEXT,

                    created_at TEXT NOT NULL,

                    started_at TEXT,

                    finished_at TEXT,

                    updated_at TEXT NOT NULL

                );

                CREATE TABLE IF NOT EXISTS campaign_queue_control (

                    singleton_id INTEGER PRIMARY KEY
                        CHECK (singleton_id = 1),

                    active_campaign_id TEXT,

                    locked_at TEXT,

                    FOREIGN KEY (active_campaign_id)
                        REFERENCES campaign_queue_items(campaign_id)

                );

                INSERT OR IGNORE INTO campaign_queue_control (

                    singleton_id,
                    active_campaign_id,
                    locked_at

                )

                VALUES (1, NULL, NULL);

            """)

    @staticmethod
    def _format_campaign(row):

        if row is None:
            return None

        campaign = dict(row)

        campaign["details"] = json.loads(
            campaign.pop("payload_json")
        )

        return campaign

    def enqueue_campaign(
        self,
        campaign_key: str,
        platform: str,
        title: str,
        campaign_url=None,
        details=None
    ):

        campaign_key = campaign_key.strip()
        platform = platform.strip()
        title = title.strip()

        if not campaign_key or not platform or not title:
            raise ValueError(
                "Campaign key, platform and title are required."
            )

        if details is None:
            details = {}

        if not isinstance(details, dict):
            raise TypeError("Campaign details must be a dictionary.")

        with self._transaction() as connection:

            existing = connection.execute("""

                SELECT * FROM campaign_queue_items

                WHERE campaign_key = ?

            """, (campaign_key,)).fetchone()

            if existing:

                return {
                    "created": False,
                    "campaign": self._format_campaign(existing)
                }

            campaign_id = str(uuid.uuid4())
            now = self._now()

            connection.execute("""

                INSERT INTO campaign_queue_items (

                    campaign_id,
                    campaign_key,
                    platform,
                    title,
                    campaign_url,
                    payload_json,
                    status,
                    created_at,
                    updated_at

                )

                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)

            """, (

                campaign_id,
                campaign_key,
                platform,
                title,
                campaign_url,
                json.dumps(details, ensure_ascii=False),
                "queued",
                now,
                now

            ))

            row = connection.execute("""

                SELECT * FROM campaign_queue_items

                WHERE campaign_id = ?

            """, (campaign_id,)).fetchone()

            return {
                "created": True,
                "campaign": self._format_campaign(row)
            }

    def start_next(self):

        with self._transaction() as connection:

            control = connection.execute("""

                SELECT active_campaign_id

                FROM campaign_queue_control

                WHERE singleton_id = 1

            """).fetchone()

            if control["active_campaign_id"] is not None:

                print(
                    "[QUEUE] Another campaign already owns the lock."
                )

                return None

            row = connection.execute("""

                SELECT * FROM campaign_queue_items

                WHERE status = 'queued'

                ORDER BY queue_number ASC

                LIMIT 1

            """).fetchone()

            if row is None:

                print("[QUEUE] No waiting campaigns.")

                return None

            campaign_id = row["campaign_id"]
            now = self._now()

            connection.execute("""

                UPDATE campaign_queue_items

                SET status = 'active',
                    started_at = ?,
                    updated_at = ?

                WHERE campaign_id = ?
                AND status = 'queued'

            """, (now, now, campaign_id))

            connection.execute("""

                UPDATE campaign_queue_control

                SET active_campaign_id = ?,
                    locked_at = ?

                WHERE singleton_id = 1

            """, (campaign_id, now))

            activated = connection.execute("""

                SELECT * FROM campaign_queue_items

                WHERE campaign_id = ?

            """, (campaign_id,)).fetchone()

            print(
                f"[QUEUE] Activated: {activated['title']}"
            )

            return self._format_campaign(activated)

    def get_active_campaign(self):

        with self._transaction() as connection:

            row = connection.execute("""

                SELECT campaign_queue_items.*

                FROM campaign_queue_items

                JOIN campaign_queue_control

                ON campaign_queue_items.campaign_id =
                   campaign_queue_control.active_campaign_id

                WHERE campaign_queue_control.singleton_id = 1

            """).fetchone()

            return self._format_campaign(row)

    def _verify_active(self, connection, campaign_id):

        control = connection.execute("""

            SELECT active_campaign_id

            FROM campaign_queue_control

            WHERE singleton_id = 1

        """).fetchone()

        if control["active_campaign_id"] != campaign_id:

            raise ValueError(
                "This campaign does not own the execution lock."
            )

        row = connection.execute("""

            SELECT * FROM campaign_queue_items

            WHERE campaign_id = ?

        """, (campaign_id,)).fetchone()

        return row

    def complete_active(self, campaign_id):

        with self._transaction() as connection:

            self._verify_active(connection, campaign_id)

            now = self._now()

            connection.execute("""

                UPDATE campaign_queue_items

                SET status = 'completed',
                    finished_at = ?,
                    updated_at = ?

                WHERE campaign_id = ?

            """, (now, now, campaign_id))

            connection.execute("""

                UPDATE campaign_queue_control

                SET active_campaign_id = NULL,
                    locked_at = NULL

                WHERE singleton_id = 1

            """)

            print("[QUEUE] Campaign completed. Lock released.")

            return True

    def pause_active(self, campaign_id):

        with self._transaction() as connection:

            row = self._verify_active(connection, campaign_id)

            if row["status"] != "active":
                raise ValueError("Only active campaigns can be paused.")

            connection.execute("""

                UPDATE campaign_queue_items

                SET status = 'paused',
                    updated_at = ?

                WHERE campaign_id = ?

            """, (self._now(), campaign_id))

            print("[QUEUE] Campaign paused. Lock retained.")

    def fail_active(self, campaign_id, reason):

        with self._transaction() as connection:

            self._verify_active(connection, campaign_id)

            connection.execute("""

                UPDATE campaign_queue_items

                SET status = 'failed',
                    resolution_note = ?,
                    updated_at = ?

                WHERE campaign_id = ?

            """, (reason, self._now(), campaign_id))

            print("[QUEUE] Campaign failed. Lock retained.")

    def resume_active(self, campaign_id):

        with self._transaction() as connection:

            row = self._verify_active(connection, campaign_id)

            if row["status"] not in ("paused", "failed"):

                raise ValueError(
                    "Only paused or failed campaigns can be resumed."
                )

            connection.execute("""

                UPDATE campaign_queue_items

                SET status = 'active',
                    resolution_note = NULL,
                    updated_at = ?

                WHERE campaign_id = ?

            """, (self._now(), campaign_id))

            print("[QUEUE] Campaign resumed.")

    def release_blocked_campaign(self, campaign_id, reason):

        with self._transaction() as connection:

            row = self._verify_active(connection, campaign_id)

            if row["status"] not in ("paused", "failed"):

                raise ValueError(
                    "Only paused or failed campaigns can be released."
                )

            now = self._now()

            connection.execute("""

                UPDATE campaign_queue_items

                SET status = 'cancelled',
                    resolution_note = ?,
                    finished_at = ?,
                    updated_at = ?

                WHERE campaign_id = ?

            """, (reason, now, now, campaign_id))

            connection.execute("""

                UPDATE campaign_queue_control

                SET active_campaign_id = NULL,
                    locked_at = NULL

                WHERE singleton_id = 1

            """)

            print(
                "[QUEUE] Blocked campaign released. "
                "Lock cleared after explicit cancellation."
            )

    def list_campaigns(self, limit=50):

        if not isinstance(limit, int) or limit < 1:
            raise ValueError("Limit must be a positive integer.")

        with self._transaction() as connection:

            rows = connection.execute("""

                SELECT * FROM campaign_queue_items

                ORDER BY queue_number ASC

                LIMIT ?

            """, (limit,)).fetchall()

            return [
                self._format_campaign(row)
                for row in rows
            ]