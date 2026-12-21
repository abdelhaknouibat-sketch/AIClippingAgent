import json

from pathlib import Path
from tempfile import TemporaryDirectory

from core.database import DatabaseConnections, create_new_database
from core.orchestration.campaign_coordinator import CampaignCoordinator
from core.production_coordinates_store import ProductionCoordinatesStore
from agents.campaign_analyst.agent import CampaignAnalyst
from core.contracts.production_coordinates import ProductionCoordinatesContract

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
        
        create_new_database(database)

        system = CampaignCoordinator(DatabaseConnections(database))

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

        store = ProductionCoordinatesStore(system.database_connections)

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

        assert report["status"] == "needs_review"
        assert report["requirements_status"] == "ready_for_production"
        assert report["media_analysis_status"] == "not_run"

        saved = store.get_current(active["campaign_id"])

        assert saved is not None
        assert saved["version"] == 1

        # Verify unknown requirements block production readiness.

        invalid_coordinates = saved["coordinates"].copy()
        invalid_coordinates["analysis"] = saved["coordinates"]["analysis"].copy()
        invalid_coordinates["analysis"]["unknown_requirements"] = [
            "Unresolved campaign requirement"
        ]
        invalid_coordinates["analysis"]["status"] = "ready_for_production"

        errors = ProductionCoordinatesContract.validate(
            invalid_coordinates
        )
        
        assert any(
            "unknown requirements" in error.lower()
            for error in errors
        )

        print("PASS: Contract rejects unknown requirements.")
    
        print("PASS: Complete campaign analyzed successfully.")

        print("PASS: Production Coordinates saved.")

        # Test Campaign Analyst media-analysis coordinate updates.

        original_requirements = saved["coordinates"]["output"].copy()

        media_update = {
            "media_analysis_reason": None,
            "research_method": "campaign_analyst_test"
        }

        new_version = store.update_media_analysis(
            campaign_id=active["campaign_id"],
            expected_version=1,
            media_analysis=media_update
        )

        assert new_version == 2

        updated = store.get_current(active["campaign_id"])

        assert updated["version"] == 2
        assert updated["coordinates"]["output"] == original_requirements

        history = store.get_history(active["campaign_id"])

        assert history[-1]["version"] == 2
        assert history[-1]["created_by"] == "campaign_analyst"

        print("PASS: Media analysis update preserves campaign requirements.")
        print("PASS: Coordinates version increments correctly.")
        print("PASS: Update history records Campaign Analyst.")

        # Reject stale version.

        try:
            store.update_media_analysis(
                campaign_id=active["campaign_id"],
                expected_version=1,
                media_analysis=media_update
            )
            raise AssertionError("Stale coordinates version was accepted.")
        except RuntimeError:
            print("PASS: Stale coordinates version rejected.")

        # Reject media-analysis updates to campaign requirements.

        try:
            store.update_media_analysis(
                campaign_id=active["campaign_id"],
                expected_version=2,
                media_analysis={"requirements_status": "needs_review"}
            )
            raise AssertionError("Unauthorized field update was accepted.")
        except ValueError:
            print("PASS: Unauthorized field update rejected.")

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

        print("Complete campaign: REQUIREMENTS PASSED; AWAITING VIDEO ANALYSIS")
        print("Incomplete campaign: NEEDS REVIEW")
        print("Automatic pause: PASSED")
        print("Production protection: PASSED")
        print("Queue protection: PASSED")

        print("\nALL CAMPAIGN ANALYST TESTS PASSED.")


if __name__ == "__main__":
    main()
