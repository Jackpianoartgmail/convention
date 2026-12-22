import unittest

import appearance
import caption_schema
import trees


class ClothingLineTests(unittest.TestCase):
    def test_clothing_has_its_own_line_after_beauty(self):
        state = {'beauty_tags': {'beauty': [appearance.BY_ID['beauty']['options'][0]],
                                 'clothing': ['Bust-hugging top']}}
        result = trees.compile_all_fields(state)
        self.assertEqual(result['CLOTHING'].rstrip('.'), 'Bust-hugging top')
        self.assertNotIn('Bust-hugging', result['BEAUTY / APPEARANCE'])
        lines = result['formatted_text'].splitlines()
        self.assertEqual(lines.index('CLOTHING: Bust-hugging top.'),
                         next(i for i, line in enumerate(lines) if line.startswith('BEAUTY / APPEARANCE:')) + 1)

    def test_untagged_images_have_no_clothing_line(self):
        self.assertNotIn('CLOTHING:', trees.compile_all_fields({})['formatted_text'])

    def test_existing_clothing_headers_are_recognised(self):
        self.assertIn('CLOTHING', caption_schema.fields_for_state({}))


if __name__ == '__main__':
    unittest.main()
