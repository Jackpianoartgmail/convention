import tempfile
import unittest
from pathlib import Path

import app


class FaceShapeTests(unittest.TestCase):
    def test_one_shape_jaw_and_chin_with_independent_cheeks(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.png').write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)
            for label in ('Round face', 'Oval face'):
                workspace.set_subject_label('beauty', 'face_shape', label, ['a.png'])
            for label in ('Square jaw', 'Narrow jaw', 'Pointed chin', 'Square chin', 'Full cheeks'):
                workspace.set_subject_label('beauty', 'face_details', label, ['a.png'])
            state = workspace.data['a.png']['state']
            self.assertEqual(state['beauty_tags']['face_shape'], ['Oval face'])
            self.assertEqual(sorted(state['beauty_tags']['face_details']),
                             ['Full cheeks', 'Narrow jaw', 'Square chin'])
            text = app.trees.compile_all_fields(state)['formatted_text'].lower()
            for label in ('oval face', 'narrow jaw', 'square chin', 'full cheeks'):
                self.assertIn(label, text)


if __name__ == '__main__':
    unittest.main()
