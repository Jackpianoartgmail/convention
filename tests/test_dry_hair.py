import unittest

import appearance


class DryHairTests(unittest.TestCase):
    def test_dry_hair_is_a_hair_texture_option(self):
        self.assertIn("Dry hair", appearance.BY_ID["hair_texture"]["options"])

    def test_dry_hair_compiles_in_appearance_caption(self):
        fields = dict(appearance.caption_fields({"beauty_tags": {"hair_texture": ["Dry hair"]}}))
        self.assertIn("Dry hair", fields["BEAUTY / APPEARANCE"])


if __name__ == "__main__":
    unittest.main()
