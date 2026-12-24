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
                             'Sitting on a hot tub rim in an ass-sit pose')

    def test_saddles_and_a_lower_figures_crotch(self):
        for category, option, noun in (
                ('surfcat_outdoors', 'motorcycle_saddle', 'a motorcycle saddle'),
                ('surfcat_outdoors', 'motorcycle', 'a motorcycle'),
                ('surfcat_outdoors', 'motor_saddle', 'a motor saddle'),
                ('surfcat_ledges', 'wooden_fence', 'a wooden fence'),
                ('surfcat_outdoors', 'horse_saddle', 'a horse saddle'),
                ('surfcat_figure', 'lower_figure_crotch', "a lower figure's crotch")):
            state = {'root_posture': 'sitting', 'pose_archetype': 'sitting_standard',
                     'primary_framing': 'Full-body framing', 'camera_azimuth': 'Front view'}
            for node_id, pick in (('sitting_surface', category), ('support_surface_group__sitting_surface', option)):
                node = app.trees.get_node(node_id, state)
                state.update(next(o for o in node['options'] if o['id'] == pick)['updates'])
            self.assertIn('Sitting on ' + noun, app.trees.compile_all_fields(state)['POSE DESCRIPTION'])
            self.assertEqual(app.trees._sitting_seat_height_eligible(state), option != 'lower_figure_crotch')

    def test_every_surface_belongs_to_one_group(self):
        grouped = [name for _, names in app.trees._SURFACE_CATEGORIES.values() for name in names]
        self.assertEqual(sorted(grouped), sorted(set(app.trees._SUPPORT_SURFACES) - {'other'}))


if __name__ == '__main__':
    unittest.main()
