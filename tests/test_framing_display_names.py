import unittest

import trees
import concise_labels


class FramingDisplayNameTests(unittest.TestCase):
    def test_standing_thigh_crop_uses_cropped_display_name_and_legacy_state_value(self):
        framing = trees._build_framing_node({"root_posture": "standing", "posture_group": "upright"})
        option = next(item for item in framing["options"] if item["id"] == "thigh_up")
        self.assertTrue(option["label"].startswith("Thigh-cropped framing"))
        self.assertEqual(option["updates"]["primary_framing"], "Thigh-up framing")
        self.assertEqual(concise_labels._EXACT_BY_ID["thigh_up"], "Thigh-cropped")

    def test_standing_thigh_crop_archetype_title_uses_cropped_name(self):
        node = trees._build_standing_archetype_node({
            "root_posture": "standing",
            "primary_framing": "Thigh-up framing",
            "knees_visible": False,
        })
        self.assertIn("Thigh-Cropped", node["title"])


if __name__ == "__main__":
    unittest.main()
