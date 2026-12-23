import tempfile
import unittest
from pathlib import Path

import app
import trees


class UpperBodyFramingTests(unittest.TestCase):
    def test_second_level_captions_without_any_cutoff_wording(self):
        cases = (('upper_body_only', 'Upper body framing', False),
                 ('upper_body_thighs', 'Upper body and thighs framing', True),
                 ('upper_body_partial_legs', 'Upper body and partial legs framing', True))
        for option, framing, knees in cases:
            with tempfile.TemporaryDirectory() as temp:
                (Path(temp) / 'a.png').write_bytes(b'x')
                workspace = app.Workspace()
                workspace.load_folder(temp)
                state = workspace.data['a.png']['state']
                # A cutoff saved earlier must not survive into the new framing.
                state.update({'secondary_workflow': 'structured', 'secondary_detail_0_region': 'head',
                              'secondary_detail_0_level': 'entire', 'secondary_detail_0_source': 'frame'})
                workspace.apply_option('camera', 'primary_framing', 'upper_body', ['a.png'])
                self.assertEqual(workspace.data['a.png']['camera_node_id'], 'upper_body_extent')
                workspace.apply_option('camera', 'upper_body_extent', option, ['a.png'])
                record = workspace.data['a.png']
                self.assertEqual(record['camera_node_id'], 'camera_azimuth_bracket')
                self.assertEqual(app.trees.compile_all_fields(record['state'])['COMPOSITION'],
                                 f'{framing} with the model centered.')
                self.assertEqual(trees.compute_visibility_flags(record['state'])['knees_visible'], knees)


if __name__ == '__main__':
    unittest.main()
