import tempfile
import unittest
from pathlib import Path

import app


class LedgeCrotchTests(unittest.TestCase):
    def test_tick_on_the_surface_page_reaches_the_caption(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.png').write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)
            record = workspace.data['a.png']
            record['state'].update(root_posture='sitting', posture_group='upright')
            record['pose_node_id'] = 'sitting_archetype'
            workspace.apply_option('pose', 'sitting_archetype', 'sit_ledge_sit', ['a.png'])
            page = 'support_surface__sitting_archetype'
            node = workspace.get_node_options('pose', page, 'a.png', ['a.png'])
            self.assertEqual([m['label'] for m in node['modifiers']], ['Open crotch', 'Closed crotch'])

            def pose():
                return app.trees.compile_all_fields(workspace.data['a.png']['state'])['POSE DESCRIPTION']

            workspace.set_ledge_crotch(['a.png'], 'crotch_open', True)
            self.assertEqual(pose(), 'Sitting on a raised surface in a ledge-sit pose, with an open crotch')
            workspace.set_ledge_crotch(['a.png'], 'crotch_closed', True)
            self.assertEqual(pose(), 'Sitting on a raised surface in a ledge-sit pose, with a closed crotch')
            self.assertEqual(workspace.data['a.png']['pose_node_id'], page)
            option = next(o for o in node.get('options') if o['id'] == 'ledge')
            workspace.apply_option('pose', page, option['id'], ['a.png'])
            self.assertEqual(pose(), 'Sitting on a ledge in a ledge-sit pose, with a closed crotch')


if __name__ == '__main__':
    unittest.main()
