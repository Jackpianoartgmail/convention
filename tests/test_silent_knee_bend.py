import re
import tempfile
import unittest
from pathlib import Path

import app
import extensions
import seated_leg_tiers
import trees


def open_at(node, **state):
    temp = tempfile.TemporaryDirectory()
    (Path(temp.name) / "a.png").write_bytes(b"x")
    workspace = app.Workspace()
    workspace.load_folder(temp.name)
    record = workspace.data["a.png"]
    record["state"].update(primary_framing="Full-body framing", **state)
    record["pose_node_id"] = node
    return temp, workspace


def pick(workspace, option_id):
    workspace.apply_option("pose", workspace.data["a.png"]["pose_node_id"], option_id, ["a.png"])


def options(workspace):
    node = workspace.get_node_options("pose", workspace.data["a.png"]["pose_node_id"], "a.png", ["a.png"])
    return node, node.get("ui_buckets") or node["options"]


def legs(workspace):
    state = workspace.data["a.png"]["state"]
    first = trees.compile_all_fields(state).get("LEG CONFIGURATION")
    assert first == extensions.compile_all_fields_extended(state).get("LEG CONFIGURATION")
    return first


class SilentKneeBendTests(unittest.TestCase):
    def test_straddling_bend_page_can_be_left_silent(self):
        temp, workspace = open_at("straddling_leg_details", root_posture="sitting", pose_archetype="straddling")
        with temp:
            pick(workspace, next(o["id"] for o in options(workspace)[1] if o["label"] == "Both legs visible"))
            pick(workspace, next(o["id"] for o in options(workspace)[1] if o["label"] == "The legs are spread apart"))
            node, plates = options(workspace)
            self.assertIn("knee bend", node["prompt"])
            self.assertEqual(plates[0]["id"], "__silent_default__")
            pick(workspace, "__silent_default__")
            for _ in range(3):
                pick(workspace, next(o["id"] for o in options(workspace)[1] if o["id"] != "__silent_default__"))
            clause = legs(workspace)
            self.assertNotIn("bent", clause)
            self.assertIn("The legs are spread apart, with the thighs", clause)

    def test_knee_pop_bend_can_be_left_silent(self):
        temp, workspace = open_at(
            "sitting_knee_pop_bend", root_posture="sitting", pose_archetype="sitting_rear_braced",
            sitting_rear_braced_flow=True, sitting_knee_pop_flow=True, sitting_rear_braced_module="knee-pop",
            sitting_knee_pop_side="left")
        with temp:
            pick(workspace, "__silent_default__")
            self.assertIn("the left thigh is angled upward", legs(workspace))
            self.assertNotIn("bent", legs(workspace))

    def test_wording_keeps_everything_but_the_bend(self):
        for before, after in (
                ("The left leg is slightly bent at the knee, with the thigh level.", "The left thigh is level."),
                ("The legs are spread apart and sharply bent, with the thighs level.",
                 "The legs are spread apart, with the thighs level."),
                ("The legs are spread apart, bent, and crossed.", "The legs are spread apart, and crossed."),
                ("The legs are bent and crossed at the knee.", "The legs are crossed at the knee.")):
            self.assertEqual(seated_leg_tiers.strip_bend_clause(before), after)


if __name__ == "__main__":
    unittest.main()
