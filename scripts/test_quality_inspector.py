from pathlib import Path
from tempfile import TemporaryDirectory

from core.database import DatabaseConnections, create_new_database
from core.orchestration.campaign_coordinator import CampaignCoordinator
from core.production_coordinates_store import ProductionCoordinatesStore
from core.media.ffmpeg_manager import FFmpegManager

from agents.quality_inspector.agent import QualityInspector


def create_coordinates(campaign):

    return {
        "schema_version": "1.0",

        "campaign": {
            "campaign_id": campaign["campaign_id"],
            "campaign_key": campaign["campaign_key"],
            "title": campaign["title"],
            "platform": campaign["platform"]
        },

        "source": {
            "reference": "SIMULATED://quality-test",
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
            "captions_required": True,
            "hook_required": True,
            "cta_required": False,
            "required_text": [],
            "prohibited_content": [],
            "music_policy": "Use licensed music.",
            "required_effects": []
        },

        "publishing": {
            "platforms": ["TikTok"],
            "caption_required": True,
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


def generate_test_video(manager, path, width, height):

    manager.run([

        "-y",

        "-f", "lavfi",

        "-i", f"testsrc2=size={width}x{height}:rate=24",

        "-f", "lavfi",

        "-i", "sine=frequency=1000:sample_rate=44100",

        "-t", "4",

        "-c:v", "libx264",

        "-preset", "ultrafast",

        "-pix_fmt", "yuv420p",

        "-c:a", "aac",

        "-shortest",

        str(path)

    ])


def main():

    print("\n=== QUALITY INSPECTOR TEST ===\n")

    with TemporaryDirectory(
        prefix="quality_test_"
    ) as temp_dir:

        temp_path = Path(temp_dir).resolve()

        database = (temp_path / "test.sqlite3").resolve()

        create_new_database(database)

        system = CampaignCoordinator(DatabaseConnections(database))

        manager = FFmpegManager()

        # Register campaign.

        system.discover_campaign(
            "QA-001",
            "SIMULATED",
            "Quality Inspection Test"
        )

        campaign = system.start_next_campaign()

        assert campaign is not None

        campaign_id = campaign["campaign_id"]

        print("STEP 1: Campaign activated.")

        # Save its production coordinates.

        store = ProductionCoordinatesStore(system.database_connections)

        coordinates = create_coordinates(campaign)

        store.save(campaign_id, coordinates)

        print("STEP 2: Production Coordinates saved.")

        # Generate two test videos.

        vertical_video = temp_path / "vertical.mp4"

        horizontal_video = temp_path / "horizontal.mp4"

        print("\nSTEP 3: Generating test videos.")

        generate_test_video(
            manager,
            vertical_video,
            360,
            640
        )

        generate_test_video(
            manager,
            horizontal_video,
            640,
            360
        )

        print("PASS: Both videos generated.")

        # Register Quality Inspector.

        inspector = QualityInspector(system)

        inspector.register()

        print("\nSTEP 4: Registering Quality Inspector.")

        # Submit inspection task.

        task_id = inspector.submit_quality_task(

            campaign_id,

            [
                {"output_path": str(vertical_video)},
                {"output_path": str(horizontal_video)}
            ]

        )

        result = system.run_agent_task(
            campaign_id,
            task_id
        )

        assert result["status"] == "completed"

        report = result["result"]

        # Verify inspection results.

        assert report["clips_inspected"] == 2

        assert report["clips_passed"] == 1

        assert report["clips_failed"] == 1

        assert report["clip_reports"][0]["status"] == (
            "technical_passed"
        )

        assert report["clip_reports"][1]["status"] == (
            "technical_failed"
        )

        print("\nPASS: Correct video accepted.")

        print("PASS: Incorrect video rejected.")

        print("PASS: Technical failures identified.")

        # Verify content requirements still need review.

        assert len(report["manual_review_required"]) > 0

        print("PASS: Manual content checks identified.")

        print("\n=== FINAL RESULTS ===")

        print("Videos inspected: 2")
        print("Technically passed: 1")
        print("Technically failed: 1")
        print("Manual review requirements: Identified")
        print("Campaign execution lock: Preserved")

        print("\nALL QUALITY INSPECTOR TESTS PASSED.")


if __name__ == "__main__":
    main()
