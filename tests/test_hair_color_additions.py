import unittest

import appearance


class HairColorAdditionTests(unittest.TestCase):
    def test_honey_blonde_and_ginger_are_hair_color_options(self):
        options = appearance.BY_ID["hair_color"]["options"]
        self.assertIn("Honey blonde", options)
        self.assertIn("Ginger", options)

    def test_both_colors_compile_in_appearance_caption(self):
        fields = dict(appearance.caption_fields({
            "beauty_tags": {"hair_color": ["Honey blonde", "Ginger"]}
        }))
        self.assertIn("Honey blonde", fields["BEAUTY / APPEARANCE"])
        self.assertIn("Ginger", fields["BEAUTY / APPEARANCE"])


if __name__ == "__main__":
    unittest.main()
