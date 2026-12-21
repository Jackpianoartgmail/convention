import unittest

import app
import extensions
import trees


class VoiceFriendlyPromptTests(unittest.TestCase):
    def test_reclined_side_lean_asks_a_direct_question(self):
        node = trees._build_torso_recline_side_lean_node({})
        self.assertEqual(node["prompt"], "Is the torso leaning to the side? If so, how much?")

    def test_sideways_tier_asks_for_the_degree(self):
        node = trees._build_torso_pitch_sideways_degree_node({})
        self.assertEqual(node["prompt"], "How much does the torso lean sideways?")

    def test_one_vertical_splay_asks_which_shin_before_splay_amount(self):
        state = {"root_posture": "sitting", "pose_archetype": "sitting_splay_sit",
                 "primary_framing": "Full-body framing", "sitting_splay_mode": "asymmetrical",
                 "sitting_splay_pattern": "one_vertical"}
        self.assertEqual(extensions.resolve_next_node_id_extended("sitting_splay_pattern", state),
                         "sitting_splay_vertical_side")
        side = app.get_tab_node("pose", "sitting_splay_vertical_side", state)
        self.assertEqual(side["prompt"], "Which shin is vertical?")
        self.assertEqual([option["label"] for option in side["options"] if option.get("id") != "__silent_default__"],
                         ["Left shin is vertical", "Right shin is vertical"])
        self.assertEqual(extensions.resolve_next_node_id_extended("sitting_splay_vertical_side", state),
                         "sitting_splay_knee_rotation")

    def test_pelvis_can_be_aligned_with_a_pitched_or_leaning_torso(self):
        pitched = trees._build_pelvis_orientation_node({
            "root_posture": "standing", "torso_base_pitch": "Pitched backward"})
        aligned = next(option for option in pitched["options"] if option["id"] == "aligned_with_torso")
        self.assertEqual(aligned["label"], "Aligned with the torso")
        self.assertEqual(trees.format_pelvis_orientation(aligned["updates"]),
                         "Aligned with the torso")
        neutral = trees._build_pelvis_orientation_node({
            "root_posture": "standing", "torso_base_pitch": "Upright"})
        self.assertNotIn("aligned_with_torso", [option["id"] for option in neutral["options"]])

    def test_toe_support_after_footwear_asks_count_and_side(self):
        state = {"root_posture": "sitting", "primary_framing": "Full-body framing",
                 "propped_on_toes": True, "standing_toes_propped": "none"}
        self.assertEqual(extensions.resolve_next_node_id_extended("footwear", state),
                         "toe_support_side")
        node = app.get_tab_node("pose", "toe_support_side", state)
        self.assertIn("one foot or both feet", node["prompt"])
        labels = [option["label"] for option in node["options"]]
        self.assertIn("One foot — Left foot", labels)
        self.assertIn("One foot — Right foot", labels)
        self.assertIn("Both feet", labels)
        self.assertEqual(trees._toe_support_caption_suffix({**state, "toe_support_side": "left"}),
                         ", with the left foot propped on the toes")
        self.assertEqual(trees._toe_support_caption_suffix({**state, "toe_support_side": "both"}),
                         ", with both feet propped on the toes")

    def test_splay_full_body_uses_specific_foot_width_choices(self):
        node = trees._build_sitting_splay_foot_width_node({})
        self.assertEqual([option["label"] for option in node["options"]],
                         ["Foot width unspecified", "Feet at hip width", "Feet wide apart",
                          "Feet very wide apart"])
        caption = trees._compile_sitting_splay_legs({
            "root_posture": "sitting", "pose_archetype": "sitting_splay_sit",
            "primary_framing": "Full-body framing", "sitting_splay_mode": "symmetrical",
            "sitting_splay_foot_width": "very_wide"})
        self.assertIn("feet very wide apart", caption)
        self.assertNotIn("feet together", caption)

    def test_full_body_pending_splay_amount_migrates_to_foot_width(self):
        record = {"pose_node_id": "sitting_splay_degree",
                  "state": {"root_posture": "sitting", "pose_archetype": "sitting_splay_sit",
                            "primary_framing": "Full-body framing", "sitting_splay_degree": "sharp"},
                  "choices": {"pose": {"sitting_splay_degree": {"option_id": "splay_degree_sharp"}}}}
        app._migrate_splay_amount_pending_to_foot_width(record)
        self.assertEqual(record["pose_node_id"], "sitting_splay_foot_width")
        self.assertEqual(record["state"]["sitting_splay_degree"], "")
        self.assertNotIn("sitting_splay_degree", record["choices"]["pose"])

    def test_splay_amount_tiers_only_run_when_feet_are_cropped(self):
        full_body = {"root_posture": "sitting", "pose_archetype": "sitting_splay_sit",
                     "primary_framing": "Full-body framing", "sitting_splay_mode": "symmetrical"}
        cropped = {**full_body, "primary_framing": "Knee-up framing"}
        next_step = extensions.resolve_next_node_id_extended("sitting_splay_thigh_angle", full_body)
        self.assertEqual(next_step, "sitting_splay_foot_width")
        self.assertEqual(extensions.resolve_next_node_id_extended("sitting_splay_foot_width", full_body),
                         "sitting_stagger")
        self.assertEqual(extensions.resolve_next_node_id_extended("sitting_stagger", full_body),
                         "sitting_foot_stance")
        self.assertEqual(extensions.resolve_next_node_id_extended("sitting_splay_thigh_angle", cropped),
                         "sitting_splay_degree")
        foot_width = trees._build_sitting_foot_stance_node(full_body)
        self.assertTrue(any(option["label"].startswith("Feet at hip width")
                            for option in foot_width["options"]))

    def test_splay_prompts_ask_directly_about_pattern_and_amount(self):
        pattern = trees._build_sitting_splay_pattern_node({"sitting_splay_mode": "asymmetrical"})
        degree = trees._build_sitting_splay_degree_node({})
        self.assertEqual(pattern["prompt"], "Is one shin vertical or are both shins splayed outwards?")
        self.assertEqual([option["label"] for option in pattern["options"]],
                         ["Both splayed", "One vertical"])
        rendered = app.get_tab_node("pose", "sitting_splay_pattern", {
            "root_posture": "sitting", "pose_archetype": "sitting_splay_sit",
            "primary_framing": "Full-body framing", "sitting_splay_mode": "asymmetrical",
            "sitting_splay_side": "left"})
        self.assertEqual(rendered["prompt"], pattern["prompt"])
        self.assertEqual(degree["prompt"], "How far outward are the shins splayed?")


if __name__ == "__main__":
    unittest.main()
