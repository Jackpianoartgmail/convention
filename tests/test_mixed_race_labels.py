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

    def test_black_is_renamed_to_black_african_and_afro_american_is_added(self):
        self.assertIn("Black — African", appearance.RACES)
        self.assertIn("Afro-American", appearance.RACES)
        state = {
            "subject_race": "Black",
            "group_race_skin": {
                "slots": {"first": {"race": "Black"}},
                "man_labels": {"race": "Black"},
                "counts": {"race": {"Black": 2}},
            },
        }
        appearance.migrate_black_race_label(state)
        self.assertEqual(state["subject_race"], "Black — African")
        self.assertEqual(state["group_race_skin"]["slots"]["first"]["race"], "Black — African")
        self.assertEqual(state["group_race_skin"]["man_labels"]["race"], "Black — African")
        self.assertEqual(state["group_race_skin"]["counts"]["race"], {"Black — African": 2})

    def test_mixed_race_label_compiles(self):
        fields = dict(appearance.caption_fields({"subject_race": "European mixed race"}))
        self.assertIn("European mixed race", fields["RACE / PHENOTYPE"])


if __name__ == "__main__":
    unittest.main()
