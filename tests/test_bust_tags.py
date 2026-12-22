import unittest

import appearance
import caption_schema


def beauty(**tags):
    return dict(appearance.caption_fields({'beauty_tags': tags}))['BEAUTY / APPEARANCE']


class BustTagTests(unittest.TestCase):
    def test_medium_bust_sits_with_the_sizes(self):
        self.assertEqual(beauty(bust=['Medium bust']), 'Medium bust')

    def test_nice_bust_combines_with_a_size(self):
        self.assertEqual(beauty(bust_quality=['Nice bust']), 'Nice bust')
        self.assertEqual(beauty(bust=['Medium bust'], bust_quality=['Nice bust']), 'Nice medium bust')

    def test_combined_phrase_still_conflicts_with_another_size(self):
        self.assertTrue(caption_schema.suggestions_conflict('BEAUTY / APPEARANCE', 'Nice medium bust', 'Large bust'))


if __name__ == '__main__':
    unittest.main()
