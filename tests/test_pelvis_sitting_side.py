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

        degree = app._seated_leg_node("pelvis_orientation", 1, state)
        self.assertEqual(degree["prompt"].rstrip(":"), "Choose side-tilt degree")
        self.assertEqual([o["label"] for o in degree["options"]],
                         ["Slightly tilted to the side", "Moderately tilted to the side", "Sharply tilted to the side"])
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
            "Slightly tilted to the side": "Upright, slightly tilted to the side",
            "Moderately tilted to the side": "Upright, moderately tilted to the side",
            "Sharply tilted to the side": "Upright, sharply tilted to the side",
        }
        for option in degree["options"]:
            tier_state = {**state, **option["updates"]}
            self.assertEqual(trees.format_pelvis_orientation(tier_state), expected[option["label"]])


if __name__ == "__main__":
    unittest.main()
