import unittest

import trees


class LowerBodyFramingTest(unittest.TestCase):
    """Lower-body framing reaches up to the lower chest, so the torso is in shot."""

    def test_torso_is_asked_before_pelvis(self):
        state = {"primary_framing": "Lower-body framing", "root_posture": "sitting",
                 "_full_alignment_asked": True}
        self.assertTrue(trees.compute_visibility_flags(state)["torso_visible"])
        self.assertEqual(trees._resolve_torso_or_next(state), "torso_pitch")


if __name__ == "__main__":
    unittest.main()
