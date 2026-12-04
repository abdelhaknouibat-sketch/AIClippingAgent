import json

from pathlib import Path
from tempfile import TemporaryDirectory

from core.orchestration.campaign_coordinator import CampaignCoordinator
from core.production_coordinates_store import ProductionCoordinatesStore
from agents.campaign_analyst.agent import CampaignAnalyst


def main():

    print("\n=== CAMPAIGN ANALYST TEST ===\n")

    source = Path(
        "sample_data/simulated_campaigns/campaigns.json"
    )

    with source.open("r", encoding="utf-8-sig") as file:
        source_campaigns = json.load(file)

    complete = source_campaigns[0]
    incomplete = source_campaigns[2]

    database_folder = Path("data/database").resolve()

    with TemporaryDirectory(
        prefix="analyst_test_",
        dir=database_folder
    ) as temp_dir:

        database = Path(temp_dir) / "test.sqlite3"

        system = CampaignCoordinator(database)

        analyst = CampaignAnalyst(system)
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

        store = ProductionCoordinatesStore(database)

        # Analyze complete campaign.

        active = system.start_next_campaign()

        assert active["campaign_key"] == "SIM-001"

        task_id = analyst.submit_analysis_task(
            active["campaign_id"]
        )

        result = system.run_agent_task(
            active["campaign_id"],
            task_id
        )

        assert result["status"] == "completed"

        report = result["result"]

        assert report["status"] == "ready_for_production"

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
            active["campaign_id"]
        )

        result = system.run_agent_task(
            active["campaign_id"],
            task_id
        )

        assert result["status"] == "completed"

        report = result["result"]

        assert report["status"] == "needs_review"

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