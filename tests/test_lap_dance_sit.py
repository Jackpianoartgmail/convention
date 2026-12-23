import tempfile
import unittest
from pathlib import Path

import app


class LapDanceSitTests(unittest.TestCase):
    def test_alone_and_with_glute_shelf_for_any_leg_visibility(self):
        for framing in ('Full-body framing', 'Upper body framing'):
            for option, caption, plate in (
                    ('sit_lap_dance', 'Sitting in a lap-dance pose', 'Lap-dance pose'),
                    ('sit_lap_dance_glute_shelf', 'Sitting in a glute-shelf lap-dance pose',
                     'Lap-dance pose + glute shelf')):
                with tempfile.TemporaryDirectory() as temp:
                    (Path(temp) / 'a.png').write_bytes(b'x')
                    workspace = app.Workspace()
                    workspace.load_folder(temp)
                    record = workspace.data['a.png']
                    record['state'].update(root_posture='sitting', posture_group='upright',
                                           primary_framing=framing, camera_azimuth='Rear view')
                    record['pose_node_id'] = 'sitting_archetype'
                    node = workspace.get_node_options('pose', 'sitting_archetype', 'a.png', ['a.png'])
                    found = next(o for o in node['buckets'] if o['id'] == option)
                    self.assertEqual(found['display_label'], plate)
                    workspace.apply_option('pose', 'sitting_archetype', option, ['a.png'])
                    record = workspace.data['a.png']
                    self.assertNotIn(record['pose_node_id'], ('sitting_surface', 'sitting_archetype'))
                    compiled = app.trees.compile_all_fields(record['state'])
                    self.assertEqual(compiled['POSE DESCRIPTION'], caption)
                    self.assertFalse(compiled.get('ACTION'))

    def test_plain_glute_shelf_is_offered_from_every_angle_when_legs_are_hidden(self):
        for azimuth in ('Direct rear view', 'Three-quarter rear view', 'Side view', 'Front view'):
            state = dict(root_posture='sitting', posture_group='upright',
                         primary_framing='Upper body framing', camera_azimuth=azimuth)
            ids = [o['id'] for o in app.trees._build_sitting_archetype_node(state)['options']]
            self.assertIn('sit_glute_shelf', ids, azimuth)

    def test_ledge_sit_with_glute_shelf_keeps_the_ledge_support_page(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.png').write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)
            record = workspace.data['a.png']
            record['state'].update(root_posture='sitting', posture_group='upright',
                                   primary_framing='Upper body framing', camera_azimuth='Direct rear view')
            record['pose_node_id'] = 'sitting_archetype'
            workspace.apply_option('pose', 'sitting_archetype', 'sit_ledge_sit_glute_shelf', ['a.png'])
            record = workspace.data['a.png']
            self.assertEqual(record['pose_node_id'], 'support_surface__sitting_archetype')
            self.assertEqual(app.trees.compile_all_fields(record['state'])['POSE DESCRIPTION'],
                             'Sitting on a raised surface in a glute-shelf ledge-sit pose')
            workspace.apply_option('pose', 'support_surface__sitting_archetype', 'chair', ['a.png'])
            record = workspace.data['a.png']
            self.assertNotIn(record['pose_node_id'], ('sitting_surface', 'sitting_seat_height'))
            self.assertEqual(app.trees.compile_all_fields(record['state'])['POSE DESCRIPTION'],
                             'Sitting on a chair in a glute-shelf ledge-sit pose')

    def test_sitting_page_collapses_these_under_ledge_sit_with_glute_shelf_drop(self):
        for framing in ('Full-body framing', 'Upper body framing'):
            with tempfile.TemporaryDirectory() as temp:
                (Path(temp) / 'a.png').write_bytes(b'x')
                workspace = app.Workspace()
                workspace.load_folder(temp)
                record = workspace.data['a.png']
                record['state'].update(root_posture='sitting', posture_group='upright',
                                       primary_framing=framing, camera_azimuth='Front view')
                node = workspace.get_node_options('pose', 'sitting_archetype', 'a.png', ['a.png'])
                self.assertEqual(node['ledge_sit_group']['glute_shelf'], {
                    'sit_ledge_sit': 'sit_ledge_sit_glute_shelf',
                    'sit_lap_dance': 'sit_lap_dance_glute_shelf'})


if __name__ == '__main__':
    unittest.main()
