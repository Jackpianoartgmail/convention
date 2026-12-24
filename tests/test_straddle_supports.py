import tempfile
import unittest
from pathlib import Path

import app
import trees


class StraddleSupportTests(unittest.TestCase):
    def state(self, option_id):
        state = {"root_posture": "sitting", "pose_archetype": "sitting_straddling",
                 "primary_framing": "Full-body framing"}
        node = trees.get_node("straddling_archetype", state)
        state.update(next(o for o in node["options"] if o["id"] == option_id)["updates"])
        return state

    def test_only_straddleable_supports_are_listed_flat(self):
        ids = {o["id"] for o in trees.get_node("straddling_archetype", {})["options"]}
        self.assertLessEqual({"straddle_chair", "straddle_bench", "straddle_horse_saddle"}, ids)
        self.assertFalse(ids & {"straddle_bed", "straddle_table", "straddle_sink", "straddle_sofa"})

    def test_chair_decomposes_then_moves_to_the_legs(self):
        state = self.state("straddle_chair")
        page = trees.resolve_next_node_id("straddling_archetype", state)
        self.assertEqual(page, "support_surface_detail__straddling_archetype")
        node = trees.get_node(page, state)
        shown = [o["id"] for o in node["options"] if not o.get("legacy_surface")]
        self.assertIn("office_chair", shown)
        self.assertNotIn("armchair", shown)
        state.update(next(o for o in node["options"] if o["id"] == "office_chair")["updates"])
        self.assertEqual(trees.resolve_next_node_id(page, state), "straddling_leg_details")
        self.assertIn("Straddling an office chair", trees.compile_all_fields(state).values())

    def test_plain_support_goes_straight_to_the_legs(self):
        state = self.state("straddle_railing")
        self.assertEqual(trees.resolve_next_node_id("straddling_archetype", state), "straddling_leg_details")
        self.assertIn("Straddling a railing", trees.compile_all_fields(state).values())

    def test_chair_type_is_staged_and_applied_in_the_workspace(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / "a.png").write_bytes(b"x")
            workspace = app.Workspace()
            workspace.load_folder(temp)
            record = workspace.data["a.png"]
            record["state"].update(root_posture="sitting", pose_archetype="sitting_straddling",
                                   primary_framing="Full-body framing")
            record["pose_node_id"] = "straddling_archetype"
            workspace.apply_option("pose", "straddling_archetype", "straddle_chair", ["a.png"])
            page = workspace.data["a.png"]["pose_node_id"]
            self.assertEqual(page, "support_surface_detail__straddling_archetype")
            workspace.apply_option("pose", page, "dining_chair", ["a.png"])
            record = workspace.data["a.png"]
            self.assertEqual(record["pose_node_id"], "straddling_leg_details")
            self.assertIn("Straddling a dining chair", trees.compile_all_fields(record["state"]).values())

    def test_legs_hook_over_both_armrests_only_on_a_chair_with_arms(self):
        clause = "The legs are spread wide apart and hooked over the armrests, with the legs dangling."
        state = self.state("straddle_chair")
        page = trees.resolve_next_node_id("straddling_archetype", state)
        node = trees.get_node(page, state)
        state.update(next(o for o in node["options"] if o["id"] == "office_chair")["updates"])
        legs = trees.get_node("straddling_leg_details", state)
        state.update(next(o for o in legs["options"] if o["id"] == "strad_armrest_hooked")["updates"])
        self.assertIn(clause, " ".join(map(str, trees.compile_all_fields(state).values())))
        railing = trees.get_node("straddling_leg_details", self.state("straddle_railing"))
        self.assertNotIn("strad_armrest_hooked", [o["id"] for o in railing["options"]])

    def test_widest_bent_step_is_not_called_a_frog_split(self):
        node = trees.get_node("straddling_leg_details", self.state("straddle_railing"))
        clauses = [o["updates"].get("straddling_leg_clause", "") for o in node["options"]]
        self.assertFalse([c for c in clauses if "frog" in c])
        self.assertTrue([c for c in clauses if c.startswith("The legs are spread fully apart, with")])
        saved = {"straddling_leg_clause": "The legs are spread fully apart in a frog split, with the thighs level."}
        trees.migrate_straddling_frog_wording(saved)
        self.assertEqual(saved["straddling_leg_clause"], "The legs are spread fully apart, with the thighs level.")


if __name__ == "__main__":
    unittest.main()
