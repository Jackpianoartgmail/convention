import unittest

import app
import trees


class TorsoSideSupportPairChoiceTests(unittest.TestCase):
    def state(self):
        return {
            "root_posture": "sitting",
            "pose_archetype": "sitting_hip_sit",
            "primary_framing": "Full-body framing",
            "camera_azimuth": "front",
        }

    def test_bilateral_mixed_support_caption_does_not_overstate_both_arms(self):
        clause = trees._torso_arm_brace_prefix("both", "mixed")
        self.assertIn("with the arms braced at different contact points", clause)
        self.assertNotIn("both arms", clause.lower())

    def test_upright_sideways_pair_has_supported_side_lean_choice(self):
        state = self.state()
        pitch = app.get_tab_node("pose", "torso_pitch", state)
        pair_choice = next(o for o in pitch["category_options"]
                           if o["id"] == "torso_sideways_pair_upright")
        state.update(pair_choice["updates"])
        pair_node_id = app.advance_tab_node("pose", "torso_pitch", state)
        self.assertEqual(pair_node_id, "torso_pitch_sideways_pair_tier")

        pair_node = app.get_tab_node("pose", pair_node_id, state)
        choice = next(o for o in pair_node["options"]
                      if o["id"] == "sideways_pair_upright_upright_side_support")
        self.assertEqual(choice["label"], "Leaning to the side with support")
        self.assertTrue(choice["updates"]["torso_pitch_support_flow"])
        self.assertNotIn("legacy_torso_pitch", choice)

        state.update(choice["updates"])
        self.assertEqual(app.advance_tab_node("pose", pair_node_id, state), "torso_pitch_sideways_degree")
        degree = app.get_tab_node("pose", "torso_pitch_sideways_degree", state)
        state.update(next(o["updates"] for o in degree["options"]
                          if o["id"] == "sideways_pair_degree_moderate"))
        self.assertEqual(app.advance_tab_node("pose", "torso_pitch_sideways_degree", state),
                         "torso_support_type")
        self.assertTrue(state["torso_pitch_support_flow"])


if __name__ == "__main__":
    unittest.main()
