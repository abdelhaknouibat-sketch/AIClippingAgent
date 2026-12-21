import json

from pathlib import Path
from tempfile import TemporaryDirectory

from core.database import DatabaseConnections, create_new_database
from core.orchestration.campaign_coordinator import CampaignCoordinator
from core.media.video_inspector import VideoInspector

from agents.campaign_hunter.agent import CampaignHunter
from agents.campaign_analyst.agent import CampaignAnalyst
from agents.clipping_editor.agent import VideoEditorAgent
from agents.quality_inspector.agent import QualityInspector


class FakeMediaAnalyzer:

    def analyze(self, **settings):
        return {
            "status": "completed",
            "source": {"duration_seconds": 60, "video": {}},
            "audio": {
                "available": True,
                "path": "test_audio.wav",
                "sample_rate": 16000,
                "channels": 1,
            },
            "visual": {"frame_count": 0, "frame_paths": []},
        }


class FakeTranscriber:

    def transcribe(self, audio_path):
        return {
            "text": "Integration test clip",
            "language": "en",
            "model": "test",
            "segments": [{
                "start_ms": 1000,
                "end_ms": 5000,
                "text": "Integration test clip",
            }],
        }


def main():

    print("\n=== FOUR-AGENT INTEGRATION TEST ===\n")

    source_video = Path(
        "media/input/test_source.mp4"
    ).resolve()

    assert source_video.is_file()

    source_json = Path(
        "sample_data/simulated_campaigns/campaigns.json"
    )

    with source_json.open(
        "r",
        encoding="utf-8-sig"
    ) as file:

        campaigns = json.load(file)

    # Prepare lightweight test requirements.

    details = campaigns[0]["details"]

    details["requirements"]["output"].update({
        "min_duration_seconds": 4,
        "max_duration_seconds": 4,
        "resolution": "360x640",
        "max_clips_per_source": 1
    })

    details["requirements"]["editing"].update({
        "required_text": ["FOLLOW FOR MORE"],
        "captions_required": False,
        "hook_required": False,
        "cta_required": False,
        "prohibited_content": [],
        "music_policy": "",
        "required_effects": []
    })

    with TemporaryDirectory(
        prefix="four_agents_"
    ) as temp_dir:

        temp_path = Path(temp_dir).resolve()

        database = (temp_path / "test.sqlite3").resolve()

        create_new_database(database)

        campaign_file = temp_path / "campaigns.json"

        with campaign_file.open(
            "w",
            encoding="utf-8"
        ) as file:

            json.dump(campaigns, file, indent=4)

        system = CampaignCoordinator(DatabaseConnections(database))

        # AGENT 1

        print("\nSTEP 1: CAMPAIGN DISCOVERY")

        hunter = CampaignHunter(system)
        hunter.register()

        task_id = hunter.submit_discovery_task(
            campaign_file
        )

        result = system.orchestrator.run_task(task_id)

        assert result["status"] == "completed"
        assert result["result"]["added_to_queue"] == 2

        print("PASS: Agent 1 discovered campaigns.")

        # Activate first campaign.

        campaign = system.start_next_campaign()

        assert campaign["campaign_key"] == "SIM-001"

        campaign_id = campaign["campaign_id"]

        print("\nSTEP 2: CAMPAIGN ACTIVATED")

        # AGENT 2

        print("\nSTEP 3: CAMPAIGN ANALYSIS")

        analyst = CampaignAnalyst(
            system,
            analyzer=FakeMediaAnalyzer(),
            transcriber=FakeTranscriber(),
        )
        analyst.register()

        task_id = analyst.submit_analysis_task(
            campaign_id,
            source_path=source_video,
            source_authorized=True,
        )

        result = system.run_agent_task(
            campaign_id,
            task_id
        )

        assert result["status"] == "completed"

        assert (
            result["result"]["status"]
            == "ready_for_production"
        )

        print("PASS: Agent 2 generated Production Coordinates.")

        # AGENT 3

        print("\nSTEP 4: VIDEO PRODUCTION")

        editor = VideoEditorAgent(system)
        editor.register()

        task_id = editor.submit_production_task(

            campaign_id=campaign_id,

            source_path=source_video,

            source_authorized=True,

            expected_coordinates_version=(
                result["result"]["coordinates_version"]
            ),

            output_dir=temp_path / "drafts"

        )

        production = system.run_agent_task(
            campaign_id,
            task_id
        )

        assert production["status"] == "completed"

        draft_report = production["result"]

        assert draft_report["clips_generated"] == 1

        print("PASS: Video Editor produced the draft video.")

        # AGENT 4

        print("\nSTEP 5: QUALITY INSPECTION AND FINISHING")

        inspector = QualityInspector(system)
        inspector.register()

        task_id = inspector.submit_quality_task(

            campaign_id,

            draft_report["clips"]

        )

        quality = system.run_agent_task(
            campaign_id,
            task_id
        )

        assert quality["status"] == "completed"

        final_report = quality["result"]

        assert final_report["clips_passed"] == 1
        assert final_report["clips_failed"] == 0

        assert final_report["status"] == "needs_human_review"

        assert final_report["publishing_authorized"] is False

        # Verify final video.

        final_path = Path(
            final_report["final_clips"][0]["output_path"]
        )

        assert final_path.is_file()

        information = VideoInspector().inspect(final_path)

        assert information["video"]["width"] == 360
        assert information["video"]["height"] == 640
        assert information["has_audio"] is True

        # Verify the second campaign remains waiting.

        queue = system.get_campaign_queue()

        waiting = [
            item for item in queue
            if item["status"] == "queued"
        ]

        assert len(waiting) == 1

        assert waiting[0]["campaign_key"] == "SIM-002"

        assert (
            system.get_active_campaign()["campaign_id"]
            == campaign_id
        )

        print("PASS: Agent 4 finished and verified the video.")

        print("PASS: Mandatory text applied.")

        print("PASS: Human approval still required.")

        print("PASS: Second campaign remains waiting.")

        print("\n=== FINAL RESULTS ===")

        print("Agent 1: PASSED")
        print("Agent 2: PASSED")
        print("Agent 3: PASSED")
        print("Agent 4: PASSED")

        print("Final video: VERIFIED")
        print("Mandatory text: APPLIED")
        print("Publishing authorization: BLOCKED")
        print("Simultaneous campaigns: 1")

        print("\nALL FOUR-AGENT INTEGRATION TESTS PASSED.")


if __name__ == "__main__":
    main()
