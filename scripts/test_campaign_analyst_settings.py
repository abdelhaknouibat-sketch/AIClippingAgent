import math
import unittest

from agents.campaign_analyst.agent import CampaignAnalyst


class CampaignAnalystSettingsTests(unittest.TestCase):

    @staticmethod
    def validate(
        min_duration_seconds=1,
        max_duration_seconds=10,
        max_clips=3,
        max_gap_seconds=2.0,
    ):
        return CampaignAnalyst._validate_settings(
            min_duration_seconds,
            max_duration_seconds,
            max_clips,
            max_gap_seconds,
        )

    def assert_invalid_settings(self, expected_message, **settings):
        with self.assertRaises(ValueError) as context:
            self.validate(**settings)

        self.assertEqual(str(context.exception), expected_message)

    def test_valid_integer_and_float_settings(self):
        self.assertIsNone(
            self.validate(
                min_duration_seconds=1,
                max_duration_seconds=10,
                max_clips=3,
                max_gap_seconds=0.5,
            )
        )

        self.assertIsNone(
            self.validate(
                min_duration_seconds=1.5,
                max_duration_seconds=10.5,
                max_clips=1,
                max_gap_seconds=2,
            )
        )

    def test_equal_minimum_and_maximum_durations_are_valid(self):
        self.assertIsNone(
            self.validate(
                min_duration_seconds=4,
                max_duration_seconds=4,
            )
        )

    def test_zero_speech_gap_is_valid(self):
        self.assertIsNone(self.validate(max_gap_seconds=0))

    def test_invalid_minimum_durations_are_rejected(self):
        cases = (
            (0, "Minimum duration must be positive."),
            (-1, "Minimum duration must be a valid non-negative number."),
            (True, "Minimum duration must be a valid non-negative number."),
            ("1", "Minimum duration must be a valid non-negative number."),
            (None, "Minimum duration must be a valid non-negative number."),
            (math.nan, "Minimum duration must be a valid non-negative number."),
            (math.inf, "Minimum duration must be a valid non-negative number."),
            (-math.inf, "Minimum duration must be a valid non-negative number."),
        )

        for value, message in cases:
            with self.subTest(min_duration_seconds=value):
                self.assert_invalid_settings(
                    message,
                    min_duration_seconds=value,
                )

    def test_invalid_maximum_durations_are_rejected(self):
        cases = (
            (0, "Maximum duration cannot be below minimum duration."),
            (-1, "Maximum duration must be a valid non-negative number."),
            (True, "Maximum duration must be a valid non-negative number."),
            ("10", "Maximum duration must be a valid non-negative number."),
            (None, "Maximum duration must be a valid non-negative number."),
            (math.nan, "Maximum duration must be a valid non-negative number."),
            (math.inf, "Maximum duration must be a valid non-negative number."),
            (-math.inf, "Maximum duration must be a valid non-negative number."),
        )

        for value, message in cases:
            with self.subTest(max_duration_seconds=value):
                self.assert_invalid_settings(
                    message,
                    max_duration_seconds=value,
                )

    def test_maximum_duration_below_minimum_is_rejected(self):
        self.assert_invalid_settings(
            "Maximum duration cannot be below minimum duration.",
            min_duration_seconds=5,
            max_duration_seconds=4,
        )

    def test_invalid_speech_gaps_are_rejected(self):
        invalid_values = (
            -1,
            True,
            "1",
            None,
            math.nan,
            math.inf,
            -math.inf,
        )

        for value in invalid_values:
            with self.subTest(max_gap_seconds=value):
                self.assert_invalid_settings(
                    "Maximum speech gap must be a valid non-negative number.",
                    max_gap_seconds=value,
                )

    def test_invalid_clip_counts_are_rejected(self):
        invalid_values = (0, -1, True, 1.0, "1", None)

        for value in invalid_values:
            with self.subTest(max_clips=value):
                self.assert_invalid_settings(
                    "Maximum clips must be a positive integer.",
                    max_clips=value,
                )

    def test_validation_order_for_multiple_invalid_settings(self):
        self.assert_invalid_settings(
            "Maximum duration must be a valid non-negative number.",
            min_duration_seconds=0,
            max_duration_seconds=-1,
            max_clips=0,
            max_gap_seconds=-1,
        )

        self.assert_invalid_settings(
            "Maximum speech gap must be a valid non-negative number.",
            min_duration_seconds=0,
            max_duration_seconds=0,
            max_clips=0,
            max_gap_seconds=-1,
        )

    def test_extremely_large_minimum_duration_is_accepted(self):
        huge_integer = 10 ** 10000
        self.assertIsNone(
            self.validate(
                min_duration_seconds=huge_integer,
                max_duration_seconds=huge_integer + 1,
            )
        )

    def test_extremely_large_maximum_duration_is_accepted(self):
        huge_integer = 10 ** 10000
        self.assertIsNone(
            self.validate(max_duration_seconds=huge_integer)
        )

    def test_extremely_large_speech_gap_is_accepted(self):
        huge_integer = 10 ** 10000
        self.assertIsNone(
            self.validate(max_gap_seconds=huge_integer)
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
