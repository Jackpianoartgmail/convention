import tempfile
import unittest
from pathlib import Path

import app


class SkinStrengthTests(unittest.TestCase):
    def test_one_strength_at_a_time_and_the_two_plates_stay_independent(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.png').write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)
            for strength in ('Shiny', 'Slightly shiny', 'Moderately shiny', 'Very shiny'):
                label = f'{strength} skin'
                workspace.set_subject_label('beauty', 'skin_details', label, ['a.png'])
                state = workspace.data['a.png']['state']
                self.assertEqual(state['beauty_tags']['skin_details'], [label])
                self.assertIn(label.lower(), app.trees.compile_all_fields(state)['formatted_text'].lower())
            for label in ('Tan lines', 'Subtle tan lines', 'Moderate tan lines', 'Prominent tan lines'):
                workspace.set_subject_label('beauty', 'skin_details', label, ['a.png'])
                state = workspace.data['a.png']['state']
                self.assertEqual(sorted(state['beauty_tags']['skin_details']), sorted([label, 'Very shiny skin']))
                self.assertIn(label.lower(), app.trees.compile_all_fields(state)['formatted_text'].lower())


if __name__ == '__main__':
    unittest.main()
