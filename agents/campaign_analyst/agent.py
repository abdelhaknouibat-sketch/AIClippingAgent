import math
from typing import Any

from collections.abc import Mapping

from core.orchestration.campaign_coordinator import CampaignCoordinator
from core.production_coordinates_store import ProductionCoordinatesStore


class CampaignAnalyst:

    NAME = "campaign_analyst"

    def __init__(self, coordinator: CampaignCoordinator):

        self.coordinator = coordinator

        self.store = ProductionCoordinatesStore(
            coordinator.db_path
        )

    def register(self):

        self.coordinator.register_agent(
            name=self.NAME,
            description=(
                "Analyses campaign conditions and generates "
                "validated Production Coordinates for Agent 3."
            ),
            handler=self.handle_analysis_task
        )

    def submit_analysis_task(self, campaign_id):

        return self.coordinator.submit_agent_task(
            campaign_id=campaign_id,
            agent_name=self.NAME,
            task_type="analyze_campaign",
            payload={
                "campaign_id": campaign_id
            }
        )

    def handle_analysis_task(self, payload):

        campaign_id = payload.get("campaign_id")

        system_campaign_id = payload.get(
            "_system_campaign_id"
        )

        if campaign_id != system_campaign_id:

            raise RuntimeError(
                "Campaign identity verification failed."
            )

        active = self.coordinator.get_active_campaign()

        if active is None or active["campaign_id"] != campaign_id:

            raise RuntimeError(
                "Campaign is not authorized for analysis."
            )

        coordinates = self.analyze_campaign(active)

        version = self.store.save(
            campaign_id=campaign_id,
            coordinates=coordinates,
            created_by=self.NAME
        )

        if coordinates["analysis"]["status"] == "needs_review":

            self.coordinator.pause_campaign(campaign_id)

            print(
                "[CAMPAIGN ANALYST] Review required. "
                "Campaign paused."
            )

        report = {
            "campaign_id": campaign_id,
            "coordinates_version": version,
            "status": coordinates["analysis"]["status"],
            "unknown_requirements": (
                coordinates["analysis"]["unknown_requirements"]
            ),
            "blocking_issues": (
                coordinates["analysis"]["blocking_issues"]
            )
        }

        print("\n[CAMPAIGN ANALYST] Analysis completed.")
        print(f"Status: {report['status']}")
        print(f"Coordinates version: {version}")

        return report

    def analyze_campaign(self, campaign):

        details = campaign.get("details", {})

        if not isinstance(details, dict):
            details = {}

        unknown = []
        blockers = []

        def read_section(name):

            section = details.get("requirements")

            if not isinstance(section, dict):
                return {}

            value = section.get(name)

            if not isinstance(value, dict):
                return {}

            return value

        def read_value(section, key, label, expected_type):

            value = section.get(key)

            if expected_type == int:

                valid = (
                    isinstance(value, int)
                    and not isinstance(value, bool)
                    and value > 0
                )

            elif expected_type == list:

                valid = (
                    isinstance(value, list)
                    and all(isinstance(item, str) for item in value)
                )

            else:

                valid = isinstance(value, expected_type)

            if not valid:

                unknown.append(label)

                if key not in section or value is None:

                    blockers.append(
                        f"Missing requirement: {label}"
                    )

                else:

                    blockers.append(
                        f"Invalid requirement: {label}"
                    )

                if expected_type == list:
                    return []

                return None

            return value

        # -------------------------------------------------
        # SOURCE ANALYSIS
        # -------------------------------------------------

        source_available = (
            details.get("source_material_available") is True
        )

        source_reference = details.get(
            "source_material_reference"
        )

        if "source_material_available" not in details:

            unknown.append("Source material availability")
            blockers.append(
                "Source material availability is not confirmed."
            )

        elif not source_available:

            blockers.append(
                "Source material is unavailable or unconfirmed."
            )

        if not isinstance(source_reference, str) or not source_reference.strip():

            source_reference = None

            unknown.append("Source material reference")

            blockers.append(
                "A valid source material reference is required."
            )

        # -------------------------------------------------
        # CAMPAIGN BRIEF
        # -------------------------------------------------

        brief_available = details.get("brief_available")

        if brief_available is not True:

            unknown.append("Campaign brief availability")

            blockers.append(
                "A complete campaign brief is not confirmed."
            )

        # -------------------------------------------------
        # REQUIREMENTS
        # -------------------------------------------------

        output_rules = read_section("output")
        editing_rules = read_section("editing")
        publishing_rules = read_section("publishing")
        submission_rules = read_section("submission")

        if not isinstance(details.get("requirements"), dict):

            unknown.append("Campaign requirements")
            blockers.append(
                "Campaign requirements section is missing."
            )

        # -------------------------------------------------
        # OUTPUT SPECIFICATIONS
        # -------------------------------------------------

        output = {

            "aspect_ratio": read_value(
                output_rules,
                "aspect_ratio",
                "Output aspect ratio",
                str
            ),

            "min_duration_seconds": read_value(
                output_rules,
                "min_duration_seconds",
                "Minimum video duration",
                int
            ),

            "max_duration_seconds": read_value(
                output_rules,
                "max_duration_seconds",
                "Maximum video duration",
                int
            ),

            "resolution": read_value(
                output_rules,
                "resolution",
                "Video resolution",
                str
            ),

            "max_clips_per_source": read_value(
                output_rules,
                "max_clips_per_source",
                "Maximum clips per source",
                int
            )

        }

        minimum = output["min_duration_seconds"]
        maximum = output["max_duration_seconds"]

        if (
            minimum is not None
            and maximum is not None
            and minimum > maximum
        ):

            blockers.append(
                "Minimum duration exceeds maximum duration."
            )

        # -------------------------------------------------
        # EDITING REQUIREMENTS
        # -------------------------------------------------

        editing = {

            "style": read_value(
                editing_rules,
                "style",
                "Editing style",
                str
            ),

            "captions_required": read_value(
                editing_rules,
                "captions_required",
                "Caption requirement",
                bool
            ),

            "hook_required": read_value(
                editing_rules,
                "hook_required",
                "Opening hook requirement",
                bool
            ),

            "cta_required": read_value(
                editing_rules,
                "cta_required",
                "CTA requirement",
                bool
            ),

            "required_text": read_value(
                editing_rules,
                "required_text",
                "Mandatory text",
                list
            ),

            "prohibited_content": read_value(
                editing_rules,
                "prohibited_content",
                "Prohibited content",
                list
            ),

            "music_policy": read_value(
                editing_rules,
                "music_policy",
                "Music policy",
                str
            ),

            "required_effects": read_value(
                editing_rules,
                "required_effects",
                "Required effects",
                list
            )

        }

        # -------------------------------------------------
        # PUBLISHING REQUIREMENTS
        # -------------------------------------------------

        publishing = {

            "platforms": read_value(
                publishing_rules,
                "platforms",
                "Publishing platforms",
                list
            ),

            "caption_required": read_value(
                publishing_rules,
                "caption_required",
                "Publishing caption requirement",
                bool
            ),

            "hashtags_required": read_value(
                publishing_rules,
                "hashtags_required",
                "Hashtag requirement",
                bool
            )

        }

        # -------------------------------------------------
        # SUBMISSION REQUIREMENTS
        # -------------------------------------------------

        submission_method = read_value(
            submission_rules,
            "method",
            "Submission method",
            str
        )

        approval_required = read_value(
            submission_rules,
            "draft_approval_required",
            "Draft approval requirement",
            bool
        )

        # A null deadline explicitly means no deadline was supplied.

        if "deadline" not in submission_rules:

            unknown.append("Submission deadline")

        deadline = submission_rules.get("deadline")

        if deadline is not None and not isinstance(deadline, str):

            unknown.append("Submission deadline")
            blockers.append("Invalid submission deadline.")
            deadline = None

        submission = {

            "method": submission_method,

            "draft_approval_required": approval_required,

            "deadline": deadline

        }

        # -------------------------------------------------
        # FINAL COORDINATES
        # -------------------------------------------------

        status = (
            "ready_for_production"
            if not unknown and not blockers
            else "needs_review"
        )

        coordinates = {

            "schema_version": "1.0",

            "campaign": {

                "campaign_id": campaign["campaign_id"],

                "campaign_key": campaign["campaign_key"],

                "title": campaign["title"],

                "platform": campaign["platform"]

            },

            "source": {

                "reference": source_reference,

                "available": source_available

            },

            "output": output,

            "editing": editing,

            "publishing": publishing,

            "submission": submission,

            "analysis": {

                "status": status,

                "unknown_requirements": sorted(set(unknown)),

                "blocking_issues": sorted(set(blockers))

            }

        }

        return coordinates

    @staticmethod
    def _validate_settings(
        min_duration_seconds,
        max_duration_seconds,
        max_clips,
        max_gap_seconds,
    ):

        for value, name in [
            (min_duration_seconds, "Minimum duration"),
            (max_duration_seconds, "Maximum duration"),
            (max_gap_seconds, "Maximum speech gap"),
        ]:

            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or (
                    isinstance(value, float)
                    and not math.isfinite(value)
                )
                or value < 0
            ):

                raise ValueError(
                    f"{name} must be a valid non-negative number."
                )

        if min_duration_seconds <= 0:

            raise ValueError(
                "Minimum duration must be positive."
            )

        if max_duration_seconds < min_duration_seconds:

            raise ValueError(
                "Maximum duration cannot be below minimum duration."
            )

        if (
            isinstance(max_clips, bool)
            or not isinstance(max_clips, int)
            or max_clips <= 0
        ):

            raise ValueError(
                "Maximum clips must be a positive integer."
            )

    @staticmethod
    def _normalize_segments(transcription):

        if not isinstance(transcription, Mapping):
            raise ValueError("transcription must be a mapping.")

        normalized = []

        if "segments" not in transcription:
            return normalized

        try:
            segments = iter(transcription["segments"])
        except TypeError as error:
            raise ValueError("segments must be iterable.") from error

        for item in segments:

            if not isinstance(item, Mapping):
                continue

            start = item.get("start_ms")
            end = item.get("end_ms")
            text = item.get("text", "")

            if (
                isinstance(start, bool)
                or not isinstance(start, (int, float))
                or isinstance(end, bool)
                or not isinstance(end, (int, float))
            ):

                continue

            if (
                isinstance(start, float)
                and not math.isfinite(start)
            ) or (
                isinstance(end, float)
                and not math.isfinite(end)
            ):

                continue

            if start < 0 or end <= start:
                continue

            if not isinstance(text, str):
                continue

            text = text.strip()

            if not text:
                continue

            normalized.append({

                "start_seconds": start / 1000,

                "end_seconds": end / 1000,

                "text": text

            })

        return sorted(
            normalized,
            key=lambda item: item["start_seconds"]
        )
