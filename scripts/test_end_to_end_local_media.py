import json
import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from core.database import DatabaseConnections, create_new_database
from core.media.ffmpeg_manager import FFmpegManager
from core.media.source_media_analyzer import SourceMediaAnalyzer
from core.orchestration.campaign_pipeline import CampaignPipelineRunner


class DeterministicTranscriber:
    """Test-only transcript input; extraction, rendering, and inspection are real."""

    def transcribe(self, audio_path):
        return {
            "language": "en",
            "model": "test-fixture",
            "audio_path": str(audio_path),
            "text": "Here is an important idea and how it works.",
            "segments": [{
                "start_ms": 1000,
                "end_ms": 5000,
                "text": "Here is an important idea and how it works.",
            }],
        }


@unittest.skipUnless(
    shutil.which("ffmpeg") and shutil.which("ffprobe"),
    "FFmpeg and FFprobe are required for local media integration.",
)
class LocalMediaPipelineTests(unittest.TestCase):
    def test_real_render_and_quality_gate_stop_for_approval(self):
        with TemporaryDirectory(prefix="local_media_pipeline_") as temp_dir:
            root = Path(temp_dir)
            source = root / "authorized_source.mp4"
            subprocess.run(
                [
                    shutil.which("ffmpeg"),
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=size=360x640:rate=24",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=440:sample_rate=44100",
                    "-t",
                    "8",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    str(source),
                ],
                check=True,
                capture_output=True,
                text=True,
            )

            campaign_path = root / "campaigns.json"
            campaigns_path = (
                Path(__file__).resolve().parents[1]
                / "sample_data"
                / "simulated_campaigns"
                / "campaigns.json"
            )
            campaigns = json.loads(campaigns_path.read_text(encoding="utf-8-sig"))
            campaign = campaigns[0]
            output = campaign["details"]["requirements"]["output"]
            output.update({
                "min_duration_seconds": 4,
                "max_duration_seconds": 6,
                "resolution": "360x640",
                "max_clips_per_source": 1,
            })
            editing = campaign["details"]["requirements"]["editing"]
            editing.update({
                "required_text": [],
                "captions_required": False,
                "hook_required": False,
                "cta_required": False,
                "prohibited_content": [],
                "music_policy": "",
                "required_effects": [],
            })
            campaign_path.write_text(
                json.dumps([campaign]),
                encoding="utf-8",
            )

            database = root / "pipeline.sqlite3"
            create_new_database(database)
            runner = CampaignPipelineRunner(DatabaseConnections(database))
            runner.analyst.analyzer = SourceMediaAnalyzer(
                audio_output_dir=root / "audio",
                frames_output_dir=root / "frames",
            )
            runner.analyst.transcriber = DeterministicTranscriber()
            runner.editor.project_root = root
            runner.quality.project_root = root

            self.assertEqual(
                FFmpegManager().check_installation()["status"],
                "operational",
            )
            self.assertEqual(
                runner.discover_campaigns(campaign_path)["added_to_queue"],
                1,
            )
            active = runner.activate_next_campaign()
            result = runner.process_active_campaign(
                source_path=source,
                source_authorized=True,
            )

            self.assertEqual(result["status"], "awaiting_approval")
            self.assertEqual(
                runner.workflow.get_workflow(active["campaign_id"])["stage"],
                "awaiting_approval",
            )
            coordinates = runner.coordinates.get_current(active["campaign_id"])
            self.assertEqual(coordinates["version"], 2)
            self.assertEqual(
                coordinates["coordinates"]["analysis"]["media_analysis_status"],
                "completed",
            )
            recommendations = coordinates["coordinates"]["analysis"]["recommendations"]
            self.assertEqual(len(recommendations), 1)
            self.assertTrue(recommendations[0]["visual_evidence"])
            self.assertEqual(
                recommendations[0]["visual_analysis_status"],
                "frames_extracted_not_interpreted",
            )

            quality_report = result["quality_report"]
            self.assertEqual(quality_report["status"], "needs_human_review")
            self.assertEqual(quality_report["clips_passed"], 1)
            final_clip = Path(quality_report["final_clips"][0]["output_path"])
            self.assertTrue(final_clip.is_file())
            clip_info = FFmpegManager().probe(final_clip)
            video_stream = next(
                stream for stream in clip_info["streams"]
                if stream["codec_type"] == "video"
            )
            self.assertEqual((video_stream["width"], video_stream["height"]), (360, 640))
            self.assertEqual(
                runner.coordinator.get_active_campaign()["status"],
                "paused",
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
