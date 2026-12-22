import unittest

import trees


class PoseActionSubjectDedupTests(unittest.TestCase):
    def test_repeated_shes_doing_leadin_is_silenced_after_first_action(self):
        state = {"pose_actions": [
            {"id": "a", "label": "", "caption": "She's doing XYZ"},
            {"id": "b", "label": "", "caption": "She's doing ABC"},
        ]}
        self.assertEqual(trees._compile_pose_action(state), "She's doing XYZ, ABC")

    def test_she_leadin_is_detected_without_the_word_doing(self):
        state = {"pose_actions": [
            {"id": "a", "label": "", "caption": "She's waving"},
            {"id": "b", "label": "", "caption": "she's smiling"},
        ]}
        self.assertEqual(trees._compile_pose_action(state), "She's waving, smiling")

    def test_does_not_remove_leadin_when_first_action_does_not_have_it(self):
        state = {"pose_actions": [
            {"id": "a", "label": "", "caption": "Waving"},
            {"id": "b", "label": "", "caption": "She's doing ABC"},
        ]}
        self.assertEqual(trees._compile_pose_action(state), "Waving, She's doing ABC")

    def test_supports_curly_apostrophe_and_more_than_two_actions(self):
        state = {"pose_actions": [
            {"id": "a", "label": "", "caption": "She’s doing XYZ"},
            {"id": "b", "label": "", "caption": "She's doing ABC"},
            {"id": "c", "label": "", "caption": "She's doing DEF"},
        ]}
        self.assertEqual(trees._compile_pose_action(state), "She’s doing XYZ, ABC, DEF")


if __name__ == "__main__":
    unittest.main()
