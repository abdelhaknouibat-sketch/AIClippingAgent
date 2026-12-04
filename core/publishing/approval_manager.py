import json
import sqlite3
import uuid

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator


class ApprovalManager:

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

                CREATE TABLE IF NOT EXISTS content_approvals (

                    approval_id TEXT PRIMARY KEY,

                    campaign_id TEXT NOT NULL,

                    coordinates_version INTEGER NOT NULL,

                    report_json TEXT NOT NULL,

                    status TEXT NOT NULL CHECK (
                        status IN (
                            'pending',
                            'approved',
                            'rejected'
                        )
                    ),

                    reviewer TEXT,

                    decision_notes TEXT,

                    created_at TEXT NOT NULL,

                    updated_at TEXT NOT NULL,

                    FOREIGN KEY (campaign_id)
                        REFERENCES campaign_queue_items(campaign_id)

                )

            """)

    def request_review(
        self,
        campaign_id,
        coordinates_version,
        quality_report
    ):

        if not isinstance(quality_report, dict):
            raise TypeError("Quality report must be a dictionary.")

        if quality_report.get("campaign_id") != campaign_id:
            raise ValueError("Campaign identity mismatch.")

        if quality_report.get("status") != "needs_human_review":
            raise ValueError(
                "Video must have passed technical inspection "
                "before human review."
            )

        if quality_report.get("publishing_authorized") is not False:
            raise ValueError(
                "Initial quality report must not authorize publishing."
            )

        if quality_report.get("clips_failed") != 0:
            raise ValueError(
                "Failed clips cannot enter the approval process."
            )

        clips = quality_report.get("final_clips")

        if not isinstance(clips, list) or not clips:
            raise ValueError("No final clips supplied.")

        for clip in clips:

            path = Path(
                clip["output_path"]
            ).expanduser().resolve()

            if not path.is_file() or path.stat().st_size == 0:
                raise FileNotFoundError(
                    f"Final video is missing or empty: {path}"
                )

        if (
            not isinstance(coordinates_version, int)
            or isinstance(coordinates_version, bool)
            or coordinates_version < 1
        ):
            raise ValueError("Invalid coordinates version.")

        approval_id = str(uuid.uuid4())
        now = self._now()

        with self._connection() as connection:

            campaign = connection.execute("""

                SELECT q.status, c.active_campaign_id

                FROM campaign_queue_items AS q

                CROSS JOIN campaign_queue_control AS c

                WHERE q.campaign_id = ?
                AND c.singleton_id = 1

            """, (campaign_id,)).fetchone()

            if campaign is None:
                raise ValueError("Campaign does not exist.")

            if (
                campaign["status"] != "active"
                or campaign["active_campaign_id"] != campaign_id
            ):
                raise RuntimeError(
                    "Only the active campaign can request approval."
                )

            connection.execute("""

                INSERT INTO content_approvals (

                    approval_id,
                    campaign_id,
                    coordinates_version,
                    report_json,
                    status,
                    created_at,
                    updated_at

                )

                VALUES (?, ?, ?, ?, ?, ?, ?)

            """, (

                approval_id,
                campaign_id,
                coordinates_version,
                json.dumps(quality_report, ensure_ascii=False),
                "pending",
                now,
                now

            ))

        print(
            f"[APPROVAL] Human review requested: {approval_id}"
        )

        return approval_id

    def _get_row(self, connection, approval_id):

        row = connection.execute("""

            SELECT *

            FROM content_approvals

            WHERE approval_id = ?

        """, (approval_id,)).fetchone()

        if row is None:
            raise ValueError("Approval request not found.")

        return row

    def approve(self, approval_id, reviewer, notes=""):

        if not isinstance(reviewer, str) or not reviewer.strip():
            raise ValueError("Reviewer identification is required.")

        with self._connection() as connection:

            row = self._get_row(connection, approval_id)

            if row["status"] != "pending":
                raise RuntimeError(
                    "This approval request is no longer pending."
                )

            now = self._now()

            connection.execute("""

                UPDATE content_approvals

                SET status = 'approved',
                    reviewer = ?,
                    decision_notes = ?,
                    updated_at = ?

                WHERE approval_id = ?

            """, (
                reviewer,
                notes,
                now,
                approval_id
            ))

        print("[APPROVAL] Human approval recorded.")

        return self.get_review(approval_id)

    def reject(self, approval_id, reviewer, notes):

        if not isinstance(reviewer, str) or not reviewer.strip():
            raise ValueError("Reviewer identification is required.")

        if not isinstance(notes, str) or not notes.strip():
            raise ValueError("Rejection reason is required.")

        with self._connection() as connection:

            row = self._get_row(connection, approval_id)

            if row["status"] != "pending":
                raise RuntimeError(
                    "This approval request is no longer pending."
                )

            now = self._now()

            connection.execute("""

                UPDATE content_approvals

                SET status = 'rejected',
                    reviewer = ?,
                    decision_notes = ?,
                    updated_at = ?

                WHERE approval_id = ?

            """, (
                reviewer,
                notes,
                now,
                approval_id
            ))

        print("[APPROVAL] Rejection recorded.")

        return self.get_review(approval_id)

    def get_review(self, approval_id):

        with self._connection() as connection:

            row = self._get_row(connection, approval_id)

            result = dict(row)

            result["quality_report"] = json.loads(
                result.pop("report_json")
            )

            return result

    def get_latest_review(self, campaign_id):

        with self._connection() as connection:

            row = connection.execute("""

                SELECT *

                FROM content_approvals

                WHERE campaign_id = ?

                ORDER BY created_at DESC

                LIMIT 1

            """, (campaign_id,)).fetchone()

            if row is None:
                return None

            result = dict(row)

            result["quality_report"] = json.loads(
                result.pop("report_json")
            )

            return result