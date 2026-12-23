import unittest

import app


class GroupChipTests(unittest.TestCase):
    def test_chips_name_only_what_the_whole_group_shares(self):
        base = {'root_posture': 'sitting', 'posture_group': 'upright'}
        rear = dict(base, camera_azimuth='Direct rear view', elevation_group='elevated',
                    camera_elevation='from a level angle at approximately midsection height')
        side = dict(base, camera_azimuth='Side view', camera_elevation='from an elevated angle',
                    elevation_group='elevated')
        # A stale elevation group must not override the captioned angle.
        self.assertEqual(app._extract_context_features('torso_pitch', rear)['elevation'], 'Level')
        labels = app._compute_node_filter_groups('torso_pitch', 'pose', [('a', side), ('b', rear)])
        for name, (_, label) in labels.items():
            if len({gid for gid, _ in labels.values()}) == 1:
                self.assertNotIn('Near/Far', label)
                self.assertNotIn('Elevated', label)
        self.assertNotIn('Near/Far', labels['b'][1])
        self.assertNotIn('Elevated', labels['b'][1])


if __name__ == '__main__':
    unittest.main()
