import tempfile
import unittest
from pathlib import Path

import app
import extensions
import trees

CARRY_STATE = {
    "root_posture": "standing",
    "pose_archetype": "standing_carry",
    "standing_mode": "standing_carry",
    "primary_framing": "Full-body framing",
    "camera_azimuth": "Front view",
}


def run(picks, state=None):
    with tempfile.TemporaryDirectory() as temp:
        (Path(temp) / "a.png").write_bytes(b"x")
        workspace = app.Workspace()
        workspace.load_folder(temp)
        record = workspace.data["a.png"]
        record["state"].update(camera_azimuth="Front view", **(state or {}))
        workspace.apply_option("pose", "entry_profile", "standing", ["a.png"])
        for pick in picks:
            record = workspace.data["a.png"]
            workspace.apply_option("pose", record["pose_node_id"], pick, ["a.png"])
        record = workspace.data["a.png"]
        fields = extensions.compile_all_fields_extended(record["state"])
        return fields.get("POSE DESCRIPTION"), fields.get("LEG CONFIGURATION"), record["pose_node_id"]


def option_ids(node):
    return [o["id"] for o in node["options"] if o["id"] != "__silent_default__"]


def compile_state(extra=None):
    state = dict(CARRY_STATE)
    state.update(extra or {})
    return extensions.compile_all_fields_extended(state)


class StandingCarryOfferTests(unittest.TestCase):
    def test_carry_option_is_offered_in_full_and_thigh_cropped_cascades(self):
        full = trees.get_node("standing_archetype", {"root_posture": "standing",
                                                     "primary_framing": "Full-body framing"})
        cropped = trees.get_node("standing_archetype", {"root_posture": "standing",
                                                        "primary_framing": "Thigh-up framing"})
        self.assertIn("standing_carry", option_ids(full))
        self.assertIn("standing_carry", option_ids(cropped))

    def test_carry_leg_details_asks_the_anchor_first(self):
        node = trees.get_node("standing_leg_details", dict(CARRY_STATE))
        self.assertEqual(node["title"], "Standing Carry — Leg Anchor")
        self.assertEqual(option_ids(node), ["carry_anchor_waist_wrap", "carry_anchor_inverted_hook"])

    def test_extended_leg_details_offers_no_generic_leg_stances(self):
        node = extensions.get_node_extended("standing_leg_details", dict(CARRY_STATE))
        self.assertEqual(option_ids(node), ["carry_anchor_waist_wrap", "carry_anchor_inverted_hook"])

    def test_separation_node_offers_the_five_width_tiers(self):
        node = trees.get_node("standing_carry_separation", dict(CARRY_STATE))
        self.assertEqual(option_ids(node),
                         ["carry_width_held_together", "carry_width_loosely_held_together",
                          "carry_width_at_hip_width", "carry_width_spread_apart",
                          "carry_width_spread_wide_apart"])

    def test_inverted_hook_knee_crop_note(self):
        cropped = dict(CARRY_STATE, primary_framing="Thigh-up framing")
        node = trees.get_node("standing_leg_details", cropped)
        hook = next(o for o in node["options"] if o["id"] == "carry_anchor_inverted_hook")
        self.assertIn("knees cropped", hook["label"])
        full = trees.get_node("standing_leg_details", dict(CARRY_STATE))
        hook_full = next(o for o in full["options"] if o["id"] == "carry_anchor_inverted_hook")
        self.assertNotIn("knees cropped", hook_full["label"])


class StandingCarryFlowTests(unittest.TestCase):
    def test_wrap_flow_names_the_pose_and_compiles_the_bilateral_clause(self):
        pose, legs, node = run(["standing_carry", "carry_anchor_waist_wrap",
                                "carry_width_at_hip_width"])
        self.assertEqual(pose, "Standing in a carry pose")
        self.assertEqual(legs, "The legs are at hip width, wrapped around the lower figure's waist.")
        self.assertNotEqual(node, "standing_foot_stance")

    def test_wrap_separation_tiers_change_only_the_width(self):
        pose, legs, _ = run(["standing_carry", "carry_anchor_waist_wrap",
                             "carry_width_spread_wide_apart"])
        self.assertEqual(pose, "Standing in a carry pose")
        self.assertEqual(legs, "The legs are spread wide apart, wrapped around the lower figure's waist.")

    def test_inverted_hook_flow_compiles_thighs_and_shin_hook(self):
        pose, legs, _ = run(["standing_carry", "carry_anchor_inverted_hook",
                             "carry_width_held_together"])
        self.assertEqual(pose, "Standing in a carry pose")
        self.assertEqual(legs, "The legs are held together, with the thighs inverted vertical and "
                               "the shins hooked over the lower figure's arms.")

    def test_loose_together_tier(self):
        _, legs, _ = run(["standing_carry", "carry_anchor_waist_wrap",
                          "carry_width_loosely_held_together"])
        self.assertEqual(legs, "The legs are loosely held together, wrapped around the lower figure's waist.")

    def test_separation_routes_to_phase3_not_the_foot_stance(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / "a.png").write_bytes(b"x")
            workspace = app.Workspace()
            workspace.load_folder(temp)
            record = workspace.data["a.png"]
            record["state"].update(camera_azimuth="Front view")
            workspace.apply_option("pose", "entry_profile", "standing", ["a.png"])
            for pick in ("standing_carry", "carry_anchor_inverted_hook"):
                record = workspace.data["a.png"]
                workspace.apply_option("pose", record["pose_node_id"], pick, ["a.png"])
            record = workspace.data["a.png"]
            self.assertEqual(record["pose_node_id"], "standing_carry_separation")
            workspace.apply_option("pose", "standing_carry_separation",
                                   "carry_width_spread_apart", ["a.png"])
            record = workspace.data["a.png"]
            self.assertNotEqual(record["pose_node_id"], "standing_foot_stance")


class StandingCarryCompileTests(unittest.TestCase):
    def test_knee_crop_drops_the_shin_hook_but_keeps_the_thighs(self):
        state = dict(CARRY_STATE, primary_framing="Thigh-up framing",
                     standing_carry_anchor="inverted_hook", standing_carry_separation="held together")
        fields = extensions.compile_all_fields_extended(state)
        self.assertEqual(fields.get("POSE DESCRIPTION"), "Standing in a carry pose")
        self.assertEqual(fields.get("LEG CONFIGURATION"),
                         "The legs are held together, with the thighs inverted vertical.")

    def test_ankle_up_crop_keeps_the_shin_hook_without_foot_detail(self):
        state = dict(CARRY_STATE, primary_framing="Ankle-up framing",
                     standing_carry_anchor="inverted_hook", standing_carry_separation="spread apart")
        fields = extensions.compile_all_fields_extended(state)
        self.assertEqual(fields.get("LEG CONFIGURATION"),
                         "The legs are spread apart, with the thighs inverted vertical and the "
                         "shins hooked over the lower figure's arms.")

    def test_unselected_anchor_omits_the_leg_configuration(self):
        fields = compile_state({"standing_carry_anchor": "", "standing_carry_separation": ""})
        self.assertEqual(fields.get("POSE DESCRIPTION"), "Standing in a carry pose")
        self.assertIsNone(fields.get("LEG CONFIGURATION"))

    def test_legless_crop_omits_the_leg_configuration(self):
        fields = compile_state({"primary_framing": "Hip-up framing",
                                "standing_carry_anchor": "waist_wrap",
                                "standing_carry_separation": "held together"})
        self.assertIsNone(fields.get("LEG CONFIGURATION"))

    def test_airborne_feet_are_never_heels_eligible(self):
        state = dict(CARRY_STATE, standing_carry_anchor="waist_wrap",
                     standing_carry_separation="at hip width", in_high_heels=True)
        self.assertFalse(trees.is_footwear_eligible(state))
        fields = extensions.compile_all_fields_extended(state)
        self.assertEqual(fields.get("POSE DESCRIPTION"), "Standing in a carry pose")


if __name__ == "__main__":
    unittest.main()
