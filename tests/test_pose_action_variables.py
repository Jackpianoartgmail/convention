import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app


class PoseActionVariableTests(unittest.TestCase):
    def test_y_body_parts_are_saved_offered_and_resolved_after_x(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            settings = app.GroupModuleSettings(folder / "modules.json")
            action = settings.save_singleton_action(
                "Touch X on Y", "touching X on Y", clothing_items=["Y jacket"],
                body_parts=["left arm"],
            )
            candidate = next(item for item in app._singleton_action_candidates(settings._read_unlocked())
                             if item["id"] == action["id"])
            self.assertEqual(candidate["body_parts"], ["left arm"])

            record = app._default_image_record()
            record["camera_node_id"] = "DONE"
            record["pose_node_id"] = "pose_action"
            record["state"] = {"root_posture": "standing", "pose_actions": []}
            record["choices"] = {"pose": {}}
            record["reviews"] = []
            workspace = app.Workspace()
            workspace.folder = folder
            workspace.images = ["sample.jpg"]
            workspace.data = {"sample.jpg": record}

            with patch.object(app, "GROUP_MODULE_SETTINGS", settings):
                questions = workspace.set_pose_action_tags(
                    ["sample.jpg"], action["id"], singleton_mode="one",
                    inspect_variants=True, inspect_clothing=True,
                )
                self.assertTrue(questions["needs_clothing"])
                self.assertEqual(questions["clothing_items"], ["Y jacket"])
                self.assertTrue(questions["needs_body_part"])
                self.assertEqual(questions["body_parts"], ["left arm"])

                workspace.set_pose_action_tags(
                    ["sample.jpg"], action["id"], singleton_mode="one",
                    clothing_item="Y jacket", body_part="left arm",
                )
            self.assertEqual(
                workspace.data["sample.jpg"]["state"]["pose_actions"][0]["caption"],
                "touching Y jacket on left arm",
            )

    def test_magnitude_z_is_saved_offered_and_substituted_after_y(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            settings = app.GroupModuleSettings(folder / "modules.json")
            action = settings.save_singleton_action(
                "Z touch on Y", "Z touching on Y", body_parts=["shoulder"],
                magnitude_options=["lightly", "heavily"],
            )
            record = app._default_image_record()
            record["camera_node_id"] = "DONE"
            record["pose_node_id"] = "pose_action"
            record["state"] = {"root_posture": "standing", "pose_actions": []}
            record["choices"] = {"pose": {}}
            record["reviews"] = []
            workspace = app.Workspace()
            workspace.folder = folder
            workspace.images = ["sample.jpg"]
            workspace.data = {"sample.jpg": record}
            with patch.object(app, "GROUP_MODULE_SETTINGS", settings):
                questions = workspace.set_pose_action_tags(
                    ["sample.jpg"], action["id"], singleton_mode="one",
                    inspect_variants=True, inspect_body_parts=True, inspect_magnitudes=True,
                )
                self.assertTrue(questions["needs_magnitude"])
                self.assertEqual(questions["magnitude_options"], ["lightly", "heavily"])
                workspace.set_pose_action_tags(
                    ["sample.jpg"], action["id"], singleton_mode="one",
                    body_part="shoulder", magnitude="heavily",
                )
            self.assertEqual(workspace.data["sample.jpg"]["state"]["pose_actions"][0]["caption"], "heavily touching on shoulder")

    def test_application_query_order_is_x_then_y_then_z(self):
        script = app.INDEX_HTML
        self.assertLess(script.index("Choose the clothing item for X"),
                        script.index("Choose the body part for Y"))
        self.assertLess(script.index("Choose the body part for Y"),
                        script.index("Choose the magnitude for Z"))

    def test_search_insert_uses_y_choice_prompt_instead_of_omitting_y_value(self):
        script = app.INDEX_HTML
        start = script.index("async function setSubjectLabel(")
        end = script.index("async function sendBackSelected", start)
        self.assertIn("custom_y_choices", script[start:end])
        self.assertLess(script.index("Choose the body part for Y", start), script.index("/api/subject_label", start))

    def test_y_requires_a_body_parts_list(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = app.GroupModuleSettings(Path(directory) / "modules.json")
            with self.assertRaisesRegex(ValueError, "body part for Y"):
                settings.save_singleton_action("Touch Y", "touching Y")


if __name__ == "__main__":
    unittest.main()
