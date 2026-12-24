import tempfile
import unittest
from pathlib import Path

import app


class SittingKneeUpTests(unittest.TestCase):
    def _walk(self, module, pitch=''):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.png').write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)
            for node, option in [('entry_profile', 'sitting'), ('sitting_archetype', 'sit_knee_up'),
                                 ('sitting_knee_up_module', module), ('sitting_surface', 'surf_floor')]:
                workspace.apply_option('pose', node, option, ['a.png'])
            visited = []
            for _ in range(8):
                record = workspace.data['a.png']
                node = record['pose_node_id']
                if not node.startswith(('sitting_knee', 'sitting_seat')):
                    break
                visited.append(node)
                options = workspace.get_node_options('pose', node, 'a.png', ['a.png'])['options']
                option = options[1] if node == 'sitting_knee_pop_side' else options[0]
                workspace.apply_option('pose', node, option['id'], ['a.png'])
            state = dict(record['state'], torso_base_pitch=pitch)
            return (visited, app.trees._compile_sitting_pose_head(state, ''),
                    app.trees._compile_sitting_structured_legs(state, ''))

    def test_modules_name_the_pose_without_assuming_a_lean(self):
        for option, name in (('__silent_default__', 'knee-up'), ('knee_up_pop', 'knee-pop'),
                             ('knee_up_half_butterfly', 'knee-up half-butterfly'),
                             ('knee_up_crossed', 'knee-up crossed')):
            with self.subTest(name=name):
                visited, head, legs = self._walk(option)
                self.assertEqual(head, f'Sitting in a {name} pose')
                self.assertEqual('sitting_knee_pop_detail' in visited, name == 'knee-pop')
                self.assertIn('left', legs.lower())
                _, head, _ = self._walk(option, 'Pitched backward')
                self.assertEqual(head, f'Sitting in a semi-reclined {name} pose')


if __name__ == '__main__':
    unittest.main()
