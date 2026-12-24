import tempfile
import unittest
from pathlib import Path

import app


class SittingKneePopTests(unittest.TestCase):
    def _walk(self, plate, brace):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.png').write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)
            record = workspace.data['a.png']
            for node, option in [('entry_profile', 'sitting'), ('sitting_archetype', plate),
                                 ('sitting_rear_brace', brace)]:
                workspace.apply_option('pose', node, option, ['a.png'])
                record = workspace.data['a.png']
            return record

    def test_knee_pop_has_its_own_plate(self):
        for brace, lean in (('knee_pop_upright', False), ('__silent_default__', False), ('rear_hands_braced_ground', True)):
            with self.subTest(brace=brace):
                record = self._walk('sit_knee_pop', brace)
                self.assertEqual(record['pose_node_id'], 'sitting_surface')
                clause = app.trees._compile_sitting_pose_head(record['state'], '')
                self.assertIn('in a knee-pop pose', clause)
                self.assertEqual('leaning backward' in clause, lean)

    def test_rear_braced_no_longer_asks_about_knee_pop(self):
        record = self._walk('sit_rear_braced', 'rear_hands_braced_ground')
        self.assertEqual(record['pose_node_id'], 'sitting_surface')


if __name__ == '__main__':
    unittest.main()
