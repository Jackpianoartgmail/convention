import unittest

import app
import trees


class SittingSpreadWorkflowTests(unittest.TestCase):
    def state(self, **updates):
        state = {
            "root_posture": "sitting",
            "pose_archetype": "sitting_spread",
            "sitting_recline_flow": True,
            "sitting_surface_type": "floor",
            "primary_framing": "Full-body framing",
            "camera_azimuth": "front",
            "sitting_spread_width": "fully_apart",
            "sitting_spread_thigh_pitch": "level",
            "sitting_spread_thigh_abduction": "sharply_outward",
            "sitting_spread_bend": "moderately_bent",
            "sitting_spread_shin": "vertical",
        }
        state.update(updates)
        return state

    def test_each_plate_owns_only_its_anatomical_dimension(self):
        nodes = {
            "sitting_spread_width": "sitting_spread_width",
            "sitting_spread_thigh_pitch": "sitting_spread_thigh_pitch",
            "sitting_spread_thigh_pitch_degree": "sitting_spread_thigh_pitch_degree",
            "sitting_spread_thigh_abduction": "sitting_spread_thigh_abduction",
            "sitting_spread_bend": "sitting_spread_bend",
            "sitting_spread_shin": "sitting_spread_shin",
            "sitting_spread_shin_degree": "sitting_spread_shin_degree",
        }
        for node_id, owner in nodes.items():
            self.assertTrue(app._headstart_leg_node(node_id), node_id)
            state = self.state()
            if node_id == "sitting_spread_thigh_pitch_degree":
                state["sitting_spread_thigh_pitch"] = "upward"
            if node_id == "sitting_spread_shin_degree":
                state["sitting_spread_shin"] = "forward"
            node = app.get_tab_node("pose", node_id, state)
            self.assertTrue(node["prompt"])
            for option in node["options"]:
                if option["id"] == "__silent_default__":
                    continue
                with self.subTest(node=node_id, option=option["id"]):
                    keys = {k for k in option["updates"] if not k.startswith("_")}
                    self.assertEqual(keys, {owner})

    def test_width_pitch_abduction_and_bend_tiers_are_separate(self):
        expected = {
            "sitting_spread_width": ("moderately_apart", "wide_apart", "fully_apart"),
            "sitting_spread_thigh_pitch": ("level", "upward"),
            "sitting_spread_thigh_pitch_degree": ("slightly", "moderately", "steeply"),
            "sitting_spread_thigh_abduction": (
                "slightly_outward", "moderately_outward", "wide_outward", "sharply_outward"),
            "sitting_spread_bend": ("straight", "slightly_bent", "moderately_bent", "sharply_bent"),
        }
        labels = {
            "sitting_spread_width": ("Moderately apart", "Wide apart", "Fully apart"),
            "sitting_spread_thigh_pitch_degree": ("Slightly upward pitch", "Moderately upward pitch", "Steeply upward pitch"),
            "sitting_spread_shin_degree": ("Slightly angled", "Moderately angled", "Sharply angled"),
            "sitting_spread_thigh_abduction": (
                "Slightly outward", "Moderately outward", "Wide outward", "Sharply outward"),
            "sitting_spread_bend": ("Straight", "Slightly bent", "Moderately bent", "Sharply bent"),
        }
        for node_id, values in expected.items():
            state = self.state()
            if node_id == "sitting_spread_thigh_pitch_degree":
                state["sitting_spread_thigh_pitch"] = "upward"
            if node_id == "sitting_spread_shin_degree":
                state["sitting_spread_shin"] = "forward"
            node = app.get_tab_node("pose", node_id, state)
            options = [option for option in node["options"] if option["id"] != "__silent_default__"]
            actual = tuple(option["updates"][node_id] for option in options)
            self.assertEqual(actual, values)
            if node_id in labels:
                self.assertEqual(tuple(option["label"] for option in options), labels[node_id])

    def test_full_visible_ui_sequence_and_end_to_end_caption(self):
        state = self.state()
        self.assertEqual(app.advance_tab_node("pose", "sitting_archetype", state), "sitting_recline")
        self.assertEqual(app.advance_tab_node("pose", "sitting_recline", state), "sitting_surface")
        self.assertEqual(app.advance_tab_node("pose", "sitting_surface", state), "sitting_spread_width")
        flow = (
            ("sitting_spread_width", "sitting_spread_thigh_pitch"),
            ("sitting_spread_thigh_pitch", "sitting_spread_thigh_pitch_degree"),
            ("sitting_spread_thigh_pitch_degree", "sitting_spread_thigh_abduction"),
            ("sitting_spread_thigh_abduction", "sitting_spread_bend"),
            ("sitting_spread_bend", "sitting_spread_shin"),
            ("sitting_spread_shin", "sitting_spread_shin_degree"),
            ("sitting_spread_shin_degree", "sitting_knee_rotation"),
        )
        selections = {
            "sitting_spread_width": "wide_apart",
            "sitting_spread_thigh_pitch": "upward",
            "sitting_spread_thigh_pitch_degree": "moderately",
            "sitting_spread_thigh_abduction": "moderately_outward",
            "sitting_spread_bend": "sharply_bent",
            "sitting_spread_shin": "forward",
            "sitting_spread_shin_degree": "sharply",
        }
        for node_id, next_id in flow:
            node = app.get_tab_node("pose", node_id, state)
            option = next(o for o in node["options"] if o.get("updates", {}).get(node_id) == selections[node_id])
            before = dict(state)
            state.update(option["updates"])
            for key in before:
                if key.startswith("sitting_spread_") and key != node_id:
                    self.assertEqual(state[key], before[key], (node_id, key))
            self.assertEqual(app.advance_tab_node("pose", node_id, state), next_id)
        final = trees.compile_all_fields(state)["LEG CONFIGURATION"]
        self.assertIn("spread wide apart", final)
        self.assertIn("thighs moderately angled upward and moderately outward", final)
        self.assertIn("knees sharply bent", final)
        self.assertIn("shins angled sharply forward", final)

    def test_visibility_skips_only_unseen_knee_and_shin_dimensions(self):
        thigh_crop = self.state(primary_framing="Thigh-up framing")
        self.assertEqual(app.advance_tab_node("pose", "sitting_spread_thigh_abduction", thigh_crop),
                         trees._resolve_sitting_post_leg_entry(thigh_crop))
        caption = trees._compile_sitting_structured_legs(thigh_crop)
        self.assertNotIn("knee", caption)
        self.assertNotIn("shin", caption)

        knee_up = self.state(primary_framing="Knee-up framing")
        self.assertTrue(trees.compute_visibility_flags(knee_up)["knees_visible"])
        self.assertTrue(trees.compute_visibility_flags(knee_up)["shins_visible"])
        self.assertEqual(app.advance_tab_node("pose", "sitting_spread_bend", knee_up),
                         "sitting_spread_shin")
        caption = trees._compile_sitting_structured_legs(knee_up)
        self.assertIn("knees moderately bent", caption)
        self.assertIn("shins vertical", caption)

        knees_hidden_shins_visible = self.state(
            secondary_workflow="structured",
            secondary_detail_0_region="knees",
            secondary_detail_0_count="both",
            secondary_detail_0_level="entire",
            secondary_detail_0_source="self_body",
        )
        visibility = trees.compute_visibility_flags(knees_hidden_shins_visible)
        self.assertFalse(visibility["knees_visible"])
        self.assertTrue(visibility["shins_visible"])
        self.assertEqual(app.advance_tab_node("pose", "sitting_spread_thigh_abduction", knees_hidden_shins_visible),
                         "sitting_spread_shin")
        caption = trees._compile_sitting_structured_legs(knees_hidden_shins_visible)
        self.assertNotIn("knee", caption)
        self.assertIn("shins vertical", caption)

    def test_straight_leg_branch_keeps_extended_shins_and_skips_shin_plate(self):
        state = self.state(sitting_spread_bend="straight")
        self.assertEqual(app.advance_tab_node("pose", "sitting_spread_bend", state),
                         trees._resolve_sitting_post_leg_entry(state))
        caption = trees._compile_sitting_structured_legs(state)
        self.assertIn("legs straight", caption)
        self.assertIn("shins extended outward", caption)

    def test_level_thigh_and_vertical_shin_skip_only_their_tier_nodes(self):
        state = self.state(sitting_spread_thigh_pitch="level", sitting_spread_shin="vertical")
        self.assertEqual(app.advance_tab_node("pose", "sitting_spread_thigh_pitch", state),
                         "sitting_spread_thigh_abduction")
        self.assertEqual(app.advance_tab_node("pose", "sitting_spread_shin", state),
                         trees._resolve_sitting_post_leg_entry(state))

    def test_old_saved_choice_falls_back_to_legacy_caption(self):
        legacy = {
            "root_posture": "sitting",
            "pose_archetype": "sitting_spread",
            "primary_framing": "Full-body framing",
            "sitting_surface_type": "floor",
            "sitting_spread_choice": "spread_wide_bent_fwd",
        }
        self.assertIn("shins angled forward", trees._compile_sitting_structured_legs(legacy))


if __name__ == "__main__":
    unittest.main()
