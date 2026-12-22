import unittest

import appearance


class MixedRaceLabelsTests(unittest.TestCase):
    def test_requested_mixed_race_categories_exist_in_dark_to_light_order(self):
        expected = [
            "African mixed race",
            "Middle Eastern mixed race",
            "Asian mixed race",
            "European mixed race",
        ]
        positions = [appearance.RACES.index(label) for label in expected]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("Mixed-race", appearance.RACES)
        self.assertIn("Afro-Latina", appearance.RACES)
        self.assertIn("Afro-Middle Eastern", appearance.RACES)

    def test_mixed_race_label_compiles(self):
        fields = dict(appearance.caption_fields({"subject_race": "European mixed race"}))
        self.assertIn("European mixed race", fields["RACE / PHENOTYPE"])


if __name__ == "__main__":
    unittest.main()
