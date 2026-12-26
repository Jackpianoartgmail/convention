import tempfile
import unittest
from pathlib import Path

import app
import extensions


def run_to_torso_pitch():
    with tempfile.TemporaryDirectory() as temp:
        (Path(temp) / "a.png").write_bytes(b"x")
        workspace = app.Workspace()
        workspace.load_folder(temp)
        record = workspace.data["a.png"]
        record["state"].update(camera_azimuth="Front view")
        workspace.apply_option("pose", "entry_profile", "standing", ["a.png"])
        for _ in range(30):
            record = workspace.data["a.png"]
            nid = record["pose_node_id"]
            if nid == "torso_pitch":
                break
            node = extensions.get_node_extended(nid, record["state"])
            ids = [o["id"] for o in node.get("options", [])]
            pick = "__silent_default__" if "__silent_default__" in ids else ids[0]
            workspace.apply_option("pose", nid, pick, ["a.png"])
        return workspace


def walk(workspace, picks):
    fields = None
    for pick in picks:
        record = workspace.data["a.png"]
        workspace.apply_option("pose", record["pose_node_id"], pick, ["a.png"])
    record = workspace.data["a.png"]
    return record["pose_node_id"], extensions.compile_all_fields_extended(record["state"])


class SidewaysPairDropMetaTests(unittest.TestCase):
    def test_page_one_drop_metadata_unchanged(self):
        node = app.get_tab_node("pose", "torso_pitch",
                                {"root_posture": "standing", "primary_framing": "Full-body framing"})
        drop = node["sideways_pair_drop"]
        self.assertEqual(drop["target_label"], "Sideways")
        self.assertEqual(drop["source_labels"], ["Upright", "Forward", "Backward"])
        self.assertEqual(drop["options"]["Backward"], "torso_sideways_pair_backward")

    def test_pair_tier_offers_side_lean_drop_targets(self):
        node = app.get_tab_node("pose", "torso_pitch_sideways_pair_tier",
                                {"root_posture": "standing", "primary_framing": "Full-body framing",
                                 "torso_sideways_pair_base": "upright", "torso_sideways_pair_flow": True})
        drop = node["sideways_pair_drop"]
        self.assertEqual(drop["source_labels"], ["Leaning forward", "Leaning backward"])
        self.assertEqual([t["label"] for t in drop["targets"]],
                         ["Leaning to the side", "Leaning to the side with support"])
        by_target = {t["label"]: t["options"] for t in drop["targets"]}
        self.assertEqual(by_target["Leaning to the side"]["Leaning backward"], "sideways_pair_side_backward")
        self.assertEqual(by_target["Leaning to the side"]["Leaning forward"], "sideways_pair_side_forward")
        self.assertEqual(by_target["Leaning to the side with support"]["Leaning backward"],
                         "sideways_pair_side_support_backward")
        self.assertEqual(by_target["Leaning to the side with support"]["Leaning forward"],
                         "sideways_pair_side_support_forward")
        combo_ids = {o["id"] for o in node["category_options"]}
        self.assertEqual(combo_ids, {"sideways_pair_side_backward", "sideways_pair_side_forward",
                                     "sideways_pair_side_support_backward", "sideways_pair_side_support_forward"})
        self.assertIn("Drag Leaning forward or Leaning backward onto a side lean", node["prompt"])

    def test_only_the_upright_pair_tier_offers_side_drop_targets(self):
        node = trees_node = extensions.get_node_extended(
            "torso_pitch_sideways_pair_tier",
            {"root_posture": "standing", "primary_framing": "Full-body framing",
             "torso_sideways_pair_base": "backward", "torso_sideways_pair_flow": True})
        self.assertNotIn("sideways_pair_drop", node)
        self.assertNotIn("category_options", node)


class SidewaysPairComboFlowTests(unittest.TestCase):
    def test_backward_dropped_onto_side_lean_compiles_both_axes(self):
        workspace = run_to_torso_pitch()
        workspace.apply_option("pose", "torso_pitch", "torso_sideways_pair_upright", ["a.png"])
        node_id, fields = walk(workspace, ["sideways_pair_side_backward", "__silent_default__",
                                           "sideways_pair_degree_moderate"])
        self.assertEqual(node_id, "torso_chest_and_twist")
        self.assertEqual(fields.get("TORSO ORIENTATION"),
                         "Upright and leaning backward, leaning moderately to the side")

    def test_forward_dropped_onto_side_lean_compiles_both_axes(self):
        workspace = run_to_torso_pitch()
        workspace.apply_option("pose", "torso_pitch", "torso_sideways_pair_upright", ["a.png"])
        node_id, fields = walk(workspace, ["sideways_pair_side_forward", "pair_lean_slightly",
                                           "sideways_pair_degree_slight"])
        self.assertEqual(fields.get("TORSO ORIENTATION"),
                         "Upright and slightly leaning forward and leaning slightly to the side")

    def test_support_target_keeps_the_support_module(self):
        workspace = run_to_torso_pitch()
        workspace.apply_option("pose", "torso_pitch", "torso_sideways_pair_upright", ["a.png"])
        node_id, fields = walk(workspace, ["sideways_pair_side_support_backward", "__silent_default__",
                                           "sideways_pair_degree_sharp"])
        self.assertEqual(fields.get("TORSO ORIENTATION"),
                         "Upright and leaning backward, leaning sharply to the side with support")

    def test_plain_side_sort_without_a_drop_still_works(self):
        workspace = run_to_torso_pitch()
        workspace.apply_option("pose", "torso_pitch", "torso_sideways_pair_upright", ["a.png"])
        node_id, fields = walk(workspace, ["sideways_pair_upright_upright_side",
                                           "sideways_pair_degree_moderate"])
        self.assertEqual(node_id, "torso_chest_and_twist")
        self.assertEqual(fields.get("TORSO ORIENTATION"), "Upright, leaning moderately to the side")


class SidewaysPairDropScriptTests(unittest.TestCase):
    def test_drop_handler_supports_per_target_option_maps(self):
        script = app.INDEX_HTML
        start = script.index("function configureSidewaysPairDrop")
        end = script.index("if (nodeDef.side_contexts?.length)", start)
        body = script[start:end]
        self.assertIn("sidewaysPairDrop.targets", body)
        self.assertIn("targetOptions[source]", body)
        self.assertIn("label === sidewaysPairDrop.target_label", body)

    def test_drop_handler_is_enabled_on_the_pair_tier_page(self):
        script = app.INDEX_HTML
        start = script.index("const sidewaysPairDrop =")
        end = script.index("function configureSidewaysPairDrop", start)
        self.assertIn("torso_pitch_sideways_pair_tier", script[start:end])


if __name__ == "__main__":
    unittest.main()
