import unittest

import trees


class TiltedVWorkflowTests(unittest.TestCase):
    def state(self, **overrides):
        state = {
            "root_posture": "sitting",
            "pose_archetype": "sitting_tilted_v",
            "primary_framing": "Full-body framing",
            "camera_azimuth": "front",
            "sitting_surface_type": "floor",
            "sitting_tilted_v_side": "near",
            "sitting_tilted_v_width": "apart",
            "sitting_tilted_v_thigh_pitch": "upward",
            "sitting_tilted_v_thigh_direction": "outward",
            "sitting_tilted_v_shin_angle": "vertical",
            "sitting_tilted_v_lower_fold": "level",
            "sitting_tilted_v_lower_direction": "outward",
        }
        state.update(overrides)
        return state

    def test_each_plate_updates_only_its_owned_dimension(self):
        owned = {
            "sitting_tilted_v_side": "sitting_tilted_v_side",
            "sitting_tilted_v_thigh": "sitting_tilted_v_thigh_pitch",
            "sitting_tilted_v_direction": "sitting_tilted_v_thigh_direction",
            "sitting_tilted_v_detail": "sitting_tilted_v_shin_angle",
            "sitting_tilted_v_lower_direction": "sitting_tilted_v_lower_direction",
            "sitting_tilted_v_lower": "sitting_tilted_v_lower_fold",
            "sitting_tilted_v_width": "sitting_tilted_v_width",
        }
        for node_id, key in owned.items():
            with self.subTest(node=node_id):
                node = trees.get_node(node_id, self.state())
                self.assertTrue(node.get("prompt"))
                options = [o for o in node["options"] if not o.get("updates", {}).get(f"_silenced_{node_id}", False)]
                for option in options:
                    owned_updates = set(option.get("updates", {})) - {f"_silenced_{node_id}"}
                    self.assertEqual(owned_updates, {key})
                    self.assertLessEqual(len(option["label"].split()), 4)

    def test_flow_separates_width_thigh_direction_shin_and_fold(self):
        s = self.state()
        expected = {
            "sitting_tilted_v_width": "sitting_tilted_v_thigh",
            "sitting_tilted_v_thigh": "sitting_tilted_v_direction",
            "sitting_tilted_v_direction": "sitting_tilted_v_detail",
            "sitting_tilted_v_detail": "sitting_tilted_v_lower_direction",
            "sitting_tilted_v_lower_direction": "sitting_tilted_v_lower",
        }
        for node_id, next_id in expected.items():
            with self.subTest(node=node_id):
                self.assertEqual(trees.resolve_next_node_id(node_id, s), next_id)
        self.assertEqual(
            trees.resolve_next_node_id("sitting_tilted_v_lower", s),
            trees._resolve_sitting_post_leg_entry(s),
        )

    def test_independent_values_survive_and_compile_into_complete_caption(self):
        s = self.state(
            sitting_tilted_v_width="full",
            sitting_tilted_v_thigh_pitch="steep_upward",
            sitting_tilted_v_thigh_direction="sharply_outward",
            sitting_tilted_v_shin_angle="backward",
            sitting_tilted_v_lower_fold="folded",
        )
        before = dict(s)
        # Each user's selection changes one state field only.
        for node_id, option_index in (("sitting_tilted_v_thigh", 1),
                                      ("sitting_tilted_v_direction", 2),
                                      ("sitting_tilted_v_detail", 2),
                                      ("sitting_tilted_v_lower_direction", 2),
                                      ("sitting_tilted_v_lower", 2)):
            option = trees.get_node(node_id, s)["options"][option_index]
            s.update(option["updates"])
        for key, value in before.items():
            if key not in {"sitting_tilted_v_thigh_pitch", "sitting_tilted_v_thigh_direction",
                           "sitting_tilted_v_shin_angle", "sitting_tilted_v_lower_fold",
                           "sitting_tilted_v_lower_direction"}:
                self.assertEqual(s[key], value)
        caption = trees.compile_all_fields(s)["LEG CONFIGURATION"]
        self.assertIn("spread fully apart", caption)
        self.assertIn("thigh angled steeply upward and sharply outward", caption)
        self.assertIn("shin angled backward", caption)
        self.assertIn("tightly folded", caption)
        self.assertIn("shin tucked under the thigh", caption)
        self.assertIn("angled sharply outward with the shin tucked under the thigh", caption)

        inline_lower = trees.compile_all_fields({**s, "sitting_tilted_v_lower_direction": "inline",
                                                 "sitting_tilted_v_lower_fold": "sharp"})["LEG CONFIGURATION"]
        self.assertIn("thigh level and angled straight ahead", inline_lower)
        self.assertNotIn("thigh level and angled sharply outward", inline_lower)

    def test_width_no_longer_controls_thigh_or_lower_leg_direction(self):
        base = self.state(sitting_tilted_v_thigh_direction="inline",
                          sitting_tilted_v_lower_direction="inline")
        captions = []
        for width in ("apart", "wide", "full"):
            captions.append(trees._compile_sitting_structured_legs(
                {**base, "sitting_tilted_v_width": width}))
        self.assertIn("spread apart", captions[0])
        self.assertIn("spread wide apart", captions[1])
        self.assertIn("spread fully apart", captions[2])
        for caption in captions:
            self.assertIn("thigh angled upward and the shin vertical", caption)
            self.assertNotIn("thigh angled upward and outward", caption)
            self.assertNotIn("thigh level and angled outward", caption)

    def test_cropped_shins_have_no_shin_choice_and_still_allow_visible_fold(self):
        s = self.state(primary_framing="Knee-up framing")
        node = trees.get_node("sitting_tilted_v_detail", s)
        options = [o for o in node["options"] if not o.get("updates", {}).get("_silenced_sitting_tilted_v_detail", False)]
        self.assertEqual(len(options), 1)
        self.assertEqual(options[0]["updates"]["sitting_tilted_v_shin_angle"], "not_visible")
        self.assertEqual(trees.resolve_next_node_id("sitting_tilted_v_detail", s), "sitting_tilted_v_lower_direction")
        self.assertEqual(trees.resolve_next_node_id("sitting_tilted_v_lower_direction", s), "sitting_tilted_v_lower")
        caption = trees._compile_sitting_structured_legs({**s, "sitting_tilted_v_lower_fold": "folded"})
        self.assertIn("tightly folded", caption)
        self.assertNotIn("shin vertical", caption)

    def test_thigh_only_branch_keeps_shin_step_silent(self):
        s = self.state(primary_framing="Thigh-up framing")
        node = trees.get_node("sitting_tilted_v_detail", s)
        self.assertEqual(node["options"][0]["updates"]["sitting_tilted_v_shin_angle"], "not_visible")
        self.assertEqual(trees.resolve_next_node_id("sitting_tilted_v_detail", s), trees._resolve_sitting_post_leg_entry(s))
        caption = trees.compile_all_fields(s)["LEG CONFIGURATION"]
        self.assertIn("legs are spread apart", caption)
        self.assertNotIn("shin vertical", caption)


if __name__ == "__main__":
    unittest.main()
