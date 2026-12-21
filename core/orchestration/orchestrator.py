import json
import uuid

from datetime import datetime, timezone
from typing import Any, Callable

from core.database.connection import DatabaseConnections


AgentHandler = Callable[[dict[str, Any]], dict[str, Any]]


class Orchestrator:

    def __init__(self, database_connections: DatabaseConnections):

        if not isinstance(database_connections, DatabaseConnections):
            raise TypeError("database_connections must be a DatabaseConnections factory.")

        self.database_connections = database_connections
        self.db_path = database_connections.path

        self._handlers: dict[str, AgentHandler] = {}

    @staticmethod
    def _now():

        return datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        )

    def register_agent(
        self,
        name: str,
        description: str,
        handler: AgentHandler
    ):

        if not name.strip():
            raise ValueError("Agent name cannot be empty.")

        if not callable(handler):
            raise TypeError("Agent handler must be callable.")

        self._handlers[name] = handler

        now = self._now()

        with self.database_connections.write_transaction() as connection:

            connection.execute("""

                INSERT INTO agents (
                    name,
                    description,
                    registered_at,
                    last_seen_at
                )

                VALUES (?, ?, ?, ?)

                ON CONFLICT(name)
                DO UPDATE SET

                    description = excluded.description,
                    last_seen_at = excluded.last_seen_at

            """, (name, description, now, now))

        print(f"[ORCHESTRATOR] Registered agent: {name}")

    def submit_task(
        self,
        agent_name: str,
        task_type: str,
        payload: dict[str, Any]
    ):

        if agent_name not in self._handlers:
            raise ValueError(
                f"Agent is not registered: {agent_name}"
            )

        if not isinstance(payload, dict):
            raise TypeError("Task payload must be a dictionary.")

        if "_system_task_type" in payload:
            raise ValueError("_system_task_type is reserved by the system.")

        task_id = str(uuid.uuid4())

        with self.database_connections.write_transaction() as connection:

            connection.execute("""

                INSERT INTO tasks (

                    id,
                    agent_name,
                    task_type,
                    payload_json,
                    status,
                    created_at

                )

                VALUES (?, ?, ?, ?, ?, ?)

            """, (

                task_id,
                agent_name,
                task_type,
                json.dumps(payload, ensure_ascii=False),
                "pending",
                self._now()

            ))

        print(f"[ORCHESTRATOR] Task created: {task_id}")

        return task_id

    def run_task(self, task_id: str):

        with self.database_connections.read_transaction() as connection:

            task = connection.execute(

                "SELECT * FROM tasks WHERE id = ?",
                (task_id,)

            ).fetchone()

        if task is None:
            raise ValueError("Task not found.")

        if task["status"] != "pending":
            raise ValueError("Task is not pending.")

        handler = self._handlers.get(task["agent_name"])

        if handler is None:
            raise RuntimeError("Agent handler is unavailable.")

        with self.database_connections.write_transaction() as connection:

            cursor = connection.execute("""

                UPDATE tasks

                SET status = 'running',
                    started_at = ?

                WHERE id = ?
                AND status = 'pending'

            """, (self._now(), task_id))

            if cursor.rowcount != 1:
                raise RuntimeError("Task could not be started.")

        print(f"[ORCHESTRATOR] Executing task: {task_id}")

        try:

            payload = json.loads(task["payload_json"])
            payload["_system_task_type"] = task["task_type"]

            result = handler(payload)

            if not isinstance(result, dict):
                raise TypeError(
                    "Agent must return a dictionary."
                )

            result_json = json.dumps(
                result,
                ensure_ascii=False
            )

            with self.database_connections.write_transaction() as connection:

                connection.execute("""

                    UPDATE tasks

                    SET status = 'completed',
                        result_json = ?,
                        finished_at = ?

                    WHERE id = ?

                """, (result_json, self._now(), task_id))

            print("[ORCHESTRATOR] Task completed.")

            return {
                "task_id": task_id,
                "status": "completed",
                "result": result
            }

        except Exception as error:

            with self.database_connections.write_transaction() as connection:

                connection.execute("""

                    UPDATE tasks

                    SET status = 'failed',
                        error = ?,
                        finished_at = ?

                    WHERE id = ?

                """, (str(error), self._now(), task_id))

            print(f"[ORCHESTRATOR] Task failed: {error}")

            return {
                "task_id": task_id,
                "status": "failed",
                "error": str(error)
            }

    def list_agents(self):

        if not self._handlers:
            return []

        registered_names = tuple(self._handlers)
        placeholders = ", ".join("?" for _ in registered_names)

        with self.database_connections.read_transaction() as connection:

            rows = connection.execute(
                f"""
                SELECT * FROM agents
                WHERE name IN ({placeholders})
                ORDER BY registered_at
                """,
                registered_names,
            ).fetchall()

        return [dict(row) for row in rows]

    def list_tasks(self, limit=20):

        with self.database_connections.read_transaction() as connection:

            rows = connection.execute("""

                SELECT * FROM tasks

                ORDER BY created_at DESC

                LIMIT ?

            """, (limit,)).fetchall()

        return [dict(row) for row in rows]
