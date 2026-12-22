import tempfile
import unittest
from pathlib import Path

import identity


class SortingAndReviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.registry = identity.IdentityRegistry(self.root / 'identities.sqlite3')
        for name in ('a', 'b', 'c', 'd'):
            (self.who,) = self.registry.replace_image_faces(self.root / 'one', name, name, [[1.0, 0.0]])

    def filed(self):
        return self.registry.sorting(self.who)

    def test_bursts_nest_inside_one_same_shoot(self):
        sort = self.registry.sort_images
        sort(self.who, ['a', 'b', 'c'], 'new_shoot')
        sort(self.who, ['a', 'b'], 'new_burst')
        sort(self.who, ['d'], 'new_shoot')
        self.assertEqual(self.filed()['a'], (1, 1))
        with self.assertRaises(ValueError):
            sort(self.who, ['c', 'd'], 'new_burst')
        sort(self.who, ['a', 'b'], 'shoot', 2)   # a whole burst moves as a burst
        self.assertEqual(self.filed()['b'], (2, 1))
        sort(self.who, ['a'], 'shoot', 1)        # one photo leaves it
        self.assertEqual(self.filed()['a'], (1, None))
        sort(self.who, ['a'], 'burst', 1)
        self.assertEqual(self.filed()['a'], (2, 1))
        sort(self.who, ['a'], 'none')
        self.assertNotIn('a', self.filed())

    def test_burst_shoot_found_in_new_photos_asks_then_promotes(self):
        self.registry.mark_burst_shoot(self.who)
        one, two = self.root / 'one', self.root / 'two'
        self.assertEqual(self.registry.burst_reviews(one, ['a', 'b', 'c', 'd']), [])
        self.registry.replace_image_faces(two, 'e', 'e', [[1.0, 0.0]])
        (review,) = self.registry.burst_reviews(two, ['e'])
        self.assertEqual(review['new_images'], 1)
        self.assertEqual(self.registry.gallery(two, ['e'])[0]['total_count'], 5)
        self.assertEqual(self.registry.dataset_status(two, ['e'])['recurring'], 1)
        self.registry.resolve_burst_review(self.who, True)
        self.assertEqual(self.registry.names([self.who])[self.who], '')
        self.assertEqual(self.filed()['a'], (None, 1))
        self.assertNotIn('e', self.filed())
        self.assertEqual(self.registry.burst_reviews(two, ['e']), [])

    def test_keeping_a_burst_shoot_stops_asking(self):
        self.registry.mark_burst_shoot(self.who)
        self.registry.replace_image_faces(self.root / 'two', 'e', 'e', [[1.0, 0.0]])
        self.registry.resolve_burst_review(self.who, False)
        self.assertEqual(self.registry.burst_reviews(self.root / 'two', ['e']), [])


if __name__ == '__main__':
    unittest.main()
