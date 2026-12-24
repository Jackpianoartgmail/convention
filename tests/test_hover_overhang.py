import tempfile
import unittest
from pathlib import Path

import app
import extensions
import trees


def run(picks):
    with tempfile.TemporaryDirectory() as temp:
        (Path(temp) / "a.png").write_bytes(b"x")
        workspace = app.Workspace()
        workspace.load_folder(temp)
        pages = []
        for pick in ["crouching"] + picks:
            page = "entry_profile" if pick == "crouching" else workspace.data["a.png"]["pose_node_id"]
            workspace.apply_option("pose", page, pick, ["a.png"])
            pages.append(workspace.data["a.png"]["pose_node_id"])
        state = workspace.data["a.png"]["state"]
        results = [trees.compile_all_fields(state), extensions.compile_all_fields_extended(state)]
        return pages, [(r.get("POSE DESCRIPTION"), r.get("LEG CONFIGURATION")) for r in results]


class HoverOverhangTests(unittest.TestCase):
    def test_partial_goes_straight_to_the_object(self):
        pages, captions = run(["crouching_hover_overhang", "crouch_overhang_partial", "chair", "office_chair"])
        self.assertEqual(pages[1], "crouching_overhang_archetype")
        self.assertEqual(pages[2], "support_surface__crouching_archetype")
        self.assertFalse(pages[-1].startswith(("support_surface", "crouching")), pages)
        self.assertEqual(captions, [("Crouching over an office chair in a partial hover-overhang pose", None)] * 2)

    def test_full_asks_the_same_questions_as_the_overhang(self):
        for view, pick, ending, legs in (
                ("crouch_overhang_legs_visible", "crouch_overhang_spread_wide", "pose",
                 "The legs are spread wide apart."),
                ("crouch_overhang_inner_only", "crouch_overhang_inner_parted",
                 "pose, with the inner thighs open", None)):
            with self.subTest(view=view):
                pages, captions = run(["crouching_hover_overhang", "crouch_overhang_full", view, pick])
                self.assertEqual(pages[2:], ["crouching_overhang_view", "crouching_overhang_separation",
                                             "support_surface__crouching_archetype"])
                expected = f"Crouching over a raised surface in a full hover-overhang {ending}"
                self.assertEqual(captions, [(expected, legs)] * 2)

    def test_other_crouches_do_not_ask_for_an_object(self):
        pages, _ = run(["crouching_squat"])
        self.assertEqual(pages[-1], "crouching_lower_figure")


class OverhangCrotchPlateTests(unittest.TestCase):
    def test_both_overhangs_offer_crotch_instead_of_lower_figure(self):
        for origin, archetype in (("crouching_archetype", "crouching_hover_overhang"),
                                  ("sitting_ledge_menu", "sitting_ledge_overhang")):
            node = trees.get_node("support_surface__" + origin,
                                  {"pose_archetype": archetype, "_surface_context_" + origin: "raised"})
            shown = {o["id"]: o["label"] for o in node["options"] if not o.get("legacy_surface")}
            self.assertEqual(shown.get("lower_figure_crotch"), "Crotch")
            self.assertNotIn("surfcat_figure", shown)


if __name__ == "__main__":
    unittest.main()
