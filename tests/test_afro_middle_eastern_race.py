import unittest

import appearance


class AfroMiddleEasternRaceTests(unittest.TestCase):
    def test_afro_middle_eastern_is_a_race_option(self):
        self.assertIn("Afro-Middle Eastern", appearance.RACES)

    def test_race_label_compiles(self):
        fields = dict(appearance.caption_fields({"subject_race": "Afro-Middle Eastern"}))
        self.assertIn("Afro-Middle Eastern", fields["RACE / PHENOTYPE"])


if __name__ == "__main__":
    unittest.main()
