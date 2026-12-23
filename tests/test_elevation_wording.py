import json
import tempfile
import unittest
from pathlib import Path

import app
import trees


class ElevationWordingTests(unittest.TestCase):
    def test_level_choices_name_no_front_only_body_part(self):
        options = trees.get_node('camera_elevation_tier', {'elevation_group': 'level_upright'})['options']
        captions = [o['updates']['camera_elevation'] for o in options if o['id'] != '__silent_default__']
        self.assertEqual(captions, [f'from a level angle at approximately {band} height' for band in
                                    ('upper-body', 'midsection', 'hip', 'knee', 'ground')] + ['from a level angle'])

    def test_saved_tags_are_converted_on_load(self):
        cases = {'eye': 'upper-body', 'chest': 'upper-body', 'torso': 'midsection',
                 'waist': 'hip', 'hip': 'hip', 'knee': 'knee', 'ground': 'ground'}
        with tempfile.TemporaryDirectory() as temp:
            saved = {}
            for old in cases:
                (Path(temp) / f'{old}.png').write_bytes(b'x')
                saved[f'{old}.png'] = {'state': {'camera_azimuth': 'Rear view',
                                                 'camera_elevation': f'approximately at {old} level'}}
            (Path(temp) / '.pose_workspace.json').write_text(json.dumps(saved))
            workspace = app.Workspace()
            workspace.load_folder(temp)
            for old, new in cases.items():
                self.assertEqual(trees.compile_all_fields(workspace.data[f'{old}.png']['state'])['CAMERA DETAILS'],
                                 f'Rear view, from a level angle at approximately {new} height.')


if __name__ == '__main__':
    unittest.main()
