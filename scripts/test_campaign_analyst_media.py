import json
import unittest
from unittest.mock import patch

from pathlib import Path
from tempfile import TemporaryDirectory

from core.contracts.production_coordinates import ProductionCoordinatesContract
from core.database import DatabaseConnections, create_new_database
from core.orchestration.campaign_coordinator import CampaignCoordinator
from agents.campaign_analyst.agent import CampaignAnalyst


class FakeSourceMediaAnalyzer:

    def analyze(self, source_path, **kwargs):
        return {
            "status": "completed",
            "source": {
                "duration_seconds": 20,
                "video": {"resolution": "640x360"},
            },
            "audio": {
                "available": True,
                "path": str(source_path) + ".wav",
                "sample_rate": 16000,
                "channels": 1,
            },
            "visual": {
                "frame_count": 1,
                "frame_paths": [str(source_path) + ".frame.jpg"],
            },
        }


class FakeTranscriber:

    def transcribe(self, audio_path):
        return {
            "language": "en",
            "model": "test",
            "audio_path": audio_path,
            "text": "Here is an important example for the test.",
            "segments": [{
                "start_ms": 1000,
                "end_ms": 5000,
                "text": "Here is an important example for the test.",
            }],
        }


class NoAudioAnalyzer:

    def analyze(self, source_path, **kwargs):
        return {
            "status": "completed",
            "source": {
                "duration_seconds": 20,
                "video": {"resolution": "640x360"},
            },
            "audio": {
                "available": False,
                "path": None,
                "sample_rate": None,
                "channels": None,
            },
            "visual": {"frame_count": 0, "frame_paths": []},
        }


class CampaignAnalystMediaTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = TemporaryDirectory(prefix="analyst_media_test_")
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.database = self.root / "test.sqlite3"
        create_new_database(self.database)
        self.coordinator = CampaignCoordinator(
            DatabaseConnections(self.database)
        )
        self.campaign = json.loads(
            Path("sample_data/simulated_campaigns/campaigns.json")
            .read_text(encoding="utf-8-sig")
        )[0]
        self.campaign["details"]["requirements"]["output"].update({
            "min_duration_seconds": 4,
            "max_duration_seconds": 4,
            "max_clips_per_source": 1,
        })
        self.coordinator.discover_campaign(
            self.campaign["campaign_key"],
            self.campaign["platform"],
            self.campaign["title"],
            self.campaign.get("campaign_url"),
            self.campaign["details"],
        )
        self.active = self.coordinator.start_next_campaign()
        self.analyst = CampaignAnalyst(
            self.coordinator,
            analyzer=FakeSourceMediaAnalyzer(),
            transcriber=FakeTranscriber(),
        )
        self.analyst.register()

    def test_analysis_saves_valid_recommendations_and_evidence(self):
        source = self.root / "authorized_source.mp4"
        source.write_bytes(b"test source video")
        task_id = self.analyst.submit_analysis_task(
            self.active["campaign_id"],
            source_path=source,
            source_authorized=True,
        )
        result = self.coordinator.run_agent_task(
            self.active["campaign_id"],
            task_id,
        )

        self.assertEqual(result["status"], "completed")
        report = result["result"]
        self.assertEqual(report["status"], "ready_for_production")
        self.assertEqual(report["coordinates_version"], 2)

        saved = self.analyst.store.get_current(self.active["campaign_id"])
        coordinates = saved["coordinates"]
        self.assertEqual(saved["version"], 2)
        self.assertTrue(ProductionCoordinatesContract.validate(coordinates) == [])
        self.assertEqual(
            set(coordinates) - {"coordinates_version", "schema_version"},
            set(ProductionCoordinatesContract.REQUIRED_SECTIONS),
        )
        analysis = coordinates["analysis"]
        self.assertEqual(analysis["recommendation_count"], 1)
        self.assertEqual(
            analysis["recommendations"][0]["start_seconds"], 1
        )
        self.assertEqual(
            analysis["source_analysis"]["visual"]["interpretation_status"],
            "frames_extracted_not_interpreted",
        )
        self.assertEqual(
            analysis["source_identity"]["path"],
            str(source.resolve()),
        )
        self.assertEqual(
            self.analyst._validate_recommendations(
                analysis["recommendations"]
            ),
            analysis["recommendations"],
        )

    def test_missing_source_is_reviewed_without_media_tool_initialization(self):
        task_id = self.analyst.submit_analysis_task(
            self.active["campaign_id"],
            source_path=self.root / "missing.mp4",
            source_authorized=True,
        )
        result = self.coordinator.run_agent_task(
            self.active["campaign_id"],
            task_id,
        )

        self.assertEqual(result["status"], "completed")
        report = result["result"]
        self.assertEqual(report["status"], "needs_review")
        self.assertEqual(report["media_analysis_status"], "needs_review")
        self.assertIn("not found", report["media_analysis_reason"])
        self.assertEqual(report["recommendation_count"], 0)
        self.assertEqual(
            self.coordinator.get_active_campaign()["status"],
            "paused",
        )

    def test_missing_audio_does_not_initialize_optional_transcriber(self):
        self.analyst.analyzer = NoAudioAnalyzer()
        self.analyst.transcriber = None
        source = self.root / "silent_source.mp4"
        source.write_bytes(b"test silent source")

        report = self.analyst.analyze_source(
            source,
            min_duration_seconds=4,
            max_duration_seconds=4,
            max_clips=1,
        )

        self.assertEqual(report["status"], "needs_review")
        self.assertEqual(report["reason"], "Source video has no audio track.")
        self.assertIsNone(self.analyst.transcriber)

    def test_unavailable_whisper_model_fails_analysis_safely(self):
        self.analyst.transcriber = None
        source = self.root / "source_without_available_model.mp4"
        source.write_bytes(b"test source")
        task_id = self.analyst.submit_analysis_task(
            self.active["campaign_id"],
            source_path=source,
            source_authorized=True,
        )

        with patch(
            "agents.campaign_analyst.agent.WhisperTranscriber",
            side_effect=FileNotFoundError("Whisper model missing"),
        ):
            result = self.coordinator.run_agent_task(
                self.active["campaign_id"],
                task_id,
            )

        self.assertEqual(result["status"], "completed")
        self.assertEqual(
            result["result"]["media_analysis_status"],
            "needs_review",
        )
        self.assertIn(
            "Whisper model missing",
            result["result"]["media_analysis_reason"],
        )
        self.assertEqual(result["result"]["recommendation_count"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
