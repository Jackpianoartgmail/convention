import unittest

import app
import seated_leg_tiers
import trees


class PelvisDualTiltTests(unittest.TestCase):
    def test_side_branch_keeps_direction_and_both_degrees_independent(self):
        state = {"root_posture": "sitting"}
        selections = ((0, "Side"), (1, "Tilted backward"),
                      (2, "Sharply"), (3, "Moderately to the side"))
        for depth, label in selections:
            node = app._seated_leg_node("pelvis_orientation", depth, state)
            self.assertNotIn("side_context", node)
            options = app._node_choices(node)
            option = next(o for o in options if o["label"] == label)
            tier_key = seated_leg_tiers.key("pelvis_orientation", depth)
            self.assertIn(tier_key, option["updates"])
            state.update(option["updates"])
            next_node = app.advance_tab_node("pose", node["id"], state)
            if depth < 3:
                self.assertEqual(next_node, seated_leg_tiers.node_id("pelvis_orientation", depth + 1))
            else:
                self.assertEqual(next_node, app._advance_tab_base("pose", "pelvis_orientation", state))

        self.assertEqual(state["pelvis_sagittal"], "Tilted backward")
        self.assertEqual(state["pelvis_sagittal_strength"], "sharp")
        self.assertTrue(state["pelvis_lateral_tilt"])
        self.assertEqual(state["pelvis_tilt_strength"], "normal")
        self.assertEqual(trees.format_pelvis_orientation(state),
                         "Sharply tilted backward and moderately tilted to the side")

    def test_combined_tilt_caption_uses_natural_conjunction(self):
        caption = trees.format_pelvis_orientation({
            "pelvis_sagittal": "Tilted backward",
            "pelvis_sagittal_strength": "moderate",
            "pelvis_lateral_tilt": True,
            "pelvis_tilt_strength": "strong",
            "root_posture": "sitting",
        })
        self.assertEqual(caption, "Moderately tilted backward and sharply tilted to the side")


if __name__ == "__main__":
    unittest.main()
