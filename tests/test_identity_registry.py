import tempfile
import unittest
from pathlib import Path

import identity
import trees


class IdentityRegistryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.registry = identity.IdentityRegistry(Path(self.temp.name) / "identities.sqlite3", threshold=0.8)

    def tearDown(self):
        self.temp.cleanup()

    def test_new_identity_is_reused_across_datasets_and_named_globally(self):
        one = self.registry.replace_image_faces("/dataset-a", "a.jpg", "hash-a", [[1.0, 0.0]])[0]
        two = self.registry.replace_image_faces("/dataset-b", "b.jpg", "hash-b", [[0.99, 0.01]])[0]
        self.assertEqual(one, two)
        self.registry.set_name(one, "Mira")
        self.assertEqual(self.registry.names([two])[two], "Mira")

    def test_recurring_count_is_per_distinct_image_in_active_dataset(self):
        vectors = [[0.0, 1.0]]
        self.registry.replace_image_faces("/dataset-a", "a.jpg", "h-a", vectors)
        identity_id = self.registry.replace_image_faces("/dataset-a", "b.jpg", "h-b", vectors)[0]
        self.assertEqual(self.registry.dataset_status("/dataset-a", ["a.jpg", "b.jpg"])["recurring"], 1)
        self.assertEqual(self.registry.dataset_status("/dataset-b", ["a.jpg", "b.jpg"])["recurring"], 0)
        self.assertEqual(self.registry.recurring_ids("/dataset-a", ["a.jpg", "b.jpg"]), {identity_id})

    def test_global_recurrence_survives_dataset_batch_boundaries(self):
        identity_id = self.registry.replace_image_faces("/dataset-a", "a.jpg", "g-a", [[0.0, 1.0]])[0]
        self.registry.replace_image_faces("/dataset-a", "b.jpg", "g-b", [[0.0, 1.0]])
        later = self.registry.replace_image_faces("/dataset-b", "c.jpg", "g-c", [[0.0, 1.0]])[0]
        self.assertEqual(later, identity_id)
        self.assertIn(identity_id, self.registry.globally_recurring_ids())
        self.assertEqual(self.registry.dataset_status("/dataset-b", ["c.jpg"])["recurring"], 0)

    def test_rescan_keeps_identity_id(self):
        first = self.registry.replace_image_faces("/dataset", "a.jpg", "same-hash", [[1.0, 0.0]])[0]
        second = self.registry.replace_image_faces("/dataset", "a.jpg", "same-hash", [[1.0, 0.0]])[0]
        self.assertEqual(first, second)

    def test_compiler_appends_identity_line(self):
        result = trees.compile_all_fields({"identity_caption": "Mira"})
        self.assertEqual(result["IDENTITY"], "Mira")
        self.assertIn("IDENTITY: Mira", result["formatted_text"])


if __name__ == "__main__":
    unittest.main()
