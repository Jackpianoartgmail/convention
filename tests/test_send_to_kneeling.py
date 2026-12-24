import tempfile
import unittest
from pathlib import Path

import app


class SendToKneelingTests(unittest.TestCase):
    def test_red_exit_plates_refile_sitting_images(self):
        for target in ('crouching', 'kneeling'):
            with self.subTest(target=target):
                self._check(target)

    def _check(self, target):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.png').write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)
            workspace.apply_option('pose', 'entry_profile', 'sitting', ['a.png'])
            self.assertEqual(workspace.data['a.png']['pose_node_id'], 'sitting_archetype')
            found = workspace.get_node_options('pose', 'sitting_archetype', 'a.png', ['a.png'])
            self.assertEqual([b['id'] for b in found['ui_buckets'][-2:]],
                             ['move_to_crouching', 'move_to_kneeling'])

            workspace.apply_option('pose', 'sitting_archetype', f'move_to_{target}', ['a.png'])
            record = workspace.data['a.png']
            self.assertEqual(record['pose_node_id'], f'{target}_archetype')
            self.assertEqual(record['state']['root_posture'], target)
            path = [(e['node_id'], e['option_id']) for e in app._choice_path(record, 'pose')]
            self.assertEqual(path, [('entry_profile', target)])
            workspace.undo()
            self.assertEqual(workspace.data['a.png']['pose_node_id'], 'sitting_archetype')


if __name__ == '__main__':
    unittest.main()
