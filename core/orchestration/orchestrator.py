import json
import sqlite3
import uuid

from datetime import datetime, timezone
from pathlib import Path
from contextlib import contextmanager
from typing import Any, Callable, Iterator


AgentHandler = Callable[[dict[str, Any]], dict[str, Any]]


class Orchestrator:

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

        self._handlers: dict[str, AgentHandler] = {}

        self._initialize_database()

    @staticmethod
    def _now():

        return datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        )

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:

        connection = sqlite3.connect(str(self.db_path))
        connection.row_factory = sqlite3.Row

        try:
            connection.execute("PRAGMA foreign_keys = ON")

            yield connection

            connection.commit()

        except Exception:
            connection.rollback()
            raise

        finally:
            connection.close()

    def _initialize_database(self):

        with self._connection() as connection:

            connection.executescript("""

                CREATE TABLE IF NOT EXISTS agents (

                    name TEXT PRIMARY KEY,
                    description TEXT NOT NULL,
                    registered_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL

                );

                CREATE TABLE IF NOT EXISTS tasks (

                    id TEXT PRIMARY KEY,

                    agent_name TEXT NOT NULL,

                    task_type TEXT NOT NULL,

                    payload_json TEXT NOT NULL,

                    status TEXT NOT NULL
                        CHECK (
                            status IN (
                                'pending',
                                'running',
                                'completed',
                                'failed'
                            )
                        ),

                    result_json TEXT,

                    error TEXT,

                    created_at TEXT NOT NULL,

                    started_at TEXT,

                    finished_at TEXT,

                    FOREIGN KEY (agent_name)
                        REFERENCES agents(name)

                );

            """)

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

        with self._connection() as connection:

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

        task_id = str(uuid.uuid4())

        with self._connection() as connection:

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

        with self._connection() as connection:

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

        with self._connection() as connection:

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

            result = handler(payload)

            if not isinstance(result, dict):
                raise TypeError(
                    "Agent must return a dictionary."
                )

            result_json = json.dumps(
                result,
                ensure_ascii=False
            )

            with self._connection() as connection:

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

            with self._connection() as connection:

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

        with self._connection() as connection:

            rows = connection.execute("""

                SELECT * FROM agents

                ORDER BY registered_at

            """).fetchall()

        return [dict(row) for row in rows]

    def list_tasks(self, limit=20):

        with self._connection() as connection:

            rows = connection.execute("""

                SELECT * FROM tasks

                ORDER BY created_at DESC

                LIMIT ?

            """, (limit,)).fetchall()

        return [dict(row) for row in rows]
