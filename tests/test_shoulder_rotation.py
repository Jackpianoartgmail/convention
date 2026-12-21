import unittest

import trees


class ShoulderRotationTests(unittest.TestCase):
    def state(self, **updates):
        state = {
            "root_posture": "standing",
            "primary_framing": "Full-body framing",
            "shoulder_tilt_active": True,
            "shoulder_tilt_side": "left",
            "shoulder_rotation_direction": "none",
            "shoulder_rotation_degree": "none",
        }
        state.update(updates)
        return state

    def test_rotation_node_has_exactly_seven_short_choices(self):
        node = trees.get_node("shoulder_rotation", self.state())
        options = [o for o in node["options"] if o["id"] != "__silent_default__"]
        self.assertEqual(len(options), 7)
        self.assertEqual(options[0]["label"], "No rotation")
        self.assertEqual(
            [o["label"] for o in options[1:4]],
            ["Towards the camera — slight", "Towards the camera — moderate", "Towards the camera — strong"],
        )
        self.assertEqual(
            [o["label"] for o in options[4:]],
            ["Away from the camera — slight", "Away from the camera — moderate", "Away from the camera — strong"],
        )
        self.assertTrue(all("open" not in o["label"].lower() and "closed" not in o["label"].lower()
                            for o in options))

    def test_rotation_choice_owns_only_rotation_direction_and_degree(self):
        node = trees.get_node("shoulder_rotation", self.state())
        for option in node["options"]:
            owned_updates = set(option["updates"]) - {"_silenced_shoulder_rotation"}
            if option["id"] == "__silent_default__":
                continue
            self.assertEqual(owned_updates, {
                "shoulder_rotation_direction", "shoulder_rotation_degree"
            })

    def test_sequence_places_rotation_as_its_own_level_after_tilt(self):
        state = self.state()
        self.assertEqual(trees.resolve_next_node_id("shoulder_tilt", state), "shoulder_rotation")
        self.assertEqual(trees.resolve_next_node_id("shoulder_rotation", state),
                         trees._resolve_pelvis_or_next(state))

    def test_all_six_tiered_choices_compile_camera_relative_upper_torso_caption(self):
        cases = (
            ("towards_camera", "slight", "slightly towards"),
            ("towards_camera", "moderate", "moderately towards"),
            ("towards_camera", "strong", "strongly towards"),
            ("away_from_camera", "slight", "slightly away from"),
            ("away_from_camera", "moderate", "moderately away from"),
            ("away_from_camera", "strong", "strongly away from"),
        )
        for direction, degree, phrase in cases:
            with self.subTest(direction=direction, degree=degree):
                state = self.state(shoulder_rotation_direction=direction,
                                   shoulder_rotation_degree=degree)
                caption = trees.compile_all_fields(state)["TORSO ORIENTATION"]
                self.assertIn("upper torso rotated " + phrase + " the camera", caption)
                self.assertIn("relative to the model’s underlying body orientation", caption)
                self.assertNotIn("back-facing", caption.lower())

    def test_none_choice_adds_no_rotation_claim(self):
        caption = trees.compile_all_fields(self.state())["TORSO ORIENTATION"]
        self.assertNotIn("rotated", caption.lower())

    def test_rotation_direction_does_not_change_existing_tilt_choice(self):
        state = self.state(shoulder_rotation_direction="away_from_camera",
                           shoulder_rotation_degree="strong")
        caption = trees.compile_all_fields(state)["TORSO ORIENTATION"]
        self.assertIn("shoulders tilted left", caption)
        self.assertIn("strongly away from the camera", caption)


if __name__ == "__main__":
    unittest.main()
