import unittest

import appearance


class FountainPonytailTests(unittest.TestCase):
    def test_fountain_ponytail_is_a_hair_style_option(self):
        self.assertIn("Fountain ponytail", appearance.BY_ID["hair_style"]["options"])

    def test_fountain_ponytail_compiles_as_appearance(self):
        fields = dict(appearance.caption_fields({"beauty_tags": {"hair_style": ["Fountain ponytail"]}}))
        self.assertIn("Fountain ponytail", fields["BEAUTY / APPEARANCE"])


if __name__ == "__main__":
    unittest.main()
