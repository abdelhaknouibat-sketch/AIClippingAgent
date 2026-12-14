import shutil

from pathlib import Path
from tempfile import TemporaryDirectory

from core.database import DatabaseConnections, create_new_database
from core.orchestration.campaign_coordinator import CampaignCoordinator
from core.production_coordinates_store import ProductionCoordinatesStore
from core.publishing.approval_manager import ApprovalManager
from core.publishing.publishing_manager import PublishingManager

from agents.distribution_performance.agent import SocialPublisher


def main():

    print("\n=== SOCIAL PUBLISHER TEST ===\n")

    source_video = Path(
        "media/output/test_finished_clip.mp4"
    ).resolve()

    assert source_video.is_file()

    with TemporaryDirectory(
        prefix="publisher_test_"
    ) as temp_dir:

        temp_path = Path(temp_dir).resolve()

        database = (temp_path / "test.sqlite3").resolve()

        create_new_database(database)

        video = temp_path / "approved_clip.mp4"

        shutil.copy2(source_video, video)

        system = CampaignCoordinator(DatabaseConnections(database))

        # STEP 1: Register and activate campaign.

        system.discover_campaign(
            "PUBLISH-001",
            "SIMULATED",
            "Social Publishing Test"
        )

        campaign = system.start_next_campaign()

        campaign_id = campaign["campaign_id"]

        print("STEP 1: Campaign activated.")

        # STEP 2: Save Production Coordinates.

        coordinates = {

            "schema_version": "1.0",

            "campaign": {
                "campaign_id": campaign_id,
                "campaign_key": "PUBLISH-001",
                "title": "Social Publishing Test",
                "platform": "SIMULATED"
            },

            "source": {
                "reference": "SIMULATED://source",
                "available": True
            },

            "output": {
                "aspect_ratio": "9:16",
                "min_duration_seconds": 4,
                "max_duration_seconds": 4,
                "resolution": "360x640",
                "max_clips_per_source": 2
            },

            "editing": {
                "style": "dynamic",
                "captions_required": False,
                "hook_required": False,
                "cta_required": False,
                "required_text": [],
                "prohibited_content": [],
                "music_policy": "",
                "required_effects": []
            },

            "publishing": {
                "platforms": [
                    "TikTok",
                    "YouTube Shorts"
                ],
                "caption_required": True,
                "hashtags_required": True
            },

            "submission": {
                "method": "publish_url",
                "draft_approval_required": False,
                "deadline": None
            },

            "analysis": {
                "status": "ready_for_production",
                "unknown_requirements": [],
                "blocking_issues": []
            }

        }

        coordinates_store = ProductionCoordinatesStore(system.database_connections)

        version = coordinates_store.save(
            campaign_id,
            coordinates
        )

        print("STEP 2: Production Coordinates saved.")

        # STEP 3: Prepare the quality report.

        quality_report = {

            "campaign_id": campaign_id,

            "coordinates_version": version,

            "status": "needs_human_review",

            "clips_inspected": 1,

            "clips_passed": 1,

            "clips_failed": 0,

            "final_clips": [
                {
                    "clip_number": 1,
                    "output_path": str(video)
                }
            ],

            "publishing_authorized": False

        }

        approval_manager = ApprovalManager(system.database_connections)

        # STEP 4: Test rejected approval.

        rejected_id = approval_manager.request_review(
            campaign_id,
            version,
            quality_report
        )

        approval_manager.reject(
            rejected_id,
            "test_reviewer",
            "Simulated rejection."
        )

        publishing_manager = PublishingManager(system.database_connections)

        try:

            publishing_manager.prepare_packages(
                campaign_id,
                rejected_id,
                coordinates,
                version
            )

            raise AssertionError(
                "Rejected video incorrectly entered publishing."
            )

        except PermissionError:

            print("PASS: Rejected video cannot be published.")

        # STEP 5: Approve another submission.

        approval_id = approval_manager.request_review(
            campaign_id,
            version,
            quality_report
        )

        approval_manager.approve(
            approval_id,
            "test_reviewer",
            "Approved for publishing preparation."
        )

        print("STEP 3: Human approval recorded.")

        # STEP 6: Register Social Publisher.

        publisher = SocialPublisher(system)

        publisher.register()

        # STEP 7: Prepare platform packages.

        captions = {
            "TikTok": "Discover something interesting!",
            "YouTube Shorts": "Watch this short video!"
        }

        hashtags = {
            "TikTok": ["#technology", "#shorts"],
            "YouTube Shorts": ["#technology", "#youtube"]
        }

        task_id = publisher.submit_preparation_task(

            campaign_id=campaign_id,

            approval_id=approval_id,

            captions=captions,

            hashtags=hashtags

        )

        result = system.run_agent_task(
            campaign_id,
            task_id
        )

        assert result["status"] == "completed"

        report = result["result"]

        assert report["status"] == "packages_ready"

        assert report["packages_created"] == 2

        assert report["packages_ready"] == 2

        print("PASS: Agent 5 prepared both platform packages.")

        # STEP 8: Verify package information.

        packages = publishing_manager.list_packages(
            campaign_id
        )

        assert len(packages) == 2

        for package in packages:

            assert package["status"] == "ready"

            assert package["clip_sha256"]

            assert package["caption"]

            assert package["platform"] in [
                "TikTok",
                "YouTube Shorts"
            ]

        print("PASS: Platform-specific metadata verified.")

        # STEP 9: Record a simulated publication.

        first_package = packages[0]

        publishing_manager.record_publication(
            first_package["package_id"],
            "https://example.invalid/publication/test-001"
        )

        updated = publishing_manager.list_packages(
            campaign_id
        )

        published = [
            package for package in updated
            if package["status"] == "published"
        ]

        assert len(published) == 1

        print("PASS: Publication record stored.")

        # STEP 10: Test modified video protection.

        second_package = next(
            package for package in updated
            if package["status"] == "ready"
        )

        with video.open("ab") as file:
            file.write(b"SIMULATED_MODIFICATION")

        try:

            publishing_manager.record_publication(
                second_package["package_id"],
                "https://example.invalid/publication/test-002"
            )

            raise AssertionError(
                "Modified video incorrectly accepted."
            )

        except RuntimeError:

            print("PASS: Modified video rejected.")

        print("\n=== FINAL RESULTS ===")

        print("Rejected video protection: PASSED")

        print("Human approval verification: PASSED")

        print("Platform packages created: 2")

        print("Captions and hashtags: VERIFIED")

        print("Publication tracking: PASSED")

        print("Modified video protection: PASSED")

        print("\nALL SOCIAL PUBLISHER TESTS PASSED.")


if __name__ == "__main__":
    main()
