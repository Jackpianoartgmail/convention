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
        self.assertEqual(self.registry.dataset_status("/dataset-b", ["c.jpg"])["recurring"], 1)

    def test_large_active_image_lists_do_not_exceed_sqlite_parameter_limit(self):
        image_names = [f"image-{index}.jpg" for index in range(1500)]
        self.assertEqual(self.registry.dataset_status('/dataset', image_names), {"recurring": 0, "identities": 0})
        self.assertEqual(self.registry.gallery('/dataset', image_names), [])
        self.assertEqual(self.registry.occurrences('/dataset', 'identity-missing', image_names), [])

    def test_gallery_returns_one_face_crop_per_identity_and_occurrence_faces(self):
        face = {"embedding": [0.0, 1.0], "bbox": [10, 20, 40, 60]}
        identity_id = self.registry.replace_image_faces("/dataset", "a.jpg", "crop-a", [face])[0]
        self.registry.replace_image_faces("/dataset", "b.jpg", "crop-b", [face])
        gallery = self.registry.gallery("/dataset", ["a.jpg", "b.jpg"])
        self.assertEqual(len(gallery), 1)
        self.assertEqual(gallery[0]["id"], identity_id)
        self.assertEqual(gallery[0]["image_count"], 2)
        self.assertEqual(gallery[0]["bbox"], [10.0, 20.0, 40.0, 60.0])
        faces = self.registry.occurrences("/dataset", identity_id, ["a.jpg", "b.jpg"])
        self.assertEqual([face["image"] for face in faces], ["a.jpg", "b.jpg"])

    def test_generated_names_are_reserved_case_insensitively_across_identities(self):
        one = self.registry.replace_image_faces('/dataset', 'one.jpg', 'unique-one', [[1.0, 0.0]])[0]
        two = self.registry.replace_image_faces('/dataset', 'two.jpg', 'unique-two', [[0.0, 1.0]])[0]
        self.registry.assign_race_category(one, 'Western European')
        self.registry.assign_race_category(two, 'Western European')
        self.assertEqual(self.registry.commit_generated_name(one, 'Western European', 'Amelia Smith'), 'saved')
        self.assertEqual(self.registry.commit_generated_name(two, 'Western European', 'amelia smith'), 'duplicate')
        self.assertEqual(self.registry.commit_generated_name(two, 'Western European', 'Zoë Martin'), 'saved')
        self.assertEqual(self.registry.names([one,two]), {one:'Amelia Smith',two:'Zoë Martin'})

    def test_burst_shoots_get_unique_sequential_names_and_keep_their_numbers(self):
        first = self.registry.replace_image_faces("/dataset", "a.jpg", "burst-a", [[1.0, 0.0]])[0]
        second = self.registry.replace_image_faces("/dataset", "b.jpg", "burst-b", [[0.0, 1.0]])[0]
        self.assertEqual(self.registry.mark_burst_shoot(first), {
            "identity_id": first, "sequence": 1, "name": "Burst Shoot 1"})
        self.assertEqual(self.registry.mark_burst_shoot(first)["sequence"], 1)
        self.assertEqual(self.registry.mark_burst_shoot(second)["name"], "Burst Shoot 2")
        self.registry.set_name(first, "Temporary label")
        self.assertEqual(self.registry.mark_burst_shoot(first)["name"], "Burst Shoot 1")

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
