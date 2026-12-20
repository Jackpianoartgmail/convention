import unittest

import trees


class SupportSurfaceTypeTests(unittest.TestCase):
    def test_bench_subtypes_include_piano_and_backless_benches(self):
        state = {
            trees._surface_context_key("sitting_surface"): "raised",
            trees._surface_group_key("sitting_surface"): "bench",
        }
        node = trees._build_support_surface_detail_node("sitting_surface", state)
        options = {option["id"]: option for option in node["options"]}
        self.assertEqual(options["piano_bench"]["label"], "Piano bench")
        self.assertEqual(options["backless_bench"]["label"], "Backless bench")
        self.assertEqual(trees._SUPPORT_SURFACE_DETAIL_WORDS["piano_bench"], "piano bench")
        self.assertEqual(trees._SUPPORT_SURFACE_DETAIL_WORDS["backless_bench"], "backless bench")


if __name__ == "__main__":
    unittest.main()
