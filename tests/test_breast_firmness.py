import unittest

import appearance


class BreastFirmnessTests(unittest.TestCase):
    def test_firm_breasts_is_an_independent_modifier_and_compiles(self):
        self.assertIn("Firm breasts", appearance.BY_ID["breast_modifiers"]["options"])
        fields = dict(appearance.caption_fields({
            "beauty_tags": {
                "breasts": ["Full breasts"],
                "breast_shape": ["Teardrop breasts"],
                "breast_modifiers": ["Firm breasts"],
            }
        }))
        self.assertIn("full teardrop-shaped firm breasts", fields["BEAUTY / APPEARANCE"].lower())


if __name__ == "__main__":
    unittest.main()
