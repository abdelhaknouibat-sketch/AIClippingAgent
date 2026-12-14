from pathlib import Path
from tempfile import TemporaryDirectory

from core.database import DatabaseConnections, create_new_database
from core.orchestration.campaign_coordinator import CampaignCoordinator


def test_agent(payload):

    return {
        "status": "success",
        "campaign": payload["_system_campaign_id"],
        "message": "Agent processed the campaign."
    }


def main():

    print("\n=== CAMPAIGN COORDINATOR TEST ===\n")

    with TemporaryDirectory(
        prefix="coordinator_test_"
    ) as temp_dir:

        database = (Path(temp_dir) / "test.sqlite3").resolve()

        create_new_database(database)

        system = CampaignCoordinator(DatabaseConnections(database))

        system.register_agent(
            "test_agent",
            "Temporary integration test agent.",
            test_agent
        )

        # Discover two campaigns.

        a = system.discover_campaign(
            "campaign_A",
            "WHOP",
            "Campaign A"
        )

        b = system.discover_campaign(
            "campaign_B",
            "WHOP",
            "Campaign B"
        )

        campaign_a = a["campaign"]["campaign_id"]
        campaign_b = b["campaign"]["campaign_id"]

        print("Two campaigns discovered.")

        # Activate campaign A.

        active = system.start_next_campaign()

        assert active["campaign_id"] == campaign_a

        print("Campaign A activated.")

        # Campaign B cannot execute.

        try:

            system.submit_agent_task(
                campaign_b,
                "test_agent",
                "process_campaign",
                {}
            )

            raise AssertionError(
                "Inactive campaign was incorrectly authorized."
            )

        except RuntimeError:

            print("PASS: Campaign B cannot execute.")

        # Register a task for campaign A.

        task_id = system.submit_agent_task(
            campaign_a,
            "test_agent",
            "process_campaign",
            {"operation": "integration_test"}
        )

        # Cannot complete an unfinished campaign.

        try:

            system.complete_campaign(campaign_a)

            raise AssertionError(
                "Unfinished campaign was incorrectly completed."
            )

        except RuntimeError:

            print("PASS: Unfinished task blocks completion.")

        # Execute the task.

        result = system.run_agent_task(
            campaign_a,
            task_id
        )

        assert result["status"] == "completed"

        print("PASS: Active campaign task executed.")

        # Complete campaign A.

        system.complete_campaign(campaign_a)

        print("Campaign A completed.")

        # Campaign B can now start.

        active = system.start_next_campaign()

        assert active["campaign_id"] == campaign_b

        print("PASS: Campaign B activated after A.")

        print("\n=== FINAL RESULTS ===")

        print("Campaigns discovered: 2")
        print("Campaigns processed simultaneously: 1")
        print("Inactive campaign execution: BLOCKED")
        print("Premature completion: BLOCKED")

        print("\nALL INTEGRATION TESTS PASSED.")


if __name__ == "__main__":
    main()
