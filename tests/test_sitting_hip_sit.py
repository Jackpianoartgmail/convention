import unittest

import app
import trees


class SittingHipSitTests(unittest.TestCase):
    def state(self, **overrides):
        state = {
            "root_posture": "sitting",
            "pose_archetype": "sitting_hip_sit",
            "sitting_base_text": "Sitting in a hip-sit pose",
            "sitting_recline_flow": True,
            "sitting_recline_level": "",
            "sitting_surface_type": "raised",
            "primary_framing": "Full-body framing",
        }
        state.update(overrides)
        return state

    def test_edge_sit_checkbox_is_on_first_hip_sit_choice_and_names_module(self):
        node = app.get_tab_node("pose", "sitting_hip_sit_detail", self.state())
        modifier = next(m for m in node["modifiers"] if m["id"] == "sitting_hip_sit_edge")
        self.assertEqual(modifier["label"], "Edge sit?")
        self.assertIn("edge of a raised seat", modifier["description"])
        edge = trees.compile_all_fields(self.state(sitting_hip_sit_edge=True))
        self.assertIn("edge-sit hip-sit pose", edge["POSE DESCRIPTION"])
        self.assertIn("legs hanging off toward the ground", edge["POSE DESCRIPTION"])

    def test_leg_relationship_node_does_not_encode_bend_or_thigh_angle(self):
        node = app.get_tab_node("pose", "sitting_hip_sit_detail", self.state())
        self.assertEqual(node["title"], "Seated Hip-Sit — Leg Relationship")
        overlapped = next(o for o in node["options"] if o["updates"].get("sitting_hip_sit_relation") == "partially_overlapped")
        self.assertEqual({k for k in overlapped["updates"] if not k.startswith("_")}, {"sitting_hip_sit_relation"})
        self.assertEqual(overlapped["label"], "Legs partially overlapped")

    def test_hip_sit_bend_and_angle_are_independent_and_composed(self):
        upper = app.get_tab_node("pose", "sitting_hip_sit_upper_knee", self.state())
        moderate = next(o for o in upper["options"] if o["updates"].get("sitting_hip_sit_upper_knee") == "moderately_bent")
        self.assertEqual({k for k in moderate["updates"] if not k.startswith("_")}, {"sitting_hip_sit_upper_knee"})
        caption = trees._compile_sitting_structured_legs(self.state(
            sitting_hip_sit_relation="partially_overlapped",
            sitting_hip_sit_thigh_angle="shallow",
            sitting_hip_sit_upper_knee="slightly_bent",
            sitting_hip_sit_lower_knee="moderately_bent",
            sitting_hip_sit_shin_direction="backward"))
        self.assertIn("The legs are partially overlapped", caption)
        self.assertIn("upper knee slightly bent and the lower knee moderately bent", caption)
        self.assertIn("The thighs are at a shallow angle", caption)
        self.assertIn("the shins are angled backward", caption)

    def test_downward_thigh_direction_has_a_separate_magnitude_tier(self):
        state = self.state(sitting_hip_sit_thigh_angle="downward")
        self.assertEqual(app.advance_tab_node("pose", "sitting_hip_sit_thigh_angle", state),
                         "sitting_hip_sit_thigh_angle_degree")
        node = app.get_tab_node("pose", "sitting_hip_sit_thigh_angle_degree", state)
        values = [o["updates"].get("sitting_hip_sit_thigh_angle_degree")
                  for o in node["options"] if o["id"] != "__silent_default__"]
        self.assertEqual(values, ["slightly", "moderately", "sharply"])
        caption = trees._compile_sitting_hip_sit_dimensions(state | {
            "sitting_hip_sit_relation": "together",
            "sitting_hip_sit_thigh_angle_degree": "moderately"})
        self.assertIn("moderately downward", caption)

    def test_hip_sit_shin_choices_use_anatomically_sensible_directions(self):
        node = app.get_tab_node("pose", "sitting_hip_sit_shin_direction", self.state())
        self.assertEqual(node["options"][0]["id"], "__silent_default__")
        self.assertEqual({k: v for k, v in node["options"][0]["updates"].items() if not k.startswith("_")},
                         {"sitting_hip_sit_shin_direction": ""})
        values = [o["updates"].get("sitting_hip_sit_shin_direction")
                  for o in node["options"] if o["id"] != "__silent_default__"]
        self.assertEqual(values, ["backward", "vertical", "outward"])
        self.assertFalse(any("downward" in o["label"].lower() for o in node["options"]))
        caption = trees._compile_sitting_hip_sit_dimensions(self.state(
            sitting_hip_sit_relation="together", sitting_hip_sit_shin_direction="outward"))
        self.assertIn("the shins are splayed outward", caption)
        silent = trees._compile_sitting_hip_sit_dimensions(self.state(
            sitting_hip_sit_relation="together", sitting_hip_sit_shin_direction=""))
        self.assertNotIn("shins", silent)

    def test_routing_and_cropped_visibility(self):
        state = self.state()
        self.assertEqual(app.advance_tab_node("pose", "sitting_hip_sit_detail", state), "sitting_hip_sit_thigh_angle")
        self.assertEqual(app.advance_tab_node("pose", "sitting_hip_sit_thigh_angle", state), "sitting_hip_sit_upper_knee")
        self.assertEqual(app.advance_tab_node("pose", "sitting_hip_sit_lower_knee", state), "sitting_hip_sit_shin_direction")
        cropped = self.state(primary_framing="Thigh-up framing")
        self.assertEqual(app.advance_tab_node("pose", "sitting_hip_sit_thigh_angle", cropped),
                         trees._resolve_sitting_post_leg_entry(cropped))

    def test_legacy_saved_hip_sit_choices_still_compile(self):
        old = self.state(sitting_hip_sit_choice="hip_sit_overlapped_slight")
        caption = trees._compile_sitting_structured_legs(old)
        self.assertIn("partially overlapped", caption)
        self.assertIn("slightly bent", caption)


if __name__ == "__main__":
    unittest.main()
