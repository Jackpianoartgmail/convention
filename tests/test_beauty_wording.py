import unittest
from unittest.mock import patch

import appearance


class BeautyWordingTests(unittest.TestCase):
    def test_caption_uses_custom_wording_and_substitutes_y(self):
        wording = {"skin_details": {"Lightly oiled skin": "Lightly oiled Y"}}
        state = {
            "beauty_tags": {"skin_details": ["Lightly oiled skin"]},
            "beauty_y": {"skin_details": {"Lightly oiled skin": "shoulders"}},
        }
        with patch.object(appearance, "custom_wording", return_value=wording):
            fields = dict(appearance.caption_fields(state))
        self.assertIn("Lightly oiled shoulders", fields["RACE / PHENOTYPE"])
        self.assertNotIn("Lightly oiled skin", fields["RACE / PHENOTYPE"])

    def test_caption_keeps_original_when_no_custom_wording_exists(self):
        state = {"beauty_tags": {"skin_details": ["Lightly oiled skin"]}}
        with patch.object(appearance, "custom_wording", return_value={}):
            fields = dict(appearance.caption_fields(state))
        self.assertIn("Lightly oiled skin", fields["RACE / PHENOTYPE"])

    def test_wording_rejects_x_and_unknown_option(self):
        with self.assertRaises(ValueError):
            appearance.set_custom_wording("skin_details", "Lightly oiled skin", "Oiled X")
        with self.assertRaises(ValueError):
            appearance.set_custom_wording("missing", "Unknown", "Anything")


if __name__ == "__main__":
    unittest.main()
