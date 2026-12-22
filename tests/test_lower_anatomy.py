import tempfile
import unittest
from pathlib import Path

import app
import appearance

LINE = 'LOWER ANATOMY DETAIL'


def caption(*values):
    return dict(appearance.caption_fields({'beauty_tags': {'lower_anatomy': list(values)}}))[LINE]


class LowerAnatomyTests(unittest.TestCase):
    def test_inner_and_outer_stay_separate(self):
        for chosen, text in (
                (('Innie',), 'Innie'),
                (('Innie', 'Closed outer bulbs'), 'Innie with closed outer bulbs'),
                (('Winged outie', 'Parted outer bulbs'), 'Winged outie with parted outer bulbs'),
                (('Knotted outie', 'Engorged outer bulbs', 'Darker outer bulbs'),
                 'Knotted outie with darker, engorged outer bulbs'),
                (('Two-tone', 'Draped outie', 'Parted outer bulbs'),
                 'Two-tone draped outie with parted outer bulbs'),
                (('Parted outer bulbs',), 'Parted outer bulbs'),
                (('Darker outer bulbs',), 'Darker outer bulbs'),
                (('Innie', 'Darker outer bulbs'), 'Innie with darker outer bulbs'),
                (('Two-tone',), 'Two-tone'),
                (('Two-tone', 'Closed outer bulbs'), 'Two-tone, closed outer bulbs')):
            self.assertEqual(caption(*chosen), text)

    def test_old_short_tags_are_renamed_without_being_lost(self):
        self.assertEqual(caption('Darker', 'Parted', 'Innie'), 'Innie with darker, parted outer bulbs')
        self.assertEqual(caption('Flat'), 'Flat outer bulbs')
        state = {'beauty_tags': {'lower_anatomy': ['Closed', 'Innie']}}
        appearance.migrate_lower_anatomy_labels(state)
        self.assertEqual(state['beauty_tags']['lower_anatomy'], ['Closed outer bulbs', 'Innie'])

    def test_one_inner_and_one_outer_choice(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.png').write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)
            for label in ('Innie', 'Winged outie', 'Closed outer bulbs', 'Parted outer bulbs',
                          'Engorged outer bulbs', 'Darker outer bulbs', 'Two-tone'):
                workspace.set_subject_label('beauty', 'lower_anatomy', label, ['a.png'])
            state = workspace.data['a.png']['state']
            self.assertEqual(sorted(state['beauty_tags']['lower_anatomy']),
                             ['Darker outer bulbs', 'Engorged outer bulbs', 'Two-tone', 'Winged outie'])
            self.assertIn(LINE + ': Two-tone winged outie with darker, engorged outer bulbs',
                          app.trees.compile_all_fields(state)['formatted_text'])

    def test_engorged_and_dark_tiers(self):
        self.assertEqual(caption('Very dark outer bulbs'), 'Very dark outer bulbs')
        self.assertEqual(caption('Innie', 'Very engorged outer bulbs', 'Very dark outer bulbs'),
                         'Innie with very dark, very engorged outer bulbs')
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.png').write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)
            def pick(label):
                workspace.set_subject_label('beauty', 'lower_anatomy', label, ['a.png'])
                return sorted(workspace.data['a.png']['state']['beauty_tags']['lower_anatomy'])
            for label in ('Darker', 'Slightly darker', 'Moderately darker', 'Very dark'):
                self.assertEqual(pick(label + ' outer bulbs'), [label + ' outer bulbs'])
            for label in ('Closed', 'Engorged', 'Slightly engorged', 'Parted',
                          'Moderately engorged', 'Very engorged'):
                self.assertEqual(pick(label + ' outer bulbs'),
                                 sorted([label + ' outer bulbs', 'Very dark outer bulbs']))

    def test_picking_an_outer_choice_replaces_a_retired_one(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.png').write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)
            state = workspace.data['a.png']['state']
            state['beauty_tags'] = {'lower_anatomy': ['Flat outer bulbs']}
            workspace.set_subject_label('beauty', 'lower_anatomy', 'Closed outer bulbs', ['a.png'])
            self.assertEqual(workspace.data['a.png']['state']['beauty_tags']['lower_anatomy'],
                             ['Closed outer bulbs'])

    def test_shows_on_its_own_line_even_when_appearance_text_is_locked(self):
        state = {'beauty_tags': {'lower_anatomy': ['Darker outer bulbs']},
                 'suggestion_locks': {'BEAUTY / APPEARANCE': [{'text': 'Slim', 'source': 'manual'}]}}
        text = app.trees.compile_all_fields(state)['formatted_text']
        self.assertIn(LINE + ': Darker outer bulbs', text)


if __name__ == '__main__':
    unittest.main()
