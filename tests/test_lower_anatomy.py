import tempfile
import unittest
from pathlib import Path

import app
import appearance


def caption(*values):
    return appearance.caption_fields({'beauty_tags': {'lower_anatomy': list(values)}})[1][1]


class LowerAnatomyTests(unittest.TestCase):
    def test_phrase_order_and_skipped_fields(self):
        self.assertEqual(caption('Innie'), 'Innie')
        self.assertEqual(caption('Winged outie', 'Parted'), 'Parted, winged outie')
        self.assertEqual(caption('Knotted outie', 'Engorged outer bulbs', 'Darker'),
                         'Darker, engorged outer bulbs, knotted outie')
        self.assertEqual(caption('Draped outie', 'Two-tone'), 'Two-tone, draped outie')

    def test_one_choice_per_field(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.png').write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)
            for label in ('Innie', 'Winged outie', 'Flat', 'Parted', 'Darker', 'Two-tone'):
                workspace.set_subject_label('beauty', 'lower_anatomy', label, ['a.png'])
            state = workspace.data['a.png']['state']
            self.assertEqual(sorted(state['beauty_tags']['lower_anatomy']),
                             ['Parted', 'Two-tone', 'Winged outie'])
            self.assertIn('Two-tone, parted, winged outie',
                          app.trees.compile_all_fields(state)['formatted_text'])


if __name__ == '__main__':
    unittest.main()
