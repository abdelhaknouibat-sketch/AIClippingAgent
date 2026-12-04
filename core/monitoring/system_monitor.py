import json
import sqlite3
import uuid

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator


class SystemMonitor:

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
    def _connection(self) -> Iterator[sqlite3.Connection]:

        connection = sqlite3.connect(
            str(self.db_path),
            timeout=15
        )

        connection.row_factory = sqlite3.Row

        try:

            connection.execute("PRAGMA busy_timeout = 15000")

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

                CREATE TABLE IF NOT EXISTS system_monitor_reports (

                    report_id TEXT PRIMARY KEY,

                    generated_at TEXT NOT NULL,

                    health_status TEXT NOT NULL,

                    report_json TEXT NOT NULL

                )

            """)

    @staticmethod
    def _table_exists(connection, table):

        row = connection.execute("""

            SELECT name

            FROM sqlite_master

            WHERE type = 'table'

            AND name = ?

        """, (table,)).fetchone()

        return row is not None

    def _count_by_status(self, connection, table):

        if not self._table_exists(connection, table):

            return {}

        rows = connection.execute(
            f"SELECT status, COUNT(*) AS total FROM {table} GROUP BY status"
        ).fetchall()

        return {
            row["status"]: row["total"]
            for row in rows
        }

    def generate_report(self):

        recommendations = []

        generated_at = self._now()

        with self._connection() as connection:

            # ---------------------------------------
            # AGENTS
            # ---------------------------------------

            agents = []

            if self._table_exists(connection, "agents"):

                rows = connection.execute("""

                    SELECT name, description, registered_at,
                           last_seen_at

                    FROM agents

                    ORDER BY registered_at

                """).fetchall()

                agents = [
                    dict(row)
                    for row in rows
                ]

            # ---------------------------------------
            # CAMPAIGN QUEUE
            # ---------------------------------------

            campaign_statuses = self._count_by_status(
                connection,
                "campaign_queue_items"
            )

            active_campaign = None

            queued_campaigns = []

            if (
                self._table_exists(connection, "campaign_queue_control")
                and self._table_exists(connection, "campaign_queue_items")
            ):

                control = connection.execute("""

                    SELECT active_campaign_id

                    FROM campaign_queue_control

                    WHERE singleton_id = 1

                """).fetchone()

                if control and control["active_campaign_id"]:

                    active_campaign = connection.execute("""

                        SELECT campaign_id, campaign_key,
                               title, platform, status

                        FROM campaign_queue_items

                        WHERE campaign_id = ?

                    """, (
                        control["active_campaign_id"],
                    )).fetchone()

                    if active_campaign:

                        active_campaign = dict(active_campaign)

                        if active_campaign["status"] != "active":

                            recommendations.append({

                                "priority": "high",

                                "category": "queue_integrity",

                                "message": (
                                    "The execution lock references "
                                    "a campaign that is not active."
                                ),

                                "action": (
                                    "Investigate campaign status "
                                    "before releasing the lock."
                                )

                            })

                    else:

                        recommendations.append({

                            "priority": "critical",

                            "category": "queue_integrity",

                            "message": (
                                "The execution lock references "
                                "a missing campaign."
                            ),

                            "action": (
                                "Inspect the database and recover "
                                "the campaign queue manually."
                            )

                        })

                if control:

                    queued_campaigns = [

                        dict(row)

                        for row in connection.execute("""

                            SELECT campaign_id, campaign_key,
                                   title, status, created_at

                            FROM campaign_queue_items

                            WHERE status = 'queued'

                            ORDER BY queue_number ASC

                        """).fetchall()

                    ]

            # ---------------------------------------
            # TASKS
            # ---------------------------------------

            task_statuses = self._count_by_status(
                connection,
                "tasks"
            )

            failed_tasks = []

            if self._table_exists(connection, "tasks"):

                failed_tasks = [

                    dict(row)

                    for row in connection.execute("""

                        SELECT id, agent_name, task_type,
                               error, created_at

                        FROM tasks

                        WHERE status = 'failed'

                        ORDER BY created_at DESC

                        LIMIT 20

                    """).fetchall()

                ]

                pending_total = task_statuses.get("pending", 0)

                if pending_total > 0:

                    recommendations.append({

                        "priority": "information",

                        "category": "task_backlog",

                        "message": (
                            f"{pending_total} task(s) are waiting "
                            "for execution."
                        ),

                        "action": (
                            "Review pending tasks and their assignments."
                        )

                    })

                if failed_tasks:

                    recommendations.append({

                        "priority": "high",

                        "category": "task_failures",

                        "message": (
                            f"{len(failed_tasks)} recent failed "
                            "task(s) require attention."
                        ),

                        "action": (
                            "Inspect the recorded errors and "
                            "determine whether retries are appropriate."
                        )

                    })

            # ---------------------------------------
            # HUMAN APPROVALS
            # ---------------------------------------

            approval_statuses = self._count_by_status(
                connection,
                "content_approvals"
            )

            pending_approvals = approval_statuses.get(
                "pending",
                0
            )

            if pending_approvals:

                recommendations.append({

                    "priority": "information",

                    "category": "human_approval",

                    "message": (
                        f"{pending_approvals} video approval "
                        "request(s) are awaiting a decision."
                    ),

                    "action": (
                        "Review the pending video submissions."
                    )

                })

            # ---------------------------------------
            # PUBLICATION PACKAGES
            # ---------------------------------------

            publication_statuses = self._count_by_status(
                connection,
                "publication_packages"
            )

            incomplete_packages = publication_statuses.get(
                "needs_metadata",
                0
            )

            if incomplete_packages:

                recommendations.append({

                    "priority": "medium",

                    "category": "publishing",

                    "message": (
                        f"{incomplete_packages} publishing package(s) "
                        "need additional metadata."
                    ),

                    "action": (
                        "Complete the missing captions or hashtags."
                    )

                })

            # ---------------------------------------
            # DATABASE INTEGRITY
            # ---------------------------------------

            integrity = connection.execute(
                "PRAGMA integrity_check"
            ).fetchone()[0]

            if integrity != "ok":

                recommendations.append({

                    "priority": "critical",

                    "category": "database",

                    "message": "Database integrity check failed.",

                    "action": (
                        "Stop further database modifications "
                        "and investigate the database."
                    )

                })

        # -------------------------------------------
        # SYSTEM HEALTH
        # -------------------------------------------

        critical = any(
            item["priority"] == "critical"
            for item in recommendations
        )

        high = any(
            item["priority"] == "high"
            for item in recommendations
        )

        health_status = (

            "critical"
            if critical

            else "attention_required"
            if high

            else "operational"

        )

        report = {

            "generated_at": generated_at,

            "health_status": health_status,

            "database_integrity": integrity,

            "registered_agents": agents,

            "agent_count": len(agents),

            "active_campaign": active_campaign,

            "campaign_statuses": campaign_statuses,

            "queued_campaigns": queued_campaigns,

            "task_statuses": task_statuses,

            "recent_failed_tasks": failed_tasks,

            "approval_statuses": approval_statuses,

            "publication_statuses": publication_statuses,

            "recommendations": recommendations

        }

                # Persist the monitoring report.

        report_id = str(uuid.uuid4())

        # Add the ID before saving the JSON.

        report["report_id"] = report_id

        with self._connection() as connection:

            connection.execute("""

                INSERT INTO system_monitor_reports (

                    report_id,
                    generated_at,
                    health_status,
                    report_json

                )

                VALUES (?, ?, ?, ?)

            """, (

                report_id,
                generated_at,
                health_status,
                json.dumps(report, ensure_ascii=False)

            ))

        print("\n[SYSTEM MONITOR] Report generated.")

        print(f"System health: {health_status}")

        print(f"Registered agents: {len(agents)}")

        print(
            f"Active campaign: "
            f"{active_campaign['title'] if active_campaign else 'None'}"
        )

        print(
            f"Waiting campaigns: {len(queued_campaigns)}"
        )

        print(
            f"Recommendations: {len(recommendations)}"
        )

        return report

    def get_latest_report(self):

        with self._connection() as connection:

            row = connection.execute("""

                SELECT report_json

                FROM system_monitor_reports

                ORDER BY generated_at DESC

                LIMIT 1

            """).fetchone()

        if row is None:
            return None

        return json.loads(row["report_json"])