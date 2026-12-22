import copy
import tempfile
import unittest
from pathlib import Path

import app


class CopyTagsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        for name in ('a.png', 'b.png', 'c.png'):
            (root / name).write_bytes(b'x')
        self.workspace = app.Workspace()
        self.workspace.load_folder(str(root))
        self.folder = str(self.workspace.folder)

    def state(self, name):
        return self.workspace.data[name]['state']

    def copy(self, source, images):
        return self.workspace.copy_image_tags(self.folder, source, images)

    def test_copies_every_kind_of_tag_in_one_undo_step(self):
        race = app.appearance.RACES[0]
        action = {'id': 'x', 'label': 'Wave', 'caption': 'waving'}
        self.state('a.png').update(subject_race=race, pose_actions=[action],
                                   camera_shot_modifier=next(iter(app.trees.CAMERA_SHOT_MODIFIERS)))
        group = next(g for g in app.appearance.BY_ID if not g.startswith(('nipple', 'pubic', 'makeup')))
        label = app.appearance.BY_ID[group]['options'][0]
        self.state('a.png')['beauty_tags'] = {group: [label]}
        before = copy.deepcopy(self.workspace.data)

        result = self.copy('a.png', ['b.png', 'c.png', 'a.png'])

        self.assertEqual(result['changed'], 2)
        for key in ('subject_race', 'pose_actions', 'camera_shot_modifier', 'beauty_tags'):
            self.assertEqual(self.state('c.png')[key], self.state('a.png')[key])
        self.workspace.undo()
        self.assertEqual(self.workspace.data, before)

    def test_kinds_the_source_lacks_are_kept_and_an_untagged_source_is_refused(self):
        race = app.appearance.RACES[0]
        self.state('a.png')['pose_actions'] = [{'id': 'x', 'label': 'Wave', 'caption': 'waving'}]
        self.state('b.png')['subject_race'] = race
        self.copy('a.png', ['b.png'])
        self.assertEqual(self.state('b.png')['subject_race'], race)
        with self.assertRaises(ValueError):
            self.copy('c.png', ['a.png'])
        self.assertTrue(self.state('a.png')['pose_actions'])


if __name__ == '__main__':
    unittest.main()
