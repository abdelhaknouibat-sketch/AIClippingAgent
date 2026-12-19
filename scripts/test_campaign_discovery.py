import json

from pathlib import Path
from tempfile import TemporaryDirectory

from core.database import DatabaseConnections, create_new_database
from core.orchestration.campaign_coordinator import CampaignCoordinator
from agents.campaign_analyst.agent import CampaignAnalyst


def main():

    print("\n=== CAMPAIGN DISCOVERY TEST ===\n")

    source = Path(
        "sample_data/simulated_campaigns/campaigns.json"
    )

    with TemporaryDirectory(
        prefix="discovery_test_"
    ) as temp_dir:

        temp_path = Path(temp_dir)
        database = temp_path / "test.sqlite3"

        create_new_database(database)

        system = CampaignCoordinator(
            DatabaseConnections(database)
        )

        analyst = CampaignAnalyst(system)
        analyst.register()

        # Test 1: Initial discovery.

        report = analyst.discover_from_file(source)

        assert report["total_candidates"] == 3
        assert report["added_to_queue"] == 2
        assert report["duplicates"] == 0
        assert report["rejected"] == 1

        campaigns = system.queue.list_campaigns()

        assert len(campaigns) == 2
        assert campaigns[0]["campaign_key"] == "SIM-001"
        assert campaigns[1]["campaign_key"] == "SIM-002"

        print("PASS: Valid campaigns added; incomplete campaign rejected.")
                # Test 6: Orchestrator dispatch integration.

        dispatch_database = temp_path / "dispatch.sqlite3"

        create_new_database(dispatch_database)

        dispatch_system = CampaignCoordinator(
            DatabaseConnections(dispatch_database)
        )

        dispatch_analyst = CampaignAnalyst(dispatch_system)
        dispatch_analyst.register()

        task_id = dispatch_analyst.submit_discovery_task(source)

        result = dispatch_system.orchestrator.run_task(task_id)

        assert result["status"] == "completed"

        dispatch_report = result["result"]

        assert dispatch_report["total_candidates"] == 3
        assert dispatch_report["added_to_queue"] == 2
        assert dispatch_report["duplicates"] == 0
        assert dispatch_report["rejected"] == 1

        assert len(dispatch_system.queue.list_campaigns()) == 2

        print("PASS: Orchestrator dispatched discovery task successfully.")

        # Test 2: Duplicate discovery.

        report = analyst.discover_from_file(source)

        assert report["added_to_queue"] == 0
        assert report["duplicates"] == 2
        assert report["rejected"] == 1

        assert len(system.queue.list_campaigns()) == 2

        print("PASS: Duplicate campaigns were not inserted again.")

        # Test 3: Active campaign protection.

        active = system.start_next_campaign()

        assert active["campaign_key"] == "SIM-001"

        active_id = active["campaign_id"]

        analyst.discover_from_file(source)

        current_active = system.queue.get_active_campaign()

        assert current_active["campaign_id"] == active_id

        print("PASS: Discovery did not change the active campaign.")

        # Test 4: Missing file.

        missing_file = temp_path / "missing.json"

        try:
            analyst.discover_from_file(missing_file)
            raise AssertionError("Missing file was accepted.")
        except FileNotFoundError:
            print("PASS: Missing source file rejected.")

        # Test 5: Invalid JSON.

        invalid_file = temp_path / "invalid.json"
        invalid_file.write_text(
            "{ invalid json }",
            encoding="utf-8"
        )

        try:
            analyst.discover_from_file(invalid_file)
            raise AssertionError("Invalid JSON was accepted.")
        except json.JSONDecodeError:
            print("PASS: Invalid JSON rejected.")

    print("\nALL CAMPAIGN DISCOVERY TESTS PASSED.")


if __name__ == "__main__":
    main()