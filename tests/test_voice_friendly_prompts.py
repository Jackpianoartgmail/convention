import unittest

import app
import trees


class VoiceFriendlyPromptTests(unittest.TestCase):
    def test_reclined_side_lean_asks_a_direct_question(self):
        node = trees._build_torso_recline_side_lean_node({})
        self.assertEqual(node["prompt"], "Is the torso leaning to the side? If so, how much?")

    def test_sideways_tier_asks_for_the_degree(self):
        node = trees._build_torso_pitch_sideways_degree_node({})
        self.assertEqual(node["prompt"], "How much does the torso lean sideways?")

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
