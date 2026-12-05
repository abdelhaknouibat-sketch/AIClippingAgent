import unittest

from agents.content_researcher.agent import ContentResearcherAgent


class FakeAnalyzer:

    def __init__(self, has_audio=True):
        self.has_audio = has_audio

    def analyze(self, source_path, **kwargs):
        return {
            "status": "completed",
            "source": {
                "file_name": "test_video.mp4",
                "duration_seconds": 120.0,
            },
            "audio": {
                "available": self.has_audio,
                "path": "fake_audio.wav" if self.has_audio else None,
            },
            "visual": {
                "frame_paths": [
                    "frame_0001.jpg",
                    "frame_0002.jpg",
                    "frame_0003.jpg",
                ],
            },
        }


class FakeTranscriber:

    def __init__(self, segments):
        self.segments = segments

    def transcribe(self, audio_path):
        return {
            "language": "en",
            "model": "test",
            "text": " ".join(item["text"] for item in self.segments),
            "segments": self.segments,
        }


def segment(start, end, text):
    return {
        "start_ms": start * 1000,
        "end_ms": end * 1000,
        "text": text,
    }


class ContentResearcherQualityTests(unittest.TestCase):

    def create_agent(self, segments, has_audio=True):

        return ContentResearcherAgent(
            analyzer=FakeAnalyzer(has_audio),
            transcriber=FakeTranscriber(segments),
        )

    def test_multiple_speech_groups(self):

        agent = self.create_agent([
            segment(0, 6, "First interesting section."),
            segment(6.5, 12, "More details about the first topic."),
            segment(25, 37, "Another separate topic with useful information."),
        ])

        result = agent.analyze(
            "fake_video.mp4",
            min_duration_seconds=10,
            max_duration_seconds=60,
        )

        self.assertEqual(result["recommendation_count"], 2)
        self.assertAlmostEqual(
            result["recommendations"][0]["start_seconds"], 0
        )
        self.assertAlmostEqual(
            result["recommendations"][1]["start_seconds"], 25
        )

    def test_large_gap_creates_separate_groups(self):

        agent = self.create_agent([
            segment(0, 6, "First section of speech."),
            segment(20, 30, "Second section of speech."),
        ])

        result = agent.analyze(
            "fake_video.mp4",
            min_duration_seconds=5,
            max_duration_seconds=60,
            max_gap_seconds=2,
        )

        self.assertEqual(result["recommendation_count"], 2)

    def test_duration_limits(self):

        agent = self.create_agent([
            segment(0, 4, "This section is too short."),
            segment(10, 30, "This section is longer than the allowed maximum."),
        ])

        result = agent.analyze(
            "fake_video.mp4",
            min_duration_seconds=5,
            max_duration_seconds=15,
        )

        self.assertEqual(result["recommendation_count"], 0)
        self.assertEqual(result["status"], "needs_review")

        self.assertEqual(result["review_item_count"], 1)
        self.assertEqual(len(result["review_items"]), 1)

        review_item = result["review_items"][0]

        self.assertAlmostEqual(review_item["start_seconds"], 10)
        self.assertAlmostEqual(review_item["end_seconds"], 30)
        self.assertAlmostEqual(review_item["duration_seconds"], 20)
        self.assertEqual(review_item["review_status"], "needs_review")

    def test_overlapping_timestamps(self):

        agent = self.create_agent([
            segment(0, 20, "The first speech segment."),
            segment(5, 8, "A shorter nested speech segment."),
            segment(10, 15, "The final speech segment."),
        ])

        result = agent.analyze(
            "fake_video.mp4",
            min_duration_seconds=10,
            max_duration_seconds=20,
        )

        self.assertEqual(result["recommendation_count"], 1)
        clip = result["recommendations"][0]
        self.assertAlmostEqual(clip["start_seconds"], 0)
        self.assertAlmostEqual(clip["end_seconds"], 20)
        self.assertAlmostEqual(clip["duration_seconds"], 20)

    def test_maximum_clip_count(self):

        agent = self.create_agent([
            segment(0, 10, "A short section with useful information."),
            segment(20, 35, "A longer section explaining an important solution."),
            segment(50, 70, "Another section explaining a surprising discovery."),
        ])

        result = agent.analyze(
            "fake_video.mp4",
            min_duration_seconds=5,
            max_duration_seconds=30,
            max_clips=2,
        )

        self.assertEqual(result["recommendation_count"], 2)

    def test_no_audio_returns_review_status(self):

        agent = self.create_agent([], has_audio=False)

        result = agent.analyze("fake_video.mp4")

        self.assertEqual(result["status"], "needs_review")
        self.assertEqual(result["recommendations"], [])
        self.assertIsNone(result["transcription"])

    def test_invalid_duration_settings(self):

        agent = self.create_agent([
            segment(0, 15, "A valid speech section for testing.")
        ])

        with self.assertRaises(ValueError):

            agent.analyze(
                "fake_video.mp4",
                min_duration_seconds=30,
                max_duration_seconds=10,
            )

    def test_visual_frames_are_attached(self):

        agent = self.create_agent([
            segment(0, 12, "A complete speech section for testing.")
        ])

        result = agent.analyze(
            "fake_video.mp4",
            min_duration_seconds=10,
            max_duration_seconds=20,
        )

        clip = result["recommendations"][0]

        self.assertIsInstance(clip["visual_evidence"], list)
        self.assertEqual(
            clip["visual_analysis_status"],
            "frames_extracted_not_interpreted",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
