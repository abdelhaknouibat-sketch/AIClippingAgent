import json

from pathlib import Path
from tempfile import TemporaryDirectory

from core.database import DatabaseConnections, create_new_database
from core.orchestration.campaign_coordinator import CampaignCoordinator
from core.production_coordinates_store import ProductionCoordinatesStore
from agents.campaign_analyst.agent import CampaignAnalyst


class FakeMediaAnalyzer:

    def analyze(self, **settings):
        duration = settings["min_duration_seconds"]
        return {
            "status": "completed",
            "reason": None,
            "source": {"duration_seconds": 60},
            "transcription": {"text": "Test transcript"},
            "recommendation_count": 1,
            "recommendations": [{
                "start_seconds": 1,
                "end_seconds": 1 + duration,
                "duration_seconds": duration,
                "transcript": "Test transcript",
                "score": 50,
                "reasons": ["Test recommendation"],
                "visual_evidence": [],
                "visual_analysis_status": "frames_extracted_not_interpreted"
            }],
            "review_item_count": 0,
            "review_items": [],
            "research_method": "test_media_analyzer"
        }


def main():

    print("\n=== CAMPAIGN ANALYST TEST ===\n")

    source = Path(
        "sample_data/simulated_campaigns/campaigns.json"
    )

    with source.open("r", encoding="utf-8-sig") as file:
        source_campaigns = json.load(file)

    complete = source_campaigns[0]
    incomplete = source_campaigns[2]

    with TemporaryDirectory(
        prefix="analyst_test_"
    ) as temp_dir:

        temp_path = Path(temp_dir).resolve()
        database = (temp_path / "test.sqlite3").resolve()
        source_video = temp_path / "test-source.mp4"
        source_video.write_bytes(b"synthetic test source")

        create_new_database(database)

        system = CampaignCoordinator(DatabaseConnections(database))

        analyst = CampaignAnalyst(system)
        analyst.analyze_source = FakeMediaAnalyzer().analyze
        analyst.register()

        # Register complete campaign.

        system.discover_campaign(
            complete["campaign_key"],
            complete["platform"],
            complete["title"],
            complete["campaign_url"],
            complete["details"]
        )

        # Register incomplete campaign.

        system.discover_campaign(
            incomplete["campaign_key"],
            incomplete["platform"],
            incomplete["title"],
            incomplete["campaign_url"],
            incomplete["details"]
        )

        print("STEP 1: Two campaigns registered.")

        store = ProductionCoordinatesStore(system.database_connections)

        # Analyze complete campaign.

        active = system.start_next_campaign()

        assert active["campaign_key"] == "SIM-001"

        task_id = analyst.submit_analysis_task(
            active["campaign_id"],
            source_path=source_video
        )

        result = system.run_agent_task(
            active["campaign_id"],
            task_id
        )

        assert result["status"] == "completed"

        report = result["result"]

        assert report["status"] == "ready_for_production"
        assert report["requirements_status"] == "ready_for_production"
        assert report["media_analysis_status"] == "completed"

        saved = store.get_current(active["campaign_id"])

        assert saved is not None
        assert saved["version"] == 1

        print("PASS: Complete campaign analyzed successfully.")

        print("PASS: Production Coordinates saved.")

        system.complete_campaign(active["campaign_id"])

        # Analyze incomplete campaign.

        active = system.start_next_campaign()

        assert active["campaign_key"] == "SIM-003"

        task_id = analyst.submit_analysis_task(
            active["campaign_id"],
            source_path=source_video
        )

        result = system.run_agent_task(
            active["campaign_id"],
            task_id
        )

        assert result["status"] == "completed"

        report = result["result"]

        assert report["status"] == "needs_review"
        assert report["requirements_status"] == "needs_review"
        assert report["media_analysis_status"] == "not_run"

        print("PASS: Incomplete campaign identified.")

        # Verify automatic pause.

        current = system.get_active_campaign()

        assert current["status"] == "paused"

        print("PASS: Campaign automatically paused.")

        # Verify production is blocked.

        try:

            system.submit_agent_task(
                active["campaign_id"],
                "campaign_analyst",
                "unauthorized_test",
                {}
            )

            raise AssertionError(
                "Paused campaign accepted a production task."
            )

        except RuntimeError:

            print("PASS: Production tasks blocked.")

        # Verify the next campaign cannot start.

        next_campaign = system.start_next_campaign()

        assert next_campaign is None

        print("PASS: Execution lock retained.")

        print("\n=== FINAL RESULTS ===")

        print("Complete campaign: READY FOR PRODUCTION")
        print("Incomplete campaign: NEEDS REVIEW")
        print("Automatic pause: PASSED")
        print("Production protection: PASSED")
        print("Queue protection: PASSED")

        print("\nALL CAMPAIGN ANALYST TESTS PASSED.")


if __name__ == "__main__":
    main()
