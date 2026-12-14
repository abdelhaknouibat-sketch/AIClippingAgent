from pathlib import Path
from tempfile import TemporaryDirectory

from core.database import DatabaseConnections, create_new_database
from core.orchestration.campaign_coordinator import CampaignCoordinator
from agents.campaign_hunter.agent import CampaignHunter


def main():

    print("\n=== CAMPAIGN HUNTER TEST ===\n")

    source_file = Path(
        "sample_data/simulated_campaigns/campaigns.json"
    ).resolve()

    with TemporaryDirectory(
        prefix="hunter_test_"
    ) as temp_dir:

        database = (Path(temp_dir) / "test.sqlite3").resolve()

        create_new_database(database)

        system = CampaignCoordinator(DatabaseConnections(database))

        # STEP 1: Activate an existing campaign.

        system.discover_campaign(
            campaign_key="EXISTING-001",
            platform="SIMULATED",
            title="Already Active Campaign"
        )

        active = system.start_next_campaign()

        active_id = active["campaign_id"]

        print("An existing campaign is ACTIVE.")

        # STEP 2: Register Campaign Hunter.

        hunter = CampaignHunter(system)

        hunter.register()

        # STEP 3: Discover new campaigns.

        task_id = hunter.submit_discovery_task(source_file)

        result = system.orchestrator.run_task(task_id)

        assert result["status"] == "completed"

        report = result["result"]

        # STEP 4: Verify discovery results.

        assert report["total_candidates"] == 3

        assert report["added_to_queue"] == 2

        assert report["duplicates"] == 0

        assert report["rejected"] == 1

        print("\nPASS: Suitable campaigns discovered.")

        # STEP 5: Verify the existing campaign remains active.

        current = system.get_active_campaign()

        assert current["campaign_id"] == active_id

        print("PASS: Existing campaign was not interrupted.")

        # STEP 6: Verify newly discovered campaigns are waiting.

        campaigns = system.get_campaign_queue()

        queued = [
            campaign for campaign in campaigns
            if campaign["status"] == "queued"
        ]

        assert len(queued) == 2

        assert all(
            campaign["campaign_key"] in ["SIM-001", "SIM-002"]
            for campaign in queued
        )

        print("PASS: New campaigns entered the waiting queue.")

        # STEP 7: Test duplicate protection.

        task_id = hunter.submit_discovery_task(source_file)

        duplicate_result = system.orchestrator.run_task(task_id)

        assert duplicate_result["status"] == "completed"

        duplicate_report = duplicate_result["result"]

        assert duplicate_report["added_to_queue"] == 0

        assert duplicate_report["duplicates"] == 2

        print("PASS: Duplicate campaigns rejected.")

        # STEP 8: Final verification.

        current = system.get_active_campaign()

        assert current["campaign_id"] == active_id

        assert len(system.get_campaign_queue()) == 3

        print("\n=== FINAL RESULTS ===")

        print("Candidates discovered: 3")
        print("Suitable campaigns added: 2")
        print("Unsuitable campaigns rejected: 1")
        print("Duplicate campaigns prevented: 2")
        print("Existing campaign interrupted: NO")

        print("\nALL CAMPAIGN HUNTER TESTS PASSED.")


if __name__ == "__main__":
    main()
