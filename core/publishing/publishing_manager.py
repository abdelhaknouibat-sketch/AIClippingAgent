import hashlib
import json
import sqlite3
import uuid

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator


class PublishingManager:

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

                CREATE TABLE IF NOT EXISTS publication_packages (

                    package_id TEXT PRIMARY KEY,

                    approval_id TEXT NOT NULL,

                    campaign_id TEXT NOT NULL,

                    coordinates_version INTEGER NOT NULL,

                    clip_path TEXT NOT NULL,

                    clip_sha256 TEXT NOT NULL,

                    platform TEXT NOT NULL,

                    caption TEXT,

                    hashtags_json TEXT NOT NULL,

                    status TEXT NOT NULL CHECK (
                        status IN (
                            'needs_metadata',
                            'ready',
                            'published',
                            'failed'
                        )
                    ),

                    publication_url TEXT,

                    created_at TEXT NOT NULL,

                    updated_at TEXT NOT NULL,

                    published_at TEXT,

                    UNIQUE (
                        approval_id,
                        clip_path,
                        platform
                    ),

                    FOREIGN KEY (approval_id)
                        REFERENCES content_approvals(approval_id),

                    FOREIGN KEY (campaign_id)
                        REFERENCES campaign_queue_items(campaign_id)

                )

            """)

    @staticmethod
    def _file_hash(path):

        digest = hashlib.sha256()

        with path.open("rb") as file:

            for chunk in iter(
                lambda: file.read(1024 * 1024),
                b""
            ):

                digest.update(chunk)

        return digest.hexdigest()

    def prepare_packages(
    self,
    campaign_id,
    approval_id,
    coordinates,
    coordinates_version,
    captions=None,
    hashtags=None
):

        captions = captions or {}
        hashtags = hashtags or {}

        if not isinstance(captions, dict):
            raise TypeError("Captions must be a dictionary.")

        if not isinstance(hashtags, dict):
            raise TypeError("Hashtags must be a dictionary.")

        publishing = coordinates["publishing"]

        platforms = publishing["platforms"]

        if not platforms:
            raise ValueError("No publishing platforms specified.")

        caption_required = publishing["caption_required"]
        hashtags_required = publishing["hashtags_required"]

        prepared = []

        with self._connection() as connection:

            approval = connection.execute("""

                SELECT *

                FROM content_approvals

                WHERE approval_id = ?

                AND campaign_id = ?

            """, (
                approval_id,
                campaign_id
            )).fetchone()

            if approval is None:
                raise ValueError(
                    "Approval record not found."
                )

            if approval["status"] != "approved":
                raise PermissionError(
                    "Publishing requires human approval."
                )

            if approval["coordinates_version"] != coordinates_version:
                raise RuntimeError(
                    "Approval and Production Coordinates versions differ."
                )

            campaign = connection.execute("""

                SELECT
                    q.status,
                    c.active_campaign_id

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
                    "Campaign does not own the execution lock."
                )

            quality_report = json.loads(
                approval["report_json"]
            )

            if quality_report.get("status") != "needs_human_review":
                raise RuntimeError(
                    "Approved quality report is invalid."
                )

            if quality_report.get("clips_failed") != 0:
                raise RuntimeError(
                    "Quality report contains failed clips."
                )

            clips = quality_report.get("final_clips", [])

            if not clips:
                raise ValueError(
                    "No approved videos found."
                )

            for clip in clips:

                clip_path = Path(
                    clip["output_path"]
                ).expanduser().resolve()

                if not clip_path.is_file():
                    raise FileNotFoundError(
                        f"Approved video missing: {clip_path}"
                    )

                if clip_path.stat().st_size == 0:
                    raise ValueError(
                        "Approved video is empty."
                    )

                checksum = self._file_hash(clip_path)

                for platform in platforms:

                    caption = captions.get(platform, "")

                    tags = hashtags.get(platform, [])

                    if not isinstance(caption, str):
                        raise TypeError(
                            f"Invalid caption for {platform}."
                        )

                    if not isinstance(tags, list) or not all(
                        isinstance(tag, str) for tag in tags
                    ):
                        raise TypeError(
                            f"Invalid hashtags for {platform}."
                        )

                    metadata_missing = (

                        caption_required
                        and not caption.strip()

                    ) or (

                        hashtags_required
                        and not tags

                    )

                    status = (
                        "needs_metadata"
                        if metadata_missing
                        else "ready"
                    )

                    now = self._now()

                    existing = connection.execute("""

                        SELECT *

                        FROM publication_packages

                        WHERE approval_id = ?

                        AND clip_path = ?

                        AND platform = ?

                    """, (

                        approval_id,
                        str(clip_path),
                        platform

                    )).fetchone()

                    if existing:

                        if existing["status"] == "published":

                            prepared.append(dict(existing))
                            continue

                        package_id = existing["package_id"]

                        connection.execute("""

                            UPDATE publication_packages

                            SET caption = ?,
                                hashtags_json = ?,
                                clip_sha256 = ?,
                                status = ?,
                                updated_at = ?

                            WHERE package_id = ?

                        """, (

                            caption,
                            json.dumps(tags, ensure_ascii=False),
                            checksum,
                            status,
                            now,
                            package_id

                        ))

                    else:

                        package_id = str(uuid.uuid4())

                        connection.execute("""

                            INSERT INTO publication_packages (

                                package_id,
                                approval_id,
                                campaign_id,
                                coordinates_version,
                                clip_path,
                                clip_sha256,
                                platform,
                                caption,
                                hashtags_json,
                                status,
                                created_at,
                                updated_at

                            )

                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)

                        """, (

                            package_id,
                            approval_id,
                            campaign_id,
                            approval["coordinates_version"],
                            str(clip_path),
                            checksum,
                            platform,
                            caption,
                            json.dumps(tags, ensure_ascii=False),
                            status,
                            now,
                            now

                        ))

                    row = connection.execute("""

                        SELECT *

                        FROM publication_packages

                        WHERE package_id = ?

                    """, (package_id,)).fetchone()

                    prepared.append(dict(row))

        print(
            f"[PUBLISHING MANAGER] "
            f"Prepared {len(prepared)} platform package(s)."
        )

        return prepared

    def list_packages(self, campaign_id):

        with self._connection() as connection:

            rows = connection.execute("""

                SELECT *

                FROM publication_packages

                WHERE campaign_id = ?

                ORDER BY created_at ASC

            """, (campaign_id,)).fetchall()

            return [
                dict(row)
                for row in rows
            ]

    def record_publication(
        self,
        package_id,
        publication_url
    ):

        if (
            not isinstance(publication_url, str)
            or not publication_url.startswith("https://")
        ):
            raise ValueError(
                "A valid HTTPS publication URL is required."
            )

        with self._connection() as connection:

            row = connection.execute("""

                SELECT *

                FROM publication_packages

                WHERE package_id = ?

            """, (package_id,)).fetchone()

            if row is None:
                raise ValueError("Publishing package not found.")

            if row["status"] != "ready":
                raise RuntimeError(
                    "Package is not ready for publication."
                )

            path = Path(row["clip_path"])

            if not path.is_file():
                raise FileNotFoundError(
                    "Prepared video no longer exists."
                )

            if self._file_hash(path) != row["clip_sha256"]:
                raise RuntimeError(
                    "Video changed after approval."
                )

            now = self._now()

            connection.execute("""

                UPDATE publication_packages

                SET status = 'published',
                    publication_url = ?,
                    published_at = ?,
                    updated_at = ?

                WHERE package_id = ?

            """, (
                publication_url,
                now,
                now,
                package_id
            ))

        print("[PUBLISHING MANAGER] Publication recorded.")