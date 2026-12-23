import tempfile
import unittest
from pathlib import Path

import app


class CameraRankingTests(unittest.TestCase):
    def test_most_used_framing_moves_to_the_top_and_can_be_reset(self):
        with tempfile.TemporaryDirectory() as temp:
            for name in ('a.png', 'b.png', 'c.png'):
                (Path(temp) / name).write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)

            def plates():
                node = workspace.get_node_options('camera', 'primary_framing', 'c.png', [])
                return [(o['id'], o.get('usage_count', 0)) for o in node['options']]

            default = [ident for ident, _ in plates()]
            workspace.apply_option('camera', 'primary_framing', 'knee_up', ['a.png'])
            workspace.apply_option('camera', 'primary_framing', 'upper_body', ['b.png', 'c.png'])
            self.assertEqual(plates()[1:3], [('upper_body', 2), ('knee_up', 1)])
            workspace.reset_archetype_order('primary_framing')
            self.assertEqual([ident for ident, _ in plates()], default)


if __name__ == '__main__':
    unittest.main()
