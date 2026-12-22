import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app
import identity


class IdentityGroupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name).resolve()
        registry = identity.IdentityRegistry(folder / 'identities.sqlite3')
        patcher = mock.patch.object(identity, 'REGISTRY', registry)
        patcher.start()
        self.addCleanup(patcher.stop)
        ann, bea, cat = [1, 0, 0], [0, 1, 0], [0, 0, 1]
        # Two shots of all three together; only Cat also has a photo of her own.
        photos = {'a.png': [ann, bea, cat], 'b.png': [ann, bea, cat], 'c.png': [cat]}
        self.workspace = app.Workspace()
        self.workspace.folder = folder
        self.workspace.images = list(photos)
        self.workspace.data = {n: app._default_image_record() for n in photos}
        for name, faces in photos.items():
            ids = registry.replace_image_faces(folder, name, name, faces)
            self.workspace.data[name]['identity_ids'] = ids
        self.ann, self.bea, self.cat = self.workspace.data['a.png']['identity_ids']

    def gallery(self):
        return {entry['id']: entry for entry in self.workspace.identity_gallery()}

    def test_grouping_one_card_clears_the_duplicates(self):
        self.workspace.add_identity_group('a.png', self.ann)
        entries = self.gallery()
        self.assertTrue(entries[self.ann]['grouped_only'])
        self.assertTrue(entries[self.bea]['grouped_only'])
        self.assertEqual(entries[self.cat]['image'], 'c.png')
        self.assertNotIn('grouped_only', entries[self.cat])
        (group,) = self.workspace.identity_groups()
        self.assertEqual(group['images'], ['a.png', 'b.png'])
        self.assertEqual(group['people'], 3)

    def test_same_people_join_one_group_and_ungroup_restores(self):
        self.workspace.add_identity_group('a.png', self.ann)
        self.workspace.add_identity_group('b.png', self.bea)
        (group,) = self.workspace.identity_groups()
        self.workspace.remove_identity_group(group['id'])
        self.assertEqual(self.workspace.identity_groups(), [])
        self.assertFalse(any(e.get('grouped_only') for e in self.gallery().values()))


if __name__ == '__main__':
    unittest.main()
