import tempfile
import unittest
from pathlib import Path

import app


class KneelSitTests(unittest.TestCase):
    def workspace(self, temp):
        (Path(temp) / 'a.png').write_bytes(b'x')
        workspace = app.Workspace()
        workspace.load_folder(temp)
        record = workspace.data['a.png']
        record['state'].update(root_posture='kneeling', posture_group='upright', camera_azimuth='Front view')
        record['pose_node_id'] = 'kneeling_archetype'
        return workspace

    def plates(self, workspace, node):
        options = workspace.get_node_options('pose', node, 'a.png', ['a.png'])['buckets']
        return {o['id']: o['display_label'] for o in options}

    def test_kneel_sit_asks_which_type_next(self):
        for option, plate, caption in (('kn_w_sit', 'W-sit', 'Kneeling in a W-sit pose'),
                                       ('kn_heel_sit', 'Heel-sit', 'Kneeling in a heel-sit pose'),
                                       ('kn_sole_sit', 'Sole-sit', 'Kneeling in a sole-sit pose')):
            with tempfile.TemporaryDirectory() as temp:
                workspace = self.workspace(temp)
                first = self.plates(workspace, 'kneeling_archetype')
                self.assertEqual(first['kn_kneel_sit'], 'Kneel-sit')
                self.assertNotIn(option, first)
                workspace.apply_option('pose', 'kneeling_archetype', 'kn_kneel_sit', ['a.png'])
                self.assertEqual(workspace.data['a.png']['pose_node_id'], 'kneeling_sit_type')
                second = self.plates(workspace, 'kneeling_sit_type')
                self.assertEqual(list(second.values()), ['W-sit', 'Heel-sit', 'Sole-sit'])
                workspace.apply_option('pose', 'kneeling_sit_type', option, ['a.png'])
                record = workspace.data['a.png']
                self.assertEqual(record['pose_node_id'], 'kneeling_leg_details')
                self.assertEqual(app.trees.compile_all_fields(record['state'])['POSE DESCRIPTION'], caption)
                self.assertEqual([e['option_id'] for e in app._choice_path(record, 'pose')
                                  if e['node_id'].startswith('kneeling_')], ['kn_kneel_sit', option])

    def test_kneeling_and_glute_arch_ask_which_type_next(self):
        cases = (
            ('kn_kneeling', 'Kneeling', 'kneeling_upright_type',
             {'kn_high_kneel': ('High kneel', 'Kneeling in a high kneel pose'),
              'kn_low_kneel': ('Low kneel', 'Kneeling in a low kneel pose'),
              'kn_straddle_kneel': ('Straddle kneel', 'Kneeling in a straddle kneel pose'),
              'kn_bare_base': ('Just kneeling', 'Kneeling')}),
            ('kn_glute_arch_group', 'Glute-arch', 'kneeling_glute_arch_type',
             {'kn_glute_arch': ('Glute-arch', 'Kneeling in a glute-arch pose'),
              'kn_frog_glute_arch': ('Frog glute-arch', 'Kneeling in a frog glute-arch pose'),
              'kn_low_glute_arch': ('Low glute-arch', 'Kneeling in a low glute-arch pose')}),
        )
        for plate, name, page, types in cases:
            for option, (label, caption) in types.items():
                with tempfile.TemporaryDirectory() as temp:
                    workspace = self.workspace(temp)
                    first = self.plates(workspace, 'kneeling_archetype')
                    self.assertEqual(first[plate], name)
                    self.assertFalse(set(types) & set(first))
                    workspace.apply_option('pose', 'kneeling_archetype', plate, ['a.png'])
                    self.assertEqual(workspace.data['a.png']['pose_node_id'], page)
                    self.assertEqual(self.plates(workspace, page), {k: v[0] for k, v in types.items()})
                    workspace.apply_option('pose', page, option, ['a.png'])
                    record = workspace.data['a.png']
                    self.assertEqual(record['pose_node_id'], 'kneeling_leg_details')
                    self.assertEqual(app.trees.compile_all_fields(record['state'])['POSE DESCRIPTION'], caption)
                    self.assertEqual([e['option_id'] for e in app._choice_path(record, 'pose')
                                      if e['node_id'].startswith('kneeling_')], [plate, option])

    def test_previously_tagged_choice_moves_down_a_level(self):
        record = {'state': {}, 'choices': {'pose': {'kneeling_archetype': {'option_id': 'kn_w_sit'}}}}
        app._migrate_kneel_sit_choices(record)
        self.assertEqual(record['choices']['pose']['kneeling_sit_type']['option_id'], 'kn_w_sit')
        self.assertNotIn('kneeling_archetype', record['choices']['pose'])


if __name__ == '__main__':
    unittest.main()
