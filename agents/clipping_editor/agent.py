import re
import uuid

from pathlib import Path
from math import gcd

from core.orchestration.campaign_coordinator import CampaignCoordinator
from core.production_coordinates_store import ProductionCoordinatesStore
from core.media.video_editor import VideoEditor


class VideoProducer:

    NAME = "video_producer"

    def __init__(self, coordinator):

        self.coordinator = coordinator

        self.store = ProductionCoordinatesStore(
            coordinator.db_path
        )

        self.editor = VideoEditor()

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
        segments,
        source_authorized,
        output_dir=None
    ):

        return self.coordinator.submit_agent_task(

            campaign_id=campaign_id,

            agent_name=self.NAME,

            task_type="produce_video_clips",

            payload={

                "campaign_id": campaign_id,

                "source_path": str(source_path),

                "segments": segments,

                "source_authorized": source_authorized,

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

        # Retrieve the campaign's coordinates.

        saved = self.store.get_current(campaign_id)

        if saved is None:

            raise RuntimeError(
                "Production Coordinates not found."
            )

        coordinates = saved["coordinates"]

        if coordinates["analysis"]["status"] != "ready_for_production":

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

        segments = payload.get("segments")

        if not isinstance(segments, list) or not segments:

            raise ValueError(
                "At least one video segment is required."
            )

        if len(segments) > maximum_clips:

            raise ValueError(
                "Number of requested clips exceeds campaign limits."
            )

        # Validate every segment before editing.

        validated_segments = []

        for index, segment in enumerate(segments, start=1):

            start = segment.get("start_seconds")
            duration = segment.get("duration_seconds")

            if (
                isinstance(start, bool)
                or not isinstance(start, (int, float))
            ):

                raise ValueError(
                    f"Invalid start time for clip {index}."
                )

            if (
                isinstance(duration, bool)
                or not isinstance(duration, (int, float))
            ):

                raise ValueError(
                    f"Invalid duration for clip {index}."
                )

            if duration < minimum or duration > maximum:

                raise ValueError(
                    f"Clip {index} violates campaign duration limits."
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

        # Produce clips.

        generated_clips = []

        for index, segment in enumerate(
            validated_segments,
            start=1
        ):

            output_path = (
                output_dir
                / f"clip_{index:03d}.mp4"
            )

            result = self.editor.create_clip(

                source_path=source,

                output_path=output_path,

                start_seconds=segment["start_seconds"],

                duration_seconds=segment["duration_seconds"],

                width=width,

                height=height

            )

            generated_clips.append({

                "clip_number": index,

                "output_path": result["output_path"],

                "duration_seconds": (
                    result["video"]["duration_seconds"]
                ),

                "resolution": (
                    result["video"]["video"]["resolution"]
                ),

                "has_audio": (
                    result["video"]["has_audio"]
                )

            })

        print(
            f"\n[VIDEO PRODUCER] "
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