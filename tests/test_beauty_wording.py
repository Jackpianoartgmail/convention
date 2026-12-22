import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import appearance
import app


class BeautyWordingTests(unittest.TestCase):
    def test_caption_uses_custom_wording_and_substitutes_y(self):
        wording = {"skin_details": {"Lightly oiled skin": "Lightly oiled Y"}}
        state = {
            "beauty_tags": {"skin_details": ["Lightly oiled skin"]},
            "beauty_y": {"skin_details": {"Lightly oiled skin": "shoulders"}},
        }
        with patch.object(appearance, "custom_wording", return_value=wording):
            fields = dict(appearance.caption_fields(state))
        self.assertIn("Lightly oiled shoulders", fields["BEAUTY / APPEARANCE"])
        self.assertNotIn("Lightly oiled skin", fields["BEAUTY / APPEARANCE"])

    def test_caption_uses_z_magnitude_for_beauty(self):
        wording = {"skin_details": {"Lightly oiled skin": "Z oiled Y"}}
        state = {
            "beauty_tags": {"skin_details": ["Lightly oiled skin"]},
            "beauty_y": {"skin_details": {"Lightly oiled skin": "shoulders"}},
            "beauty_z": {"skin_details": {"Lightly oiled skin": "heavily"}},
        }
        with patch.object(appearance, "custom_wording", return_value=wording):
            fields = dict(appearance.caption_fields(state))
        self.assertIn("Heavily oiled shoulders", fields["BEAUTY / APPEARANCE"])

    def test_tattoos_and_skin_surface_traits_are_beauty_not_phenotype(self):
        fields = dict(appearance.caption_fields({
            "subject_race": "Western European",
            "beauty_tags": {
                "skin_tone": ["Fair skin"],
                "skin_details": ["Tattooed", "Oiled skin"],
            },
        }))
        self.assertIn("fair skin", fields["RACE / PHENOTYPE"])
        self.assertNotIn("tattooed", fields["RACE / PHENOTYPE"].lower())
        self.assertNotIn("oiled", fields["RACE / PHENOTYPE"].lower())
        self.assertIn("tattooed skin", fields["BEAUTY / APPEARANCE"].lower())
        self.assertIn("oiled skin", fields["BEAUTY / APPEARANCE"].lower())

    def test_caption_substitutes_beauty_magnitude_z(self):
        wording = {"frame": {"Lanky": "Z Lanky"}}
        state = {
            "beauty_tags": {"frame": ["Lanky"]},
            "beauty_z": {"frame": {"Lanky": "heavily"}},
        }
        with patch.object(appearance, "custom_wording", return_value=wording):
            fields = dict(appearance.caption_fields(state))
        self.assertIn("heavily Lanky", fields["BEAUTY / APPEARANCE"])

    def test_skin_detail_caption_substitutes_magnitude_and_body_part(self):
        wording = {"skin_details": {"Lightly oiled skin": "Z oiled Y"}}
        state = {
            "beauty_tags": {"skin_details": ["Lightly oiled skin"]},
            "beauty_y": {"skin_details": {"Lightly oiled skin": "shoulders"}},
            "beauty_z": {"skin_details": {"Lightly oiled skin": "heavily"}},
        }
        with patch.object(appearance, "custom_wording", return_value=wording):
            fields = dict(appearance.caption_fields(state))
        self.assertIn("Heavily oiled shoulders", fields["BEAUTY / APPEARANCE"])

    def test_caption_keeps_original_when_no_custom_wording_exists(self):
        state = {"beauty_tags": {"skin_details": ["Lightly oiled skin"]}}
        with patch.object(appearance, "custom_wording", return_value={}):
            fields = dict(appearance.caption_fields(state))
        self.assertIn("Lightly oiled skin", fields["BEAUTY / APPEARANCE"])

    def test_full_option_editor_persists_y_choices(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(appearance, "_CUSTOM_WORDING_PATH", Path(directory) / "wording.json"), patch.object(appearance, "_CUSTOM_Y_PATH", Path(directory) / "choices.json"), patch.object(appearance, "_CUSTOM_Z_PATH", Path(directory) / "z_choices.json"), patch.object(appearance, "_CUSTOM_DISPLAY_PATH", Path(directory) / "display.json"):
                wording, choices, display, z_choices = appearance.set_custom_beauty_option("skin_details", "Lightly oiled skin", "Lightly oiled Y", ["shoulders", "legs"], "Lightly oiled Y")
                self.assertEqual(wording["skin_details"]["Lightly oiled skin"], "Lightly oiled Y")
                self.assertEqual(choices["skin_details"]["Lightly oiled skin"], ["shoulders", "legs"])
                self.assertEqual(display["skin_details"]["Lightly oiled skin"], "Lightly oiled Y")
                self.assertEqual(z_choices, {})
                _, _, _, saved_z = appearance.set_custom_beauty_option("frame", "Lanky", "Z Lanky", [], "Lanky", ["lightly", "heavily"])
                self.assertEqual(saved_z["frame"]["Lanky"], ["lightly", "heavily"])
                with self.assertRaises(ValueError):
                    appearance.set_custom_beauty_option("skin_details", "Lightly oiled skin", "Lightly oiled Y", [])

    def test_search_displays_custom_name_but_applies_original_option_id(self):
        script = app.INDEX_HTML
        start = script.index("function beautySearchCatalog(")
        end = script.index("function soloActionSearchCatalog(", start)
        catalog = script[start:end]
        self.assertIn("custom_labels", catalog)
        self.assertIn("canonical_title: label", catalog)
        search_start = script.index("function beautySearchControl(")
        search_end = script.index("function isPoseActionView(", search_start)
        search = script[search_start:search_end]
        self.assertIn("match.canonical_title || match.title", search)

    def test_wording_rejects_x_and_unknown_option(self):
        with self.assertRaises(ValueError):
            appearance.set_custom_wording("skin_details", "Lightly oiled skin", "Oiled X")
        with self.assertRaises(ValueError):
            appearance.set_custom_wording("missing", "Unknown", "Anything")


if __name__ == "__main__":
    unittest.main()
