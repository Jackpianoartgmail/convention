import unittest

import app
import trees


class TorsoSideSupportChoiceTests(unittest.TestCase):
    def state(self):
        return {
            "root_posture": "sitting",
            "pose_archetype": "sitting_hip_sit",
            "primary_framing": "Full-body framing",
            "camera_azimuth": "front",
        }

    def test_side_support_option_is_reachable_in_displayed_torso_pitch_tier(self):
        state = self.state()
        pitch = app.get_tab_node("pose", "torso_pitch", state)
        side_category = next(o for o in pitch["category_options"] if o["label"] == "Sideways")
        state.update(side_category["updates"])
        tier_node_id = app.advance_tab_node("pose", "torso_pitch", state)
        tier = app.get_tab_node("pose", tier_node_id, state)
        choice = next(o for o in tier["options"] if o["id"] == "upright_side_lean_with_support")
        self.assertEqual(choice["label"], "Leaning to the side with support")
        self.assertNotIn("legacy_torso_pitch", choice)

        state.update(choice["updates"])
        self.assertEqual(app.advance_tab_node("pose", tier_node_id, state), "torso_side_support")
        support = app.get_tab_node("pose", "torso_side_support", state)
        self.assertTrue(any(o["id"] == "side_support_hand_thigh" for o in support["options"]))
        state["torso_side_support_target"] = "thigh"
        self.assertEqual(app.advance_tab_node("pose", "torso_side_support", state), "torso_lean_degree")

        degree = app.get_tab_node("pose", "torso_lean_degree", state)
        state.update(next(o["updates"] for o in degree["options"] if o["id"] == "lean_moderately"))
        fields = trees.compile_all_fields(state)
        self.assertIn("moderately leaning to the side", fields["TORSO ORIENTATION"])
        self.assertIn("one hand braced on the thigh", fields["POSE DESCRIPTION"])


if __name__ == "__main__":
    unittest.main()
