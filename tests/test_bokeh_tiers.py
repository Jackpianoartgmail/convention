import unittest

import appearance


class BokehTierTests(unittest.TestCase):
    def test_three_bokeh_tiers_are_single_choice_beauty_options(self):
        group = appearance.BY_ID["bokeh"]
        self.assertTrue(group["single"])
        self.assertEqual(group["options"], ["Slight bokeh", "Moderate bokeh", "Full bokeh"])
        self.assertIn("bokeh", next(tab for tab in appearance.TABS if tab["id"] == "body")["groups"])

    def test_selected_tier_appears_in_compiled_appearance_caption(self):
        fields = dict(appearance.caption_fields({"beauty_tags": {"bokeh": ["Moderate bokeh"]}}))
        self.assertIn("Moderate bokeh", fields["BEAUTY / APPEARANCE"])


if __name__ == "__main__":
    unittest.main()
