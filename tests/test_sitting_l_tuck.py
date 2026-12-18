import unittest

import app
import trees


class SittingLTuckWorkflowTests(unittest.TestCase):
    def state(self):
        return {
            "root_posture": "sitting",
            "pose_archetype": "sitting_l_tuck",
            "sitting_surface_type": "floor",
            "sitting_recline_flow": True,
            "primary_framing": "Full-body framing",
            "camera_azimuth": "front",
        }

    def test_three_folded_tiers_replace_old_attitudes_and_keep_pattern_coverage(self):
        state = self.state()
        node = app.get_tab_node("pose", "sitting_leg_details", state)
        options = [o for o in node["options"] if o["id"].startswith("ltuck_")]
        labels = [o["label"] for o in options]
        for phrase in (
            "slightly folded upwards towards the pelvis and resting along the ground",
            "moderately folded upwards and approximately perpendicular to the pelvis",
            "drawn upwards towards the torso",
        ):
            with self.subTest(phrase=phrase):
                self.assertTrue(any(phrase in label for label in labels), phrase)
        for pattern in ("flush", "flush_tucked", "overlapped", "offset_higher", "offset_fwd", "stagger_mod", "stagger_wide"):
            self.assertTrue(any(o["id"].startswith("ltuck_moderately_folded_" + pattern) for o in options), pattern)
        first_step = node.get("ui_buckets") or node.get("buckets") or []
        held_together = next(o for o in first_step if o.get("display_label") == "Held together")
        state.update(held_together["updates"])
        tier_node = app.get_tab_node("pose", "seated_leg_tier__sitting_leg_details__1", state)
        display_buckets = tier_node.get("ui_buckets") or tier_node.get("buckets") or []
        display_labels = [o.get("display_label", "") for o in display_buckets]
        for label in ("Slightly folded upwards towards the pelvis",
                      "Moderately folded upwards — thigh approximately perpendicular to the pelvis",
                      "Drawn upwards towards the torso"):
            self.assertIn(label, display_labels)

    def test_selected_support_surface_is_named_in_thigh_and_shin_clauses(self):
        table_state = {**self.state(), "sitting_surface_type": "raised_surface",
                       "support_surface_sitting_surface": "table"}
        node = app.get_tab_node("pose", "sitting_leg_details", table_state)
        low_tier = next(o for o in node["options"] if o["id"] == "ltuck_slightly_folded_flush")
        self.assertIn("resting along the table", low_tier["label"])
        table_state.update(low_tier["updates"])
        caption = trees.compile_all_fields(table_state)["LEG CONFIGURATION"]
        self.assertIn("resting along the table", caption)
        self.assertIn("shins held roughly horizontal along the table", caption)

    def test_selected_tier_survives_into_caption(self):
        state = self.state()
        node = app.get_tab_node("pose", "sitting_leg_details", state)
        option = next(o for o in node["options"] if o["id"] == "ltuck_moderately_folded_flush")
        state.update(option["updates"])
        caption = trees.compile_all_fields(state)["LEG CONFIGURATION"]
        self.assertIn("moderately folded", caption)
        self.assertIn("approximately perpendicular to the pelvis", caption)
        self.assertIn("shins held roughly horizontal", caption)


if __name__ == "__main__":
    unittest.main()
