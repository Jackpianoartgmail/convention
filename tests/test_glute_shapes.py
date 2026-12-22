import tempfile
import unittest
from pathlib import Path

import app


class GluteShapeTests(unittest.TestCase):
    def test_one_shape_at_a_time_across_both_plates(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.png').write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)
            for label in ('Bubble butt', 'Soft bubble butt', 'Hard bubble butt', 'Round ass',
                          'Small round ass', 'Big round ass', 'Square ass', 'Soft bubble butt'):
                workspace.set_subject_label('beauty', 'glute_shape', label, ['a.png'])
                state = workspace.data['a.png']['state']
                self.assertEqual(state['beauty_tags']['glute_shape'], [label])
                self.assertIn(label.lower(), app.trees.compile_all_fields(state)['formatted_text'].lower())


if __name__ == '__main__':
    unittest.main()
