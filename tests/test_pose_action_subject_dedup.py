import unittest

import trees


class PoseActionSubjectDedupTests(unittest.TestCase):
    def test_repeated_shes_is_removed_after_comma_not_the_following_verb(self):
        state = {"pose_actions": [
            {"id": "a", "label": "", "caption": "shes pulling her dress up"},
            {"id": "b", "label": "", "caption": "shes pulling her jumper up"},
        ]}
        self.assertEqual(trees._compile_pose_action(state), "shes pulling her dress up, pulling her jumper up")

    def test_repeated_shes_inside_one_action_caption_is_removed(self):
        state = {"pose_actions": [{
            "id": "a", "label": "", "caption": "shes pulling her dress up, shes pulling her jumper up"
        }]}
        self.assertEqual(trees._compile_pose_action(state), "shes pulling her dress up, pulling her jumper up")

    def test_she_leadin_is_detected_without_the_word_doing(self):
        state = {"pose_actions": [
            {"id": "a", "label": "", "caption": "She's waving"},
            {"id": "b", "label": "", "caption": "she's smiling"},
        ]}
        self.assertEqual(trees._compile_pose_action(state), "She's waving, smiling")

    def test_sentence_boundary_does_not_require_comma(self):
        state = {"pose_actions": [{
            "id": "a", "label": "", "caption": "shes pulling her dress up. shes pulling her jumper up"
        }]}
        self.assertEqual(trees._compile_pose_action(state), "shes pulling her dress up. pulling her jumper up")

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
        self.assertEqual(trees._compile_pose_action(state), "She’s doing XYZ, doing ABC, doing DEF")


if __name__ == "__main__":
    unittest.main()
