import tempfile
import unittest
from pathlib import Path

import app
import appearance


class PokiesTests(unittest.TestCase):
    def test_one_sentence_replaced_by_the_next_and_never_names_nipples(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.png').write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)
            for label in ('Transparent bra', 'Faint pokies (top)', 'Visible pokies (dress)'):
                workspace.set_subject_label('beauty', 'clothing', label, ['a.png'])
            state = workspace.data['a.png']['state']
            self.assertEqual(state['beauty_tags']['clothing'], ['Transparent bra', 'Visible pokies (dress)'])
            self.assertIn('CLOTHING: Transparent bra, her dress has visible pokies, '
                          'the fabric raised into two small points',
                          app.trees.compile_all_fields(state)['formatted_text'])
        self.assertEqual(len(appearance.CLOTHING_CAPTIONS), 15)
        self.assertNotIn('nipple', ' '.join(appearance.CLOTHING_CAPTIONS).lower()
                         + ' '.join(appearance.CLOTHING_CAPTIONS.values()).lower())


if __name__ == '__main__':
    unittest.main()
