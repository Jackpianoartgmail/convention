import unittest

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

    def test_rotation_direction_is_two_choices_then_a_tier_page(self):
        node = trees.get_node("shoulder_rotation", self.state())
        self.assertEqual([option["label"] for option in node["options"]
                          if option.get("id") != "__silent_default__"],
                         ["Towards the camera", "Away from the camera"])
        self.assertEqual(trees.resolve_next_node_id("shoulder_rotation", self.state()),
                         "shoulder_rotation_degree")
        tier = trees.get_node("shoulder_rotation_degree", self.state())
        self.assertEqual([option["label"] for option in tier["options"]
                          if option.get("id") != "__silent_default__"],
                         ["Slight", "Moderate", "Strong"])

    def test_rotation_only_exists_after_an_explicit_torso_twist(self):
        self.assertTrue(trees._shoulder_rotation_available(self.state()))
        self.assertFalse(trees._shoulder_rotation_available(self.state(torso_axial_twist=False)))
        self.assertFalse(trees._shoulder_rotation_available(
            self.state(_silenced_torso_twist=True)))
        self.assertEqual(trees.resolve_next_node_id("torso_twist_degree", self.state()),
                         "shoulder_rotation")
        no_twist = self.state(torso_axial_twist=False, shoulder_tilt_active=True)
        self.assertNotEqual(trees.resolve_next_node_id("torso_twist_degree", no_twist),
                            "shoulder_rotation")

    def test_rotation_is_after_twist_and_before_pelvis_or_shoulder_tilt(self):
        state = self.state(shoulder_tilt_active=True, shoulder_tilt_side="left")
        self.assertEqual(trees.resolve_next_node_id("torso_twist_degree", state), "shoulder_rotation")
        self.assertEqual(trees.resolve_next_node_id("shoulder_rotation", state),
                         "shoulder_rotation_degree")
        self.assertEqual(trees.resolve_next_node_id("shoulder_rotation_degree", state),
                         "shoulder_tilt")
        self.assertEqual(trees.resolve_next_node_id("shoulder_tilt", state),
                         trees._resolve_pelvis_or_next(state))

    def test_caption_combines_camera_rotation_with_explicit_twist(self):
        state = self.state()
        caption = trees.compile_all_fields(state)["TORSO ORIENTATION"]
        self.assertIn("upper torso rotated moderately towards the camera", caption)
        self.assertIn("upper torso twisted moderately towards the camera", caption)

    def test_direction_and_tier_are_required_to_compile_extra_rotation(self):
        caption = trees.compile_all_fields(self.state(shoulder_rotation_degree=""))["TORSO ORIENTATION"]
        self.assertNotIn("upper torso rotated", caption)
        no_twist = trees.compile_all_fields(self.state(torso_axial_twist=False))["TORSO ORIENTATION"]
        self.assertNotIn("upper torso rotated", no_twist)


if __name__ == "__main__":
    unittest.main()
