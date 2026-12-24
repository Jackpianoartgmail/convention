import unittest

import trees


class TorsoChestTwistTierTests(unittest.TestCase):
    def test_chest_pitch_degree_options_only_update_degree(self):
        node = trees._build_torso_chest_pitch_degree_node({})
        values = [option["updates"]["torso_decoupled_chest_degree"] for option in node["options"]]
        self.assertEqual(values, ["slightly_upward", "moderately_upward", "sharply_upward", "unspecified"])
        self.assertTrue(all(set(option["updates"]) == {"torso_decoupled_chest_degree"} for option in node["options"]))

    def test_twist_direction_uses_camera_for_upright_and_reclined(self):
        for posture in ("standing", "sitting", "lying_on_back"):
            with self.subTest(posture=posture):
                node = trees._build_torso_twist_direction_node({"root_posture": posture})
                self.assertEqual([o["updates"]["torso_axial_twist_direction"] for o in node["options"]],
                                 ["towards_camera", "away_from_camera"])

    def test_only_full_side_lying_anterior_posterior_views_use_vertical_direction(self):
        state = {"root_posture": "lying_on_side", "azimuth_bracket": "side_lying_azimuth",
                 "side_lying_facing": "on the anterior side"}
        node = trees._build_torso_twist_direction_node(state)
        self.assertEqual([o["updates"]["torso_axial_twist_direction"] for o in node["options"]],
                         ["upward", "downward"])
        state["side_lying_facing"] = ""
        node = trees._build_torso_twist_direction_node(state)
        self.assertEqual([o["updates"]["torso_axial_twist_direction"] for o in node["options"]],
                         ["towards_camera", "away_from_camera"])

    def test_any_broadside_camera_uses_vertical_direction(self):
        for posture in ("standing", "sitting", "lying_on_back", "lying_on_stomach", "lying_on_side"):
            for azimuth in ("Broadside view", "Broadside view, with a head-end bias",
                            "Broadside view, on the posterior side"):
                with self.subTest(posture=posture, azimuth=azimuth):
                    node = trees._build_torso_twist_direction_node(
                        {"root_posture": posture, "camera_azimuth": azimuth})
                    self.assertEqual([o["id"] for o in node["options"]], ["upward", "downward"])

    def test_old_rotation_direction_answers_stay_silent(self):
        state = {"root_posture": "standing", "primary_framing": "Full-body framing",
                 "torso_axial_twist": False, "shoulder_rotation_direction": "away_from_camera",
                 "shoulder_rotation_degree": "strong"}
        self.assertNotIn("rotated", trees._append_shoulder_rotation(state, ""))

    def test_caption_includes_independent_chest_and_twist_degree_direction(self):
        state = {"torso_base_pitch": "Upright", "torso_lateral_mode": "none",
                 "torso_decoupled_chest": "pitched upward", "torso_decoupled_chest_degree": "moderately_upward",
                 "torso_axial_twist": True, "torso_axial_twist_direction": "away_from_camera",
                 "torso_axial_twist_degree": "strong"}
        caption = trees._compile_torso_orientation(state)
        self.assertIn("chest pitched moderately upward", caption)
        self.assertIn("upper torso twisted strongly away from the camera", caption)


if __name__ == "__main__":
    unittest.main()
