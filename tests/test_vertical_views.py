import tempfile
import unittest
from pathlib import Path

import app


class VerticalViewTests(unittest.TestCase):
    def apply(self, posture, group, bracket, choice, detail=None):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.png').write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)
            record = workspace.data['a.png']
            record['state'].update(root_posture=posture, posture_group=group)
            record['camera_node_id'] = 'camera_azimuth_bracket'
            workspace.apply_option('camera', 'camera_azimuth_bracket', bracket, ['a.png'])
            self.assertEqual(workspace.data['a.png']['camera_node_id'], 'camera_vertical_facing')
            workspace.apply_option('camera', 'camera_vertical_facing', choice, ['a.png'])
            record = workspace.data['a.png']
            if detail:
                self.assertEqual(record['camera_node_id'], 'camera_azimuth_detail')
                workspace.apply_option('camera', 'camera_azimuth_detail', detail, ['a.png'])
                record = workspace.data['a.png']
            self.assertEqual(record['camera_node_id'], 'camera_perspective')
            return app.trees.compile_all_fields(record['state'])['CAMERA DETAILS']

    def test_top_down_and_bottom_up_ask_which_side(self):
        for posture, group, bracket in (('standing', 'upright', 'zenith_override'),
                                        ('lying_on_back', 'reclining', 'zenith_reclining'),
                                        ('lying_on_side', 'reclining', 'side_lying_top_down')):
            self.assertEqual(self.apply(posture, group, bracket, 'vertical_3q_front'),
                             'Top-down three-quarter front view, from above.')
            self.assertEqual(self.apply(posture, group, bracket, 'vertical_straight'),
                             'Top-down view, from directly above.')
        for choice, detail, expected in (
                ('front', 'direct_front', 'direct front view'), ('front', 'front', 'front view'),
                ('side', 'side_front_bias', 'side view, with a front bias'), ('side', 'side_flush', 'side view'),
                ('side', 'side_rear_bias', 'side view, with a rear bias'),
                ('rear', 'direct_rear', 'direct rear view'), ('rear', 'rear', 'rear view')):
            self.assertEqual(self.apply('standing', 'upright', 'zenith_override', 'vertical_' + choice, detail),
                             f'Top-down {expected}, from above.')
            self.assertEqual(self.apply('lying_on_back', 'reclining', 'zenith_reclining', 'vertical_' + choice, detail),
                             f'Top-down {expected}, from above.')
            self.assertEqual(self.apply('standing', 'upright', 'nadir_override', 'vertical_' + choice, detail),
                             f'Bottom-up {expected}, from an undershot angle.')
        self.assertEqual(self.apply('standing', 'upright', 'nadir_override', 'vertical_straight'),
                         'Bottom-up view, from an undershot angle.')


if __name__ == '__main__':
    unittest.main()
