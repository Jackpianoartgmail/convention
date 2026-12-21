import unittest

import app
import trees
import concise_labels


class FramingDisplayNameTests(unittest.TestCase):
    def test_standing_thigh_crop_uses_cropped_display_name_and_legacy_state_value(self):
        framing = trees._build_framing_node({"root_posture": "standing", "posture_group": "upright"})
        option = next(item for item in framing["options"] if item["id"] == "thigh_up")
        self.assertTrue(option["label"].startswith("Thigh-cropped framing"))
        self.assertEqual(option["updates"]["primary_framing"], "Thigh-up framing")
        self.assertEqual(concise_labels._EXACT_BY_ID["thigh_up"], "Thigh-cropped")

    def test_compiled_composition_uses_cropped_name_without_rewriting_saved_state(self):
        state = {"primary_framing": "Thigh-up framing"}
        composition = trees._format_composition(state)
        self.assertTrue(composition.startswith("Thigh-cropped framing"))
        self.assertEqual(state["primary_framing"], "Thigh-up framing")

    def test_compiled_caption_uses_colored_field_spans(self):
        self.assertIn("caption-field-title", app.INDEX_HTML)
        self.assertIn("caption-field-value", app.INDEX_HTML)
        self.assertIn("renderFormattedCaption(preview, res.formatted_text)", app.INDEX_HTML)

    def test_standing_thigh_crop_archetype_title_uses_cropped_name(self):
        node = trees._build_standing_archetype_node({
            "root_posture": "standing",
            "primary_framing": "Thigh-up framing",
            "knees_visible": False,
        })
        self.assertIn("Thigh-Cropped", node["title"])


if __name__ == "__main__":
    unittest.main()
