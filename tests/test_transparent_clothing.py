import tempfile
import unittest
from pathlib import Path

import app


class TransparentClothingTests(unittest.TestCase):
    def test_tops_and_bottoms_combine_and_toggle_off(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.png').write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)
            for label in ('Transparent blouse', 'Transparent bra', 'Transparent thong'):
                workspace.set_subject_label('beauty', 'clothing', label, ['a.png'])
            state = workspace.data['a.png']['state']
            self.assertIn('CLOTHING: Transparent blouse, transparent bra, transparent thong',
                          app.trees.compile_all_fields(state)['formatted_text'])
            workspace.set_subject_label('beauty', 'clothing', 'Transparent bra', ['a.png'], remove=True)
            self.assertEqual(workspace.data['a.png']['state']['beauty_tags']['clothing'],
                             ['Transparent blouse', 'Transparent thong'])


if __name__ == '__main__':
    unittest.main()
