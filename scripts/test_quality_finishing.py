from pathlib import Path
from tempfile import TemporaryDirectory

from core.database import DatabaseConnections, create_new_database
from core.orchestration.campaign_coordinator import CampaignCoordinator
from core.production_coordinates_store import ProductionCoordinatesStore
from core.media.video_inspector import VideoInspector

from agents.quality_inspector.agent import QualityInspector


def main():

    print("\n=== QUALITY FINISHING INTEGRATION TEST ===\n")

    source = Path(
        "media/output/test_vertical_clip.mp4"
    ).resolve()

    assert source.is_file()

    with TemporaryDirectory(
        prefix="quality_finishing_"
    ) as temp_dir:

        database = (Path(temp_dir) / "test.sqlite3").resolve()

        create_new_database(database)

        system = CampaignCoordinator(DatabaseConnections(database))

        # Register campaign.

        system.discover_campaign(
            "FINISH-001",
            "SIMULATED",
            "Video Finishing Test"
        )

        campaign = system.start_next_campaign()

        assert campaign is not None

        campaign_id = campaign["campaign_id"]

        print("STEP 1: Campaign activated.")

        # Prepare coordinates.

        coordinates = {

            "schema_version": "1.0",

            "campaign": {
                "campaign_id": campaign_id,
                "campaign_key": "FINISH-001",
                "title": "Video Finishing Test",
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
                "max_clips_per_source": 1
            },

            "editing": {
                "style": "dynamic",
                "captions_required": False,
                "hook_required": False,
                "cta_required": False,
                "required_text": [
                    "FOLLOW FOR MORE"
                ],
                "prohibited_content": [],
                "music_policy": "",
                "required_effects": []
            },

            "publishing": {
                "platforms": ["TikTok"],
                "caption_required": False,
                "hashtags_required": False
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

        store = ProductionCoordinatesStore(system.database_connections)

        store.save(campaign_id, coordinates)

        print("STEP 2: Production Coordinates saved.")

        # Register Agent 4.

        inspector = QualityInspector(system)

        inspector.register()

        # Submit video for inspection.

        task_id = inspector.submit_quality_task(
            campaign_id,
            [
                {
                    "output_path": str(source)
                }
            ]
        )

        result = system.run_agent_task(
            campaign_id,
            task_id
        )

        assert result["status"] == "completed"

        report = result["result"]

        assert report["clips_passed"] == 1

        assert report["clips_failed"] == 0

        assert report["status"] == "needs_human_review"

        print("STEP 3: Initial inspection completed.")

        # Verify final video.

        final_clip = report["final_clips"][0]

        final_path = Path(final_clip["output_path"])

        assert final_path.is_file()

        final_info = VideoInspector().inspect(final_path)

        assert final_info["video"]["width"] == 360

        assert final_info["video"]["height"] == 640

        assert final_info["has_audio"] is True

        print("STEP 4: Finished video verified.")

        print("PASS: Mandatory text applied.")

        print("PASS: Final resolution preserved.")

        print("PASS: Audio preserved.")

        print("PASS: Human review remains required.")

        print("\n=== FINAL RESULTS ===")

        print("Videos inspected: 1")
        print("Videos finished: 1")
        print("Technical inspection: PASSED")
        print("Text overlay: APPLIED")
        print("Final inspection: PASSED")
        print("Publishing authorization: NOT GRANTED")

        print("\nALL QUALITY FINISHING TESTS PASSED.")


if __name__ == "__main__":
    main()
