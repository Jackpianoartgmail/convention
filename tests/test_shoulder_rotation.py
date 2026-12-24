import unittest

import app
import trees


class ShoulderRotationTests(unittest.TestCase):
    def state(self, **updates):
        state = {
            "root_posture": "standing",
            "primary_framing": "Full-body framing",
            "torso_axial_twist": True,
            "torso_axial_twist_direction": "towards_camera",
            "torso_axial_twist_degree": "moderate",
            "shoulder_rotation_direction": "towards_camera",
            "shoulder_rotation_degree": "moderate",
        }
        state.update(updates)
        return state

    def test_rotated_shoulders_tick_needs_no_chest_twist(self):
        node = trees.get_node("shoulder_tilt", self.state())
        self.assertEqual([m["id"] for m in node["modifiers"]], ["head_tilted", "shoulder_rotated"])
        state = self.state(torso_axial_twist=False, shoulder_rotated=True)
        self.assertIn("with the shoulders rotated", trees.compile_all_fields(state)["TORSO ORIENTATION"])
        state.update(shoulder_tilt_active=True, shoulder_tilt_side="left")
        self.assertIn("the shoulders tilted left and rotated", trees.compile_all_fields(state)["TORSO ORIENTATION"])

    def test_twist_is_asked_once_and_captioned_once(self):
        state = self.state()
        self.assertEqual(trees.resolve_next_node_id("torso_twist_degree", state),
                         trees._resolve_pelvis_or_next(state))
        caption = trees.compile_all_fields(state)["TORSO ORIENTATION"]
        self.assertIn("upper torso twisted moderately towards the camera", caption)
        self.assertNotIn("rotated", caption)

    def test_twist_direction_is_only_asked_after_choosing_a_twist(self):
        self.assertEqual(trees._torso_chest_twist_detail_entry(self.state()), "torso_twist_direction")
        self.assertIsNone(trees._torso_chest_twist_detail_entry(self.state(torso_axial_twist=False)))

    def test_images_waiting_on_the_removed_page_move_on(self):
        for node in ("shoulder_rotation", "shoulder_rotation_degree"):
            record = {"state": self.state(), "pose_node_id": node, "choices": {"pose": {node: {}}}}
            app._migrate_removed_rotation_pages(record)
            self.assertNotIn(record["pose_node_id"], ("shoulder_rotation", "shoulder_rotation_degree"))
            self.assertNotIn(node, record["choices"]["pose"])
            self.assertNotIn("shoulder_rotation_direction", record["state"])


if __name__ == "__main__":
    unittest.main()
