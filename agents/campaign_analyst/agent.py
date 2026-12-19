import json

from pathlib import Path

from core.orchestration.campaign_coordinator import CampaignCoordinator
from core.production_coordinates_store import ProductionCoordinatesStore


class CampaignAnalyst:

    NAME = "campaign_analyst"



    def __init__(self, coordinator: CampaignCoordinator):
        self.coordinator = coordinator
        self.store = ProductionCoordinatesStore(
            coordinator.database_connections
        )

    # =================================================
    # AGENT REGISTRATION
    # =================================================

    def register(self):

        self.coordinator.register_agent(
            name=self.NAME,
            description=(
                "Discovers and evaluates campaign opportunities, "
                "checks campaign requirements, and submits "
                "suitable campaigns to the waiting queue."
            ),
            handler=self.handle_task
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
    # =================================================
    # CAMPAIGN DISCOVERY
    # =================================================

    def submit_discovery_task(self, source_file):

        return self.coordinator.orchestrator.submit_task(
            agent_name=self.NAME,
            task_type="discover_campaigns",
            payload={
                "source_file": str(source_file)
            }
        )

    def handle_discovery_task(self, payload):

        source_file = payload.get("source_file")

        if not source_file:
            raise ValueError("Source file was not provided.")

        return self.discover_from_file(source_file)

    def discover_from_file(self, source_file):

        path = Path(source_file).expanduser()

        if not path.is_file():
            raise FileNotFoundError(
                f"Campaign source file not found: {path}"
            )

        with path.open("r", encoding="utf-8-sig") as file:
            campaigns = json.load(file)

        if not isinstance(campaigns, list):
            raise ValueError(
                "Campaign source must contain a JSON list."
            )

        added = 0
        duplicates = 0
        rejected = []

        for index, campaign in enumerate(campaigns):

            try:
                self._validate_campaign(campaign)

                result = self.coordinator.discover_campaign(
                    campaign_key=campaign["campaign_key"],
                    platform=campaign["platform"],
                    title=campaign["title"],
                    campaign_url=campaign.get("campaign_url"),
                    details=campaign["details"]
                )

                if result["created"]:
                    added += 1
                else:
                    duplicates += 1

            except (ValueError, TypeError) as error:

                rejected.append({
                    "item": index + 1,
                    "reason": str(error)
                })

        report = {
            "source": str(path),
            "total_candidates": len(campaigns),
            "added_to_queue": added,
            "duplicates": duplicates,
            "rejected": len(rejected),
            "rejection_details": rejected
        }

        print("\n[CAMPAIGN ANALYST] Discovery completed.")
        print(f"Candidates: {len(campaigns)}")
        print(f"Added: {added}")
        print(f"Duplicates: {duplicates}")
        print(f"Rejected: {len(rejected)}")

        return report

    @staticmethod
    def _validate_campaign(campaign):

        if not isinstance(campaign, dict):
            raise TypeError(
                "Campaign entry must be a dictionary."
            )

        required_fields = [
            "campaign_key",
            "platform",
            "title",
            "details"
        ]

        for field in required_fields:

            if not campaign.get(field):
                raise ValueError(
                    f"Missing required field: {field}"
                )

        details = campaign["details"]

        if not isinstance(details, dict):
            raise TypeError(
                "Campaign details must be a dictionary."
            )

        if details.get("source_material_available") is not True:
            raise ValueError("Source material is unavailable.")

        if details.get("brief_available") is not True:
            raise ValueError("Campaign brief is unavailable.")

        platforms = details.get("supported_platforms")

        if not isinstance(platforms, list) or not platforms:
            raise ValueError(
                "No supported publishing platforms identified."
            )
    
    # =================================================
    # TASK HANDLER
    # =================================================
    def handle_task(self, payload):

        task_type = payload.get("_system_task_type")

        if task_type == "discover_campaigns":
            return self.handle_discovery_task(payload)

        if task_type == "analyze_campaign":
            return self.handle_analysis_task(payload)

        raise ValueError(
            f"Unsupported Campaign Analyst task: {task_type}"
        )

    def handle_analysis_task(self, payload):

        campaign_id = payload.get("campaign_id")
        system_campaign_id = payload.get("_system_campaign_id")

        if campaign_id != system_campaign_id:
            raise RuntimeError("Campaign identity verification failed.")

        active = self.coordinator.get_active_campaign()

        if active is None or active["campaign_id"] != campaign_id:
            raise RuntimeError("Campaign is not authorized for analysis.")

        coordinates = self.analyze_campaign(active)
        analysis = coordinates["analysis"]

        requirements_status = analysis["status"]
        analysis["requirements_status"] = requirements_status
        analysis["media_analysis_status"] = "not_run"
        analysis["media_analysis_reason"] = None
        analysis["recommendation_count"] = 0
        analysis["recommendations"] = []

        # Media analysis belongs to VideoProducer.
        # Keep the overall status pending until media analysis completes.
        analysis["status"] = "needs_review"

        version = self.store.save(
            campaign_id=campaign_id,
            coordinates=coordinates,
            created_by=self.NAME
        )

        if requirements_status != "ready_for_production":
            self.coordinator.pause_campaign(campaign_id)
            print("[CAMPAIGN ANALYST] Requirements need review. Campaign paused.")
        else:
            print("[CAMPAIGN ANALYST] Requirements passed. Awaiting VideoProducer.")

        report = {
            "campaign_id": campaign_id,
            "coordinates_version": version,
            "status": analysis["status"],
            "unknown_requirements": analysis["unknown_requirements"],
            "blocking_issues": analysis["blocking_issues"],
            "requirements_status": requirements_status,
            "media_analysis_status": "not_run",
            "media_analysis_reason": None,
            "recommendation_count": 0
        }

        print("\n[CAMPAIGN ANALYST] Requirements analysis completed.")
        print(f"Requirements: {requirements_status}")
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

        # SOURCE AVAILABILITY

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

        if (
            not isinstance(source_reference, str)
            or not source_reference.strip()
        ):

            source_reference = None

            unknown.append("Source material reference")

            blockers.append(
                "A valid source material reference is required."
            )

        # CAMPAIGN BRIEF

        brief_available = details.get("brief_available")

        if brief_available is not True:

            unknown.append("Campaign brief availability")

            blockers.append(
                "A complete campaign brief is not confirmed."
            )

        # REQUIREMENTS

        output_rules = read_section("output")
        editing_rules = read_section("editing")
        publishing_rules = read_section("publishing")
        submission_rules = read_section("submission")

        if not isinstance(details.get("requirements"), dict):

            unknown.append("Campaign requirements")

            blockers.append(
                "Campaign requirements section is missing."
            )

        # OUTPUT SPECIFICATIONS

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

        # EDITING REQUIREMENTS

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

        # PUBLISHING REQUIREMENTS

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

        # SUBMISSION REQUIREMENTS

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

        if "deadline" not in submission_rules:

            unknown.append("Submission deadline")

        deadline = submission_rules.get("deadline")

        if deadline is not None and not isinstance(deadline, str):

            unknown.append("Submission deadline")

            blockers.append(
                "Invalid submission deadline."
            )

            deadline = None

        submission = {

            "method": submission_method,

            "draft_approval_required": approval_required,

            "deadline": deadline

        }

        # FINAL COORDINATES

        status = (
            "ready_for_production"
            if not unknown and not blockers
            else "needs_review"
        )

        return {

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

    # =================================================
    # =================================================

