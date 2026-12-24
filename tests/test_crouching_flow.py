import tempfile
import unittest
from pathlib import Path

import app
import extensions
import trees


def run(picks, azimuth="Front view", shelf=False, state=None, figure="__silent_default__"):
    with tempfile.TemporaryDirectory() as temp:
        (Path(temp) / "a.png").write_bytes(b"x")
        workspace = app.Workspace()
        workspace.load_folder(temp)
        record = workspace.data["a.png"]
        record["state"].update(camera_azimuth=azimuth, **(state or {}))
        workspace.apply_option("pose", "entry_profile", "crouching", ["a.png"])
        if shelf:
            workspace.set_crouch_glute_shelf(["a.png"], True)
        if picks[0] in ("crouching_squat", "__silent_default__") and len(picks) > 1:
            picks = picks[:1] + [figure] + picks[1:]
        for pick in picks:
            record = workspace.data["a.png"]
            workspace.apply_option("pose", record["pose_node_id"], pick, ["a.png"])
        record = workspace.data["a.png"]
        fields = extensions.compile_all_fields_extended(record["state"])
        return fields.get("POSE DESCRIPTION"), fields.get("LEG CONFIGURATION"), record["pose_node_id"]


class CrouchingFlowTests(unittest.TestCase):
    def test_plates_carry_no_squat_modules_or_arm_support(self):
        node = trees.get_node("crouching_archetype", {"root_posture": "crouching"})
        self.assertEqual([o["id"] for o in node["options"] if o["id"] != "__silent_default__"], [
            "crouching_squat", "crouching_hip_thrust", "crouching_asymmetrical", "crouching_hover_overhang"])
        self.assertEqual([m["id"] for m in node["modifiers"]], ["crouch_glute_shelf"])

    def test_skipping_the_plate_still_uses_the_new_pages(self):
        self.assertEqual(run(["__silent_default__"])[2], "crouching_lower_figure")

    def test_over_a_lower_figure_is_its_own_yes_no_step(self):
        picks = ["crouching_squat", "crouch_thigh_deep", "crouch_heels_touching"]
        self.assertEqual(run(picks, figure="crouch_over_figure")[0],
                         "Crouching over a lower figure in a heel squat pose")
        self.assertEqual(run(picks)[0], "Crouching in a heel squat pose")
        self.assertEqual(run(["crouching_hip_thrust"])[2], "crouching_thigh_angle")

    def test_names_follow_from_the_leg_answers(self):
        self.assertEqual(run(["crouching_squat", "crouch_thigh_semi", "crouch_width_at_hip_width",
                              "__silent_default__", "feet_hip_width"])[:2],
                         ("Crouching in a semi-squat pose",
                          "The legs are at hip width, with the thighs angled downward and the feet at hip width."))
        self.assertEqual(run(["crouching_squat", "crouch_thigh_parallel", "crouch_heels_not_touching",
                              "crouch_width_spread_apart", "crouch_knees_inward", "crouch_knee_inward_both",
                              "knee_rot_tier_slight",
                              "feet_wide_apart"])[:2],
                         ("Crouching in a parallel squat pose",
                          "The legs are spread apart, with the thighs level, the knees rotated slightly inward, "
                          "and the feet wide apart."))

    def test_knee_rotation_asks_yes_no_then_side_then_tier(self):
        picks = ["crouching_squat", "crouch_thigh_semi", "crouch_width_at_hip_width"]
        for page, ids in (("crouching_knee_rotation", ["__silent_default__", "crouch_knees_inward"]),
                          ("crouching_knee_rotation_side", ["crouch_knee_inward_left", "crouch_knee_inward_right",
                                                            "crouch_knee_inward_both"])):
            node = extensions.get_node_extended(page, {"root_posture": "crouching", "camera_azimuth": "Front view"})
            self.assertEqual([o["id"] for o in node["options"]], ids)
        self.assertEqual(run(picks + ["crouch_knees_inward", "crouch_knee_inward_left", "knee_rot_tier_sharp"])[1],
                         "The legs are at hip width, with the thighs angled downward and the left knee rotated "
                         "sharply inward.")

    def test_heel_squat_with_hidden_feet_asks_the_shins(self):
        pose, legs, _ = run(["crouching_squat", "crouch_thigh_deep", "crouch_heels_touching",
                             "crouch_width_spread_wide_apart", "__silent_default__", "omit_crouch_feet",
                             "crouch_shins_sharp"], shelf=True)
        self.assertEqual(pose, "Crouching in a glute-shelf straddle heel squat pose")
        self.assertEqual(legs, "The legs are spread wide apart, with the thighs resting against the shins and "
                               "angled outward, and the shins angled sharply inward.")

    def test_skipping_the_width_keeps_the_depth_name(self):
        self.assertEqual(run(["crouching_squat", "crouch_thigh_deep", "crouch_heels_not_touching",
                              "__silent_default__"])[:2],
                         ("Crouching in a deep squat pose", "The thighs are angled upward."))

    def test_saved_modules_keep_their_wording(self):
        state = {"root_posture": "crouching", "pose_archetype": "crouching_frog_squat",
                 "crouch_leg_clause": "The legs are spread apart in a deep squat"}
        self.assertEqual(extensions.compile_all_fields_extended(state)["POSE DESCRIPTION"],
                         "Crouching in a frog squat pose")


if __name__ == "__main__":
    unittest.main()
