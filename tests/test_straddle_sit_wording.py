import unittest

import app


class StraddleSitWordingTests(unittest.TestCase):
    def test_mildest_single_leg_angle_reads_slightly_outward(self):
        node = app.trees._build_sitting_leg_details_node(
            {'root_posture': 'sitting', 'pose_archetype': 'sitting_straddle_sit'})
        labels = {o['id']: o['label'] for o in node['options']}
        self.assertIn('angled slightly outward', labels['stradsit_single_left_out'])
        self.assertIn('angled wide outward', labels['stradsit_single_left_wide'])

    def test_saved_clauses_are_reworded(self):
        state = {'sitting_leg_clause': 'The left leg is angled outward in a straddle-sit, tightly folded along the ground.'}
        app.trees.migrate_straddle_sit_wording(state)
        self.assertIn('angled slightly outward', state['sitting_leg_clause'])


if __name__ == '__main__':
    unittest.main()
