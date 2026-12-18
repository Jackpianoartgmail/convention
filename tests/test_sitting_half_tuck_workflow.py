import unittest

import app
import trees


class SittingHalfTuckWorkflowTests(unittest.TestCase):
    def state(self, **updates):
        state = {
            "root_posture": "sitting",
            "pose_archetype": "sitting_half_tuck",
            "sitting_surface_type": "floor",
            "sitting_recline_flow": True,
            "primary_framing": "Full-body framing",
            "camera_azimuth": "front",
            "sitting_half_tuck_thigh_angle": "moderately_folded",
            "sitting_half_tuck_knee_bend": "moderate",
            "sitting_half_tuck_shin_angle": "vertical",
            "sitting_half_tuck_shin_degree": "moderately",
            "sitting_half_tuck_shin_visibility": "visible",
        }
        state.update(updates)
        return state

    def test_independent_nodes_own_one_dimension_and_describe_asymmetric_legs(self):
        state = self.state()
        self.assertEqual(app.advance_tab_node("pose", "sitting_surface", state),
                         "sitting_half_tuck_thigh_angle")
        cases = {
            "sitting_half_tuck_thigh_angle": "sitting_half_tuck_thigh_angle",
            "sitting_half_tuck_knee_bend": "sitting_half_tuck_knee_bend",
            "sitting_half_tuck_shin_visibility": "sitting_half_tuck_shin_visibility",
            "sitting_half_tuck_shin_angle": "sitting_half_tuck_shin_angle",
            "sitting_half_tuck_shin_degree": "sitting_half_tuck_shin_degree",
        }
        for node_id, owner in cases.items():
            node = app.get_tab_node("pose", node_id, self.state())
            self.assertTrue(node["title"])
            for option in node["options"]:
                if option["id"] == "__silent_default__":
                    continue
                keys = {key for key in option.get("updates", {}) if not key.startswith("_")}
                self.assertEqual(keys, {owner}, (node_id, option["id"]))

        thigh = app.get_tab_node("pose", "sitting_half_tuck_thigh_angle", self.state())
        self.assertIn("upper leg stays extended along the ground", thigh["prompt"])
        thigh_options = [o for o in thigh["options"] if o["id"] != "__silent_default__"]
        self.assertEqual([o["updates"]["sitting_half_tuck_thigh_angle"] for o in thigh_options],
                         ["slightly_folded", "moderately_folded", "drawn_up"])
        self.assertEqual([o["label"] for o in thigh_options], [
            "Slightly folded upwards towards the pelvis; resting along the ground",
            "Moderately folded upwards and approximately perpendicular to the pelvis",
            "Drawn upwards towards the torso",
        ])
        knee = app.get_tab_node("pose", "sitting_half_tuck_knee_bend", self.state())
        labels = [o["label"] for o in knee["options"] if o["id"] != "__silent_default__"]
        self.assertEqual(labels, ["Lower leg slightly folded", "Lower leg moderately folded", "Lower leg tightly folded"])

    def test_direction_then_degree_tier_and_visibility_routing(self):
        s = self.state(sitting_half_tuck_shin_visibility="visible")
        self.assertEqual(app.advance_tab_node("pose", "sitting_half_tuck_thigh_angle", s), "sitting_half_tuck_knee_bend")
        self.assertEqual(app.advance_tab_node("pose", "sitting_half_tuck_knee_bend", s), "sitting_half_tuck_shin_visibility")
        self.assertEqual(app.advance_tab_node("pose", "sitting_half_tuck_shin_visibility", s), "sitting_half_tuck_shin_angle")
        direction_node = app.get_tab_node("pose", "sitting_half_tuck_shin_angle", s)
        direction_options = [o for o in direction_node["options"] if o["id"] != "__silent_default__"]
        self.assertEqual([o["updates"]["sitting_half_tuck_shin_angle"] for o in direction_options],
                         ["vertical", "forward", "backward"])
        s["sitting_half_tuck_shin_angle"] = "backward"
        self.assertEqual(app.advance_tab_node("pose", "sitting_half_tuck_shin_angle", s), "sitting_half_tuck_shin_degree")
        backward = app.get_tab_node("pose", "sitting_half_tuck_shin_degree", self.state(sitting_half_tuck_shin_angle="backward"))
        self.assertEqual([o["label"] for o in backward["options"] if o["id"] != "__silent_default__"],
                         ["Slightly backward", "Moderately backward", "Sharply folded backward"])
        self.assertEqual(app.advance_tab_node("pose", "sitting_half_tuck_shin_degree", s), "sitting_stagger")

        hidden = self.state(sitting_half_tuck_shin_visibility="occluded")
        self.assertEqual(app.advance_tab_node("pose", "sitting_half_tuck_shin_visibility", hidden), "sitting_stagger")

        cropped = self.state(primary_framing="Thigh-up framing")
        self.assertEqual(app.advance_tab_node("pose", "sitting_half_tuck_knee_bend", cropped),
                         trees._resolve_sitting_post_leg_entry(cropped))
        cropped_caption = trees._compile_sitting_half_tuck_legs(cropped)
        self.assertNotIn("knee", cropped_caption)
        self.assertNotIn("shin", cropped_caption)

    def test_selected_support_surface_is_named_in_half_tuck(self):
        table = self.state(sitting_surface_type="raised_surface",
                           support_surface_sitting_surface="table",
                           sitting_half_tuck_thigh_angle="slightly_folded")
        node = app.get_tab_node("pose", "sitting_half_tuck_thigh_angle", table)
        low = next(o for o in node["options"] if o["id"] == "half_tuck_thigh_slightly_folded")
        self.assertIn("resting along the table", low["label"])
        caption = trees._compile_sitting_half_tuck_legs(table)
        self.assertIn("upper leg is extended along the table", caption)
        self.assertIn("resting along the table", caption)

    def test_legacy_lower_thigh_values_map_to_closest_fold_tier(self):
        cases = {
            "downward": "slightly folded upwards towards the pelvis",
            "level": "moderately folded upwards and approximately perpendicular",
            "upward": "drawn upwards towards the torso",
        }
        for old_value, phrase in cases.items():
            with self.subTest(old_value=old_value):
                caption = trees._compile_sitting_half_tuck_legs(
                    self.state(sitting_half_tuck_thigh_angle=old_value))
                self.assertIn(phrase, caption)

    def test_legacy_saved_clause_falls_back_when_dimension_state_is_absent(self):
        old = {
            "root_posture": "sitting",
            "pose_archetype": "sitting_half_tuck",
            "sitting_leg_clause": "Asymmetrical; the upper leg is extended along the ground, while the lower leg is tightly folded.",
        }
        self.assertEqual(trees._is_sitting_structured_legs_active(old), False)
        self.assertIn("tightly folded", trees.compile_all_fields(old)["LEG CONFIGURATION"])

    def test_final_caption_composes_upper_and_lower_leg_state(self):
        s = self.state(
            sitting_half_tuck_thigh_angle="sharply_folded",
            sitting_half_tuck_knee_bend="sharp",
            sitting_half_tuck_shin_angle="backward",
            sitting_half_tuck_shin_degree="sharply_folded",
            sitting_half_tuck_shin_visibility="visible",
        )
        caption = trees.compile_all_fields(s)["LEG CONFIGURATION"]
        self.assertIn("asymmetrical", caption)
        self.assertIn("upper leg is extended along the ground", caption)
        self.assertIn("lower thigh is drawn upwards towards the torso", caption)
        self.assertIn("its lower leg is tightly folded", caption)
        self.assertIn("its shin is sharply folded backward", caption)


if __name__ == "__main__":
    unittest.main()
