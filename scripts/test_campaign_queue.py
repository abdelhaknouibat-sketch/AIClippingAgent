from pathlib import Path
from tempfile import TemporaryDirectory

from core.database import DatabaseConnections, create_new_database
from core.tasks.campaign_queue import CampaignQueue


def main():

    print("\n=== CAMPAIGN QUEUE SYSTEM TEST ===\n")

    with TemporaryDirectory(
        prefix="queue_test_"
    ) as temp_dir:

        database_path = (Path(temp_dir) / "test.sqlite3").resolve()

        create_new_database(database_path)

        connections = DatabaseConnections(database_path)
        queue = CampaignQueue(connections)

        # 1. Add five simulated campaigns

        print("STEP 1: Adding campaigns")

        for number in range(1, 6):

            result = queue.enqueue_campaign(
                campaign_key=f"test_campaign_{number}",
                platform="WHOP",
                title=f"Campaign {number}",
                details={
                    "campaign_number": number,
                    "test": True
                }
            )

            assert result["created"] is True

            print(f"Added Campaign {number}")

        assert len(queue.list_campaigns()) == 5

        # 2. Activate the first campaign

        print("\nSTEP 2: Activating first campaign")

        first = queue.start_next()

        assert first is not None
        assert first["title"] == "Campaign 1"

        first_id = first["campaign_id"]

        print("Campaign 1 is ACTIVE.")

        # 3. Try activating another campaign

        print("\nSTEP 3: Testing execution lock")

        second_attempt = queue.start_next()

        assert second_attempt is None

        print("PASS: Second campaign cannot start.")

        # 4. Pause the first campaign

        print("\nSTEP 4: Testing pause protection")

        queue.pause_active(first_id)

        assert queue.get_active_campaign()["campaign_id"] == first_id

        assert queue.start_next() is None

        print("PASS: Paused campaign retains the lock.")

        # 5. Test failure protection

        print("\nSTEP 5: Testing failure protection")

        queue.resume_active(first_id)

        queue.fail_active(
            first_id,
            "Simulated temporary production failure."
        )

        assert queue.start_next() is None

        print("PASS: Failed campaign retains the lock.")

        # 6. Resume and complete the first campaign

        print("\nSTEP 6: Completing first campaign")

        queue.resume_active(first_id)

        queue.complete_active(first_id)

        assert queue.get_active_campaign() is None

        print("PASS: Campaign completed and lock released.")

        # 7. Process remaining campaigns in FIFO order

        print("\nSTEP 7: Testing FIFO execution")

        for expected_number in range(2, 6):

            campaign = queue.start_next()

            assert campaign is not None

            expected_title = f"Campaign {expected_number}"

            assert campaign["title"] == expected_title

            print(f"Processing {expected_title}")

            queue.complete_active(campaign["campaign_id"])

        # 8. Verify final state

        print("\nSTEP 8: Final verification")

        remaining = queue.start_next()

        assert remaining is None

        campaigns = queue.list_campaigns()

        assert all(
            campaign["status"] == "completed"
            for campaign in campaigns
        )

        assert queue.get_active_campaign() is None

        print("\n=== FINAL RESULTS ===")

        print("Campaigns discovered: 5")
        print("Campaigns completed: 5")
        print("Campaigns waiting: 0")
        print("Simultaneous campaigns: 0")

        print("\nALL QUEUE TESTS PASSED.")


if __name__ == "__main__":
    main()
