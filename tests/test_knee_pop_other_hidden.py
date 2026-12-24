import unittest

import trees


class KneePopOtherLegHiddenTests(unittest.TestCase):
    def clauses(self, framing):
        state = {"root_posture": "sitting", "sitting_rear_braced_module": "knee-pop",
                 "sitting_knee_pop_side": "left", "primary_framing": framing}
        return {cid: clause for cid, _, clause in trees._sitting_knee_pop_templates(state)}

    def test_only_the_raised_leg_is_described(self):
        clause = self.clauses("Full-body framing")["kneepop_other_hidden"]
        self.assertIn("left leg is moderately bent", clause)
        self.assertNotIn("right", clause)

    def test_knees_out_of_frame_describes_only_the_raised_thigh(self):
        self.assertEqual(self.clauses("Hip-up framing")["kneepop_crop_other_hidden"],
                         "The left thigh is angled upward.")


if __name__ == "__main__":
    unittest.main()
