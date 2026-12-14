from pathlib import Path
from tempfile import TemporaryDirectory

from core.database import DatabaseConnections, create_new_database
from core.orchestration.campaign_coordinator import CampaignCoordinator
from core.publishing.approval_manager import ApprovalManager


def main():

    print("\n=== APPROVAL MANAGER TEST ===\n")

    source_video = Path(
        "media/output/test_finished_clip.mp4"
    ).resolve()

    if not source_video.is_file():
        raise FileNotFoundError(
            "Test finished video is missing."
        )

    with TemporaryDirectory(
        prefix="approval_test_"
    ) as temp_dir:

        database = (Path(temp_dir) / "test.sqlite3").resolve()

        create_new_database(database)

        system = CampaignCoordinator(DatabaseConnections(database))

        # Create and activate a campaign.

        system.discover_campaign(
            "APPROVAL-001",
            "SIMULATED",
            "Approval Test Campaign"
        )

        campaign = system.start_next_campaign()

        campaign_id = campaign["campaign_id"]

        manager = ApprovalManager(system.database_connections)

        print("STEP 1: Campaign activated.")

        # Prepare a valid quality report.

        quality_report = {

            "campaign_id": campaign_id,

            "coordinates_version": 1,

            "status": "needs_human_review",

            "clips_inspected": 1,

            "clips_passed": 1,

            "clips_failed": 0,

            "final_clips": [
                {
                    "clip_number": 1,
                    "output_path": str(source_video)
                }
            ],

            "publishing_authorized": False

        }

        # STEP 2: Request human review.

        approval_id = manager.request_review(

            campaign_id=campaign_id,

            coordinates_version=1,

            quality_report=quality_report

        )

        review = manager.get_review(approval_id)

        assert review["status"] == "pending"

        assert review["reviewer"] is None

        print("PASS: Video entered pending approval.")

        # STEP 3: Approve the first submission.

        approved = manager.approve(

            approval_id=approval_id,

            reviewer="test_reviewer",

            notes="Test video approved."

        )

        assert approved["status"] == "approved"

        assert approved["reviewer"] == "test_reviewer"

        print("PASS: Human approval recorded.")

        # STEP 4: Verify persistence.

        reopened_manager = ApprovalManager(system.database_connections)

        saved_review = reopened_manager.get_review(
            approval_id
        )

        assert saved_review["status"] == "approved"

        assert saved_review["decision_notes"] == (
            "Test video approved."
        )

        print("PASS: Approval survived database reconnection.")

        # STEP 5: Test rejection.

        second_approval = manager.request_review(

            campaign_id=campaign_id,

            coordinates_version=1,

            quality_report=quality_report

        )

        rejected = manager.reject(

            approval_id=second_approval,

            reviewer="test_reviewer",

            notes="Needs further editing."

        )

        assert rejected["status"] == "rejected"

        print("PASS: Rejection recorded.")

        # STEP 6: Prevent changing a final decision.

        try:

            manager.approve(
                second_approval,
                "test_reviewer"
            )

            raise AssertionError(
                "Rejected submission was incorrectly approved."
            )

        except RuntimeError:

            print("PASS: Final decision cannot be overwritten.")

        # STEP 7: Reject invalid quality reports.

        invalid_report = dict(quality_report)

        invalid_report["clips_failed"] = 1

        try:

            manager.request_review(
                campaign_id,
                1,
                invalid_report
            )

            raise AssertionError(
                "Failed video incorrectly entered approval."
            )

        except ValueError:

            print("PASS: Failed videos cannot enter approval.")

        print("\n=== FINAL RESULTS ===")

        print("Pending approval: PASSED")
        print("Human approval: PASSED")
        print("Human rejection: PASSED")
        print("Database persistence: PASSED")
        print("Decision protection: PASSED")
        print("Failed video protection: PASSED")

        print("\nALL APPROVAL MANAGER TESTS PASSED.")


if __name__ == "__main__":
    main()
