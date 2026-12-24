import tempfile
import unittest
from pathlib import Path

import app
import extensions
import trees


class KneePopAssSitTests(unittest.TestCase):
    def test_surface_side_bend_and_extended_leg(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / "a.png").write_bytes(b"x")
            workspace = app.Workspace()
            workspace.load_folder(temp)
            pages = []
            for pick in ("sitting", "sit_ledge_menu", "sit_ledge_sit_knee_pop", "chair", "office_chair",
                         "knee_pop_side_left", "kneepop_bend_sharp", "kneepop_planted_ext_dangling"):
                page = workspace.data["a.png"]["pose_node_id"] if pages else "entry_profile"
                workspace.apply_option("pose", page, pick, ["a.png"])
                pages.append(workspace.data["a.png"]["pose_node_id"])
            self.assertEqual(pages[2:], [
                "support_surface__sitting_ledge_menu", "support_surface_detail__sitting_ledge_menu",
                "sitting_knee_pop_side", "sitting_knee_pop_bend", "sitting_knee_pop_detail", "sitting_knee_rotation"])
            state = workspace.data["a.png"]["state"]
            for fields in (trees.compile_all_fields(state), extensions.compile_all_fields_extended(state)):
                self.assertEqual(fields["POSE DESCRIPTION"],
                                 "Sitting on an office chair in a knee-pop ass-sit pose")
                self.assertIn("left leg is sharply bent", fields["LEG CONFIGURATION"])
                self.assertIn("downward off the edge", fields["LEG CONFIGURATION"])


if __name__ == "__main__":
    unittest.main()
