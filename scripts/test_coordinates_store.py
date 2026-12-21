from pathlib import Path
from tempfile import TemporaryDirectory

from core.database import DatabaseConnections, create_new_database
from core.orchestration.campaign_coordinator import CampaignCoordinator
from core.production_coordinates_store import ProductionCoordinatesStore


def create_coordinates(campaign, style="dynamic"):

    return {
        "schema_version": "1.0",

        "campaign": {
            "campaign_id": campaign["campaign_id"],
            "campaign_key": campaign["campaign_key"],
            "title": campaign["title"],
            "platform": campaign["platform"]
        },

        "source": {
            "reference": "SIMULATED://source/video",
            "available": True
        },

        "output": {
            "aspect_ratio": "9:16",
            "min_duration_seconds": 30,
            "max_duration_seconds": 60,
            "resolution": "1080x1920",
            "max_clips_per_source": 5
        },

        "editing": {
            "style": style,
            "captions_required": True,
            "hook_required": True,
            "cta_required": False,
            "required_text": [],
            "prohibited_content": [],
            "music_policy": "Use licensed music.",
            "required_effects": []
        },

        "publishing": {
            "platforms": ["TikTok", "Instagram Reels"],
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
            "blocking_issues": [],
            "requirements_status": "ready_for_production",
            "media_analysis_status": "completed",
            "recommendation_count": 1,
            "recommendations": [{
                "start_seconds": 0,
                "end_seconds": 30,
                "duration_seconds": 30,
            }],
            "source_analysis": {
                "duration_seconds": 60,
                "file_path": "/tmp/source.mp4",
                "file_size_bytes": 1,
            },
            "source_identity": {
                "path": "/tmp/source.mp4",
                "sha256": "a" * 64,
                "size_bytes": 1,
            },
        }
    }


def main():

    print("\n=== PRODUCTION COORDINATES STORAGE TEST ===\n")

    with TemporaryDirectory(
        prefix="coordinates_test_"
    ) as temp_dir:

        database = (Path(temp_dir) / "test.sqlite3").resolve()

        create_new_database(database)

        system = CampaignCoordinator(DatabaseConnections(database))

        # Create two campaigns.

        system.discover_campaign(
            "COORD-001",
            "SIMULATED",
            "Technology Campaign"
        )

        system.discover_campaign(
            "COORD-002",
            "SIMULATED",
            "Gaming Campaign"
        )

        print("STEP 1: Two campaigns registered.")

        # Activate the first campaign.

        active = system.start_next_campaign()

        assert active["campaign_key"] == "COORD-001"

        print("STEP 2: First campaign activated.")

        store = ProductionCoordinatesStore(system.database_connections)

        # Save version 1.

        coordinates_v1 = create_coordinates(active)

        version_1 = store.save(
            active["campaign_id"],
            coordinates_v1
        )

        assert version_1 == 1

        print("STEP 3: Coordinates version 1 saved.")

        # Save revised version 2.

        coordinates_v2 = create_coordinates(
            active,
            style="dynamic_with_improved_captions"
        )

        version_2 = store.save(
            active["campaign_id"],
            coordinates_v2
        )

        assert version_2 == 2

        print("STEP 4: Revised coordinates version 2 saved.")

        # Verify history.

        history = store.get_history(active["campaign_id"])

        assert len(history) == 2

        assert history[0]["version"] == 1
        assert history[1]["version"] == 2

        print("PASS: Previous versions preserved.")

        # Reconnect to the database.

        reopened_store = ProductionCoordinatesStore(system.database_connections)

        current = reopened_store.get_current(
            active["campaign_id"]
        )

        assert current["version"] == 2

        assert (
            current["coordinates"]["editing"]["style"]
            == "dynamic_with_improved_captions"
        )

        print("PASS: Coordinates survived database reconnection.")

        # Attempt to save coordinates for the waiting campaign.

        waiting = system.get_campaign_queue()[1]

        waiting_coordinates = create_coordinates(waiting)

        try:

            store.save(
                waiting["campaign_id"],
                waiting_coordinates
            )

            raise AssertionError(
                "Inactive campaign incorrectly accepted coordinates."
            )

        except RuntimeError:

            print("PASS: Inactive campaign rejected.")

        print("\n=== FINAL RESULTS ===")

        print("Campaigns tested: 2")
        print("Coordinate versions saved: 2")
        print("Previous versions preserved: YES")
        print("Database persistence: PASSED")
        print("Inactive campaign protection: PASSED")

        print("\nALL COORDINATES STORAGE TESTS PASSED.")


if __name__ == "__main__":
    main()
