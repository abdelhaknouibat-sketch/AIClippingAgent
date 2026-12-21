import hashlib
import os
import re
import tempfile
import uuid

from pathlib import Path
from math import gcd, isfinite

from core.orchestration.campaign_coordinator import CampaignCoordinator
from core.production_coordinates_store import ProductionCoordinatesStore
from core.media.video_editor import VideoEditor


class VideoEditorAgent:

    NAME = "video_editor"

    def __init__(self, coordinator):

        self.coordinator = coordinator

        self.store = ProductionCoordinatesStore(
            coordinator.database_connections
        )

        self.editor = None

        self.project_root = Path(__file__).resolve().parents[2]

    def register(self):

        self.coordinator.register_agent(
            name=self.NAME,
            description=(
                "Produces campaign-specific video clips "
                "according to validated Production Coordinates."
            ),
            handler=self.handle_production_task
        )

    def submit_production_task(
        self,
        campaign_id,
        source_path,
        source_authorized,
        output_dir=None,
        expected_coordinates_version=None,
    ):

        return self.coordinator.submit_agent_task(

            campaign_id=campaign_id,

            agent_name=self.NAME,

            task_type="produce_video_clips",

            payload={

                "campaign_id": campaign_id,

                "source_path": str(source_path),

                "source_authorized": source_authorized,

                "expected_coordinates_version": (
                    expected_coordinates_version
                ),

                "output_dir": (
                    str(output_dir)
                    if output_dir else None
                )

            }

        )

    @staticmethod
    def _parse_resolution(value):

        if not isinstance(value, str):

            raise ValueError(
                "Production resolution is missing."
            )

        match = re.fullmatch(
            r"(\d+)x(\d+)",
            value
        )

        if not match:

            raise ValueError(
                f"Invalid resolution: {value}"
            )

        width, height = map(int, match.groups())

        if width <= 0 or height <= 0:

            raise ValueError(
                "Resolution dimensions must be positive."
            )

        if width % 2 or height % 2:

            raise ValueError(
                "Resolution dimensions must be even."
            )

        return width, height

    @staticmethod
    def _validate_aspect_ratio(width, height, ratio):

        if not isinstance(ratio, str):

            raise ValueError(
                "Aspect ratio is missing."
            )

        parts = ratio.split(":")

        if len(parts) != 2:

            raise ValueError(
                "Invalid aspect ratio."
            )

        try:

            expected_width, expected_height = map(
                int,
                parts
            )

        except ValueError:

            raise ValueError(
                "Invalid aspect ratio values."
            )

        if expected_width <= 0 or expected_height <= 0:

            raise ValueError(
                "Aspect ratio values must be positive."
            )

        divisor = gcd(width, height)

        actual_ratio = (
            width // divisor,
            height // divisor
        )

        expected_divisor = gcd(
            expected_width,
            expected_height
        )

        expected_ratio = (
            expected_width // expected_divisor,
            expected_height // expected_divisor
        )

        if actual_ratio != expected_ratio:

            raise ValueError(
                "Resolution does not match campaign aspect ratio."
            )

    @staticmethod
    def _fingerprint_source(source_path):

        path = Path(source_path).expanduser().resolve()
        digest = hashlib.sha256()
        size_bytes = 0

        with path.open("rb") as source_file:
            while True:
                chunk = source_file.read(1024 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
                size_bytes += len(chunk)

        return {
            "path": str(path),
            "sha256": digest.hexdigest(),
            "size_bytes": size_bytes,
        }

    @staticmethod
    def _copy_source_snapshot(source_path, snapshot_path):

        digest = hashlib.sha256()
        size_bytes = 0

        with Path(source_path).open("rb") as source_file:
            with Path(snapshot_path).open("xb") as snapshot_file:
                while True:
                    chunk = source_file.read(1024 * 1024)
                    if not chunk:
                        break

                    written = snapshot_file.write(chunk)
                    if written != len(chunk):
                        raise OSError("Incomplete write while staging source video.")

                    digest.update(chunk)
                    size_bytes += written

                snapshot_file.flush()

        return {
            "sha256": digest.hexdigest(),
            "size_bytes": size_bytes,
        }

    def handle_production_task(self, payload):

        campaign_id = payload.get("campaign_id")

        system_campaign_id = payload.get(
            "_system_campaign_id"
        )

        if campaign_id != system_campaign_id:

            raise RuntimeError(
                "Campaign identity verification failed."
            )

        active = self.coordinator.get_active_campaign()

        if (
            active is None
            or active["campaign_id"] != campaign_id
        ):

            raise RuntimeError(
                "Campaign is not authorized for production."
            )

        # Check source authorization.

        if payload.get("source_authorized") is not True:

            raise PermissionError(
                "Source authorization must be confirmed."
            )

        expected_coordinates_version = payload.get(
            "expected_coordinates_version"
        )
        if (
            not isinstance(expected_coordinates_version, int)
            or isinstance(expected_coordinates_version, bool)
            or expected_coordinates_version < 1
        ):
            raise ValueError(
                "A valid expected Production Coordinates version is required."
            )

        # Retrieve the campaign's coordinates.

        saved = self.store.get_current(campaign_id)

        if saved is None:

            raise RuntimeError(
                "Production Coordinates not found."
            )

        if (
            saved.get("campaign_id") != campaign_id
            or saved.get("version_verified") is not True
            or saved.get("version") != expected_coordinates_version
        ):
            raise RuntimeError(
                "Saved Production Coordinates do not match the approved version."
            )

        coordinates = saved["coordinates"]

        if (
            coordinates.get("campaign", {}).get("campaign_id") != campaign_id
            or coordinates.get("coordinates_version")
            != expected_coordinates_version
        ):
            raise RuntimeError(
                "Production Coordinates identity or version is inconsistent."
            )

        analysis = coordinates["analysis"]

        if (
            analysis.get("status") != "ready_for_production"
            or analysis.get("requirements_status")
            != "ready_for_production"
            or analysis.get("media_analysis_status") != "completed"
        ):

            raise RuntimeError(
                "Campaign is not approved for production."
            )

        if coordinates["source"]["available"] is not True:

            raise RuntimeError(
                "Campaign source material is unavailable."
            )

        # Source video.

        source = Path(
            payload["source_path"]
        ).expanduser().resolve()

        if not source.is_file():

            raise FileNotFoundError(
                f"Source video not found: {source}"
            )

        source_identity = analysis.get("source_identity")
        if not isinstance(source_identity, dict):
            raise RuntimeError(
                "Production Coordinates do not contain a verified source identity."
            )

        try:
            recorded_source_path = Path(
                source_identity["path"]
            ).expanduser().resolve()
        except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
            raise RuntimeError(
                "Production Coordinates contain an invalid source identity path."
            ) from error

        if os.path.normcase(str(recorded_source_path)) != os.path.normcase(
            str(source)
        ):
            raise RuntimeError(
                "The production source path differs from the analyzed source."
            )

        try:
            current_source_identity = self._fingerprint_source(source)
        except OSError as error:
            raise RuntimeError(
                "The analyzed source video is no longer readable."
            ) from error

        if (
            current_source_identity["sha256"] != source_identity.get("sha256")
            or current_source_identity["size_bytes"]
            != source_identity.get("size_bytes")
        ):
            raise RuntimeError(
                "The source video changed after Campaign Analyst analysis."
            )

        # Read production specifications.

        output = coordinates["output"]

        width, height = self._parse_resolution(
            output["resolution"]
        )

        self._validate_aspect_ratio(
            width,
            height,
            output["aspect_ratio"]
        )

        minimum = output["min_duration_seconds"]

        maximum = output["max_duration_seconds"]

        maximum_clips = output["max_clips_per_source"]

        source_analysis = analysis.get("source_analysis")
        source_duration = (
            source_analysis.get("duration_seconds")
            if isinstance(source_analysis, dict)
            else None
        )
        if (
            isinstance(source_duration, bool)
            or not isinstance(source_duration, (int, float))
            or not isfinite(source_duration)
            or source_duration <= 0
        ):
            raise ValueError(
                "Production Coordinates contain no valid inspected source duration."
            )

        segments = coordinates["analysis"].get("recommendations")

        if not isinstance(segments, list) or not segments:
            raise ValueError(
                "Production Coordinates contain no clip recommendations."
            )

        if len(segments) > maximum_clips:
            raise ValueError(
                "Number of recommended clips exceeds campaign limits."
            )

        # Validate every segment before editing.

        validated_segments = []

        for index, segment in enumerate(segments, start=1):

            start = segment.get("start_seconds")
            duration = segment.get("duration_seconds")

            if (
                isinstance(start, bool)
                or not isinstance(start, (int, float))
                or not isfinite(start)
                or start < 0
            ):

                raise ValueError(
                    f"Invalid start time for clip {index}."
                )

            if (
                isinstance(duration, bool)
                or not isinstance(duration, (int, float))
                or not isfinite(duration)
            ):

                raise ValueError(
                    f"Invalid duration for clip {index}."
                )

            if duration < minimum or duration > maximum:

                raise ValueError(
                    f"Clip {index} violates campaign duration limits."
                )

            if start + duration > source_duration:
                raise ValueError(
                    f"Clip {index} ends beyond the inspected source duration."
                )

            validated_segments.append({
                "start_seconds": start,
                "duration_seconds": duration
            })

        # Prepare output directory.

        if payload.get("output_dir"):

            output_dir = Path(
                payload["output_dir"]
            ).expanduser().resolve()

        else:

            safe_name = re.sub(
                r"[^a-zA-Z0-9_-]+",
                "_",
                active["campaign_key"]
            )

            output_dir = (
                self.project_root
                / "media"
                / "output"
                / "drafts"
                / safe_name
                / uuid.uuid4().hex[:8]
            )

        output_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        # Render from a private snapshot so external changes to the source
        # cannot affect clips while the production task is running.
        generated_clips = []
        try:
            staging_directory = tempfile.TemporaryDirectory(
                prefix="ai_clipping_source_"
            )
        except OSError as error:
            raise RuntimeError(
                "Could not allocate temporary storage for the private source snapshot."
            ) from error

        with staging_directory as staging_dir:
            staged_source = Path(staging_dir) / source.name
            try:
                staged_identity = self._copy_source_snapshot(
                    source,
                    staged_source
                )
            except OSError as error:
                raise RuntimeError(
                    "Could not create the private source snapshot; verify that "
                    "temporary storage has enough free space and is writable."
                ) from error

            if (
                staged_identity["sha256"] != source_identity.get("sha256")
                or staged_identity["size_bytes"] != source_identity.get("size_bytes")
            ):
                raise RuntimeError(
                    "The source video changed while its production snapshot was created."
                )

            if self.editor is None:
                self.editor = VideoEditor()

            for index, segment in enumerate(validated_segments, start=1):
                output_path = output_dir / f"clip_{index:03d}.mp4"
                result = self.editor.create_clip(
                    source_path=staged_source,
                    output_path=output_path,
                    start_seconds=segment["start_seconds"],
                    duration_seconds=segment["duration_seconds"],
                    width=width,
                    height=height
                )

                if not isinstance(result, dict):
                    raise RuntimeError(
                        f"Video Editor returned a malformed result for clip {index}."
                    )
                result_path = result.get("output_path")
                if (
                    not isinstance(result_path, (str, os.PathLike))
                    or not str(result_path).strip()
                ):
                    raise RuntimeError(
                        f"Video Editor returned no valid output_path for clip {index}."
                    )

                video = result.get("video")
                if not isinstance(video, dict):
                    raise RuntimeError(
                        f"Video Editor returned no video metadata for clip {index}."
                    )

                duration = video.get("duration_seconds")
                if (
                    isinstance(duration, bool)
                    or not isinstance(duration, (int, float))
                    or not isfinite(duration)
                ):
                    raise RuntimeError(
                        f"Video Editor returned an invalid video.duration_seconds for clip {index}."
                    )

                video_stream = video.get("video") if isinstance(video, dict) else None
                if not isinstance(video_stream, dict):
                    raise RuntimeError(
                        f"Video Editor returned no video.video metadata for clip {index}."
                    )
                resolution = video_stream.get("resolution")
                if not isinstance(resolution, str) or not resolution.strip():
                    raise RuntimeError(
                        f"Video Editor returned an invalid video.video.resolution for clip {index}."
                    )

                has_audio = video.get("has_audio")
                if not isinstance(has_audio, bool):
                    raise RuntimeError(
                        f"Video Editor returned an invalid video.has_audio for clip {index}."
                    )

                generated_clips.append({
                    "clip_number": index,
                    "output_path": str(result_path),
                    "duration_seconds": duration,
                    "resolution": resolution,
                    "has_audio": has_audio
                })

        print(
            f"\n[VIDEO EDITOR] "
            f"Generated {len(generated_clips)} clip(s)."
        )

        return {

            "campaign_id": campaign_id,

            "coordinates_version": saved["version"],

            "status": "drafts_generated",

            "clips_generated": len(generated_clips),

            "output_directory": str(output_dir),

            "clips": generated_clips

        }
