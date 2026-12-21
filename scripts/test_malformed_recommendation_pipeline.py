import json

from pathlib import Path
from tempfile import TemporaryDirectory

from core.database import DatabaseConnections, create_new_database
from core.orchestration.campaign_pipeline import CampaignPipelineRunner


class MalformedFakeMediaAnalyzer:

    def analyze(self, source_path, **kwargs):
        return {
            "status": "completed",
            "source": {"duration_seconds": 20, "video": {}},
            "audio": {
                "available": True,
                "path": str(source_path) + ".wav",
                "sample_rate": 16000,
                "channels": 1,
            },
            "visual": {"frame_count": 0, "frame_paths": []},
        }


class MalformedFakeTranscriber:

    def transcribe(self, audio_path):
        return {
            "text": "Invalid timestamp test",
            "language": "en",
            "model": "test",
            "segments": [{
                "start_ms": -1000,
                "end_ms": 3000,
                "text": "Invalid timestamp test",
            }],
        }


def main():

    print("\n=== MALFORMED RECOMMENDATION PIPELINE TEST ===")

    source_json = Path(
        "sample_data/simulated_campaigns/campaigns.json"
    )

    with source_json.open(
        "r",
        encoding="utf-8-sig"
    ) as file:
        campaigns = json.load(file)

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

    details["requirements"]["publishing"].update({
        "caption_required": True,
        "hashtags_required": True
    })

    with TemporaryDirectory(
        prefix="malformed_pipeline_"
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

        runner = CampaignPipelineRunner(DatabaseConnections(database))
        source_video = temp_path / "source.mp4"
        source_video.write_bytes(b"synthetic authorized source")

        # Keep every agent-generated artifact within this fixture directory.
        runner.analyst.analyzer = MalformedFakeMediaAnalyzer()
        runner.analyst.transcriber = MalformedFakeTranscriber()
        runner.editor.project_root = temp_path
        runner.quality.project_root = temp_path

        discovery = runner.discover_campaigns(campaign_file)

        assert discovery["added_to_queue"] == 2

        campaign = runner.activate_next_campaign()

        assert campaign["campaign_key"] == "SIM-001"

        campaign_id = campaign["campaign_id"]

        editor_called = False

        def block_production(*args, **kwargs):
            nonlocal editor_called
            editor_called = True
            raise AssertionError(
                "Video Editor must not receive invalid recommendations."
            )

        runner.editor.submit_production_task = block_production

        print("\nSTEP 1: PROCESS MALFORMED RECOMMENDATION")

        result = runner.process_active_campaign(
            source_path=source_video,
            source_authorized=True
        )

        assert result["status"] == "needs_review"

        analysis_report = result["analysis_report"]

        assert analysis_report["status"] == "needs_review"
        assert analysis_report["media_analysis_status"] == "needs_review"
        assert "no usable speech segments" in (
            analysis_report["media_analysis_reason"].lower()
        )

        print("PASS: Invalid timestamp rejected.")

        print("\nSTEP 2: VIDEO EDITOR PROTECTION")

        assert editor_called is False

        print("PASS: Video Editor was never called.")

        print("\nSTEP 3: CAMPAIGN PAUSE AND LOCK")

        active = runner.coordinator.get_active_campaign()

        assert active is not None
        assert active["campaign_id"] == campaign_id
        assert active["status"] == "paused"

        workflow = runner.workflow.get_workflow(campaign_id)

        assert workflow["stage"] == "needs_review"

        print("PASS: Campaign and workflow require review.")
        print("PASS: Paused campaign retains execution lock.")

        print("\nSTEP 4: NEXT CAMPAIGN PROTECTION")

        next_attempt = runner.activate_next_campaign()

        assert next_attempt is None

        still_active = runner.coordinator.get_active_campaign()

        assert still_active["campaign_id"] == campaign_id
        assert still_active["status"] == "paused"

        waiting = [
            item
            for item in runner.coordinator.get_campaign_queue()
            if item["campaign_key"] == "SIM-002"
        ]

        assert len(waiting) == 1
        assert waiting[0]["status"] == "queued"

        print("PASS: Next campaign was not activated.")
        print("PASS: Second campaign remains queued.")

    print("\nALL MALFORMED RECOMMENDATION TESTS PASSED.")


if __name__ == "__main__":
    main()
