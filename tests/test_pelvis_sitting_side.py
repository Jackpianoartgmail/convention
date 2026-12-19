import unittest

import app
import seated_leg_tiers
import trees


class SittingPelvisSideTests(unittest.TestCase):
    def test_sitting_removes_horizontal_orientations_but_non_sitting_keeps_them(self):
        sitting = app._seated_leg_node("pelvis_orientation", 0, {"root_posture": "sitting"})
        standing = app._seated_leg_node("pelvis_orientation", 0, {"root_posture": "standing"})
        sitting_ids = {o["id"] for o in sitting["options"]}
        standing_ids = {o["id"] for o in standing["options"]}
        self.assertFalse(any(i.startswith("horizontal_") for i in sitting_ids))
        self.assertTrue({"horizontal_upward", "horizontal_downward", "horizontal_fully_on_side"}.issubset(standing_ids))

    def test_side_is_a_separate_plate_with_degree_step_and_caption(self):
        state = {"root_posture": "sitting", "pelvis_sagittal": "Tilted backward",
                 "pelvis_tilt_strength": "normal"}
        base = app._seated_leg_node("pelvis_orientation", 0, state)
        side = next(o for o in base["category_options"] if o["label"] == "Side")
        state.update(side["updates"])
        self.assertEqual(state["pelvis_sagittal"], "Neutral")
        self.assertFalse(state["pelvis_lateral_tilt"])
        self.assertEqual(app.advance_tab_node("pose", base["id"], state),
                         seated_leg_tiers.node_id("pelvis_orientation", 1))

        direction = app._seated_leg_node("pelvis_orientation", 1, state)
        upright = next(o for o in app._node_choices(direction) if o["label"] == "Upright")
        state.update(upright["updates"])
        self.assertEqual(app.advance_tab_node("pose", direction["id"], state),
                         seated_leg_tiers.node_id("pelvis_orientation", 2))
        degree = app._seated_leg_node("pelvis_orientation", 2, state)
        self.assertEqual(degree["prompt"].rstrip(":"), "Choose side-tilt degree")
        self.assertEqual([o["label"] for o in degree["options"]],
                         ["Slightly to the side", "Moderately to the side", "Sharply to the side"])
        chosen = degree["options"][1]
        prior_tilt_strength = state.get("pelvis_sagittal_strength", "")
        state.update(chosen["updates"])
        self.assertEqual(state["pelvis_sagittal"], "Upright")
        self.assertTrue(state["pelvis_lateral_tilt"])
        self.assertEqual(state["pelvis_tilt_strength"], "normal")
        self.assertEqual(state.get("pelvis_sagittal_strength", ""), prior_tilt_strength)
        self.assertEqual(app.advance_tab_node("pose", degree["id"], state),
                         app._advance_tab_base("pose", "pelvis_orientation", state))
        self.assertEqual(trees.format_pelvis_orientation(state),
                         "Upright, moderately tilted to the side")
        expected = {
            "Slightly to the side": "Upright, slightly tilted to the side",
            "Moderately to the side": "Upright, moderately tilted to the side",
            "Sharply to the side": "Upright, sharply tilted to the side",
        }
        for option in degree["options"]:
            tier_state = {**state, **option["updates"]}
            self.assertEqual(trees.format_pelvis_orientation(tier_state), expected[option["label"]])

    def test_backward_side_tilt_uses_separate_direction_and_degree_plates(self):
        state = {"root_posture": "sitting"}
        selections = [
            (0, "Side"),
            (1, "Tilted backward"),
            (2, "Sharply"),
            (3, "Slightly to the side"),
        ]
        expected_nodes = [
            seated_leg_tiers.node_id("pelvis_orientation", depth + 1)
            for depth in range(3)
        ]
        for depth, label in selections:
            node = app._seated_leg_node("pelvis_orientation", depth, state)
            options = app._node_choices(node)
            self.assertNotIn("horizontal_fully_on_side", {o["id"] for o in options})
            option = next(o for o in options if o["label"] == label)
            state.update(option["updates"])
            next_node = app.advance_tab_node("pose", node["id"], state)
            if depth < 3:
                self.assertEqual(next_node, expected_nodes[depth])
        self.assertEqual(state["pelvis_sagittal"], "Tilted backward")
        self.assertEqual(state["pelvis_sagittal_strength"], "sharp")
        self.assertTrue(state["pelvis_lateral_tilt"])
        self.assertEqual(state["pelvis_tilt_strength"], "mild")
        self.assertEqual(trees.format_pelvis_orientation(state),
                         "Sharply tilted backward and slightly tilted to the side")


if __name__ == "__main__":
    unittest.main()
