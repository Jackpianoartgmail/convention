import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app
import identity


class IdentityRaceTagTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.folder = root / 'set'
        self.folder.mkdir()
        registry = identity.IdentityRegistry(root / 'identities.sqlite3')
        for target, value in ((identity, 'REGISTRY'), (app.NAME_GENERATION_QUEUE, 'submit')):
            patcher = mock.patch.object(target, value, registry if value == 'REGISTRY' else lambda i: True)
            patcher.start()
            self.addCleanup(patcher.stop)
        for name in ('a.png', 'b.png'):
            (self.folder / name).write_bytes(b'x')
            (self.who,) = registry.replace_image_faces(self.folder, name, name, [[1.0, 0.0]])
        self.registry = registry
        self.workspace = self.load()
        for record in self.workspace.data.values():
            record['identity_ids'] = [self.who]
        self.first, self.second = app.appearance.RACES[:2]

    def load(self):
        workspace = app.Workspace()
        workspace.load_folder(str(self.folder))
        return workspace

    def race(self, name, workspace=None):
        return (workspace or self.workspace).data[name]['state'].get('subject_race')

    def assign(self, race):
        self.workspace.assign_identity_race('a.png', self.who, race)

    def test_race_plate_tags_every_image_and_survives_reopening(self):
        self.assign(self.first)
        self.assertEqual([self.race('a.png'), self.race('b.png')], [self.first] * 2)
        self.assertEqual(self.race('b.png', self.load()), self.first)
        self.assign(self.second)
        self.assertEqual(self.race('b.png'), self.second)

    def test_earlier_drops_are_applied_when_the_folder_opens(self):
        self.workspace._save_unlocked()
        self.registry.assign_race_category(self.who, self.first)
        self.assertEqual(self.race('a.png', self.load()), self.first)

    def test_hand_chosen_and_removed_tags_are_respected(self):
        self.workspace.set_subject_label('race', 'race', self.second, ['b.png'])
        self.assign(self.first)
        self.assertEqual(self.race('b.png'), self.second)
        self.workspace.set_subject_label('race', 'race', self.first, ['a.png'], remove=True)
        self.workspace._refresh_identity_captions_unlocked()
        self.assertIsNone(self.race('a.png'))
        self.assign(self.first)
        self.assertEqual(self.race('a.png'), self.first)

    def test_burst_shoot_takes_the_automatic_tag_back(self):
        self.assign(self.first)
        self.workspace.mark_identity_burst_shoot('a.png', self.who)
        self.assertIsNone(self.race('a.png'))


if __name__ == '__main__':
    unittest.main()
