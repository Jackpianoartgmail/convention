import unittest

import app
import trees


class SittingLTuckWorkflowTests(unittest.TestCase):
    def state(self, **updates):
        state = {
            "root_posture": "sitting",
            "pose_archetype": "sitting_l_tuck",
            "sitting_surface_type": "floor",
            "sitting_recline_flow": True,
            "primary_framing": "Full-body framing",
            "camera_azimuth": "bottom_end",
            "sitting_l_tuck_thigh_fold": "moderately_folded",
            "sitting_l_tuck_thigh_relation": "stacked",
            "sitting_l_tuck_cross_depth": "moderate",
            "sitting_l_tuck_thigh_occlusion": "partially_occluded",
            "sitting_l_tuck_knee_bend": "moderately_bent",
            "sitting_l_tuck_shin_relation": "perfectly_together",
        }
        state.update(updates)
        return state

    def test_actual_ui_sequence_and_one_owner_per_choice(self):
        state = self.state()
        self.assertEqual(app.advance_tab_node("pose", "sitting_surface", state), "sitting_l_tuck_thigh_fold")
        cases = {
            "sitting_l_tuck_thigh_fold": "sitting_l_tuck_thigh_fold",
            "sitting_l_tuck_thigh_relation": "sitting_l_tuck_thigh_relation",
            "sitting_l_tuck_cross_depth": "sitting_l_tuck_cross_depth",
            "sitting_l_tuck_thigh_occlusion": "sitting_l_tuck_thigh_occlusion",
            "sitting_l_tuck_knee_bend": "sitting_l_tuck_knee_bend",
            "sitting_l_tuck_shin_relation": "sitting_l_tuck_shin_relation",
        }
        for node_id, owner in cases.items():
            self.assertTrue(app._headstart_leg_node(node_id))
            node = app.get_tab_node("pose", node_id, state)
            for option in node["options"]:
                if option["id"] == "__silent_default__":
                    continue
                keys = {key for key in option.get("updates", {}) if not key.startswith("_")}
                self.assertEqual(keys, {owner}, (node_id, option["id"]))

        self.assertEqual(app.advance_tab_node("pose", "sitting_l_tuck_thigh_fold", state),
                         "sitting_l_tuck_thigh_relation")
        self.assertEqual(app.advance_tab_node("pose", "sitting_l_tuck_thigh_relation", state),
                         "sitting_l_tuck_thigh_occlusion")
        crossed = self.state(sitting_l_tuck_thigh_relation="crossed")
        self.assertEqual(app.advance_tab_node("pose", "sitting_l_tuck_thigh_relation", crossed),
                         "sitting_l_tuck_cross_depth")
        self.assertEqual(app.advance_tab_node("pose", "sitting_l_tuck_cross_depth", crossed),
                         "sitting_l_tuck_thigh_occlusion")
        self.assertEqual(app.advance_tab_node("pose", "sitting_l_tuck_knee_bend", state),
                         "sitting_l_tuck_shin_relation")

    def test_depth_occlusion_bend_and_simple_shin_togetherness_caption(self):
        state = self.state(
            sitting_l_tuck_thigh_fold="drawn_up",
            sitting_l_tuck_thigh_relation="crossed",
            sitting_l_tuck_cross_depth="deep",
            sitting_l_tuck_thigh_occlusion="fully_occluded",
            sitting_l_tuck_knee_bend="sharply_bent",
            sitting_l_tuck_shin_relation="not_perfectly_together",
        )
        caption = trees.compile_all_fields(state)["LEG CONFIGURATION"]
        self.assertIn("thighs are drawn upwards towards the torso and deeply crossed", caption)
        self.assertIn("bottom-end view", caption)
        self.assertIn("fully occluded", caption)
        self.assertIn("Both knees are sharply bent", caption)
        self.assertIn("shins are not perfectly together", caption)

    def test_cross_depth_has_three_explicit_choices_and_occlusion_has_two(self):
        cross = app.get_tab_node("pose", "sitting_l_tuck_cross_depth", self.state())
        cross_values = {o["updates"]["sitting_l_tuck_cross_depth"] for o in cross["options"]
                        if "sitting_l_tuck_cross_depth" in o.get("updates", {})}
        self.assertEqual(cross_values, {"partial", "moderate", "deep"})
        occlusion = app.get_tab_node("pose", "sitting_l_tuck_thigh_occlusion", self.state())
        occlusion_values = {o["updates"]["sitting_l_tuck_thigh_occlusion"] for o in occlusion["options"]
                            if "sitting_l_tuck_thigh_occlusion" in o.get("updates", {})}
        self.assertEqual(occlusion_values, {"partially_occluded", "fully_occluded"})

    def test_legacy_saved_caption_falls_back_without_new_fields(self):
        old = self.state()
        for key in tuple(old):
            if key.startswith("sitting_l_tuck_"):
                old.pop(key)
        old["sitting_leg_clause"] = "The legs are held together and bent at the knees, with the thighs level."
        self.assertFalse(trees._is_sitting_structured_legs_active(old))
        self.assertIn("thighs level", trees.compile_all_fields(old)["LEG CONFIGURATION"])


if __name__ == "__main__":
    unittest.main()
