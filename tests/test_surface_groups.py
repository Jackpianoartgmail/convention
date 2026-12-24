import tempfile
import unittest
from pathlib import Path

import app


class SurfaceGroupTests(unittest.TestCase):
    def test_surfaces_are_chosen_in_two_short_pages(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.png').write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)
            record = workspace.data['a.png']
            record['state'].update(root_posture='sitting', posture_group='upright',
                                   primary_framing='Full-body framing', camera_azimuth='Front view')
            record['pose_node_id'] = 'sitting_archetype'

            def apply(option):
                node = workspace.data['a.png']['pose_node_id']
                workspace.apply_option('pose', node, option, ['a.png'])

            def plates():
                node = workspace.data['a.png']['pose_node_id']
                found = workspace.get_node_options('pose', node, 'a.png', ['a.png'])
                return [o['id'] for o in found.get('ui_buckets') or found['buckets']]

            apply('sit_ledge_menu')
            apply('sit_ledge_sit')
            self.assertEqual(plates(), ['__silent_default__', 'custom_surface', *app.trees._SURFACE_CATEGORIES])
            apply('surfcat_water')
            self.assertEqual(plates(), ['pool_edge', 'infinity_pool_edge', 'bathtub_rim', 'hot_tub_rim', 'sink'])
            apply('hot_tub_rim')
            self.assertEqual(app.trees.compile_all_fields(workspace.data['a.png']['state'])['POSE DESCRIPTION'],
                             'Sitting on a hot tub rim in a ledge-sit pose')

    def test_every_surface_belongs_to_one_group(self):
        grouped = [name for _, names in app.trees._SURFACE_CATEGORIES.values() for name in names]
        self.assertEqual(sorted(grouped), sorted(set(app.trees._SUPPORT_SURFACES) - {'other'}))


if __name__ == '__main__':
    unittest.main()
