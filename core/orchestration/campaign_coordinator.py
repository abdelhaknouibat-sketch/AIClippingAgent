import json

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

        self._verify_active_campaign(
            campaign_id,
            require_running=True
        )

        campaign_tasks = []

        with self.database_connections.read_transaction() as connection:

            rows = connection.execute("""

                SELECT payload_json, status

                FROM tasks

            """).fetchall()

        for payload_json, status in rows:

            payload = json.loads(payload_json)

            if payload.get("_system_campaign_id") == campaign_id:
                campaign_tasks.append(status)

        if not campaign_tasks:
            raise RuntimeError(
                "Cannot complete a campaign without registered tasks."
            )

        unfinished = [
            status for status in campaign_tasks
            if status != "completed"
        ]

        if unfinished:
            raise RuntimeError(
                f"Campaign still has {len(unfinished)} unfinished task(s)."
            )

        self.queue.complete_active(campaign_id)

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

    def get_active_campaign(self):

        return self.queue.get_active_campaign()

    def get_campaign_queue(self):

        return self.queue.list_campaigns()
