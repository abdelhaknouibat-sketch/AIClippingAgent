import math
import unittest

from agents.campaign_analyst.agent import CampaignAnalyst


class CampaignAnalystSegmentNormalizationTests(unittest.TestCase):

    @staticmethod
    def normalize(segments=None, transcription=None):
        if transcription is None:
            transcription = {"segments": segments or []}
        return CampaignAnalyst._normalize_segments(transcription)

    def test_converts_milliseconds_trims_text_and_sorts_segments(self):
        result = self.normalize([
            {"start_ms": 2500, "end_ms": 4750, "text": " later "},
            {"start_ms": 1250, "end_ms": 2000, "text": " first "},
        ])

        self.assertEqual(
            result,
            [
                {
                    "start_seconds": 1.25,
                    "end_seconds": 2.0,
                    "text": "first",
                },
                {
                    "start_seconds": 2.5,
                    "end_seconds": 4.75,
                    "text": "later",
                },
            ],
        )

    def test_equal_start_times_preserve_input_order(self):
        result = self.normalize([
            {"start_ms": 1000, "end_ms": 1500, "text": "first"},
            {"start_ms": 1000, "end_ms": 1750, "text": "second"},
            {"start_ms": 500, "end_ms": 900, "text": "earlier"},
        ])

        self.assertEqual(
            [item["text"] for item in result],
            ["earlier", "first", "second"],
        )

    def test_missing_segments_returns_empty_list(self):
        self.assertEqual(
            CampaignAnalyst._normalize_segments({}),
            [],
        )

    def test_missing_start_or_end_timestamp_skips_segment(self):
        result = self.normalize([
            {"end_ms": 1000, "text": "missing start"},
            {"start_ms": 0, "text": "missing end"},
        ])

        self.assertEqual(result, [])

    def test_invalid_timestamp_order_skips_segment(self):
        result = self.normalize([
            {"start_ms": -1, "end_ms": 100, "text": "negative start"},
            {"start_ms": 100, "end_ms": 100, "text": "zero duration"},
            {"start_ms": 200, "end_ms": 100, "text": "negative duration"},
        ])

        self.assertEqual(result, [])

    def test_boolean_timestamps_are_skipped(self):
        for field in ("start_ms", "end_ms"):
            for value in (True, False):
                with self.subTest(field=field, value=value):
                    segment = {
                        "start_ms": 0,
                        "end_ms": 1000,
                        "text": "speech",
                    }
                    segment[field] = value
                    self.assertEqual(self.normalize([segment]), [])

    def test_non_numeric_timestamp_types_are_skipped(self):
        invalid_values = ("100", None, [], {}, object())

        for field in ("start_ms", "end_ms"):
            for value in invalid_values:
                with self.subTest(field=field, value_type=type(value).__name__):
                    segment = {
                        "start_ms": 0,
                        "end_ms": 1000,
                        "text": "speech",
                    }
                    segment[field] = value
                    self.assertEqual(self.normalize([segment]), [])

    def test_non_finite_timestamps_are_skipped(self):
        for field in ("start_ms", "end_ms"):
            for value in (math.nan, math.inf, -math.inf):
                with self.subTest(field=field, value=value):
                    segment = {
                        "start_ms": 0,
                        "end_ms": 1000,
                        "text": "speech",
                    }
                    segment[field] = value
                    self.assertEqual(self.normalize([segment]), [])

    def test_empty_and_whitespace_only_text_are_skipped(self):
        result = self.normalize([
            {"start_ms": 0, "end_ms": 1000, "text": ""},
            {"start_ms": 1000, "end_ms": 2000, "text": " \t\n "},
            {"start_ms": 2000, "end_ms": 3000},
        ])

        self.assertEqual(result, [])

    def test_non_string_text_is_skipped_without_raising(self):
        invalid_values = (None, 42, [], {}, True, b"speech", object())

        for value in invalid_values:
            with self.subTest(value_type=type(value).__name__):
                result = self.normalize([
                    {"start_ms": 0, "end_ms": 1000, "text": value},
                ])
                self.assertEqual(result, [])

    def test_non_mapping_transcription_raises_clear_value_error(self):
        for transcription in (None, [], "invalid", 42):
            with self.subTest(value_type=type(transcription).__name__):
                with self.assertRaisesRegex(ValueError, "(?i)transcription"):
                    CampaignAnalyst._normalize_segments(transcription)

    def test_non_iterable_segments_raise_clear_value_error(self):
        for segments in (None, 42):
            with self.subTest(value=segments):
                with self.assertRaisesRegex(ValueError, "(?i)segments"):
                    CampaignAnalyst._normalize_segments({"segments": segments})

    def test_non_mapping_segment_items_are_skipped(self):
        result = self.normalize([None, 42, "invalid", []])

        self.assertEqual(result, [])

    def test_extremely_large_start_timestamp_is_accepted(self):
        huge_timestamp = 10 ** 309
        result = self.normalize([
            {
                "start_ms": huge_timestamp,
                "end_ms": huge_timestamp * 2,
                "text": "large start",
            },
        ])

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["start_seconds"], 1e306)
        self.assertEqual(result[0]["end_seconds"], 2e306)
        self.assertTrue(math.isfinite(result[0]["start_seconds"]))
        self.assertTrue(math.isfinite(result[0]["end_seconds"]))

    def test_extremely_large_end_timestamp_is_accepted(self):
        huge_timestamp = 10 ** 309
        result = self.normalize([
            {
                "start_ms": 1000,
                "end_ms": huge_timestamp,
                "text": "large end",
            },
        ])

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["start_seconds"], 1.0)
        self.assertEqual(result[0]["end_seconds"], 1e306)
        self.assertTrue(math.isfinite(result[0]["end_seconds"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
