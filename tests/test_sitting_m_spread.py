import unittest

import app
import trees


class SittingMSpreadWorkflowTests(unittest.TestCase):
    def state(self, **updates):
        state = {
            "root_posture": "sitting",
            "pose_archetype": "sitting_m_spread",
            "sitting_recline_flow": True,
            "sitting_surface_type": "floor",
            "primary_framing": "Full-body framing",
            "camera_azimuth": "front",
            "sitting_m_spread_width": "wide",
            "sitting_m_spread_thigh_pitch": "upward",
            "sitting_m_spread_thigh_abduction": "outward",
            "sitting_m_spread_bend": "moderately_bent",
            "sitting_m_spread_shin": "vertical",
            "sitting_m_spread_shin_degree": "moderately",
        }
        state.update(updates)
        return state

    def test_each_m_spread_plate_owns_one_dimension(self):
        nodes = {
            "sitting_m_spread_width": "sitting_m_spread_width",
            "sitting_m_spread_thigh_pitch": "sitting_m_spread_thigh_pitch",
            "sitting_m_spread_thigh_abduction": "sitting_m_spread_thigh_abduction",
            "sitting_m_spread_bend": "sitting_m_spread_bend",
            "sitting_m_spread_shin": "sitting_m_spread_shin",
            "sitting_m_spread_shin_degree": "sitting_m_spread_shin_degree",
        }
        for node_id, owner in nodes.items():
            self.assertTrue(app._headstart_leg_node(node_id))
            state = self.state()
            if node_id == "sitting_m_spread_shin_degree":
                state["sitting_m_spread_shin"] = "forward"
            node = app.get_tab_node("pose", node_id, state)
            for option in node["options"]:
                if option["id"] == "__silent_default__":
                    continue
                keys = {key for key in option.get("updates", {}) if not key.startswith("_")}
                self.assertEqual(keys, {owner}, (node_id, option["id"]))

    def test_rendered_width_labels_are_short_and_discriminative(self):
        node = app.get_tab_node("pose", "sitting_m_spread_width", self.state())
        self.assertEqual([o["label"] for o in node["options"]],
                         ["Wide apart (default)", "Moderately apart", "Fully apart"])
        self.assertNotIn("Apart", [o["label"] for o in node["options"]])
        moderate = next(o for o in node["options"] if o["id"] == "m_width_moderate")
        self.assertEqual({k: v for k, v in moderate["updates"].items() if not k.startswith("_")},
                         {"sitting_m_spread_width": "moderately_apart"})

    def test_full_flow_preserves_choices_and_compiles_caption(self):
        state = self.state()
        self.assertEqual(app.advance_tab_node("pose", "sitting_surface", state), "sitting_m_spread_width")
        flow = (
            ("sitting_m_spread_width", "sitting_m_spread_thigh_pitch", "full"),
            ("sitting_m_spread_thigh_pitch", "sitting_m_spread_thigh_abduction", "steep_upward"),
            ("sitting_m_spread_thigh_abduction", "sitting_m_spread_bend", "sharply_outward"),
            ("sitting_m_spread_bend", "sitting_m_spread_shin", "sharply_bent"),
            ("sitting_m_spread_shin", "sitting_m_spread_shin_degree", "forward"),
        )
        for node_id, next_id, value in flow:
            node = app.get_tab_node("pose", node_id, state)
            option = next(option for option in node["options"]
                          if option.get("updates", {}).get(node_id) == value)
            before = dict(state)
            state.update(option["updates"])
            for key, old in before.items():
                if key.startswith("sitting_m_spread_") and key != node_id:
                    self.assertEqual(state[key], old, (node_id, key))
            self.assertEqual(app.advance_tab_node("pose", node_id, state), next_id)
        degree = app.get_tab_node("pose", "sitting_m_spread_shin_degree", state)
        option = next(o for o in degree["options"] if o["updates"].get("sitting_m_spread_shin_degree") == "sharply")
        state.update(option["updates"])
        self.assertEqual(app.advance_tab_node("pose", degree["id"], state), "sitting_knee_rotation")
        caption = trees.compile_all_fields(state)["LEG CONFIGURATION"]
        self.assertIn("spread fully apart", caption)
        self.assertIn("thighs angled steeply upward and sharply outward", caption)
        self.assertIn("knees sharply bent", caption)
        self.assertIn("shins angled sharply forward", caption)

    def test_knee_crop_skips_knee_and_shin_steps_only(self):
        cropped = self.state(primary_framing="Thigh-up framing")
        self.assertEqual(app.advance_tab_node("pose", "sitting_m_spread_thigh_abduction", cropped),
                         trees._resolve_sitting_post_leg_entry(cropped))
        caption = trees.compile_all_fields(cropped)["LEG CONFIGURATION"]
        self.assertNotIn("knee", caption)
        self.assertNotIn("shin", caption)

    def test_knees_occluded_but_shins_visible_keeps_shin_decisions(self):
        state = self.state(
            secondary_workflow="structured",
            secondary_detail_0_region="knees",
            secondary_detail_0_count="both",
            secondary_detail_0_level="entire",
            secondary_detail_0_source="self_body",
        )
        visibility = trees.compute_visibility_flags(state)
        self.assertFalse(visibility["knees_visible"])
        self.assertTrue(visibility["shins_visible"])
        self.assertEqual(app.advance_tab_node("pose", "sitting_m_spread_thigh_abduction", state),
                         "sitting_m_spread_shin")
        state["sitting_m_spread_shin"] = "backward"
        self.assertEqual(app.advance_tab_node("pose", "sitting_m_spread_shin", state),
                         "sitting_m_spread_shin_degree")
        caption = trees.compile_all_fields(state)["LEG CONFIGURATION"]
        self.assertNotIn("knee", caption)
        self.assertIn("shins angled moderately backward", caption)

    def test_vertical_shins_skip_degree_and_legacy_choice_still_compiles(self):
        vertical = self.state(sitting_m_spread_shin="vertical")
        self.assertEqual(app.advance_tab_node("pose", "sitting_m_spread_shin", vertical),
                         trees._resolve_sitting_post_leg_entry(vertical))
        legacy = self.state(sitting_m_spread_choice="mspread_sharp_drawn_down")
        for key in ("sitting_m_spread_thigh_pitch", "sitting_m_spread_thigh_abduction",
                    "sitting_m_spread_bend", "sitting_m_spread_shin"):
            legacy.pop(key, None)
        self.assertIn("thighs drawn up toward the chest", trees._compile_sitting_structured_legs(legacy))
        self.assertIn("shins angled downward", trees._compile_sitting_structured_legs(legacy))


if __name__ == "__main__":
    unittest.main()
