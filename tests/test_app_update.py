import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app
import app_update


def git(directory, *args):
    return subprocess.run(['git', '-C', str(directory), '-c', 'user.name=t', '-c', 'user.email=t@t', *args],
                          check=True, capture_output=True, text=True).stdout.strip()


@unittest.skipUnless(shutil.which('git'), 'Git is not installed')
class UpdateOnRebootTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.remote, self.mine = root / 'remote', root / 'mine'
        self.remote.mkdir()
        git(self.remote, 'init', '-q', '-b', 'main')
        self.publish('one')
        git(root, 'clone', '-q', str(self.remote), str(self.mine))
        # Stand in for the GitHub page so tests never touch the network.
        patcher = mock.patch.object(app_update, 'REPOSITORY', str(self.remote))
        patcher.start()
        self.addCleanup(patcher.stop)

    def publish(self, text, name='app.py'):
        (self.remote / name).write_text(text)
        git(self.remote, 'add', name)
        git(self.remote, 'commit', '-q', '-m', text)

    def run_update(self, check=lambda directory: True):
        return app_update.update(self.mine, check)['status']

    def installed(self):
        return app_update.installed_version(self.mine)['subject']

    def test_installs_newer_work_from_any_branch_and_then_reports_current(self):
        git(self.remote, 'checkout', '-q', '-b', 'next')
        self.publish('two')
        self.assertEqual(self.run_update(), 'updated')
        self.assertEqual(self.installed(), 'two')
        self.assertEqual(self.run_update(), 'current')

    def test_a_version_that_cannot_start_is_rolled_back(self):
        self.publish('broken')
        self.assertEqual(self.run_update(check=lambda directory: False), 'failed')
        self.assertEqual(self.installed(), 'one')
        self.assertEqual((self.mine / 'app.py').read_text(), 'one')

    def test_unrelated_newer_work_is_not_installed(self):
        self.publish('two')
        self.run_update()
        git(self.remote, 'checkout', '-q', '-b', 'other', 'HEAD~1')
        (self.remote / 'app.py').write_text('elsewhere')
        git(self.remote, 'add', 'app.py')
        subprocess.run(['git', '-C', str(self.remote), '-c', 'user.name=t', '-c', 'user.email=t@t',
                        'commit', '-q', '-m', 'elsewhere'], check=True,
                       env={**__import__('os').environ, 'GIT_COMMITTER_DATE': '2090-01-01T00:00:00Z'})
        result = app_update.update(self.mine, lambda directory: True)
        self.assertIn('other', result['message'])
        self.assertEqual(self.installed(), 'two')

    def test_finds_updates_even_when_origin_is_somewhere_stale(self):
        stale = self.remote.parent / 'stale'
        git(self.remote.parent, 'clone', '-q', str(self.remote), str(stale))
        git(self.mine, 'remote', 'set-url', 'origin', str(stale))
        self.publish('two')
        self.assertEqual(self.run_update(), 'updated')
        self.assertEqual(self.installed(), 'two')

    def test_each_reboot_is_logged(self):
        self.publish('two')
        self.run_update()
        self.run_update()
        log = (self.mine / app_update.LOG).read_text().splitlines()
        self.assertEqual([line.split(': ')[0].split()[-1] for line in log], ['updated', 'current'])

    def test_local_edits_are_never_overwritten(self):
        (self.mine / 'app.py').write_text('my edit')
        self.publish('two')
        self.assertEqual(self.run_update(), 'failed')
        self.assertEqual((self.mine / 'app.py').read_text(), 'my edit')


class SinglePortTests(unittest.TestCase):
    def test_a_second_copy_on_windows_is_refused(self):
        with mock.patch.object(app.RestartableHTTPServer, 'allow_reuse_address', False):
            first = app._start_server(('127.0.0.1', 0))
            self.addCleanup(first.server_close)
            with self.assertRaisesRegex(SystemExit, 'already in use'):
                app._start_server(first.server_address, attempts=2, delay=0)


if __name__ == '__main__':
    unittest.main()
