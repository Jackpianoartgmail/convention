import tempfile
import unittest
from pathlib import Path

import app
import trees


class UpperBodyFramingTests(unittest.TestCase):
    def test_leg_pages_caption_count_and_crop(self):
        cases = ((None, None, 'Upper body framing', False, False),
                 ('one', 'thigh', 'Upper body and one thigh-cropped leg framing', False, False),
                 ('two', 'knee', 'Upper body and two knee-cropped legs framing', True, False),
                 ('one', 'shin', 'Upper body and one shin-cropped leg framing', True, False),
                 ('two', 'ankle', 'Upper body and two ankle-cropped legs framing', True, False),
                 ('one', 'uncropped', 'Upper body and one uncropped leg framing', True, True))
        for count, crop, framing, knees, feet in cases:
            with tempfile.TemporaryDirectory() as temp:
                (Path(temp) / 'a.png').write_bytes(b'x')
                workspace = app.Workspace()
                workspace.load_folder(temp)
                state = workspace.data['a.png']['state']
                # A cutoff saved earlier must not survive into the new framing.
                state.update({'secondary_workflow': 'structured', 'secondary_detail_0_region': 'head',
                              'secondary_detail_0_level': 'entire', 'secondary_detail_0_source': 'frame'})
                workspace.apply_option('camera', 'primary_framing', 'upper_body', ['a.png'])
                path = [('upper_body_extent', 'upper_body_only')] if count is None else [
                    ('upper_body_extent', 'upper_body_legs'),
                    ('upper_body_leg_count', 'upper_body_legs_' + count),
                    ('upper_body_leg_crop', 'upper_body_leg_crop_' + crop)]
                for node, option in path:
                    self.assertEqual(workspace.data['a.png']['camera_node_id'], node)
                    workspace.apply_option('camera', node, option, ['a.png'])
                record = workspace.data['a.png']
                self.assertEqual(record['camera_node_id'], 'camera_azimuth_bracket')
                self.assertEqual(app.trees.compile_all_fields(record['state'])['COMPOSITION'],
                                 f'{framing} with the model centered.')
                flags = trees.compute_visibility_flags(record['state'])
                self.assertEqual((flags['knees_visible'], flags['feet_visible']), (knees, feet))


if __name__ == '__main__':
    unittest.main()
