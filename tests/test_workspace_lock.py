import threading
import unittest
from unittest import mock

import app


class ImageChoicesLockTests(unittest.TestCase):
    def test_image_choices_does_not_deadlock_on_workspace_lock(self):
        workspace = app.Workspace()
        workspace.folder = app.Path('.').resolve()
        workspace.images = ['a.png']
        workspace.data = {'a.png': app._default_image_record()}
        done = threading.Event()

        def run():
            workspace.get_image_choices('a.png')
            done.set()

        with mock.patch.object(app.identity, 'REGISTRY') as registry:
            registry.names.return_value = {}
            registry.recurring_ids.return_value = set()
            threading.Thread(target=run, daemon=True).start()
            self.assertTrue(done.wait(5), 'get_image_choices deadlocked')


if __name__ == '__main__':
    unittest.main()
