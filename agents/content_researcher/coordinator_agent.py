from pathlib import Path

from core.orchestration.campaign_coordinator import CampaignCoordinator
from core.production_coordinates_store import ProductionCoordinatesStore
from agents.content_researcher.agent import ContentResearcherAgent


class ContentResearchCoordinatorAgent:

    NAME = "content_researcher"

    def __init__(
        self,
        coordinator: CampaignCoordinator,
        researcher=None
    ):

        self.coordinator = coordinator

        self.researcher = researcher or ContentResearcherAgent()

        self.coordinates = ProductionCoordinatesStore(
            coordinator.db_path
        )

    def register(self):

        self.coordinator.register_agent(
            name=self.NAME,
            description=(
                "Inspects source videos, transcribes speech, "
                "and recommends timestamped short-form clips."
            ),
            handler=self.handle_research_task
        )

    def submit_research_task(self, campaign_id, source_path):

        return self.coordinator.submit_agent_task(
            campaign_id=campaign_id,
            agent_name=self.NAME,
            task_type="research_source_video",
            payload={
                "campaign_id": campaign_id,
                "source_path": str(source_path)
            }
        )

    def handle_research_task(self, payload):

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
                "Campaign is not authorized for content research."
            )

        source_path = payload.get("source_path")

        if not isinstance(source_path, str) or not source_path.strip():

            raise ValueError(
                "A valid source video path is required."
            )

        if not Path(source_path).is_file():

            raise FileNotFoundError(source_path)

        current = self.coordinates.get_current(campaign_id)

        if current is None:

            raise RuntimeError(
                "Production Coordinates are unavailable."
            )

        if current["status"] != "ready_for_production":

            raise RuntimeError(
                "Campaign requirements are not ready for research."
            )

        output = current["coordinates"]["output"]

        print("\n[CONTENT RESEARCHER] Analysing source video.")

        result = self.researcher.analyze(
            source_path=source_path,
            min_duration_seconds=output["min_duration_seconds"],
            max_duration_seconds=output["max_duration_seconds"],
            max_clips=output["max_clips_per_source"]
        )

        report = {
            "campaign_id": campaign_id,
            "coordinates_version": current["version"],
            **result
        }

        if report["status"] == "needs_review":

            self.coordinator.pause_campaign(campaign_id)

            print(
                "[CONTENT RESEARCHER] Manual review required. "
                "Campaign paused."
            )

        print("\n[CONTENT RESEARCHER] Research completed.")
        print(f"Status: {report['status']}")
        print(
            f"Recommendations: {report['recommendation_count']}"
        )

        return report
