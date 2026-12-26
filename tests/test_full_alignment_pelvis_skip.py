import tempfile
import unittest
from pathlib import Path

import app
import extensions
import trees

BASE = {"root_posture": "standing", "primary_framing": "Full-body framing"}


def alignment_state(option_id):
    node = trees._build_full_alignment_node({})
    updates = next(o["updates"] for o in node["options"] if o["id"] == option_id)
    return {**BASE, **updates}


class FullAlignmentPelvisSkipTests(unittest.TestCase):
    def test_yes_answers_skip_the_pelvis_pages(self):
        for option_id in ("full_alignment_yes", "full_alignment_slouched", "full_alignment_arched"):
            with self.subTest(option=option_id):
                state = alignment_state(option_id)
                self.assertEqual(extensions.resolve_next_node_id_extended("full_alignment", state),
                                 "torso_pitch")
                self.assertEqual(extensions._resolve_pelvis_or_next_ext(state), "secondary_figure")
                self.assertEqual(trees._resolve_pelvis_or_next(state), "secondary_figure")

    def test_no_answer_still_asks_the_pelvis_pages(self):
        state = alignment_state("full_alignment_no")
        self.assertEqual(extensions._resolve_pelvis_or_next_ext(state), "pelvis_orientation")
        self.assertEqual(trees._resolve_pelvis_or_next(state), "pelvis_orientation")

    def test_yes_answers_compile_the_silent_aligned_pelvis(self):
        for option_id in ("full_alignment_yes", "full_alignment_slouched", "full_alignment_arched"):
            with self.subTest(option=option_id):
                fields = extensions.compile_all_fields_extended(alignment_state(option_id))
                self.assertEqual(fields.get("PELVIS ORIENTATION"), "Upright")
                self.assertTrue(fields.get("TORSO ORIENTATION"))

    def test_end_to_end_yes_walk_never_lands_on_the_pelvis_page(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / "a.png").write_bytes(b"x")
            workspace = app.Workspace()
            workspace.load_folder(temp)
            record = workspace.data["a.png"]
            record["state"].update(camera_azimuth="Front view")
            workspace.apply_option("pose", "entry_profile", "standing", ["a.png"])
            seen = []
            for _ in range(40):
                record = workspace.data["a.png"]
                nid = record["pose_node_id"]
                if nid in ("secondary_figure", "camera_tilt_direction", "composition_placement", "DONE"):
                    break
                node = extensions.get_node_extended(nid, record["state"])
                ids = [o["id"] for o in node.get("options", [])]
                if nid == "full_alignment":
                    seen.append(nid)
                    workspace.apply_option("pose", nid, "full_alignment_yes", ["a.png"])
                    continue
                pick = "__silent_default__" if "__silent_default__" in ids else ids[0]
                seen.append(nid)
                workspace.apply_option("pose", nid, pick, ["a.png"])
            self.assertIn("full_alignment", seen)
            self.assertNotIn("pelvis_orientation", seen)
            fields = extensions.compile_all_fields_extended(workspace.data["a.png"]["state"])
            self.assertEqual(fields.get("PELVIS ORIENTATION"), "Upright")

    def test_end_to_end_no_walk_still_visits_the_pelvis_page(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / "a.png").write_bytes(b"x")
            workspace = app.Workspace()
            workspace.load_folder(temp)
            record = workspace.data["a.png"]
            record["state"].update(camera_azimuth="Front view")
            workspace.apply_option("pose", "entry_profile", "standing", ["a.png"])
            seen = []
            for _ in range(40):
                record = workspace.data["a.png"]
                nid = record["pose_node_id"]
                if nid in ("secondary_figure", "camera_tilt_direction", "composition_placement", "DONE"):
                    break
                node = extensions.get_node_extended(nid, record["state"])
                ids = [o["id"] for o in node.get("options", [])]
                if nid == "full_alignment":
                    seen.append(nid)
                    workspace.apply_option("pose", nid, "full_alignment_no", ["a.png"])
                    continue
                pick = "__silent_default__" if "__silent_default__" in ids else ids[0]
                seen.append(nid)
                workspace.apply_option("pose", nid, pick, ["a.png"])
            self.assertIn("pelvis_orientation", seen)


if __name__ == "__main__":
    unittest.main()
