import unittest

import trees


class TorsoSupportArmBendTests(unittest.TestCase):
    def base_state(self, **updates):
        state = {
            "root_posture": "standing",
            "primary_framing": "Full-body framing",
            "torso_pitch_support_flow": True,
            "torso_base_pitch": "Pitched forward with support",
            "torso_support_mode": "arm",
            "torso_support_arm_count": "one",
            "torso_support_arm_part": "hand",
            "torso_support_arm_target": "table",
        }
        state.update(updates)
        return state

    def test_arm_support_placement_prompt_is_concise(self):
        node = trees._build_torso_support_arm_target_category_node(self.base_state())
        self.assertEqual(node["prompt"], "Where is the supporting arm placed?")

    def test_arm_support_part_step_has_a_bent_arm_checkbox(self):
        node = trees._build_torso_support_arm_part_node(self.base_state())
        modifier = next(modifier for modifier in node["modifiers"]
                        if modifier["id"] == "torso_support_arm_bent")
        self.assertIn("leave unchecked if straight", modifier["label"])
        self.assertIn("bent", modifier["description"])

    def test_bent_support_arm_is_named_in_caption(self):
        straight = trees._torso_support_clause(self.base_state())
        bent = trees._torso_support_clause(self.base_state(torso_support_arm_bent=True))
        self.assertIn("one hand braced on a table", straight)
        self.assertNotIn("bent", straight)
        self.assertIn("one hand braced on a table", bent)
        self.assertIn("supporting arm is bent at the elbow", bent)

    def test_bilateral_arm_support_uses_plural_bend_wording(self):
        clause = trees._torso_support_clause(self.base_state(
            torso_support_arm_count="both", torso_support_arm_bent=True))
        self.assertIn("the hands braced on a table", clause)
        self.assertIn("both supporting arms are bent at the elbows", clause)


if __name__ == "__main__":
    unittest.main()
