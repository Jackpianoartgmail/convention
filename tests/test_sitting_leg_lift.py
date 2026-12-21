import unittest

import app
import extensions
import trees


class SittingLegLiftWorkflowTests(unittest.TestCase):
    def test_all_aligned_variants_continue_to_torso_orientation(self):
        node = trees._build_full_alignment_node({})
        for option in node["options"][:3]:
            with self.subTest(option=option["id"]):
                state = {"root_posture": "standing", "primary_framing": "Full-body framing",
                         **option["updates"]}
                self.assertEqual(extensions.resolve_next_node_id_extended("full_alignment", state),
                                 "torso_pitch")
                self.assertEqual(extensions.resolve_next_node_id_extended("torso_pitch", state),
                                 "torso_chest_and_twist")
        aligned = {"root_posture": "standing", "primary_framing": "Full-body framing",
                   **node["options"][0]["updates"]}
        self.assertNotIn("back arched", trees._compile_torso_orientation(aligned).lower())
        slouched = {"root_posture": "standing", "primary_framing": "Full-body framing",
                    **node["options"][1]["updates"]}
        self.assertIn("slouched", trees._compile_torso_orientation(slouched).lower())
        arched = {"root_posture": "standing", "primary_framing": "Full-body framing",
                  **node["options"][2]["updates"]}
        self.assertIn("back arched", trees._compile_torso_orientation(arched).lower())

    def state(self, **overrides):
        state = {
            "root_posture": "sitting",
            "pose_archetype": "sitting_leg_lift",
            "sitting_leg_lift_v2": True,
            "sitting_lift_count": "both",
            "sitting_lift_side": "",
            "sitting_surface_type": "floor",
            "primary_framing": "Full-body framing",
            "sitting_leg_lift_shin_height": "",
            "sitting_leg_lift_choice": "",
        }
        state.update(overrides)
        return state

    def test_count_and_side_prompts_name_shins_not_lifted_legs(self):
        count = trees._build_sitting_lift_count_node(self.state())
        self.assertIn("both shins", count["prompt"])
        self.assertIn("one shin", count["prompt"])
        side = trees._build_sitting_lift_side_node(self.state(sitting_lift_count="single"))
        self.assertIn("Which shin is raised?", side["prompt"])
        self.assertTrue(all("shin" in option["label"].lower() for option in side["options"]))

    def test_shin_height_tiers_are_separate_and_explicit(self):
        node = trees._build_sitting_leg_lift_detail_node(self.state())
        rendered = app.get_tab_node("pose", "sitting_leg_lift_detail", self.state())
        self.assertEqual(rendered["title"], "Seated Shin-Lift — Shin Height")
        self.assertEqual(len(rendered["options"]), 4)
        self.assertEqual([o["updates"]["sitting_leg_lift_shin_height"] for o in node["options"]],
                         ["slightly_raised", "moderately_raised", "near_horizontal", "unspecified"])
        self.assertTrue(all(set(o["updates"]) == {"sitting_leg_lift_shin_height"} for o in node["options"]))
        self.assertIn("approximately horizontal", node["options"][2]["label"])

    def test_caption_describes_only_shin_elevation_with_level_thighs(self):
        single = trees._compile_sitting_structured_legs(self.state(
            sitting_lift_count="single", sitting_lift_side="left",
            sitting_leg_lift_shin_height="near_horizontal"))
        self.assertIn("thighs are level", single)
        self.assertIn("left shin raised to approximately horizontal (parallel to the ground)", single)
        self.assertIn("right shin remains vertical", single)
        self.assertNotIn("left leg raised", single)
        bilateral = trees.compile_all_fields(self.state(
            sitting_leg_lift_shin_height="moderately_raised"))["LEG CONFIGURATION"]
        self.assertIn("both shins moderately raised from vertical", bilateral)
        unclear = trees._compile_sitting_structured_legs(self.state(
            sitting_leg_lift_shin_height="unspecified"))
        self.assertIn("both shins raised", unclear)
        self.assertNotIn("height is unclear", unclear)

    def test_shin_height_step_remains_available_when_shins_are_partial(self):
        state = self.state(primary_framing="Knee-up framing")
        self.assertEqual(app.advance_tab_node("pose", "sitting_lift_count", state),
                         "sitting_leg_lift_detail")
        node = app.get_tab_node("pose", "sitting_leg_lift_detail", state)
        self.assertEqual(node["options"][-1]["id"], "__silent_default__")
        self.assertEqual(node["options"][-1]["updates"]["sitting_leg_lift_shin_height"], "unspecified")
        self.assertFalse(node["options"][-1]["updates"]["_silenced_sitting_leg_lift_detail"])

    def test_runtime_routes_single_vs_double_and_staggered_shin_lifts(self):
        single = self.state(sitting_lift_count="single")
        self.assertEqual(app.advance_tab_node("pose", "sitting_lift_count", single), "sitting_lift_side")
        self.assertEqual(app.advance_tab_node("pose", "sitting_lift_side", single), "sitting_leg_lift_detail")
        self.assertNotEqual(app.advance_tab_node("pose", "sitting_leg_lift_detail", single), "sitting_stagger")

        both = self.state()
        self.assertEqual(app.advance_tab_node("pose", "sitting_leg_lift_detail", both), "sitting_stagger")
        level = trees.get_node("sitting_stagger", both)
        self.assertIn("Level — double shin lift", level["options"][0]["label"])
        self.assertIn("staggered shin lift", level["options"][1]["label"].lower())
        both["sitting_stagger_tier"] = "moderate"
        self.assertEqual(app.advance_tab_node("pose", "sitting_stagger", both), "sitting_stagger_side")
        side = trees.get_node("sitting_stagger_side", both)
        self.assertEqual(side["title"], "Shin-Lift — Forward Shin")

    def test_stagger_selection_changes_pose_name_but_level_selection_is_double(self):
        level_caption = trees._compile_sitting_structured_legs(self.state(
            sitting_leg_lift_shin_height="unspecified", sitting_stagger_tier=""))
        self.assertIn("A double shin lift", level_caption)
        final_level_caption = trees.compile_all_fields(self.state(
            sitting_leg_lift_shin_height="unspecified"))["LEG CONFIGURATION"]
        self.assertIn("A double shin lift", final_level_caption)
        staggered = trees._compile_sitting_structured_legs(self.state(
            sitting_leg_lift_shin_height="near_horizontal", sitting_stagger_tier="moderate",
            sitting_stagger_side="left"))
        self.assertIn("A staggered shin lift", staggered)
        self.assertIn("moderate front-to-back stagger", staggered)
        self.assertIn("the left shin forward", staggered)
        single_caption = trees._compile_sitting_structured_legs(self.state(
            sitting_lift_count="single", sitting_lift_side="left",
            sitting_leg_lift_shin_height="unspecified", sitting_stagger_tier="moderate"))
        self.assertIn("A single-leg shin lift", single_caption)
        self.assertNotIn("staggered shin lift", single_caption)

    def test_thigh_crossing_routes_and_composes_with_shin_lift(self):
        state = self.state(sitting_lift_count="single", sitting_lift_side="left")
        self.assertEqual(app.advance_tab_node("pose", "sitting_leg_lift_detail", state),
                         "sitting_leg_lift_thigh_cross")
        node = trees.get_node("sitting_leg_lift_thigh_cross", state)
        self.assertTrue(any(o["updates"].get("sitting_leg_lift_thigh_cross_over") == "left"
                            for o in node["options"]))
        state.update(sitting_leg_lift_thigh_cross_over="left")
        self.assertEqual(app.advance_tab_node("pose", "sitting_leg_lift_thigh_cross", state),
                         "sitting_leg_lift_thigh_cross_depth")
        caption = trees._compile_sitting_structured_legs(state | {
            "sitting_leg_lift_shin_height": "near_horizontal",
            "sitting_leg_lift_thigh_cross_depth": "partial"})
        self.assertIn("A single-leg shin lift", caption)
        self.assertIn("left shin raised to approximately horizontal", caption)
        self.assertIn("thighs partially crossed", caption)
        self.assertIn("left thigh crossed over the right thigh", caption)

    def test_full_alignment_variants_all_continue_to_torso_orientation(self):
        state = self.state()
        node = trees.get_node("full_alignment", state)
        self.assertEqual(node["prompt"], "Are the pelvis and torso aligned with each other? Slouching or arching can still be aligned.")
        self.assertEqual(len(node["options"]), 4)
        self.assertEqual(node["options"][1]["label"], "Yes — Full alignment + slouched")
        self.assertEqual(node["options"][2]["label"], "Yes — Full alignment + arched")
        for option in node["options"][:3]:
            with self.subTest(option=option["id"]):
                chosen = state | option["updates"]
                self.assertEqual(trees.resolve_next_node_id("full_alignment", chosen), "torso_pitch")
                self.assertTrue(trees.compile_all_fields(chosen).get("PELVIS ORIENTATION"))

    def test_old_choice_is_mapped_without_reusing_whole_leg_caption(self):
        caption = trees._compile_sitting_structured_legs(self.state(
            sitting_leg_lift_shin_height="", sitting_leg_lift_choice="leglift_single_bent_level_other_ext"))
        self.assertIn("shins raised to approximately horizontal", caption)
        self.assertNotIn("leg is raised", caption)


if __name__ == "__main__":
    unittest.main()
