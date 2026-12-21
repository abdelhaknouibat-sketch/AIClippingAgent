from datetime import datetime, timezone

from core.database.connection import DatabaseConnections


class WorkflowManager:

    TRANSITIONS = {

        "queued": [
            "analysis",
            "cancelled"
        ],

        "analysis": [
            "needs_review",
            "analysis_running",
            "failed"
        ],

        "analysis_running": [
            "needs_review",
            "production",
            "failed"
        ],

        "needs_review": [
            "analysis",
            "cancelled"
        ],

        "production": [
            "production_running",
            "failed"
        ],

        "production_running": [
            "quality_check",
            "failed"
        ],

        "quality_check": [
            "quality_check_running",
            "failed"
        ],

        "quality_check_running": [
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
            "publishing_preparation_running",
            "failed"
        ],

        "publishing_preparation_running": [
            "awaiting_publication",
            "publishing_preparation",
            "failed"
        ],

        "awaiting_publication": [
            "failed"
        ],

        "failed": [
            "analysis",
            "cancelled"
        ],

        "completed": [],
        "cancelled": []

    }

    def __init__(self, database_connections: DatabaseConnections):

        if not isinstance(database_connections, DatabaseConnections):
            raise TypeError("database_connections must be a DatabaseConnections factory.")

        self.database_connections = database_connections
        self.db_path = database_connections.path

    @staticmethod
    def _now():

        return datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        )

    def register_campaign(self, campaign_id):

        with self.database_connections.write_transaction() as connection:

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

        with self.database_connections.write_transaction() as connection:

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

            if new_stage == "completed":
                raise RuntimeError(
                    "Campaign completion must use CampaignCoordinator so "
                    "publication state and the queue lock commit atomically."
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

        with self.database_connections.read_transaction() as connection:

            row = connection.execute("""

                SELECT *

                FROM campaign_workflows

                WHERE campaign_id = ?

            """, (campaign_id,)).fetchone()

        return dict(row) if row else None

    def get_history(self, campaign_id):

        with self.database_connections.read_transaction() as connection:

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

        with self.database_connections.read_transaction() as connection:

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
