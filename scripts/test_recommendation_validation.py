import math
import unittest

from agents.campaign_analyst.agent import CampaignAnalyst


class ClipRecommendationValidationTests(unittest.TestCase):

    def test_valid_recommendations(self):
        recommendations = [
            {"start_seconds": 1.5, "duration_seconds": 4},
            {"start_seconds": 10, "duration_seconds": 20.5}
        ]

        result = CampaignAnalyst._validate_recommendations(
            recommendations
        )

        self.assertEqual(result, recommendations)

    def test_empty_list_is_valid(self):
        result = CampaignAnalyst._validate_recommendations([])
        self.assertEqual(result, [])

    def test_non_list_is_rejected(self):
        for value in (None, {}, "invalid", 123):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "Invalid recommendations"):
                    CampaignAnalyst._validate_recommendations(value)

    def test_non_dictionary_item_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Invalid structure"):
            CampaignAnalyst._validate_recommendations([None])

    def test_invalid_start_times_are_rejected(self):
        invalid_values = [-1, "1", True, None, math.nan, math.inf, -math.inf]

        for value in invalid_values:
            with self.subTest(start_seconds=value):
                recommendation = {
                    "start_seconds": value,
                    "duration_seconds": 5
                }

                with self.assertRaisesRegex(ValueError, "Invalid start time"):
                    CampaignAnalyst._validate_recommendations(
                        [recommendation]
                    )

    def test_invalid_durations_are_rejected(self):
        invalid_values = [0, -1, "5", True, None, math.nan, math.inf, -math.inf]

        for value in invalid_values:
            with self.subTest(duration_seconds=value):
                recommendation = {
                    "start_seconds": 1,
                    "duration_seconds": value
                }

                with self.assertRaisesRegex(ValueError, "Invalid duration"):
                    CampaignAnalyst._validate_recommendations(
                        [recommendation]
                    )


if __name__ == "__main__":
    unittest.main(verbosity=2)
