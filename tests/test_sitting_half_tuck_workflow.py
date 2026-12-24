import unittest

import app
import extensions
import trees


class SittingHalfTuckWorkflowTests(unittest.TestCase):
    def state(self, **updates):
        state = {
            "root_posture": "sitting",
            "pose_archetype": "sitting_half_tuck",
            "sitting_surface_type": "floor",
            "sitting_recline_flow": True,
            "primary_framing": "Full-body framing",
            "camera_azimuth": "front",
            "sitting_half_tuck_thigh_angle": "moderately_folded",
            "sitting_half_tuck_thigh_relation": "uncrossed",
            "sitting_half_tuck_cross_depth": "moderately_crossed",
            "sitting_half_tuck_thigh_occlusion": "mostly_occluded",
            "sitting_half_tuck_knee_bend": "moderate",
            "sitting_half_tuck_shin_angle": "moderately_folded_back",
            "sitting_half_tuck_shin_degree": "moderately",
            "sitting_half_tuck_shin_visibility": "visible",
        }
        state.update(updates)
        return state

    def test_independent_nodes_own_one_dimension_and_describe_asymmetric_legs(self):
        state = self.state()
        self.assertEqual(app.advance_tab_node("pose", "sitting_surface", state),
                         "sitting_half_tuck_thigh_angle")
        cases = {
            "sitting_half_tuck_thigh_angle": "sitting_half_tuck_thigh_angle",
            "sitting_half_tuck_thigh_crossing": {"sitting_half_tuck_thigh_relation", "sitting_half_tuck_cross_depth"},
            "sitting_half_tuck_cross_depth": "sitting_half_tuck_cross_depth",
            "sitting_half_tuck_thigh_occlusion": "sitting_half_tuck_thigh_occlusion",
            "sitting_half_tuck_knee_bend": "sitting_half_tuck_knee_bend",
            "sitting_half_tuck_shin_visibility": "sitting_half_tuck_shin_visibility",
        }
        for node_id, owner in cases.items():
            node = app.get_tab_node("pose", node_id, self.state())
            self.assertTrue(node["title"])
            for option in node["options"]:
                if option["id"] == "__silent_default__":
                    continue
                keys = {key for key in option.get("updates", {}) if not key.startswith("_")}
                expected_keys = owner if isinstance(owner, set) else {owner}
                self.assertEqual(keys, expected_keys, (node_id, option["id"]))

        thigh = app.get_tab_node("pose", "sitting_half_tuck_thigh_angle", self.state())
        self.assertIn("upper leg stays extended along the ground", thigh["prompt"])
        thigh_options = [o for o in thigh["options"] if o["id"] != "__silent_default__"]
        self.assertEqual([o["updates"]["sitting_half_tuck_thigh_angle"] for o in thigh_options],
                         ["slightly_folded", "moderately_folded", "drawn_up"])
        self.assertEqual([o["label"] for o in thigh_options], [
            "Slightly folded upwards towards the pelvis; resting along the ground",
            "Moderately folded upwards and approximately perpendicular to the pelvis",
            "Drawn upwards towards the torso",
        ])
        crossing = app.get_tab_node("pose", "sitting_half_tuck_thigh_crossing", self.state())
        self.assertEqual(crossing["options"][0]["label"], "Silent")
        self.assertEqual(crossing["options"][0]["updates"]["sitting_half_tuck_thigh_relation"], "unspecified")
        self.assertEqual([o["label"] for o in crossing["options"] if o["id"] != "__silent_default__"], [
            "Partially crossed", "Moderately crossed", "Deeply crossed",
        ])
        cross_depth = app.get_tab_node("pose", "sitting_half_tuck_cross_depth", self.state())
        self.assertEqual([o["label"] for o in cross_depth["options"] if o["id"] != "__silent_default__"],
                         ["Partially crossed", "Moderately crossed", "Deeply crossed"])
        thigh_occlusion = app.get_tab_node("pose", "sitting_half_tuck_thigh_occlusion", self.state())
        thigh_occlusion_options = [o for o in thigh_occlusion.get("ui_buckets", thigh_occlusion.get("buckets", thigh_occlusion["options"]))
                                   if o["id"] != "__silent_default__"]
        self.assertEqual([o.get("display_label", o["label"]) for o in thigh_occlusion_options], [
            "Thighs visible, not occluded", "Thighs partially occluded",
            "Thighs mostly occluded", "Thighs fully occluded",
        ])
        for option in thigh_occlusion_options:
            self.assertEqual({key for key in option["updates"] if not key.startswith("_")},
                             {"sitting_half_tuck_thigh_occlusion"})

        knee = app.get_tab_node("pose", "sitting_half_tuck_knee_bend", self.state())
        labels = [o.get("display_label", o["label"])
                  for o in knee.get("ui_buckets", knee.get("buckets", knee["options"]))
                  if o["id"] != "__silent_default__"]
        self.assertEqual(labels, ["Lower leg slightly folded back", "Lower leg moderately folded back", "Lower leg tightly folded back"])
        self.assertNotIn("sitting_half_tuck_shin_angle", trees.NODE_BUILDERS)

    def test_lower_leg_can_be_partially_or_mostly_occluded(self):
        for value, words in (("partially_occluded", "partially occluded"), ("mostly_occluded", "mostly occluded"),
                             ("occluded", "occluded"), ("visible", "")):
            caption = trees._compile_sitting_half_tuck_legs(self.state(sitting_half_tuck_shin_visibility=value))
            expected = f"but {words} beneath the upper thigh"
            (self.assertIn if words else self.assertNotIn)(expected if words else "beneath the upper", caption)

    def test_single_lower_leg_fold_choice_and_visibility_routing(self):
        s = self.state(sitting_half_tuck_shin_visibility="visible")
        self.assertEqual(extensions.resolve_next_node_id_extended("sitting_half_tuck_thigh_angle", s),
                         "sitting_half_tuck_thigh_crossing")
        self.assertEqual(app.advance_tab_node("pose", "sitting_half_tuck_thigh_angle", s), "sitting_half_tuck_thigh_crossing")
        self.assertEqual(app.advance_tab_node("pose", "sitting_half_tuck_thigh_crossing", s), "sitting_half_tuck_thigh_occlusion")
        crossed = self.state(sitting_half_tuck_thigh_relation="crossed")
        self.assertEqual(app.advance_tab_node("pose", "sitting_half_tuck_thigh_crossing", crossed),
                         "sitting_half_tuck_thigh_occlusion")
        self.assertEqual(extensions.resolve_next_node_id_extended("sitting_half_tuck_thigh_crossing", crossed),
                         "sitting_half_tuck_thigh_occlusion")
        self.assertEqual(app.advance_tab_node("pose", "sitting_half_tuck_thigh_occlusion", s), "sitting_half_tuck_knee_bend")
        self.assertEqual(app.advance_tab_node("pose", "sitting_half_tuck_knee_bend", s), "sitting_half_tuck_shin_visibility")
        self.assertEqual(app.advance_tab_node("pose", "sitting_half_tuck_shin_visibility", s), "sitting_stagger")
        self.assertEqual(trees.resolve_next_node_id("sitting_half_tuck_shin_visibility", s), "sitting_stagger")
        self.assertEqual(extensions.resolve_next_node_id_extended("sitting_half_tuck_shin_visibility", s), "sitting_stagger")

        hidden = self.state(sitting_half_tuck_shin_visibility="occluded")
        self.assertEqual(app.advance_tab_node("pose", "sitting_half_tuck_shin_visibility", hidden), "sitting_stagger")

        cropped = self.state(primary_framing="Thigh-up framing")
        self.assertEqual(app.advance_tab_node("pose", "sitting_half_tuck_knee_bend", cropped),
                         trees._resolve_sitting_post_leg_entry(cropped))
        cropped_caption = trees._compile_sitting_half_tuck_legs(cropped)
        self.assertNotIn("knee", cropped_caption)
        self.assertNotIn("shin", cropped_caption)

    def test_selected_support_surface_is_named_in_half_tuck(self):
        table = self.state(sitting_surface_type="raised_surface",
                           support_surface_sitting_surface="table",
                           sitting_half_tuck_thigh_angle="slightly_folded")
        node = app.get_tab_node("pose", "sitting_half_tuck_thigh_angle", table)
        low = next(o for o in node["options"] if o["id"] == "half_tuck_thigh_slightly_folded")
        self.assertIn("resting along the table", low["label"])
        caption = trees._compile_sitting_half_tuck_legs(table)
        self.assertIn("upper leg is extended along the table", caption)
        self.assertIn("resting along the table", caption)

    def test_half_tuck_thigh_crossing_choice_and_depth_compile(self):
        uncrossed_state = self.state(sitting_half_tuck_thigh_relation="uncrossed")
        uncrossed_caption = trees._compile_sitting_half_tuck_legs(uncrossed_state)
        self.assertIn("remains alongside the extended upper thigh without crossing", uncrossed_caption)
        silent_caption = trees._compile_sitting_half_tuck_legs(self.state(
            sitting_half_tuck_thigh_relation="unspecified", sitting_half_tuck_cross_depth=""))
        self.assertNotIn("crosses", silent_caption)
        expected = {
            "slightly_crossed": "partially crosses over the folded lower thigh",
            "moderately_crossed": "moderately crosses over the folded lower thigh",
            "deeply_crossed": "deeply crosses over the folded lower thigh",
        }
        for value, phrase in expected.items():
            with self.subTest(value=value):
                caption = trees._compile_sitting_half_tuck_legs(self.state(
                    sitting_half_tuck_thigh_relation="crossed",
                    sitting_half_tuck_cross_depth=value,
                ))
                self.assertIn(phrase, caption)

    def test_thigh_occlusion_tiers_survive_into_caption(self):
        expected = {
            "none": "thighs are not occluded",
            "partially_occluded": "thighs are partially occluded",
            "mostly_occluded": "thighs are mostly occluded",
            "fully_occluded": "thighs are fully occluded",
        }
        for value, phrase in expected.items():
            with self.subTest(value=value):
                caption = trees._compile_sitting_half_tuck_legs(
                    self.state(sitting_half_tuck_thigh_occlusion=value))
                self.assertIn(phrase, caption)

    def test_legacy_lower_thigh_values_map_to_closest_fold_tier(self):
        cases = {
            "downward": "slightly folded upwards towards the pelvis",
            "level": "moderately folded upwards and approximately perpendicular",
            "upward": "drawn upwards towards the torso",
        }
        for old_value, phrase in cases.items():
            with self.subTest(old_value=old_value):
                caption = trees._compile_sitting_half_tuck_legs(
                    self.state(sitting_half_tuck_thigh_angle=old_value))
                self.assertIn(phrase, caption)

    def test_legacy_shin_angle_falls_back_to_one_lower_leg_description(self):
        state = {
            "root_posture": "sitting",
            "pose_archetype": "sitting_half_tuck",
            "sitting_half_tuck_thigh_angle": "moderately_folded",
            "sitting_half_tuck_shin_angle": "tightly_folded_back",
            "sitting_half_tuck_shin_visibility": "visible",
        }
        caption = trees._compile_sitting_half_tuck_legs(state)
        self.assertEqual(caption.count("lower leg is"), 1)
        self.assertIn("lower leg is tightly folded back", caption)
        self.assertNotIn("shin", caption.lower())

    def test_legacy_saved_clause_falls_back_when_dimension_state_is_absent(self):
        old = {
            "root_posture": "sitting",
            "pose_archetype": "sitting_half_tuck",
            "sitting_leg_clause": "Asymmetrical; the upper leg is extended along the ground, while the lower leg is tightly folded.",
        }
        self.assertEqual(trees._is_sitting_structured_legs_active(old), False)
        self.assertIn("tightly folded", trees.compile_all_fields(old)["LEG CONFIGURATION"])

    def test_final_caption_composes_upper_and_lower_leg_state(self):
        s = self.state(
            sitting_half_tuck_thigh_angle="sharply_folded",
            sitting_half_tuck_knee_bend="sharp",
            sitting_half_tuck_shin_angle="backward",
            sitting_half_tuck_shin_degree="sharply_folded",
            sitting_half_tuck_shin_visibility="visible",
        )
        caption = trees.compile_all_fields(s)["LEG CONFIGURATION"]
        self.assertIn("asymmetrical", caption)
        self.assertIn("upper leg is extended along the ground", caption)
        self.assertIn("lower thigh is drawn upwards towards the torso", caption)
        self.assertIn("the thighs are mostly occluded", caption)
        self.assertIn("its lower leg is tightly folded back", caption)
        self.assertEqual(caption.count("lower leg is"), 1)
        self.assertNotIn("shin", caption.lower())


if __name__ == "__main__":
    unittest.main()
