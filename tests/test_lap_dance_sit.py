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
                    workspace.apply_option('pose', 'sitting_archetype', 'sit_ledge_menu', ['a.png'])
                    self.assertEqual(workspace.data['a.png']['pose_node_id'], 'sitting_ledge_menu')
                    node = workspace.get_node_options('pose', 'sitting_ledge_menu', 'a.png', ['a.png'])
                    found = next(o for o in node['buckets'] if o['id'] == option)
                    self.assertEqual(found['display_label'], plate)
                    workspace.apply_option('pose', 'sitting_ledge_menu', option, ['a.png'])
                    record = workspace.data['a.png']
                    self.assertNotIn(record['pose_node_id'], ('sitting_surface', 'sitting_archetype', 'sitting_ledge_menu'))
                    compiled = app.trees.compile_all_fields(record['state'])
                    self.assertEqual(compiled['POSE DESCRIPTION'], caption)
                    self.assertFalse(compiled.get('ACTION'))

    def test_hidden_leg_page_keeps_glute_shelf_under_ledge_sit(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.png').write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)
            record = workspace.data['a.png']
            record['state'].update(root_posture='sitting', posture_group='upright',
                                   primary_framing='Upper body framing', camera_azimuth='Direct rear view')
            record['pose_node_id'] = 'sitting_archetype'
            found = workspace.get_node_options('pose', 'sitting_archetype', 'a.png', ['a.png'])
            ids = {o['id'] for o in found.get('ui_buckets') or found['buckets']} - {'__silent_default__'}
            self.assertEqual(ids, {'sit_ledge_menu', 'sit_straddling', 'sit_cropped_standard', 'move_to_crouching', 'move_to_kneeling'})

    def test_overhang_ledge_sit(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.png').write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)
            record = workspace.data['a.png']
            record['state'].update(root_posture='sitting', posture_group='upright',
                                   primary_framing='Full-body framing', camera_azimuth='Direct rear view')
            record['pose_node_id'] = 'sitting_archetype'
            workspace.apply_option('pose', 'sitting_archetype', 'sit_ledge_menu', ['a.png'])
            workspace.apply_option('pose', 'sitting_ledge_menu', 'sit_ledge_sit_overhang', ['a.png'])
            self.assertEqual(workspace.data['a.png']['pose_node_id'], 'sitting_overhang_archetype')
            found = workspace.get_node_options('pose', 'sitting_overhang_archetype', 'a.png', ['a.png'])
            self.assertEqual({o['id']: o['display_label'] for o in found.get('ui_buckets') or found['buckets']},
                             {'sit_overhang_partial': 'Partial overhang', 'sit_overhang_full': 'Full overhang'})
            workspace.apply_option('pose', 'sitting_overhang_archetype', 'sit_overhang_full', ['a.png'])
            workspace.apply_option('pose', 'sitting_overhang_view', 'sit_overhang_inner_only', ['a.png'])
            workspace.apply_option('pose', 'sitting_overhang_separation', '__silent_default__', ['a.png'])
            self.assertEqual(workspace.data['a.png']['pose_node_id'], 'support_surface__sitting_ledge_menu')
            workspace.apply_option('pose', 'support_surface__sitting_ledge_menu', 'chair', ['a.png'])
            record = workspace.data['a.png']
            self.assertTrue(app.trees._is_leg_config_omitted(record['state']))
            self.assertNotIn(record['pose_node_id'], ('sitting_surface', 'sitting_seat_height'))
            compiled = app.trees.compile_all_fields(record['state'])
            self.assertEqual(compiled['POSE DESCRIPTION'], 'Sitting on a chair in a full-overhang ass-sit pose')
            self.assertFalse(compiled.get('LEG CONFIGURATION'))

    def test_ledge_hover_glute_shelf(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.png').write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)
            record = workspace.data['a.png']
            record['state'].update(root_posture='sitting', posture_group='upright',
                                   primary_framing='Full-body framing', camera_azimuth='Direct rear view')
            record['pose_node_id'] = 'sitting_archetype'
            workspace.apply_option('pose', 'sitting_archetype', 'sit_ledge_menu', ['a.png'])
            workspace.apply_option('pose', 'sitting_ledge_menu', 'sit_ledge_sit_hover', ['a.png'])
            self.assertEqual(workspace.data['a.png']['pose_node_id'], 'support_surface__sitting_ledge_menu')
            workspace.apply_option('pose', 'support_surface__sitting_ledge_menu', 'chair', ['a.png'])
            record = workspace.data['a.png']
            self.assertTrue(app.trees._is_leg_config_omitted(record['state']))
            self.assertNotIn(record['pose_node_id'], ('sitting_surface', 'sitting_seat_height'))
            compiled = app.trees.compile_all_fields(record['state'])
            self.assertEqual(compiled['POSE DESCRIPTION'], 'Sitting on a chair in a glute-shelf ass-hover pose')
            self.assertFalse(compiled.get('LEG CONFIGURATION'))

    def test_ledge_sit_with_glute_shelf_keeps_the_ledge_support_page(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.png').write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)
            record = workspace.data['a.png']
            record['state'].update(root_posture='sitting', posture_group='upright',
                                   primary_framing='Upper body framing', camera_azimuth='Direct rear view')
            record['pose_node_id'] = 'sitting_archetype'
            workspace.apply_option('pose', 'sitting_archetype', 'sit_ledge_menu', ['a.png'])
            workspace.apply_option('pose', 'sitting_ledge_menu', 'sit_ledge_sit_glute_shelf', ['a.png'])
            record = workspace.data['a.png']
            self.assertEqual(record['pose_node_id'], 'support_surface__sitting_ledge_menu')
            self.assertEqual(app.trees.compile_all_fields(record['state'])['POSE DESCRIPTION'],
                             'Sitting on a raised surface in a glute-shelf ass-sit pose')
            workspace.apply_option('pose', 'support_surface__sitting_ledge_menu', 'chair', ['a.png'])
            record = workspace.data['a.png']
            self.assertNotIn(record['pose_node_id'], ('sitting_surface', 'sitting_seat_height'))
            self.assertEqual(app.trees.compile_all_fields(record['state'])['POSE DESCRIPTION'],
                             'Sitting on a chair in a glute-shelf ass-sit pose')

    def test_ledge_sit_is_a_level_of_its_own(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.png').write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)
            record = workspace.data['a.png']
            record['state'].update(root_posture='sitting', posture_group='upright',
                                   primary_framing='Full-body framing', camera_azimuth='Front view')
            record['pose_node_id'] = 'sitting_archetype'

            def plates(node):
                found = workspace.get_node_options('pose', node, 'a.png', ['a.png'])
                return {o['id']: o.get('display_label') for o in found.get('ui_buckets') or found['buckets']}

            first = plates('sitting_archetype')
            self.assertEqual(first['sit_ledge_menu'], 'Ass sit')
            self.assertFalse([i for i in first if 'lap_dance' in i or i.startswith('sit_ledge_sit')])
            workspace.apply_option('pose', 'sitting_archetype', 'sit_ledge_menu', ['a.png'])
            self.assertEqual(workspace.data['a.png']['pose_node_id'], 'sitting_ledge_menu')
            second = plates('sitting_ledge_menu')
            second.pop('__silent_default__', None)
            self.assertEqual(second, {'sit_ledge_sit': 'Ass sit',
                                      'sit_ledge_sit_knee_pop': 'Knee-pop ass-sit',
                                      'sit_ledge_sit_glute_shelf': 'Ass sit + glute shelf',
                                      'sit_ledge_sit_hover': 'Ass hover + glute shelf',
                                      'sit_ledge_sit_overhang': 'Ass sit overhang',
                                      'sit_lap_dance': 'Lap-dance pose',
                                      'sit_lap_dance_glute_shelf': 'Lap-dance pose + glute shelf'})
            workspace.apply_option('pose', 'sitting_ledge_menu', 'sit_ledge_sit', ['a.png'])
            path = [(e['node_id'], e['option_id']) for e in app._choice_path(workspace.data['a.png'], 'pose')]
            self.assertIn(('sitting_archetype', 'sit_ledge_menu'), path)
            self.assertIn(('sitting_ledge_menu', 'sit_ledge_sit'), path)

    def test_older_ledge_sit_tags_move_down_a_level(self):
        state = dict(root_posture='sitting', pose_archetype='sitting_ledge_sit',
                     sitting_base_text='Sitting in an ass-sit pose', sitting_surface_clause=' on a raised surface',
                     support_surface_context_sitting_archetype='raised')
        for make_key, value in ((app.trees._surface_context_key, 'raised'), (app.trees._surface_object_key, 'chair')):
            state.pop(make_key('sitting_archetype'), None)
            state[make_key('sitting_archetype')] = value
        before = app.trees.compile_all_fields(state)['POSE DESCRIPTION']
        record = {'state': state, 'pose_node_id': 'DONE', 'choices': {'pose': {
            'sitting_archetype': {'node_id': 'sitting_archetype', 'option_id': 'sit_ledge_sit'}}}}
        app._migrate_ledge_sit_choices(record)
        choices = record['choices']['pose']
        self.assertEqual(choices['sitting_archetype']['option_id'], 'sit_ledge_menu')
        self.assertEqual(choices['sitting_ledge_menu']['option_id'], 'sit_ledge_sit')
        self.assertEqual(app.trees.compile_all_fields(record['state'])['POSE DESCRIPTION'], before)
        self.assertIn('chair', before)


if __name__ == '__main__':
    unittest.main()
