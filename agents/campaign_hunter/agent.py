import json

from pathlib import Path
from typing import Any

from core.orchestration.campaign_coordinator import CampaignCoordinator


class CampaignHunter:

    NAME = "campaign_hunter"

    def __init__(self, coordinator: CampaignCoordinator):

        self.coordinator = coordinator

    def register(self):

        self.coordinator.register_agent(
            name=self.NAME,
            description=(
                "Discovers campaign opportunities, performs "
                "initial screening and submits suitable "
                "campaigns to the waiting queue."
            ),
            handler=self.handle_discovery_task
        )

    def handle_discovery_task(
        self,
        payload: dict[str, Any]
    ):

        source_file = payload.get("source_file")

        if not source_file:
            raise ValueError("Source file was not provided.")

        return self.discover_from_file(source_file)

    def submit_discovery_task(self, source_file):

        return self.coordinator.orchestrator.submit_task(
            agent_name=self.NAME,
            task_type="discover_campaigns",
            payload={
                "source_file": str(source_file)
            }
        )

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

        print("\n[CAMPAIGN HUNTER] Discovery completed.")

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

            raise ValueError(
                "Source material is unavailable."
            )

        if details.get("brief_available") is not True:

            raise ValueError(
                "Campaign brief is unavailable."
            )

        platforms = details.get("supported_platforms")

        if not isinstance(platforms, list) or not platforms:

            raise ValueError(
                "No supported publishing platforms identified."
            )