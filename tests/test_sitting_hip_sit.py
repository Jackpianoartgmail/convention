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
            "sitting_hip_sit_choice": "hip_sit_slight_shallow_stacked",
            "primary_framing": "Full-body framing",
        }
        state.update(overrides)
        return state

    def test_edge_sit_checkbox_is_on_first_hip_sit_choice(self):
        node = app.get_tab_node("pose", "sitting_hip_sit_detail", self.state())
        modifier = next(m for m in node["modifiers"] if m["id"] == "sitting_hip_sit_edge")
        self.assertEqual(modifier["label"], "Edge sit?")
        self.assertIn("edge of a raised seat", modifier["description"])

    def test_edge_sit_is_a_distinct_pose_module_and_keeps_leg_configuration(self):
        regular = trees.compile_all_fields(self.state())
        edge = trees.compile_all_fields(self.state(sitting_hip_sit_edge=True))
        self.assertIn("hip-sit pose", regular["POSE DESCRIPTION"])
        self.assertIn("edge-sit hip-sit pose", edge["POSE DESCRIPTION"])
        self.assertIn("legs hanging off toward the ground", edge["POSE DESCRIPTION"])
        self.assertEqual(regular["LEG CONFIGURATION"], edge["LEG CONFIGURATION"])


if __name__ == "__main__":
    unittest.main()
