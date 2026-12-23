import tempfile
import unittest
from pathlib import Path

import app


class FramingOcclusionTests(unittest.TestCase):
    def test_thigh_and_ankle_framings_ask_cropped_or_occluded(self):
        checked = 0
        for posture in ('standing', 'kneeling', 'sitting', 'lying_on_back'):
            state = {'root_posture': posture}
            for option in app.trees.get_node('primary_framing', dict(state))['options']:
                framing = option.get('updates', {}).get('primary_framing', '')
                if not framing.startswith(('Thigh-', 'Ankle-')):
                    continue
                stem = framing.split('-')[0]
                for choice, word, following in (('framing_cut_cropped', 'cropped', 'secondary_crop'),
                                                ('framing_cut_occluded', 'occluded', 'camera_azimuth_bracket')):
                    with tempfile.TemporaryDirectory() as temp:
                        (Path(temp) / 'a.png').write_bytes(b'x')
                        workspace = app.Workspace()
                        workspace.load_folder(temp)
                        workspace.data['a.png']['state']['root_posture'] = posture
                        workspace.apply_option('camera', 'primary_framing', option['id'], ['a.png'])
                        self.assertEqual(workspace.data['a.png']['camera_node_id'], 'framing_occlusion')
                        workspace.apply_option('camera', 'framing_occlusion', choice, ['a.png'])
                        record = workspace.data['a.png']
                        self.assertEqual(record['camera_node_id'], following)
                        self.assertEqual(app.trees.compile_all_fields(record['state'])['COMPOSITION'],
                                         f'{stem}-{word} framing with the model centered.')
                        checked += 1
        self.assertGreater(checked, 4)


if __name__ == '__main__':
    unittest.main()
