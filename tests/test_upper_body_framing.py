import json
import tempfile
import unittest
from pathlib import Path

import app
import trees


class UpperBodyFramingTests(unittest.TestCase):
    def test_one_click_goes_straight_to_the_angle(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.png').write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)
            workspace.apply_option('camera', 'primary_framing', 'upper_body', ['a.png'])
            record = workspace.data['a.png']
            self.assertEqual(record['camera_node_id'], 'camera_azimuth_bracket')
            self.assertEqual(trees.compile_all_fields(record['state'])['COMPOSITION'],
                             'Upper body framing with the model centered.')

    def test_images_tagged_with_the_removed_leg_pages_are_moved_on(self):
        for pending, expected in (('upper_body_leg_crop', 'camera_azimuth_bracket'),
                                  ('framing_occlusion', 'secondary_crop')):
            with tempfile.TemporaryDirectory() as temp:
                (Path(temp) / 'a.png').write_bytes(b'x')
                saved = {'a.png': {'camera_node_id': pending, 'state': {
                    'primary_framing': 'Upper body and two knee-cropped legs framing',
                    'upper_body_leg_count': 'two'}}}
                (Path(temp) / '.pose_workspace.json').write_text(json.dumps(saved))
                workspace = app.Workspace()
                workspace.load_folder(temp)
                record = workspace.data['a.png']
                self.assertEqual(record['camera_node_id'], expected)
                self.assertEqual(record['state']['primary_framing'], 'Upper body framing')


if __name__ == '__main__':
    unittest.main()
