import tempfile
import unittest
from pathlib import Path

import app


class CroppedWordingTests(unittest.TestCase):
    def test_tick_box_stays_on_and_rewords_up_framings(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / 'images'
            folder.mkdir()
            for name in ('a.png', 'b.png', 'c.png'):
                (folder / name).write_bytes(b'x')
            saved = Path(temp) / 'wording.json'
            workspace = app.Workspace()
            workspace.framing_wording = app.FramingWordingSettings(saved)
            workspace.load_folder(str(folder))
            workspace.framing_wording.set(True)

            def pick(image, label):
                node = workspace.get_node_options('camera', 'primary_framing', image, [image])
                option = next(o for o in node['options'] if o.get('updates', {}).get('primary_framing') == label)
                workspace.apply_option('camera', 'primary_framing', option['id'], [image])
                record = workspace.data[image]
                return option, record, app.trees.compile_all_fields(record['state'])['COMPOSITION']

            for image, stem in (('a.png', 'Ankle'), ('b.png', 'Knee')):
                option, record, caption = pick(image, stem + '-up framing')
                self.assertEqual(caption, stem + '-cropped framing with the model centered.')
                self.assertNotIn('-up', ' '.join(str(v) for k, v in option.items() if k not in ('id', 'updates')))
                self.assertEqual(record['state']['primary_framing'], stem + '-up framing')
            self.assertTrue(app.FramingWordingSettings(saved).enabled)
            workspace.framing_wording.set(False)
            self.assertEqual(pick('c.png', 'Ankle-up framing')[2], 'Ankle-up framing with the model centered.')
            # Earlier images keep the wording they were picked with.
            self.assertIn('Ankle-cropped', app.trees.compile_all_fields(workspace.data['a.png']['state'])['COMPOSITION'])


if __name__ == '__main__':
    unittest.main()
