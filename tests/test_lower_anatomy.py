import tempfile
import unittest
from pathlib import Path

import app
import appearance


def caption(*values):
    return dict(appearance.caption_fields({'beauty_tags': {'lower_anatomy': list(values)}}))['LOWER ANATOMY DETAIL']


class LowerAnatomyTests(unittest.TestCase):
    def test_phrase_order_and_skipped_fields(self):
        self.assertEqual(caption('Innie'), 'Innie')
        self.assertEqual(caption('Winged outie', 'Parted'), 'Parted, winged outie')
        self.assertEqual(caption('Knotted outie', 'Engorged outer bulbs', 'Darker outer bulbs'),
                         'Darker, engorged outer bulbs, knotted outie')
        self.assertEqual(caption('Draped outie', 'Two-tone'), 'Two-tone, draped outie')
        self.assertEqual(caption('Darker outer bulbs'), 'Darker outer bulbs')

    def test_closed_and_parted_read_straight_into_innie(self):
        self.assertEqual(caption('Closed', 'Innie'), 'Closed innie')
        self.assertEqual(caption('Parted', 'Innie'), 'Parted innie')
        self.assertEqual(caption('Two-tone', 'Closed', 'Innie'), 'Two-tone, closed innie')
        self.assertEqual(caption('Closed', 'Winged outie'), 'Closed, winged outie')

    def test_only_parted_and_engorged_combine(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.png').write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)
            def pick(label):
                workspace.set_subject_label('beauty', 'lower_anatomy', label, ['a.png'])
                return sorted(workspace.data['a.png']['state']['beauty_tags']['lower_anatomy'])
            pick('Parted')
            self.assertEqual(pick('Engorged outer bulbs'), ['Engorged outer bulbs', 'Parted'])
            self.assertEqual(pick('Closed'), ['Closed'])
            self.assertEqual(pick('Parted'), ['Parted'])
            self.assertEqual(pick('Flat'), ['Flat'])

    def test_old_darker_tag_is_renamed_without_being_lost(self):
        self.assertEqual(caption('Darker'), 'Darker outer bulbs')
        state = {'beauty_tags': {'lower_anatomy': ['Darker', 'Innie']}}
        appearance.migrate_darker_label(state)
        self.assertEqual(state['beauty_tags']['lower_anatomy'], ['Darker outer bulbs', 'Innie'])

    def test_one_choice_per_field(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.png').write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)
            for label in ('Innie', 'Winged outie', 'Flat', 'Parted', 'Darker outer bulbs', 'Two-tone'):
                workspace.set_subject_label('beauty', 'lower_anatomy', label, ['a.png'])
            state = workspace.data['a.png']['state']
            self.assertEqual(sorted(state['beauty_tags']['lower_anatomy']),
                             ['Parted', 'Two-tone', 'Winged outie'])
            self.assertIn('LOWER ANATOMY DETAIL: Two-tone, parted, winged outie',
                          app.trees.compile_all_fields(state)['formatted_text'])

    def test_shows_on_its_own_line_even_when_appearance_text_is_locked(self):
        state = {'beauty_tags': {'lower_anatomy': ['Darker outer bulbs']},
                 'suggestion_locks': {'BEAUTY / APPEARANCE': [{'text': 'Slim', 'source': 'manual'}]}}
        text = app.trees.compile_all_fields(state)['formatted_text']
        self.assertIn('LOWER ANATOMY DETAIL: Darker outer bulbs', text)


if __name__ == '__main__':
    unittest.main()
