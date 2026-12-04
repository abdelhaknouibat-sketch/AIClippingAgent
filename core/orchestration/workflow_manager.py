import sqlite3

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


class WorkflowManager:

    TRANSITIONS = {

        "queued": [
            "analysis",
            "cancelled"
        ],

        "analysis": [
            "production",
            "needs_review",
            "failed"
        ],

        "needs_review": [
            "analysis",
            "cancelled"
        ],

        "production": [
            "quality_check",
            "failed"
        ],

        "quality_check": [
            "awaiting_approval",
            "production",
            "failed"
        ],

        "awaiting_approval": [
            "publishing_preparation",
            "production",
            "cancelled",
            "failed"
        ],

        "publishing_preparation": [
            "awaiting_publication",
            "failed"
        ],

        "awaiting_publication": [
            "completed",
            "failed"
        ],

        "failed": [
            "analysis",
            "production",
            "quality_check",
            "publishing_preparation",
            "awaiting_publication",
            "cancelled"
        ],

        "completed": [],
        "cancelled": []

    }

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

        self.db_path.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        self._initialize_database()

    @staticmethod
    def _now():

        return datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        )

    @contextmanager
    def _connection(self):

        connection = sqlite3.connect(
            str(self.db_path),
            timeout=15
        )

        connection.row_factory = sqlite3.Row

        try:

            connection.execute(
                "PRAGMA foreign_keys = ON"
            )

            connection.execute(
                "PRAGMA busy_timeout = 15000"
            )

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

                CREATE TABLE IF NOT EXISTS campaign_workflows (

                    campaign_id TEXT PRIMARY KEY,

                    stage TEXT NOT NULL,

                    revision INTEGER NOT NULL DEFAULT 1,

                    updated_at TEXT NOT NULL,

                    notes TEXT,

                    FOREIGN KEY (campaign_id)
                        REFERENCES campaign_queue_items(campaign_id)

                )

            """)

            connection.execute("""

                CREATE TABLE IF NOT EXISTS campaign_workflow_events (

                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,

                    campaign_id TEXT NOT NULL,

                    previous_stage TEXT,

                    new_stage TEXT NOT NULL,

                    actor TEXT NOT NULL,

                    reason TEXT,

                    created_at TEXT NOT NULL,

                    FOREIGN KEY (campaign_id)
                        REFERENCES campaign_queue_items(campaign_id)

                )

            """)

    def register_campaign(self, campaign_id):

        with self._connection() as connection:

            campaign = connection.execute("""

                SELECT status

                FROM campaign_queue_items

                WHERE campaign_id = ?

            """, (campaign_id,)).fetchone()

            if campaign is None:

                raise ValueError(
                    "Campaign does not exist."
                )

            if campaign["status"] not in (
                "queued",
                "active",
                "paused",
                "failed"
            ):

                raise RuntimeError(
                    "Campaign cannot enter a new workflow."
                )

            existing = connection.execute("""

                SELECT *

                FROM campaign_workflows

                WHERE campaign_id = ?

            """, (campaign_id,)).fetchone()

            if existing:

                return dict(existing)

            now = self._now()

            connection.execute("""

                INSERT INTO campaign_workflows (

                    campaign_id,
                    stage,
                    revision,
                    updated_at

                )

                VALUES (?, ?, ?, ?)

            """, (
                campaign_id,
                "queued",
                1,
                now
            ))

            connection.execute("""

                INSERT INTO campaign_workflow_events (

                    campaign_id,
                    previous_stage,
                    new_stage,
                    actor,
                    reason,
                    created_at

                )

                VALUES (?, ?, ?, ?, ?, ?)

            """, (
                campaign_id,
                None,
                "queued",
                "workflow_manager",
                "Campaign registered.",
                now
            ))

            row = connection.execute("""

                SELECT *

                FROM campaign_workflows

                WHERE campaign_id = ?

            """, (campaign_id,)).fetchone()

            return dict(row)

    def transition(
        self,
        campaign_id,
        new_stage,
        actor="workflow_manager",
        reason=""
    ):

        if not isinstance(actor, str) or not actor.strip():

            raise ValueError(
                "Transition actor is required."
            )

        with self._connection() as connection:

            workflow = connection.execute("""

                SELECT *

                FROM campaign_workflows

                WHERE campaign_id = ?

            """, (campaign_id,)).fetchone()

            if workflow is None:

                raise ValueError(
                    "Campaign workflow not registered."
                )

            previous_stage = workflow["stage"]

            allowed = self.TRANSITIONS.get(
                previous_stage,
                []
            )

            if new_stage not in allowed:

                raise RuntimeError(
                    f"Invalid workflow transition: "
                    f"{previous_stage} -> {new_stage}"
                )

            # Verify that the campaign still owns the lock.

            control = connection.execute("""

                SELECT active_campaign_id

                FROM campaign_queue_control

                WHERE singleton_id = 1

            """).fetchone()

            if (
                control is None
                or control["active_campaign_id"] != campaign_id
            ):

                raise RuntimeError(
                    "Campaign does not own the execution lock."
                )

            campaign = connection.execute("""

                SELECT status

                FROM campaign_queue_items

                WHERE campaign_id = ?

            """, (campaign_id,)).fetchone()

            if campaign is None:

                raise ValueError(
                    "Campaign does not exist."
                )

            if campaign["status"] not in (
                "active",
                "paused",
                "failed"
            ):

                raise RuntimeError(
                    "Campaign is not eligible for workflow progression."
                )

            if (
                new_stage == "completed"
                and campaign["status"] != "active"
            ):

                raise RuntimeError(
                    "Only an active campaign can be completed."
                )

            now = self._now()

            connection.execute("""

                UPDATE campaign_workflows

                SET stage = ?,
                    revision = revision + 1,
                    updated_at = ?,
                    notes = ?

                WHERE campaign_id = ?

            """, (
                new_stage,
                now,
                reason,
                campaign_id
            ))

            connection.execute("""

                INSERT INTO campaign_workflow_events (

                    campaign_id,
                    previous_stage,
                    new_stage,
                    actor,
                    reason,
                    created_at

                )

                VALUES (?, ?, ?, ?, ?, ?)

            """, (
                campaign_id,
                previous_stage,
                new_stage,
                actor,
                reason,
                now
            ))

        print(
            f"[WORKFLOW] {previous_stage} -> {new_stage}"
        )

        return self.get_workflow(campaign_id)

    def get_workflow(self, campaign_id):

        with self._connection() as connection:

            row = connection.execute("""

                SELECT *

                FROM campaign_workflows

                WHERE campaign_id = ?

            """, (campaign_id,)).fetchone()

        return dict(row) if row else None

    def get_history(self, campaign_id):

        with self._connection() as connection:

            rows = connection.execute("""

                SELECT *

                FROM campaign_workflow_events

                WHERE campaign_id = ?

                ORDER BY event_id ASC

            """, (campaign_id,)).fetchall()

        return [
            dict(row)
            for row in rows
        ]

    def list_workflows(self):

        with self._connection() as connection:

            rows = connection.execute("""

                SELECT

                    w.*,

                    q.campaign_key,

                    q.title,

                    q.status AS queue_status

                FROM campaign_workflows AS w

                JOIN campaign_queue_items AS q

                ON w.campaign_id = q.campaign_id

                ORDER BY q.queue_number ASC

            """).fetchall()

        return [
            dict(row)
            for row in rows
        ]