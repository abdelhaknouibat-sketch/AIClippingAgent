import re
import shutil
import uuid

from pathlib import Path
from fractions import Fraction

from core.orchestration.campaign_coordinator import CampaignCoordinator
from core.production_coordinates_store import ProductionCoordinatesStore

from core.media.video_inspector import VideoInspector
from core.media.video_finisher import VideoFinisher


class QualityInspector:

    NAME = "quality_inspector"

    def __init__(self, coordinator):

        self.coordinator = coordinator

        self.store = ProductionCoordinatesStore(
            coordinator.database_connections
        )

        self.inspector = None
        self.finisher = None

        self.project_root = Path(__file__).resolve().parents[2]

    def register(self):

        self.coordinator.register_agent(
            name=self.NAME,
            description=(
                "Inspects campaign videos, applies required "
                "text overlays and prepares final videos "
                "for human approval."
            ),
            handler=self.handle_quality_task
        )

    def submit_quality_task(self, campaign_id, clips):

        return self.coordinator.submit_agent_task(

            campaign_id=campaign_id,

            agent_name=self.NAME,

            task_type="inspect_and_finish_videos",

            payload={
                "campaign_id": campaign_id,
                "clips": clips
            }

        )

    def _technical_check(self, video_path, coordinates):

        information = self.inspector.inspect(video_path)

        video = information["video"]
        output = coordinates["output"]

        width, height = map(
            int,
            output["resolution"].split("x")
        )

        expected_ratio = Fraction(
            output["aspect_ratio"].replace(":", "/")
        )

        actual_ratio = Fraction(
            video["width"],
            video["height"]
        )

        duration = information["duration_seconds"]

        minimum = output["min_duration_seconds"]
        maximum = output["max_duration_seconds"]

        checks = {

            "duration": {
                "passed": (
                    duration is not None
                    and minimum - 0.25 <= duration <= maximum + 0.25
                ),
                "actual": duration
            },

            "resolution": {
                "passed": (
                    video["width"] == width
                    and video["height"] == height
                ),
                "actual": video["resolution"],
                "expected": output["resolution"]
            },

            "aspect_ratio": {
                "passed": actual_ratio == expected_ratio,
                "actual": str(actual_ratio),
                "expected": str(expected_ratio)
            }

        }

        return {
            "checks": checks,
            "passed": all(
                item["passed"]
                for item in checks.values()
            ),
            "information": information
        }

    def handle_quality_task(self, payload):

        if self.inspector is None:
            self.inspector = VideoInspector()
        if self.finisher is None:
            self.finisher = VideoFinisher()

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
            or active["status"] != "active"
        ):
            raise RuntimeError(
                "Campaign is not authorized for inspection."
            )

        saved = self.store.get_current(campaign_id)

        if saved is None:
            raise RuntimeError(
                "Production Coordinates not found."
            )

        coordinates = saved["coordinates"]

        if coordinates["analysis"]["status"] != "ready_for_production":
            raise RuntimeError(
                "Campaign requirements are not approved."
            )

        clips = payload.get("clips")

        if not isinstance(clips, list) or not clips:
            raise ValueError("No videos supplied.")

        output = coordinates["output"]

        if len(clips) > output["max_clips_per_source"]:
            raise ValueError(
                "Clip count exceeds campaign limits."
            )

        editing = coordinates["editing"]

        required_text = editing["required_text"]

        if not all(isinstance(item, str) for item in required_text):
            raise ValueError("Invalid required text.")

        overlay_text = "\n".join(required_text)

        safe_campaign = re.sub(
            r"[^a-zA-Z0-9_-]+",
            "_",
            active["campaign_key"]
        )

        run_id = uuid.uuid4().hex[:8]

        output_directory = (
            self.project_root
            / "media"
            / "output"
            / "final"
            / safe_campaign
            / run_id
        )

        output_directory.mkdir(
            parents=True,
            exist_ok=True
        )

        reports = []
        final_clips = []

        for index, clip in enumerate(clips, start=1):

            report = {
                "clip_number": index,
                "status": "pending",
                "checks": {},
                "finishing": {}
            }

            try:

                source = Path(
                    clip["output_path"]
                ).expanduser().resolve()

                if not source.is_file():
                    raise FileNotFoundError(
                        f"Video not found: {source}"
                    )

                # Initial technical inspection.

                initial = self._technical_check(
                    source,
                    coordinates
                )

                report["checks"]["initial"] = initial["checks"]

                if not initial["passed"]:

                    report["status"] = "technical_failed"

                    reports.append(report)
                    continue

                # Prepare final output.

                final_path = (
                    output_directory
                    / f"clip_{index:03d}_final.mp4"
                )

                # Apply campaign-required text.

                if overlay_text:

                    self.finisher.add_text_overlay(

                        source_path=source,

                        output_path=final_path,

                        text=overlay_text,

                        position="bottom",

                        color="white",

                        box=True

                    )

                    report["finishing"]["required_text"] = {
                        "applied": True,
                        "text": required_text
                    }

                else:

                    shutil.copy2(source, final_path)

                    report["finishing"]["required_text"] = {
                        "applied": False,
                        "reason": "No mandatory text specified."
                    }

                # Final technical inspection.

                final_check = self._technical_check(
                    final_path,
                    coordinates
                )

                report["checks"]["final"] = final_check["checks"]

                if not final_check["passed"]:

                    report["status"] = "final_technical_failed"
                    reports.append(report)
                    continue

                report["status"] = "technical_passed"
                report["final_path"] = str(final_path)

                final_clips.append({
                    "clip_number": index,
                    "output_path": str(final_path)
                })

            except Exception as error:

                report["status"] = "finishing_failed"
                report["error"] = str(error)

            reports.append(report)

        # Identify requirements requiring further review.

        manual_review = []

        if editing["captions_required"]:
            manual_review.append(
                "Verify captions, accuracy and synchronization."
            )

        if editing["hook_required"]:
            manual_review.append(
                "Verify the opening hook."
            )

        if editing["cta_required"]:
            manual_review.append(
                "Verify that the required CTA exists and is correctly worded."
            )

        if editing["prohibited_content"]:
            manual_review.append(
                "Check prohibited content."
            )

        if editing["music_policy"]:
            manual_review.append(
                "Verify music licensing and campaign policy."
            )

        if editing["required_effects"]:
            manual_review.append(
                "Required effects need implementation or verification."
            )

        if required_text:
            manual_review.append(
                "Visually verify required text legibility and placement."
            )

        failed = sum(
            report["status"] != "technical_passed"
            for report in reports
        )

        result = {

            "campaign_id": campaign_id,

            "coordinates_version": saved["version"],

            "status": (
                "technical_failed"
                if failed
                else "needs_human_review"
            ),

            "clips_inspected": len(reports),

            "clips_passed": len(final_clips),

            "clips_failed": failed,

            "clip_reports": reports,

            "final_clips": final_clips,

            "manual_review_required": manual_review,

            "publishing_authorized": False

        }

        print("\n[QUALITY INSPECTOR] Inspection completed.")

        print(f"Clips inspected: {len(reports)}")
        print(f"Final clips produced: {len(final_clips)}")
        print(f"Failed clips: {failed}")
        print("Human approval required before publishing.")

        return result
