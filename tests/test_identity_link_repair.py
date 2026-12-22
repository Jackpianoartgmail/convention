import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app
import identity


class IdentityLinkRepairTests(unittest.TestCase):
    """Faces are in the registry but the workspace never received the links."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name).resolve()
        registry = identity.IdentityRegistry(folder / 'identities.sqlite3')
        patcher = mock.patch.object(identity, 'REGISTRY', registry)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.workspace = app.Workspace()
        self.workspace.folder = folder
        self.workspace.images = ['a.png', 'b.png']
        self.workspace.data = {n: app._default_image_record() for n in self.workspace.images}
        for name in self.workspace.images:
            (self.identity_id,) = registry.replace_image_faces(folder, name, name, [[1.0, 0.0]])

    def assert_linked_and_saved(self):
        saved = json.loads((self.workspace.folder / '.pose_workspace.json').read_text(encoding='utf-8'))
        for name in self.workspace.images:
            self.assertEqual(self.workspace.data[name]['identity_ids'], [self.identity_id])
            self.assertIn(self.identity_id, json.dumps(saved))

    def test_burst_shoot_repairs_missing_links(self):
        result = self.workspace.mark_identity_burst_shoot('a.png', self.identity_id)
        self.assertEqual(result['name'], 'Burst Shoot 1')
        self.assert_linked_and_saved()

    def test_rename_repairs_missing_links(self):
        self.workspace.set_identity_name('b.png', self.identity_id, 'Ada')
        self.assert_linked_and_saved()
        self.assertEqual(self.workspace.data['a.png']['state']['identity_caption'], 'Ada')

    def test_opening_gallery_repairs_missing_links(self):
        self.workspace.identity_gallery()
        self.assert_linked_and_saved()

    def test_unrelated_identity_is_still_rejected(self):
        with self.assertRaises(ValueError):
            self.workspace.mark_identity_burst_shoot('a.png', 'identity-0000000000')


if __name__ == '__main__':
    unittest.main()
