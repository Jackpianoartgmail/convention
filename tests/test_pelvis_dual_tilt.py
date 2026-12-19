import unittest

import app
import seated_leg_tiers
import trees


class PelvisDualTiltTests(unittest.TestCase):
    def test_dual_tilt_keeps_independent_tiers_without_redundant_plate(self):
        state = {"root_posture": "standing"}
        selections = ((0, "Dual tilt"), (1, "Backward"), (2, "Moderately"))
        for depth, label in selections:
            node = app._seated_leg_node("pelvis_orientation", depth, state)
            self.assertNotIn("side_context", node)
            options = app._node_choices(node)
            if depth == 1:
                self.assertEqual([o["label"] for o in options], ["Backward", "Forward"])
                self.assertNotIn("tilted to the side", " ".join(o["label"] for o in options).lower())
            option = next(o for o in options if o["label"] == label)
            tier_key = seated_leg_tiers.key("pelvis_orientation", depth)
            self.assertIn(tier_key, option["updates"])
            state.update(option["updates"])

        side_node = app._seated_leg_node("pelvis_orientation", 3, state)
        self.assertNotIn("side_context", side_node)
        self.assertEqual(side_node["prompt"].rstrip(":"), "Choose side-tilt degree")
        self.assertEqual([o["label"] for o in side_node["options"]],
                         ["Slightly to the side", "Moderately to the side", "Sharply to the side"])
        strongest = side_node["options"][2]
        state.update(strongest["updates"])
        self.assertEqual(state[seated_leg_tiers.key("pelvis_orientation", 3)],
                         seated_leg_tiers._token("pelvis_lateral_tier", "Sharply to the side"))
        # Applying the final degree directly supplies the actual leaf; no fifth selection plate.
        self.assertEqual(strongest["id"], "tilted_backward_and_side_strong")
        self.assertEqual(app.advance_tab_node("pose", side_node["id"], state),
                         app._advance_tab_base("pose", "pelvis_orientation", state))

    def test_combined_tilt_caption_uses_natural_conjunction(self):
        caption = trees.format_pelvis_orientation({
            "pelvis_sagittal": "Tilted backward",
            "pelvis_sagittal_strength": "moderate",
            "pelvis_lateral_tilt": True,
            "pelvis_tilt_strength": "strong",
            "root_posture": "sitting",
        })
        self.assertEqual(caption, "Moderately tilted backward and strongly tilted to the side")


if __name__ == "__main__":
    unittest.main()
