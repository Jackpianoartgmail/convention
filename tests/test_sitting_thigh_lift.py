import unittest

import app
import trees


class SittingThighLiftWorkflowTests(unittest.TestCase):
    def state(self, **updates):
        state = {
            "root_posture": "sitting",
            "pose_archetype": "sitting_thigh_lift",
            "sitting_lift_count": "both",
            "sitting_lift_side": "",
            "sitting_surface_type": "floor",
            "primary_framing": "Full-body framing",
            "sitting_thigh_lift_spacing": "together",
            "sitting_thigh_lift_angle": "moderate_up",
            "sitting_thigh_lift_bend": "sharply_bent",
            "sitting_thigh_lift_shin": "vertical",
            "sitting_thigh_lift_other_leg": "seated",
            "sitting_thigh_lift_other_shin_direction": "vertical",
            "sitting_thigh_lift_other_shin_degree": "",
            "sitting_thigh_lift_other_thigh": "level",
            "sitting_thigh_lift_other_thigh_direction": "neutral",
            "sitting_thigh_lift_other_thigh_degree": "",
        }
        state.update(updates)
        return state

    def test_each_plate_owns_one_independent_choice(self):
        expected = {
            "sitting_thigh_lift_spacing": "sitting_thigh_lift_spacing",
            "sitting_thigh_lift_angle": "sitting_thigh_lift_angle",
            "sitting_thigh_lift_direction": "sitting_thigh_lift_direction",
            "sitting_thigh_lift_bend": "sitting_thigh_lift_bend",
            "sitting_thigh_lift_shin": "sitting_thigh_lift_shin",
            "sitting_thigh_lift_other_leg": "sitting_thigh_lift_other_leg",
            "sitting_thigh_lift_other_shin_direction": "sitting_thigh_lift_other_shin_direction",
            "sitting_thigh_lift_other_thigh": "sitting_thigh_lift_other_thigh",
            "sitting_thigh_lift_other_thigh_direction": "sitting_thigh_lift_other_thigh_direction",
            "sitting_thigh_lift_other_thigh_degree": "sitting_thigh_lift_other_thigh_degree",
        }
        for node_id, key in expected.items():
            node = trees.get_node(node_id, self.state(sitting_lift_count="single" if "other_" in node_id else "both"))
            self.assertTrue(node["options"], node_id)
            for option in node["options"]:
                if option["id"] == "__silent_default__":
                    continue
                with self.subTest(node=node_id, option=option["id"]):
                    anatomical_updates = {k for k in option["updates"] if not k.startswith("_")}
                    self.assertEqual(anatomical_updates, {key})

    def test_bend_degree_tiers_use_explicit_non_overlapping_labels_and_values(self):
        node = trees.get_node("sitting_thigh_lift_bend", self.state())
        tiers = [(option["label"], option["updates"]["sitting_thigh_lift_bend"])
                 for option in node["options"] if option["id"] != "__silent_default__"]
        self.assertEqual(tiers, [
            ("Slightly bent", "slightly_bent"),
            ("Moderately bent", "moderately_bent"),
            ("Sharply bent", "sharply_bent"),
        ])

    def test_planted_shin_has_fixed_vertical_and_three_explicit_angle_tiers(self):
        s = self.state(sitting_lift_count="single")
        direction = trees.get_node("sitting_thigh_lift_other_shin_direction", s)
        direction_labels = [o["label"] for o in direction["options"] if o["id"] != "__silent_default__"]
        self.assertEqual(direction_labels, ["Vertical", "Angled forward", "Angled backward"])
        s["sitting_thigh_lift_other_shin_direction"] = "backward"
        backward = trees.get_node("sitting_thigh_lift_other_shin_degree", s)
        backward_options = [o for o in backward["options"] if o["id"] != "__silent_default__"]
        self.assertEqual([o["label"] for o in backward_options],
                         ["Slightly backward", "Moderately backward", "Sharply folded backward"])
        self.assertEqual([{k for k in o["updates"] if not k.startswith("_")} for o in backward_options],
                         [{"sitting_thigh_lift_other_shin_degree"}] * 3)
        s["sitting_thigh_lift_other_shin_direction"] = "forward"
        forward = trees.get_node("sitting_thigh_lift_other_shin_degree", s)
        self.assertEqual([o["label"] for o in forward["options"] if o["id"] != "__silent_default__"],
                         ["Slightly forward", "Moderately forward", "Sharply forward"])

    def test_cross_choice_uses_anatomical_anchor_and_then_crossing_depth(self):
        left_right = trees._build_sitting_thigh_lift_cross_over_node(self.state())
        self.assertEqual([o["updates"]["sitting_thigh_lift_cross_over"] for o in left_right["options"]],
                         ["none", "left", "right"])
        stacked = trees._build_sitting_thigh_lift_cross_over_node(
            self.state(sitting_side_hip_stack=True))
        self.assertEqual([o["updates"]["sitting_thigh_lift_cross_over"] for o in stacked["options"]],
                         ["none", "upper"])
        depth = trees._build_sitting_thigh_lift_cross_depth_node({})
        self.assertEqual([o["updates"]["sitting_thigh_lift_cross_depth"] for o in depth["options"]],
                         ["partial", "moderate", "deep", "unspecified"])
        caption = trees._compile_sitting_structured_legs(self.state(
            sitting_thigh_lift_cross_over="left", sitting_thigh_lift_cross_depth="moderate"))
        self.assertIn("thighs moderately crossed", caption)
        self.assertIn("the left thigh crossed over the right thigh", caption)
        stacked_caption = trees._compile_sitting_structured_legs(self.state(
            sitting_side_hip_stack=True, sitting_thigh_lift_cross_over="upper",
            sitting_thigh_lift_cross_depth="partial"))
        self.assertIn("the upper thigh crossed over the lower thigh", stacked_caption)

    def test_bilateral_sequence_keeps_spacing_angle_bend_and_shin_distinct(self):
        s = self.state()
        flow = {
            "sitting_lift_count": "sitting_thigh_lift_spacing",
            "sitting_thigh_lift_spacing": "sitting_thigh_lift_angle",
            "sitting_thigh_lift_angle": "sitting_thigh_lift_direction",
            "sitting_thigh_lift_direction": "sitting_thigh_lift_bend",
            "sitting_thigh_lift_bend": "sitting_thigh_lift_shin",
        }
        for node, expected in flow.items():
            self.assertEqual(trees.resolve_next_node_id(node, s), expected)
        self.assertEqual(trees.resolve_next_node_id("sitting_thigh_lift_shin", s),
                         "sitting_thigh_lift_cross_over")

    def test_single_branch_selects_side_then_independent_lift_and_support_geometry(self):
        s = self.state(sitting_lift_count="single", sitting_lift_side="left")
        self.assertEqual(trees.resolve_next_node_id("sitting_lift_count", s), "sitting_lift_side")
        self.assertEqual(trees.resolve_next_node_id("sitting_lift_side", s), "sitting_thigh_lift_angle")
        self.assertEqual(trees.resolve_next_node_id("sitting_thigh_lift_bend", s),
                         "sitting_thigh_lift_other_leg")
        self.assertEqual(trees.resolve_next_node_id("sitting_thigh_lift_other_leg", s),
                         "sitting_thigh_lift_other_shin_direction")
        s["sitting_thigh_lift_other_shin_direction"] = "vertical"
        self.assertEqual(trees.resolve_next_node_id("sitting_thigh_lift_other_shin_direction", s),
                         "sitting_thigh_lift_other_thigh")
        self.assertEqual(trees.resolve_next_node_id("sitting_thigh_lift_other_thigh", s),
                         "sitting_thigh_lift_other_thigh_direction")
        self.assertEqual(trees.resolve_next_node_id("sitting_thigh_lift_other_thigh_direction", s),
                         "sitting_thigh_lift_cross_over")
        outward = {**s, "sitting_thigh_lift_other_thigh_direction": "outward"}
        self.assertEqual(trees.resolve_next_node_id("sitting_thigh_lift_other_thigh_direction", outward),
                         "sitting_thigh_lift_other_thigh_degree")
        self.assertEqual(trees.resolve_next_node_id("sitting_thigh_lift_other_thigh_degree", outward),
                         "sitting_thigh_lift_cross_over")
        extended = self.state(sitting_lift_count="single", sitting_thigh_lift_other_leg="extended")
        self.assertEqual(trees.resolve_next_node_id("sitting_thigh_lift_other_leg", extended),
                         "sitting_thigh_lift_cross_over")

    def test_actual_pose_ui_routes_bilateral_and_single_branches(self):
        state = self.state(sitting_recline_flow=True)
        expected = (
            ("sitting_lift_count", "sitting_thigh_lift_spacing"),
            ("sitting_thigh_lift_spacing", "sitting_thigh_lift_angle"),
            ("sitting_thigh_lift_angle", "sitting_thigh_lift_direction"),
            ("sitting_thigh_lift_direction", "sitting_thigh_lift_bend"),
            ("sitting_thigh_lift_bend", "sitting_thigh_lift_shin"),
            ("sitting_thigh_lift_shin", "sitting_thigh_lift_cross_over"),
        )
        for node_id, next_id in expected:
            node = app.get_tab_node("pose", node_id, state)
            self.assertTrue(node["options"])
            self.assertEqual(app.advance_tab_node("pose", node_id, state), next_id)
        single = self.state(sitting_lift_count="single", sitting_lift_side="left",
                            sitting_recline_flow=True)
        self.assertEqual(app.advance_tab_node("pose", "sitting_lift_side", single),
                         "sitting_thigh_lift_angle")
        self.assertEqual(app.advance_tab_node("pose", "sitting_thigh_lift_bend", single),
                         "sitting_thigh_lift_other_leg")
        other_leg = app.get_tab_node("pose", "sitting_thigh_lift_other_leg", single)
        self.assertEqual(other_leg["prompt"], "Is the other leg seated, or extended forward along the surface?")
        self.assertIn("Seated; choose thigh pitch separately", [o["label"] for o in other_leg["options"]])
        self.assertNotIn("thigh level", " ".join(o["label"] for o in other_leg["options"]))
        single["sitting_thigh_lift_other_leg"] = "seated"
        self.assertEqual(app.advance_tab_node("pose", "sitting_thigh_lift_other_leg", single),
                         "sitting_thigh_lift_other_shin_direction")
        single["sitting_thigh_lift_other_shin_direction"] = "backward"
        self.assertEqual(app.advance_tab_node("pose", "sitting_thigh_lift_other_shin_direction", single),
                         "sitting_thigh_lift_other_shin_degree")
        single["sitting_thigh_lift_other_shin_direction"] = "vertical"
        single["sitting_thigh_lift_other_thigh"] = "level"
        other_thigh = app.get_tab_node("pose", "sitting_thigh_lift_other_thigh", single)
        self.assertEqual([o["label"] for o in other_thigh["options"] if o["id"] != "__silent_default__"],
                         ["Level", "Angled downward"])
        direction = app.get_tab_node("pose", "sitting_thigh_lift_other_thigh_direction", single)
        self.assertEqual(direction["options"][0]["updates"]["sitting_thigh_lift_other_thigh_direction"], "neutral")
        self.assertIn("Angled outward", [o["label"] for o in direction["options"]])
        self.assertEqual(app.advance_tab_node("pose", "sitting_thigh_lift_other_thigh_direction", single),
                         "sitting_thigh_lift_cross_over")
        single["sitting_thigh_lift_other_thigh_direction"] = "outward"
        self.assertEqual(app.advance_tab_node("pose", "sitting_thigh_lift_other_thigh_direction", single),
                         "sitting_thigh_lift_other_thigh_degree")
        degree = app.get_tab_node("pose", "sitting_thigh_lift_other_thigh_degree", single)
        degree_options = [o for o in degree["options"] if o["id"] != "__silent_default__"]
        self.assertEqual([o["label"] for o in degree_options],
                         ["Slightly outward", "Moderately outward", "Sharply outward"])
        self.assertEqual([{k for k in o["updates"] if not k.startswith("_")} for o in degree_options],
                         [{"sitting_thigh_lift_other_thigh_degree"}] * 3)
        self.assertEqual(app.advance_tab_node("pose", "sitting_thigh_lift_other_thigh_degree", single),
                         "sitting_thigh_lift_cross_over")
        single["sitting_thigh_lift_cross_over"] = "none"
        self.assertEqual(app.advance_tab_node("pose", "sitting_thigh_lift_cross_over", single),
                         "sitting_knee_rotation")
        single["sitting_thigh_lift_cross_over"] = "left"
        self.assertEqual(app.advance_tab_node("pose", "sitting_thigh_lift_cross_over", single),
                         "sitting_thigh_lift_cross_depth")
        self.assertEqual(app.advance_tab_node("pose", "sitting_thigh_lift_cross_depth", single),
                         "sitting_knee_rotation")

    def test_caption_composes_independent_state_and_preserves_asymmetry(self):
        bilateral = trees._compile_sitting_structured_legs(self.state(
            sitting_thigh_lift_spacing="spread",
            sitting_thigh_lift_angle="steep_up",
            sitting_thigh_lift_direction="outward",
            sitting_thigh_lift_bend="moderately_bent",
            sitting_thigh_lift_shin="forward",
        ))
        self.assertEqual(bilateral,
                         "The legs are spread apart and moderately bent, with the thighs angled steeply upward and outward and the shins angled forward.")
        single = trees._compile_sitting_structured_legs(self.state(
            sitting_lift_count="single", sitting_lift_side="left",
            sitting_thigh_lift_angle="drawn_toward_torso",
            sitting_thigh_lift_other_leg="seated",
            sitting_thigh_lift_other_shin_direction="backward",
            sitting_thigh_lift_other_shin_degree="sharply_folded_backward",
        ))
        self.assertIn("left leg is sharply bent", single)
        self.assertIn("left thigh drawn up towards the torso", single)
        self.assertIn("right thigh is level and the right shin is sharply folded backward", single)
        self.assertNotIn("left shin", single)
        downward = trees._compile_sitting_thigh_lift_dimensions(self.state(
            sitting_lift_count="single", sitting_lift_side="left",
            sitting_thigh_lift_other_leg="seated", sitting_thigh_lift_other_thigh="downward"))
        self.assertIn("right thigh is angled downward", downward)
        self.assertNotIn("right thigh is level", downward)
        level_outward = trees._compile_sitting_thigh_lift_dimensions(self.state(
            sitting_lift_count="single", sitting_lift_side="left",
            sitting_thigh_lift_other_leg="seated", sitting_thigh_lift_other_thigh="level",
            sitting_thigh_lift_other_thigh_direction="outward",
            sitting_thigh_lift_other_thigh_degree="moderately_outward"))
        self.assertIn("right thigh is level and angled moderately outward", level_outward)
        final_caption = trees.compile_all_fields(self.state(
            sitting_lift_count="single", sitting_lift_side="left",
            sitting_thigh_lift_other_leg="seated", sitting_thigh_lift_other_thigh="level",
            sitting_thigh_lift_other_thigh_direction="outward",
            sitting_thigh_lift_other_thigh_degree="moderately_outward"))["LEG CONFIGURATION"]
        self.assertIn("right thigh is level and angled moderately outward", final_caption)
        downward_final = trees.compile_all_fields(self.state(
            sitting_lift_count="single", sitting_lift_side="left",
            sitting_thigh_lift_other_leg="seated", sitting_thigh_lift_other_thigh="downward"))["LEG CONFIGURATION"]
        self.assertIn("right thigh is angled downward", downward_final)
        self.assertNotIn("right thigh is level", downward_final)
        legacy_outward_state = self.state(sitting_lift_count="single", sitting_lift_side="left",
                                          sitting_thigh_lift_other_thigh="outward")
        legacy_outward_state.pop("sitting_thigh_lift_other_thigh_direction")
        self.assertIn("right thigh is level and angled outward",
                      trees._compile_sitting_thigh_lift_dimensions(legacy_outward_state))

    def test_knee_cropped_branch_skips_unobservable_bend_and_shin(self):
        s = self.state(primary_framing="Thigh-up framing")
        node = trees.get_node("sitting_thigh_lift_bend", s)
        self.assertEqual([option["id"] for option in node["options"]], ["__silent_default__"])
        self.assertEqual(trees.resolve_next_node_id("sitting_thigh_lift_direction", s),
                         "sitting_thigh_lift_cross_over")
        self.assertEqual(trees.resolve_next_node_id("sitting_thigh_lift_angle", s),
                         "sitting_thigh_lift_direction")
        self.assertEqual(trees.resolve_next_node_id("sitting_thigh_lift_direction", s),
                         "sitting_thigh_lift_cross_over")
        cropped_caption = trees._compile_sitting_structured_legs(s)
        self.assertNotIn("shin", cropped_caption)
        self.assertNotIn("bent", cropped_caption)
        single = self.state(primary_framing="Thigh-up framing", sitting_lift_count="single")
        self.assertEqual(trees.resolve_next_node_id("sitting_thigh_lift_angle", single),
                         "sitting_thigh_lift_direction")
        self.assertEqual(trees.resolve_next_node_id("sitting_thigh_lift_direction", single),
                         "sitting_thigh_lift_other_thigh")


if __name__ == "__main__":
    unittest.main()
