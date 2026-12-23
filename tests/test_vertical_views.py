import tempfile
import unittest
from pathlib import Path

import app


class VerticalViewTests(unittest.TestCase):
    def apply(self, posture, group, bracket, choice):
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
        self.assertEqual(self.apply('standing', 'upright', 'nadir_override', 'vertical_front'),
                         'Bottom-up front view, from an undershot angle.')
        self.assertEqual(self.apply('standing', 'upright', 'nadir_override', 'vertical_straight'),
                         'Bottom-up view, from an undershot angle.')


if __name__ == '__main__':
    unittest.main()
