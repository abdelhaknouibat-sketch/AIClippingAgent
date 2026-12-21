import json
import math

from datetime import datetime, timedelta, timezone

from core.database.connection import DatabaseConnections
from core.orchestration.orchestrator import Orchestrator
from core.tasks.campaign_queue import CampaignQueue


class CampaignCoordinator:

    def __init__(self, database_connections: DatabaseConnections):

        if not isinstance(database_connections, DatabaseConnections):
            raise TypeError("database_connections must be a DatabaseConnections factory.")

        self.database_connections = database_connections
        self.db_path = database_connections.path

        # Validate that the explicitly selected database already exists before
        # constructing CampaignQueue, whose initialization is not migrated yet.
        with self.database_connections.read_only_connection():
            pass

        self.orchestrator = Orchestrator(self.database_connections)
        self.queue = CampaignQueue(self.database_connections)

    def register_agent(self, name, description, handler):

        self.orchestrator.register_agent(
            name,
            description,
            handler
        )

    def discover_campaign(
        self,
        campaign_key,
        platform,
        title,
        campaign_url=None,
        details=None
    ):

        return self.queue.enqueue_campaign(
            campaign_key=campaign_key,
            platform=platform,
            title=title,
            campaign_url=campaign_url,
            details=details
        )

    def start_next_campaign(self):

        return self.queue.start_next()

    def _verify_active_campaign(
        self,
        campaign_id,
        require_running=False
    ):

        active = self.queue.get_active_campaign()

        if active is None:
            raise RuntimeError(
                "No campaign currently owns the execution lock."
            )

        if active["campaign_id"] != campaign_id:
            raise RuntimeError(
                "This campaign is not authorized to execute."
            )

        if require_running and active["status"] != "active":
            raise RuntimeError(
                "Campaign is paused or failed. "
                "Production tasks are blocked."
            )

        return active

    def submit_agent_task(
        self,
        campaign_id,
        agent_name,
        task_type,
        payload
    ):

        self._verify_active_campaign(
            campaign_id,
            require_running=True
        )

        if not isinstance(payload, dict):
            raise TypeError("Payload must be a dictionary.")

        task_payload = dict(payload)

        if "_system_campaign_id" in task_payload:
            raise ValueError(
                "_system_campaign_id is reserved by the system."
            )

        task_payload["_system_campaign_id"] = campaign_id

        return self.orchestrator.submit_task(
            agent_name=agent_name,
            task_type=task_type,
            payload=task_payload
        )

    def run_agent_task(self, campaign_id, task_id):

        self._verify_active_campaign(
            campaign_id,
            require_running=True
        )

        with self.database_connections.read_transaction() as connection:

            row = connection.execute("""

                SELECT payload_json

                FROM tasks

                WHERE id = ?

            """, (task_id,)).fetchone()

        if row is None:
            raise ValueError("Task does not exist.")

        payload = json.loads(row[0])

        if payload.get("_system_campaign_id") != campaign_id:
            raise RuntimeError(
                "Task does not belong to the active campaign."
            )

        return self.orchestrator.run_task(task_id)

    def complete_campaign(self, campaign_id):
        now = self.orchestrator._now()
        with self.database_connections.write_transaction() as connection:
            control = connection.execute(
                """
                SELECT active_campaign_id
                FROM campaign_queue_control
                WHERE singleton_id = 1
                """
            ).fetchone()
            if control is None or control["active_campaign_id"] != campaign_id:
                raise RuntimeError("Campaign does not own the execution lock.")

            campaign = connection.execute(
                """
                SELECT status
                FROM campaign_queue_items
                WHERE campaign_id = ?
                """,
                (campaign_id,),
            ).fetchone()
            if campaign is None or campaign["status"] != "active":
                raise RuntimeError("Only an active campaign can be completed.")

            campaign_tasks = connection.execute(
                """
                SELECT agent_name, task_type, status
                FROM tasks AS current
                WHERE json_extract(payload_json, '$._system_campaign_id') = ?
                  AND rowid = (
                    SELECT rowid
                    FROM tasks AS latest
                    WHERE latest.agent_name = current.agent_name
                      AND latest.task_type = current.task_type
                      AND json_extract(
                        latest.payload_json, '$._system_campaign_id'
                      ) = ?
                    ORDER BY latest.created_at DESC, latest.rowid DESC
                    LIMIT 1
                  )
                """,
                (campaign_id, campaign_id),
            ).fetchall()
            if not campaign_tasks:
                raise RuntimeError(
                    "Cannot complete a campaign without registered tasks."
                )
            unfinished = [
                task["status"]
                for task in campaign_tasks
                if task["status"] != "completed"
            ]
            if unfinished:
                raise RuntimeError(
                    f"Campaign still has {len(unfinished)} unfinished task(s)."
                )

            workflow = connection.execute(
                """
                SELECT stage
                FROM campaign_workflows
                WHERE campaign_id = ?
                """,
                (campaign_id,),
            ).fetchone()
            if workflow is not None and workflow["stage"] not in (
                "awaiting_publication",
                "completed",
            ):
                raise RuntimeError(
                    "Campaign is not awaiting publication completion."
                )
            if workflow is not None:
                packages = connection.execute(
                    """
                    SELECT status
                    FROM publication_packages
                    WHERE campaign_id = ?
                    """,
                    (campaign_id,),
                ).fetchall()
                if not packages or any(
                    package["status"] != "published" for package in packages
                ):
                    raise RuntimeError(
                        "All publication packages must be published before completion."
                    )
            if workflow is not None and workflow["stage"] == "awaiting_publication":
                connection.execute(
                    """
                    UPDATE campaign_workflows
                    SET stage = 'completed',
                        revision = revision + 1,
                        updated_at = ?,
                        notes = 'All publication packages recorded.'
                    WHERE campaign_id = ?
                    """,
                    (now, campaign_id),
                )
                connection.execute(
                    """
                    INSERT INTO campaign_workflow_events (
                        campaign_id, previous_stage, new_stage,
                        actor, reason, created_at
                    )
                    VALUES (
                        ?, 'awaiting_publication', 'completed',
                        'publication_tracker',
                        'All publication packages recorded.', ?
                    )
                    """,
                    (campaign_id, now),
                )

            connection.execute(
                """
                UPDATE campaign_queue_items
                SET status = 'completed',
                    finished_at = ?,
                    updated_at = ?
                WHERE campaign_id = ? AND status = 'active'
                """,
                (now, now, campaign_id),
            )
            connection.execute(
                """
                UPDATE campaign_queue_control
                SET active_campaign_id = NULL, locked_at = NULL
                WHERE singleton_id = 1 AND active_campaign_id = ?
                """,
                (campaign_id,),
            )

        print("[COORDINATOR] Campaign completed successfully.")

    def pause_campaign(self, campaign_id):

        self._verify_active_campaign(
            campaign_id,
            require_running=True
        )

        self.queue.pause_active(campaign_id)

    def fail_campaign(self, campaign_id, reason):

        self._verify_active_campaign(
            campaign_id,
            require_running=True
        )

        self.queue.fail_active(campaign_id, reason)

    def resume_campaign(self, campaign_id):

        self.queue.resume_active(campaign_id)

    def release_blocked_campaign(self, campaign_id, reason):

        self._verify_active_campaign(campaign_id)

        self.queue.release_blocked_campaign(
            campaign_id,
            reason
        )

    def recover_interrupted_workflows(self, stale_after_seconds=21600):
        if (
            isinstance(stale_after_seconds, bool)
            or not isinstance(stale_after_seconds, (int, float))
            or not math.isfinite(stale_after_seconds)
            or stale_after_seconds <= 0
        ):
            raise ValueError("stale_after_seconds must be positive.")

        cutoff = (
            datetime.now(timezone.utc)
            - timedelta(seconds=stale_after_seconds)
        ).isoformat(timespec="seconds")
        interrupted_reason = (
            "Execution was interrupted before the stage completed. "
            "Review saved outputs before explicitly resuming."
        )
        recoverable_stages = {
            "analysis_running",
            "production_running",
            "quality_check_running",
            "publishing_preparation_running",
        }

        with self.database_connections.write_transaction() as connection:
            stale_tasks = connection.execute(
                """
                SELECT id, payload_json
                FROM tasks
                WHERE status = 'running'
                  AND started_at IS NOT NULL
                  AND started_at < ?
                """,
                (cutoff,),
            ).fetchall()

            campaign_ids = set()
            for task in stale_tasks:
                try:
                    payload = json.loads(task["payload_json"])
                except (TypeError, json.JSONDecodeError):
                    payload = {}
                if not isinstance(payload, dict):
                    payload = {}
                campaign_id = payload.get("_system_campaign_id")
                if isinstance(campaign_id, str):
                    campaign_ids.add(campaign_id)
                connection.execute(
                    """
                    UPDATE tasks
                    SET status = 'failed',
                        error = ?,
                        finished_at = ?
                    WHERE id = ? AND status = 'running'
                    """,
                    (
                        "Task was interrupted; automatic retry is unsafe.",
                        self.orchestrator._now(),
                        task["id"],
                    ),
                )

            stage_placeholders = ", ".join("?" for _ in recoverable_stages)
            stale_workflows = connection.execute(
                f"""
                SELECT campaign_id
                FROM campaign_workflows
                WHERE stage IN ({stage_placeholders})
                  AND updated_at < ?
                """,
                (*sorted(recoverable_stages), cutoff),
            ).fetchall()
            campaign_ids.update(row["campaign_id"] for row in stale_workflows)

            recovered = 0
            now = self.orchestrator._now()
            for campaign_id in sorted(campaign_ids):
                campaign = connection.execute(
                    """
                    SELECT status
                    FROM campaign_queue_items
                    WHERE campaign_id = ?
                    """,
                    (campaign_id,),
                ).fetchone()
                if campaign is None or campaign["status"] in (
                    "completed",
                    "cancelled",
                ):
                    continue

                workflow = connection.execute(
                    """
                    SELECT stage
                    FROM campaign_workflows
                    WHERE campaign_id = ?
                    """,
                    (campaign_id,),
                ).fetchone()
                if workflow is None:
                    continue
                if workflow["stage"] in ("completed", "cancelled", "needs_review"):
                    continue

                active_lock = connection.execute(
                    """
                    SELECT active_campaign_id
                    FROM campaign_queue_control
                    WHERE singleton_id = 1
                    """
                ).fetchone()
                if (
                    campaign["status"] == "active"
                    and active_lock is not None
                    and active_lock["active_campaign_id"] == campaign_id
                ):
                    connection.execute(
                        """
                        UPDATE campaign_queue_items
                        SET status = 'paused',
                            resolution_note = ?,
                            updated_at = ?
                        WHERE campaign_id = ? AND status = 'active'
                        """,
                        (interrupted_reason, now, campaign_id),
                    )

                connection.execute(
                    """
                    UPDATE tasks
                    SET status = 'failed',
                        error = ?,
                        finished_at = ?
                    WHERE status = 'pending'
                      AND json_extract(payload_json, '$._system_campaign_id') = ?
                    """,
                    (
                        "Task was pending when its campaign stage was interrupted.",
                        now,
                        campaign_id,
                    ),
                )
                previous_stage = workflow["stage"]
                connection.execute(
                    """
                    UPDATE campaign_workflows
                    SET stage = 'needs_review',
                        revision = revision + 1,
                        updated_at = ?,
                        notes = ?
                    WHERE campaign_id = ?
                    """,
                    (now, interrupted_reason, campaign_id),
                )
                connection.execute(
                    """
                    INSERT INTO campaign_workflow_events (
                        campaign_id, previous_stage, new_stage,
                        actor, reason, created_at
                    )
                    VALUES (?, ?, 'needs_review', 'recovery_manager', ?, ?)
                    """,
                    (
                        campaign_id,
                        previous_stage,
                        interrupted_reason,
                        now,
                    ),
                )
                recovered += 1

        return recovered

    def get_active_campaign(self):

        return self.queue.get_active_campaign()

    def get_campaign_queue(self):

        return self.queue.list_campaigns()
