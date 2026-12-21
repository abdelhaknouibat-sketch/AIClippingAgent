import json

from pathlib import Path
from tempfile import TemporaryDirectory

from core.database import DatabaseConnections, create_new_database
from core.orchestration.campaign_coordinator import CampaignCoordinator
from core.production_coordinates_store import ProductionCoordinatesStore
from core.media.video_inspector import VideoInspector

from agents.campaign_hunter.agent import CampaignHunter
from agents.campaign_analyst.agent import CampaignAnalyst
from agents.clipping_editor.agent import VideoEditorAgent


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

    print("\n=== THREE-AGENT INTEGRATION TEST ===\n")

    source_video = Path(
        "media/input/test_source.mp4"
    ).resolve()

    if not source_video.is_file():

        raise FileNotFoundError(
            "Test video not found. Run test_video_editor first."
        )

    source_json = Path(
        "sample_data/simulated_campaigns/campaigns.json"
    )

    with source_json.open(
        "r",
        encoding="utf-8-sig"
    ) as file:

        campaigns = json.load(file)

    # Use lightweight specifications for integration testing.

    campaigns[0]["details"]["requirements"]["output"].update({

        "min_duration_seconds": 4,

        "max_duration_seconds": 4,

        "resolution": "360x640",

        "max_clips_per_source": 1

    })

    with TemporaryDirectory(
        prefix="three_agents_"
    ) as temp_dir:

        temp_path = Path(temp_dir).resolve()

        database = (temp_path / "test.sqlite3").resolve()

        create_new_database(database)

        campaign_file = temp_path / "campaigns.json"

        with campaign_file.open(
            "w",
            encoding="utf-8"
        ) as file:

            json.dump(
                campaigns,
                file,
                ensure_ascii=False,
                indent=4
            )

        system = CampaignCoordinator(DatabaseConnections(database))

        # ==========================================
        # AGENT 1 — CAMPAIGN HUNTER
        # ==========================================

        print("\nSTEP 1: AGENT 1 — CAMPAIGN DISCOVERY")

        hunter = CampaignHunter(system)

        hunter.register()

        task_id = hunter.submit_discovery_task(
            campaign_file
        )

        discovery = system.orchestrator.run_task(task_id)

        assert discovery["status"] == "completed"

        discovery_report = discovery["result"]

        assert discovery_report["added_to_queue"] == 2

        assert discovery_report["rejected"] == 1

        print("PASS: Campaign discovery successful.")

        # ==========================================
        # ACTIVATE FIRST CAMPAIGN
        # ==========================================

        print("\nSTEP 2: CAMPAIGN ACTIVATION")

        active = system.start_next_campaign()

        assert active["campaign_key"] == "SIM-001"

        campaign_id = active["campaign_id"]

        print(f"Active campaign: {active['title']}")

        # ==========================================
        # AGENT 2 — CAMPAIGN ANALYST
        # ==========================================

        print("\nSTEP 3: AGENT 2 — REQUIREMENTS ANALYSIS")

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

        analysis = system.run_agent_task(
            campaign_id,
            task_id
        )

        assert analysis["status"] == "completed"

        analysis_report = analysis["result"]

        assert (
            analysis_report["status"]
            == "ready_for_production"
        )

        store = ProductionCoordinatesStore(system.database_connections)

        coordinates = store.get_current(campaign_id)

        assert coordinates is not None

        assert coordinates["version"] == 2

        print("PASS: Campaign requirements analysed.")

        print("PASS: Production Coordinates generated.")

        # ==========================================
        # AGENT 3 — VIDEO EDITOR
        # ==========================================

        print("\nSTEP 4: AGENT 3 — VIDEO PRODUCTION")

        editor = VideoEditorAgent(system)

        editor.register()

        output_directory = (
            temp_path / "generated_clips"
        )

        task_id = editor.submit_production_task(

            campaign_id=campaign_id,

            source_path=source_video,

            source_authorized=True,

            expected_coordinates_version=coordinates["version"],

            output_dir=output_directory

        )

        production = system.run_agent_task(
            campaign_id,
            task_id
        )

        assert production["status"] == "completed"

        production_report = production["result"]

        assert production_report["status"] == "drafts_generated"

        assert production_report["clips_generated"] == 1

        # ==========================================
        # VERIFY GENERATED VIDEO
        # ==========================================

        print("\nSTEP 5: VERIFYING GENERATED VIDEO")

        clip = production_report["clips"][0]

        clip_path = Path(clip["output_path"])

        assert clip_path.is_file()

        inspector = VideoInspector()

        clip_info = inspector.inspect(clip_path)

        assert clip_info["video"]["width"] == 360

        assert clip_info["video"]["height"] == 640

        assert 3.8 <= clip_info["duration_seconds"] <= 4.2

        assert clip_info["has_audio"] is True

        # Verify the next campaign is still waiting.

        queue = system.get_campaign_queue()

        queued_campaigns = [

            item for item in queue

            if item["status"] == "queued"

        ]

        assert len(queued_campaigns) == 1

        assert (
            queued_campaigns[0]["campaign_key"]
            == "SIM-002"
        )

        assert (
            system.get_active_campaign()["campaign_id"]
            == campaign_id
        )

        print("PASS: Video Editor produced the clip.")

        print("PASS: Vertical specifications verified.")

        print("PASS: Audio preserved.")

        print("PASS: Second campaign remains waiting.")

        print("\n=== FINAL RESULTS ===")

        print("Agent 1: Campaign discovery PASSED")

        print("Agent 2: Requirements analysis PASSED")

        print("Agent 3: Video Editor PASSED")

        print("Production Coordinates: VERIFIED")

        print("Video output: 360x640 MP4")

        print("Clip duration: 4 seconds")

        print("Simultaneous campaigns: 1")

        print("\nALL THREE-AGENT INTEGRATION TESTS PASSED.")


if __name__ == "__main__":
    main()
