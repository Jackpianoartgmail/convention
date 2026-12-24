import tempfile
import unittest
from pathlib import Path

import app


class OverhangSeparationTests(unittest.TestCase):
    def test_visible_legs_get_leg_spread_instead_of_inner_thigh_wording(self):
        for air, option, pose_end, legs in (
                (False, 'sit_overhang_inner_parted', 'ass-sit pose, with the inner thighs open', None),
                (True, 'sit_overhang_spread_apart', 'ass-sit pose', 'The legs are spread apart.'),
                (True, 'sit_overhang_spread_together', 'ass-sit pose', 'The legs are held together.')):
            with self.subTest(air=air), tempfile.TemporaryDirectory() as temp:
                (Path(temp) / 'a.png').write_bytes(b'x')
                workspace = app.Workspace()
                workspace.load_folder(temp)
                for node, choice in [('entry_profile', 'sitting'), ('sitting_archetype', 'sit_ledge_menu'),
                                     ('sitting_ledge_menu', 'sit_ledge_sit_overhang'),
                                     ('sitting_overhang_archetype', 'sit_overhang_full')]:
                    workspace.apply_option('pose', node, choice, ['a.png'])
                self.assertEqual(workspace.data['a.png']['pose_node_id'], 'sitting_overhang_view')
                node = workspace.get_node_options('pose', 'sitting_overhang_view', 'a.png', ['a.png'])
                self.assertEqual([o['id'] for o in node['options']],
                                 ['sit_overhang_legs_visible', 'sit_overhang_inner_only'])
                workspace.apply_option('pose', 'sitting_overhang_view',
                                       'sit_overhang_legs_visible' if air else 'sit_overhang_inner_only', ['a.png'])
                self.assertEqual(workspace.data['a.png']['pose_node_id'], 'sitting_overhang_separation')
                workspace.apply_option('pose', 'sitting_overhang_separation', option, ['a.png'])
                record = workspace.data['a.png']
                self.assertTrue(record['pose_node_id'].startswith('support_surface'))
                fields = app.trees.compile_all_fields(record['state'])
                self.assertTrue(fields['POSE DESCRIPTION'].rstrip('.').endswith(pose_end), fields['POSE DESCRIPTION'])
                self.assertEqual(fields.get('LEG CONFIGURATION'), legs)

    def test_saved_parted_wording_becomes_open(self):
        state = {'sitting_overhang_inner': 'fully parted', 'macro_inner_thigh_state': 'parted',
                 'supine_base_text': 'Lying on back, with the inner thighs parted'}
        app.trees.migrate_inner_thigh_wording(state)
        self.assertEqual(state, {'sitting_overhang_inner': 'wide open', 'macro_inner_thigh_state': 'open',
                                 'supine_base_text': 'Lying on back, with the inner thighs open'})

    def test_partial_overhang_skips_the_separation_page(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.png').write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)
            for node, choice in [('entry_profile', 'sitting'), ('sitting_archetype', 'sit_ledge_menu'),
                                 ('sitting_ledge_menu', 'sit_ledge_sit_overhang'),
                                 ('sitting_overhang_archetype', 'sit_overhang_partial')]:
                workspace.apply_option('pose', node, choice, ['a.png'])
            self.assertTrue(workspace.data['a.png']['pose_node_id'].startswith('support_surface'))

    def test_reload_keeps_the_ass_sit_surface_and_recovers_wiped_ones(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.png').write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)
            for node, choice in [('entry_profile', 'sitting'), ('sitting_archetype', 'sit_ledge_menu'),
                                 ('sitting_ledge_menu', 'sit_ledge_sit'),
                                 ('support_surface__sitting_ledge_menu', 'chair')]:
                workspace.apply_option('pose', node, choice, ['a.png'])

            def reload():
                fresh = app.Workspace()
                fresh.load_folder(temp)
                return fresh

            def pose(found):
                return app.trees.compile_all_fields(found.data['a.png']['state'])['POSE DESCRIPTION']

            workspace = reload()
            self.assertIn('on a chair', pose(workspace))
            # What earlier loads left behind.
            state = workspace.data['a.png']['state']
            for key in ('_surface_context_sitting_ledge_menu', 'support_surface_sitting_ledge_menu',
                        '_surface_group_sitting_ledge_menu', 'support_surface_detail_sitting_ledge_menu'):
                state[key] = ''
            workspace._save_unlocked()
            self.assertIn('on a chair', pose(reload()))


if __name__ == '__main__':
    unittest.main()
