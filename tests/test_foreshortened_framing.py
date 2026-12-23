import tempfile
import unittest
from pathlib import Path

import app
import trees


class ForeshortenedFramingTests(unittest.TestCase):
    def test_second_level_names_the_crop(self):
        cases = (('full_body', 'full-body', True, 'secondary_crop'),
                 ('ankle', 'ankle-cropped', False, 'secondary_crop'),
                 ('knee', 'knee-cropped', False, 'secondary_crop'),
                 ('thigh', 'thigh-cropped', False, 'secondary_crop'),
                 ('hip', 'hip-cropped', False, 'secondary_crop'),
                 ('upper_body', 'upper body', False, 'camera_azimuth_bracket'))
        for ident, name, feet, following in cases:
            with tempfile.TemporaryDirectory() as temp:
                (Path(temp) / 'a.png').write_bytes(b'x')
                workspace = app.Workspace()
                workspace.load_folder(temp)
                first = workspace.get_node_options('camera', 'primary_framing', 'a.png', [])
                option = next(o['id'] for o in first['options']
                              if o.get('updates', {}).get('primary_framing') == 'Foreshortened framing')
                workspace.apply_option('camera', 'primary_framing', option, ['a.png'])
                self.assertEqual(workspace.data['a.png']['camera_node_id'], 'foreshortened_extent')
                workspace.apply_option('camera', 'foreshortened_extent', 'foreshortened_' + ident, ['a.png'])
                record = workspace.data['a.png']
                if ident in ('ankle', 'thigh'):
                    self.assertEqual(record['camera_node_id'], 'framing_occlusion')
                    workspace.apply_option('camera', 'framing_occlusion', 'framing_cut_cropped', ['a.png'])
                    record = workspace.data['a.png']
                self.assertEqual(record['camera_node_id'], following)
                self.assertEqual(app.trees.compile_all_fields(record['state'])['COMPOSITION'],
                                 f'Foreshortened {name} framing with the model centered.')
                self.assertEqual(trees.compute_visibility_flags(record['state'])['feet_visible'], feet)


if __name__ == '__main__':
    unittest.main()
