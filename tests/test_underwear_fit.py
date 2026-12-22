import tempfile
import unittest
from pathlib import Path

import app
import appearance


def lines(clothing, anatomy=()):
    fields = dict(appearance.caption_fields(
        {'beauty_tags': {'clothing': list(clothing), 'lower_anatomy': list(anatomy)}}))
    return fields['CLOTHING'], fields['LOWER ANATOMY DETAIL']


class UnderwearFitTests(unittest.TestCase):
    def test_wedged_absorbs_outer_bulbs_and_drops_inner_and_two_tone(self):
        wedged = ['Wedged (panties)']
        self.assertEqual(lines(wedged, ['Innie', 'Two-tone', 'Engorged outer bulbs', 'Darker outer bulbs']),
                         ('Panties wedged between darker, engorged outer bulbs', None))
        self.assertEqual(lines(wedged, ['Parted outer bulbs'])[0], 'Panties wedged between parted outer bulbs')
        self.assertEqual(lines(wedged, ['Darker outer bulbs'])[0], 'Panties wedged between darker outer bulbs')
        self.assertEqual(lines(wedged, ['Winged outie', 'Two-tone']),
                         ('Panties wedged, bare on either side', None))

    def test_cameltoe_hides_anatomy_and_rear_fits_do_not(self):
        self.assertEqual(lines(['Cameltoe (leggings)'], ['Innie']), ('Leggings with a cameltoe', None))
        self.assertEqual(lines(['Deep cameltoe (jeans)'])[0], 'Jeans with a deep cameltoe')
        self.assertEqual(lines(['Wedgie (thong)'], ['Innie']), ('Thong with a wedgie', 'Innie'))
        self.assertEqual(lines(['Buried (G-string)'])[0], 'G-string buried between bare cheeks')

    def test_one_front_and_one_rear(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.png').write_bytes(b'x')
            workspace = app.Workspace()
            workspace.load_folder(temp)
            for label in ('Wedged (thong)', 'Wedgie (thong)', 'Cameltoe (pants)', 'Buried (thong)'):
                workspace.set_subject_label('beauty', 'clothing', label, ['a.png'])
            state = workspace.data['a.png']['state']
            self.assertEqual(sorted(state['beauty_tags']['clothing']), ['Buried (thong)', 'Cameltoe (pants)'])
            self.assertIn('CLOTHING: Pants with a cameltoe, thong buried between bare cheeks',
                          app.trees.compile_all_fields(state)['formatted_text'])


if __name__ == '__main__':
    unittest.main()
