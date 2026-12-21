import json

from datetime import datetime, timezone

from core.database.connection import DatabaseConnections

from core.contracts.production_coordinates import (
    ProductionCoordinatesContract
)


class ProductionCoordinatesStore:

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

    def save(
        self,
        campaign_id,
        coordinates,
        created_by="campaign_analyst"
    ):

        ProductionCoordinatesContract.assert_valid(
            coordinates
        )

        embedded_campaign_id = coordinates["campaign"]["campaign_id"]

        if campaign_id != embedded_campaign_id:
            raise ValueError(
                "Coordinates campaign ID does not match the storage key."
            )

        now = self._now()

        with self.database_connections.write_transaction() as connection:

            campaign = connection.execute("""

                SELECT status

                FROM campaign_queue_items

                WHERE campaign_id = ?

            """, (campaign_id,)).fetchone()

            if campaign is None:

                raise ValueError(
                    "Campaign does not exist in the queue."
                )

            if campaign["status"] != "active":

                raise RuntimeError(
                    "Coordinates can only be saved for "
                    "the active campaign."
                )

            existing = connection.execute("""

                SELECT campaign_id, version, status, coordinates_json, created_at

                FROM production_coordinates

                WHERE campaign_id = ?

            """, (campaign_id,)).fetchone()

            if existing:

                self._decode_coordinates_row(
                    existing,
                    source="current coordinates",
                )

                existing_version = existing["version"]
                if (
                    not isinstance(existing_version, int)
                    or isinstance(existing_version, bool)
                    or existing_version < 1
                ):
                    raise ValueError(
                        "Current Production Coordinates have an invalid version."
                    )

                version = existing_version + 1
                created_at = existing["created_at"]

            else:

                history = connection.execute(
                    """
                    SELECT MAX(version) AS max_version
                    FROM production_coordinates_history
                    WHERE campaign_id = ?
                    """,
                    (campaign_id,),
                ).fetchone()

                max_history_version = history["max_version"]
                if max_history_version is not None and (
                    not isinstance(max_history_version, int)
                    or isinstance(max_history_version, bool)
                    or max_history_version < 1
                ):
                    raise ValueError(
                        "Production Coordinates history has an invalid version."
                    )

                version = (
                    max_history_version + 1
                    if max_history_version is not None
                    else 1
                )
                created_at = now

            stored_coordinates = dict(coordinates)
            stored_coordinates["coordinates_version"] = version

            ProductionCoordinatesContract.assert_valid(
                stored_coordinates
            )

            status = stored_coordinates["analysis"]["status"]

            coordinates_json = json.dumps(
                stored_coordinates,
                ensure_ascii=False,
            )

            update_cursor = connection.execute("""

                INSERT INTO production_coordinates_history (

                    campaign_id,
                    version,
                    status,
                    coordinates_json,
                    created_at,
                    created_by

                )

                VALUES (?, ?, ?, ?, ?, ?)

            """, (

                campaign_id,
                version,
                status,
                coordinates_json,
                now,
                created_by

            ))

            update_cursor = connection.execute("""

                INSERT INTO production_coordinates (

                    campaign_id,
                    version,
                    status,
                    coordinates_json,
                    created_at,
                    updated_at

                )

                VALUES (?, ?, ?, ?, ?, ?)

                ON CONFLICT(campaign_id)

                DO UPDATE SET

                    version = excluded.version,
                    status = excluded.status,
                    coordinates_json = excluded.coordinates_json,
                    updated_at = excluded.updated_at

            """, (

                campaign_id,
                version,
                status,
                coordinates_json,
                created_at,
                now

            ))

        print(
            f"[COORDINATES] Saved {campaign_id}, version {version}."
        )

        return version
    def update_media_analysis(
        self,
        campaign_id,
        expected_version,
        media_analysis,
        created_by="campaign_analyst",
    ):
        """
        Atomically update Campaign Analyst-owned media-analysis fields.

        Campaign requirements and other Production Coordinates sections
        remain untouched.
        """

        allowed_fields = {
            "media_analysis_status",
            "media_analysis_reason",
            "source_analysis",
            "source_identity",
            "transcription",
            "recommendation_count",
            "recommendations",
            "review_item_count",
            "review_items",
            "research_method",
        }

        if not isinstance(media_analysis, dict):
            raise TypeError("media_analysis must be a dictionary.")

        unexpected = set(media_analysis) - allowed_fields

        if unexpected:
            raise ValueError(
                f"Media analysis cannot update fields: {sorted(unexpected)}"
            )

        if not isinstance(expected_version, int) or isinstance(
            expected_version, bool
        ) or expected_version < 1:
            raise ValueError("expected_version must be a positive integer.")

        now = self._now()

        with self.database_connections.write_transaction() as connection:

            campaign = connection.execute(
                """
                SELECT status
                FROM campaign_queue_items
                WHERE campaign_id = ?
                """,
                (campaign_id,),
            ).fetchone()

            if campaign is None:
                raise ValueError("Campaign does not exist in the queue.")

            if campaign["status"] != "active":
                raise RuntimeError(
                    "Media analysis can only be updated for an active campaign."
                )

            row = connection.execute(
                """
                SELECT campaign_id, version, status, coordinates_json, created_at
                FROM production_coordinates
                WHERE campaign_id = ?
                """,
                (campaign_id,),
            ).fetchone()

            if row is None:
                raise ValueError("Production Coordinates do not exist.")

            coordinates, _ = self._decode_coordinates_row(
                row,
                source="current coordinates",
            )

            if row["version"] != expected_version:
                raise RuntimeError(
                    "Production Coordinates version conflict: "
                    f"expected {expected_version}, found {row['version']}."
                )

            merged = json.loads(json.dumps(coordinates))

            analysis = merged["analysis"]
            analysis.update(media_analysis)

            requirements_status = analysis.get("requirements_status")

            media_status = analysis.get("media_analysis_status")
            recommendations = analysis.get("recommendations", [])

            blocking_issues = analysis.get("blocking_issues", [])
            unknown_requirements = analysis.get("unknown_requirements", [])

            if (
                requirements_status != "ready_for_production"
                or blocking_issues
                or unknown_requirements
                or media_status != "completed"
                or not recommendations
            ):
                status = "needs_review"

            else:
                status = "ready_for_production"

            analysis["status"] = status

            version = expected_version + 1
            merged["coordinates_version"] = version

            ProductionCoordinatesContract.assert_valid(merged)

            coordinates_json = json.dumps(
                merged,
                ensure_ascii=False,
            )

            connection.execute(
                """
                INSERT INTO production_coordinates_history (
                    campaign_id,
                    version,
                    status,
                    coordinates_json,
                    created_at,
                    created_by
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    campaign_id,
                    version,
                    status,
                    coordinates_json,
                    now,
                    created_by,
                ),
            )

            connection.execute(
                """
                UPDATE production_coordinates
                SET version = ?,
                    status = ?,
                    coordinates_json = ?,
                    updated_at = ?
                WHERE campaign_id = ?
                """,
                (
                    version,
                    status,
                    coordinates_json,
                    now,
                    campaign_id,
                ),
            )

        print(
            f"[COORDINATES] Media analysis updated "
            f"for {campaign_id}, version {version}."
        )

        return version

    @staticmethod
    def _decode_coordinates_row(row, source):

        try:
            coordinates = json.loads(row["coordinates_json"])
        except (
            json.JSONDecodeError,
            TypeError,
            UnicodeDecodeError,
        ) as error:
            raise ValueError(
                f"Malformed {source} JSON."
            ) from error

        if not isinstance(coordinates, dict):
            raise ValueError(
                f"Malformed {source}: coordinates are not an object."
            )

        row_campaign_id = row["campaign_id"]
        embedded_campaign = coordinates.get("campaign")
        if (
            not isinstance(embedded_campaign, dict)
            or embedded_campaign.get("campaign_id") != row_campaign_id
        ):
            raise ValueError(
                f"{source} campaign ID does not match its database row."
            )

        row_version = row["version"]
        if (
            not isinstance(row_version, int)
            or isinstance(row_version, bool)
            or row_version < 1
        ):
            raise ValueError(
                f"{source} has an invalid database version."
            )

        analysis = coordinates.get("analysis")
        if not isinstance(analysis, dict):
            raise ValueError(
                f"{source} has no valid analysis section."
            )

        if row["status"] != analysis.get("status"):
            raise ValueError(
                f"{source} status does not match its database row."
            )

        embedded_version = coordinates.get("coordinates_version")
        version_verified = embedded_version is not None

        if version_verified and embedded_version != row_version:
            raise ValueError(
                f"{source} version does not match its database row."
            )

        try:
            ProductionCoordinatesContract.assert_valid(
                coordinates,
                allow_legacy=not version_verified,
            )
        except ValueError as error:
            raise ValueError(
                f"Invalid {source}: {error}"
            ) from error

        return coordinates, version_verified

    def get_current(self, campaign_id):

        with self.database_connections.read_transaction() as connection:

            row = connection.execute("""

            SELECT campaign_id, version, status, coordinates_json,
                   created_at, updated_at

                FROM production_coordinates

                WHERE campaign_id = ?

            """, (campaign_id,)).fetchone()

        if row is None:
            return None

        coordinates, version_verified = self._decode_coordinates_row(
            row,
            source="current coordinates",
        )

        return {
            "campaign_id": row["campaign_id"],
            "version": row["version"],
            "version_verified": version_verified,
            "status": row["status"],
            "coordinates": coordinates,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"]
        }

    def get_history(self, campaign_id):

        with self.database_connections.read_transaction() as connection:

            rows = connection.execute("""

            SELECT id, campaign_id, version, status, coordinates_json,
                   created_at, created_by

                FROM production_coordinates_history

                WHERE campaign_id = ?

                ORDER BY version ASC

            """, (campaign_id,)).fetchall()

        history = []
        for row in rows:
            coordinates, version_verified = self._decode_coordinates_row(
                row,
                source=f"coordinate history entry {row['id']}",
            )
            history.append({
                "version": row["version"],
                "version_verified": version_verified,
                "status": row["status"],
                "coordinates": coordinates,
                "created_at": row["created_at"],
                "created_by": row["created_by"],
            })

        return history
