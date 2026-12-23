import tempfile
import unittest
from pathlib import Path

import app

MENUS = {
    'kn_upright_menu': ('Upright kneeling', 'kneeling_upright_menu',
                        ['Kneeling', 'Kneel-sit', 'Heel-hover', 'On one knee']),
    'kn_dog_menu': ('Dog pose', 'kneeling_dog_menu',
                    ['Glute-arch', 'Glute-crest undershot', 'All-fours', 'Chest-down hip-lift']),
    'kn_prop_menu': ('Prop variations', 'kneeling_prop_menu',
                     ['On one knee on a raised surface', 'On one knee on a block']),
}
TYPES = {
    ('kn_upright_menu', 'kn_kneeling', 'kneeling_upright_type'): {
        'kn_high_kneel': 'Kneeling in a high kneel pose', 'kn_low_kneel': 'Kneeling in a low kneel pose',
        'kn_straddle_kneel': 'Kneeling in a straddle kneel pose', 'kn_bare_base': 'Kneeling'},
    ('kn_upright_menu', 'kn_kneel_sit', 'kneeling_sit_type'): {
        'kn_w_sit': 'Kneeling in a W-sit pose', 'kn_heel_sit': 'Kneeling in a heel-sit pose',
        'kn_sole_sit': 'Kneeling in a sole-sit pose'},
    ('kn_dog_menu', 'kn_glute_arch_group', 'kneeling_glute_arch_type'): {
        'kn_glute_arch': 'Kneeling in a glute-arch pose',
        'kn_frog_glute_arch': 'Kneeling in a frog glute-arch pose',
        'kn_low_glute_arch': 'Kneeling in a low glute-arch pose'},
}
DIRECT = {
    'kn_upright_menu': {'kn_heel_hover': 'Kneeling in a heel-hover pose', 'kn_one_knee_ground': 'Kneeling on one knee'},
    'kn_dog_menu': {'kn_all_fours': 'Kneeling in an all-fours pose',
                    'kn_chest_down_hip_lift': 'Kneeling in a chest-down hip-lift pose'},
    'kn_prop_menu': {'kn_one_knee_block': 'Kneeling on one knee on a block'},
}


class KneelingGroupTests(unittest.TestCase):
    def workspace(self, temp):
        (Path(temp) / 'a.png').write_bytes(b'x')
        workspace = app.Workspace()
        workspace.load_folder(temp)
        record = workspace.data['a.png']
        record['state'].update(root_posture='kneeling', posture_group='upright', camera_azimuth='Front view')
        record['pose_node_id'] = 'kneeling_archetype'
        return workspace

    def plates(self, workspace, node):
        found = workspace.get_node_options('pose', node, 'a.png', ['a.png'])
        options = found.get('ui_buckets') or found['buckets']
        return {o['id']: o['display_label'] for o in options if o['id'] != '__silent_default__'}

    def follow(self, steps, caption, final='kneeling_leg_details'):
        with tempfile.TemporaryDirectory() as temp:
            workspace = self.workspace(temp)
            for node, option in steps:
                self.assertEqual(workspace.data['a.png']['pose_node_id'], node)
                self.assertIn(option, self.plates(workspace, node))
                workspace.apply_option('pose', node, option, ['a.png'])
            record = workspace.data['a.png']
            self.assertEqual(record['pose_node_id'], final)
            self.assertEqual(app.trees.compile_all_fields(record['state'])['POSE DESCRIPTION'], caption)
            self.assertEqual([(e['node_id'], e['option_id']) for e in app._choice_path(record, 'pose')
                              if e['node_id'].startswith('kneeling_')], steps)

    def test_three_groups_on_the_first_page(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = self.workspace(temp)
            self.assertEqual(self.plates(workspace, 'kneeling_archetype'),
                             {oid: menu[0] for oid, menu in MENUS.items()})
            for oid, (_, page, names) in MENUS.items():
                self.assertEqual(list(self.plates(workspace, page).values()), names)

    def test_every_pose_is_reachable_and_keeps_its_wording(self):
        for (menu_plate, group_plate, type_page), types in TYPES.items():
            for option, caption in types.items():
                self.follow([('kneeling_archetype', menu_plate), (MENUS[menu_plate][1], group_plate),
                             (type_page, option)], caption)
        for menu_plate, options in DIRECT.items():
            for option, caption in options.items():
                self.follow([('kneeling_archetype', menu_plate), (MENUS[menu_plate][1], option)], caption)

    def test_raised_surface_variation_still_asks_what_the_surface_is(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = self.workspace(temp)
            workspace.apply_option('pose', 'kneeling_archetype', 'kn_prop_menu', ['a.png'])
            workspace.apply_option('pose', 'kneeling_prop_menu', 'kn_one_knee_raised_surface', ['a.png'])
            self.assertEqual(workspace.data['a.png']['pose_node_id'], 'support_surface__kneeling_prop_menu')
            workspace.apply_option('pose', 'support_surface__kneeling_prop_menu', 'chair', ['a.png'])
            self.assertEqual(workspace.data['a.png']['pose_node_id'], 'support_surface_detail__kneeling_prop_menu')
            workspace.apply_option('pose', 'support_surface_detail__kneeling_prop_menu', '__silent_default__', ['a.png'])
            record = workspace.data['a.png']
            self.assertEqual(record['pose_node_id'], 'kneeling_leg_details')
            self.assertEqual(app.trees.compile_all_fields(record['state'])['POSE DESCRIPTION'],
                             'Kneeling on one knee on a chair')

    def test_heel_sit_asks_about_crossed_ankles_when_feet_show(self):
        for azimuth, asked in (('Direct rear view', True), ('Side view', True), ('Front view', False)):
            with tempfile.TemporaryDirectory() as temp:
                workspace = self.workspace(temp)
                workspace.data['a.png']['state'].update(camera_azimuth=azimuth, primary_framing='Full-body framing')
                for node, option in (('kneeling_archetype', 'kn_upright_menu'),
                                     ('kneeling_upright_menu', 'kn_kneel_sit'), ('kneeling_sit_type', 'kn_heel_sit')):
                    workspace.apply_option('pose', node, option, ['a.png'])
                legs = workspace.get_node_options('pose', 'kneeling_leg_details', 'a.png', ['a.png'])
                together = next(o for o in legs['options'] if o['id'] == 'heelsit_held_together')
                workspace.apply_option('pose', 'kneeling_leg_details', together['id'], ['a.png'])
                record = workspace.data['a.png']
                self.assertEqual(record['pose_node_id'] == 'kneeling_feet_cross', asked, azimuth)
                if asked:
                    workspace.apply_option('pose', 'kneeling_feet_cross', 'kn_feet_crossed', ['a.png'])
                    record = workspace.data['a.png']
                    self.assertNotEqual(record['pose_node_id'], 'kneeling_shin_details')
                    self.assertEqual(app.trees.compile_all_fields(record['state'])['LEG CONFIGURATION'].rstrip('.'),
                                     'The legs are held together and crossed at the ankles')

    def test_only_feet_visible_claims_no_leg_spacing(self):
        for answer, caption in (('kn_feet_not_crossed', ''), ('kn_feet_crossed', 'The ankles are crossed'),
                                ('kn_feet_over', 'The feet are crossed')):
            with tempfile.TemporaryDirectory() as temp:
                workspace = self.workspace(temp)
                workspace.data['a.png']['state'].update(camera_azimuth='Direct rear view', primary_framing='Full-body framing')
                for node, option in (('kneeling_archetype', 'kn_upright_menu'),
                                     ('kneeling_upright_menu', 'kn_kneel_sit'), ('kneeling_sit_type', 'kn_heel_sit'),
                                     ('kneeling_leg_details', 'heelsit_feet_only'), ('kneeling_feet_cross', answer)):
                    self.assertEqual(workspace.data['a.png']['pose_node_id'], node)
                    workspace.apply_option('pose', node, option, ['a.png'])
                record = workspace.data['a.png']
                compiled = app.trees.compile_all_fields(record['state'])
                self.assertEqual(compiled.get('LEG CONFIGURATION', '').rstrip('.'), caption)
                self.assertEqual(compiled['POSE DESCRIPTION'], 'Kneeling in a heel-sit pose')
                chosen = {e['node_id']: e['option_id'] for e in app._choice_path(record, 'pose')}
                self.assertEqual((chosen['kneeling_leg_details'], chosen['kneeling_feet_cross']),
                                 ('heelsit_feet_only', answer))

    def test_knee_up_framing_skips_the_feet_question(self):
        state = {'pose_archetype': 'kneeling_heel_sit', 'camera_azimuth': 'Direct rear view',
                 'primary_framing': 'Knee-up framing'}
        self.assertFalse(app.trees._heel_sit_feet_asked(state))

    def test_heel_sit_plates_name_only_the_spacing(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = self.workspace(temp)
            workspace.data['a.png']['state'].update(camera_azimuth='Direct rear view', primary_framing='Full-body framing')
            for node, option in (('kneeling_archetype', 'kn_upright_menu'),
                                 ('kneeling_upright_menu', 'kn_kneel_sit'), ('kneeling_sit_type', 'kn_heel_sit')):
                workspace.apply_option('pose', node, option, ['a.png'])
            self.assertEqual(list(self.plates(workspace, 'kneeling_leg_details').values()),
                             ['Only feet visible', 'Held together', 'Loosely together', 'Hip width', 'Moderately apart',
                              'Wide apart', 'Fully apart', 'One leg'])
            workspace.apply_option('pose', 'kneeling_leg_details', 'heelsit_spread_apart', ['a.png'])
            state = workspace.data['a.png']['state']
            self.assertEqual(app.trees.compile_all_fields(state)['LEG CONFIGURATION'].rstrip('.'),
                             'The legs are spread moderately apart')
            old = dict(state, kneeling_leg_clause='The legs are spread apart')
            app._migrate_kneel_sit_choices({'state': old})
            self.assertEqual(old['kneeling_leg_clause'], 'The legs are spread moderately apart')

    def test_previously_tagged_choices_move_down_a_level(self):
        for old, page, new in (('kn_w_sit', 'kneeling_sit_type', 'kn_w_sit'),
                               ('kn_low_glute_arch_elbows', 'kneeling_glute_arch_type', 'kn_low_glute_arch'),
                               ('kn_heel_hover', 'kneeling_upright_menu', 'kn_heel_hover'),
                               ('kn_kneel_sit', 'kneeling_upright_menu', 'kn_kneel_sit')):
            record = {'state': {}, 'choices': {'pose': {'kneeling_archetype': {'option_id': old}}}}
            app._migrate_kneel_sit_choices(record)
            self.assertEqual(record['choices']['pose'][page]['option_id'], new)
            self.assertNotIn('kneeling_archetype', record['choices']['pose'])

    def test_previously_picked_surface_is_kept(self):
        record = {'state': {'root_posture': 'kneeling', 'pose_archetype': 'kneeling_one_knee',
                            'kneeling_base_text': 'Kneeling on one knee on a raised surface',
                            '_surface_context_kneeling_archetype': 'raised',
                            'support_surface_kneeling_archetype': 'chair'}}
        app._migrate_kneel_sit_choices(record)
        self.assertEqual(app.trees.compile_all_fields(record['state'])['POSE DESCRIPTION'],
                         'Kneeling on one knee on a chair')


if __name__ == '__main__':
    unittest.main()
