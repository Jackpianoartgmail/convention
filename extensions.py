# === BEGIN EXTENSIONS_PY ===
"""
Runtime extensions for CaptionX (CX2).
Aligns all node builders, DAG routing, and field compilation with trees.py's
exact state keys while adding:
1. Universal Silent Default (Omit from Caption) at index 0 of every node.
2. General inward-angled knee options & thigh-cropped leg-shift options.
3. Camera-relative standing anchors for three-quarter views.
4. Fixed DAG router & compiler for Phase 1-4 (Camera, Standing, Bending Over,
   Crouching, Composition, Torso, Pelvis).
5. Left-hand panel scroll-position lock + LAST USED bucket badge in the UI.
"""

from __future__ import annotations
import copy
import re
import sys
from typing import Any, Dict, List, Optional

import trees


# ============================================================================
# 1. LEG ANCHORING FOR THREE-QUARTER VIEWS (NEAR / FAR)
# ============================================================================
trees.LEFT_RIGHT_AZIMUTHS.difference_update(trees.STANDING_THREE_QUARTER_AZIMUTHS)


# ============================================================================
# 2. SILENT DEFAULT (OMIT FROM CAPTION) UPDATES MAP
# ============================================================================
def _build_silent_updates(node_id: str, state: Dict[str, Any]) -> Dict[str, Any]:
    """
    Return clean, non-destructive state updates when the user selects
    'Silent Default (Omit from Caption)' on `node_id`.
    Never copies option[0] updates and never overwrites upstream framing.
    """
    u: Dict[str, Any] = {f"_silenced_{node_id}": True}
    if node_id in trees._SURFACE_ORIGINS:
        u[trees._surface_context_key(node_id)] = ""
        u[trees._surface_object_key(node_id)] = ""
        u[trees._surface_group_key(node_id)] = ""
        u[trees._surface_detail_key(node_id)] = ""
        u[trees._surface_category_key(node_id)] = ""
        if node_id == "arm_configuration":
            u["_surface_source_arm_configuration"] = ""

    if node_id == "primary_framing":
        u["primary_framing"] = state.get("primary_framing", "Full-body framing")
    elif node_id == "secondary_crop":
        u["secondary_workflow"] = "structured"
        u["secondary_detail_0_region"] = "none"
        u["secondary_detail_0_more"] = False
        u["secondary_crop"] = "none"
        u["prop_occlusion"] = "none"
        u["composition_crop_clause"] = ""
        u["composition_occlusion_clause"] = ""
    elif node_id == "camera_azimuth_bracket":
        u["azimuth_bracket"] = "silenced"
        u["_silenced_camera_azimuth"] = True
    elif node_id == "camera_azimuth_detail":
        u["_silenced_camera_azimuth"] = True
    elif node_id == "camera_longitudinal_side":
        raw_az = state.get("camera_azimuth", "")
        u["camera_azimuth"] = (
            trees._strip_longitudinal_side_qualifier(raw_az)
            if trees._is_longitudinal_or_broadside_azimuth(raw_az)
            else "Off-axis bottom-end view"
        )
        u["side_lying_facing"] = ""
    elif node_id == "camera_elevation_group":
        u["elevation_group"] = "silenced"
        u["_silenced_camera_elevation"] = True
    elif node_id == "camera_elevation_tier":
        u["_silenced_camera_elevation"] = True
    elif node_id == "camera_perspective":
        u["camera_perspective_suffix"] = ""
    elif node_id == "standing_archetype":
        u["pose_archetype"] = "standing_standard"
        u["standing_mode"] = "same_mode_or_neutral"
        u["standing_base_text"] = "Standing"
        u["standing_side_sway_shift_tier"] = "none"
        u["standing_side_sway_flow"] = False
        u["standing_side_sway_shift_side"] = ""
        u["standing_distal_splayed"] = False
        u["standing_step_knee_active"] = False
        u["standing_step_knee_bend"] = ""
        u["standing_thigh_cross_knee_active"] = False
        u["standing_thigh_cross_knee_bend"] = ""
        u["standing_cross_tier_active"] = False
        u["standing_cross_tier"] = ""
        u["standing_thigh_contact_active"] = False
        u["standing_thigh_contact"] = ""
        u.update({"standing_generic_flow": False, "standing_generic_width": "", "standing_generic_spread": "", "standing_generic_detail": "",
                  "standing_generic_shift_degree": "", "standing_generic_bend_degree": "", "standing_generic_side": "",
                  "standing_generic_both_forward_flow": False, "standing_generic_forward_degree": "", "standing_generic_both_knee_bend": ""})
        u["standing_step_thigh_active"] = False
        u["standing_step_thigh_orientation"] = ""
        u["standing_knee_pop_thigh_active"] = False
        u["standing_knee_pop_thigh_orientation"] = ""
        u.update({"standing_stagger_active": False, "standing_stagger_tier": "", "standing_stagger_side": ""})
        u.update({"standing_split_tier": "", "standing_split_bend_active": False, "standing_split_bend": "",
                  "standing_split_raised_bend": "", "standing_split_torso_active": False, "standing_split_torso_direction": ""})
    elif node_id == "standing_hip_cock_toggle":
        u["standing_hip_cock"] = False
        u["standing_toe_in_combo"] = False
    elif node_id == "standing_propped_surface":
        u["propped_surface_clause"] = ""
    elif node_id in (
        "standing_leg_details",
        "crouching_leg_details",
        "kneeling_leg_details",
        "sitting_leg_details",
        "straddling_leg_details",
        "lying_on_back_leg_details",
        "lying_on_side_leg_details",
        "lying_on_stomach_leg_details",
    ):
        u["_silenced_leg_config"] = True
        if node_id == "standing_leg_details":
            u["_standing_module_next"] = ""
            u["standing_side_sway_shift_tier"] = "none"
            u["standing_side_sway_flow"] = False
            u["standing_side_sway_shift_side"] = ""
            u["standing_base_lift_tier"] = ""
            u.update({"standing_leg_degree_v2": False, "standing_bend_degree_v2": "",
                      "standing_step_distance_v2": "", "standing_base_lift_degree_v2": False})
            u["standing_step_knee_active"] = False
            u["standing_step_knee_bend"] = ""
            u["standing_thigh_cross_knee_active"] = False
            u["standing_thigh_cross_knee_bend"] = ""
            u["standing_cross_tier_active"] = False
            u["standing_cross_tier"] = ""
            u["standing_thigh_contact_active"] = False
            u["standing_thigh_contact"] = ""
            u.update({"standing_generic_flow": False, "standing_generic_width": "", "standing_generic_spread": "", "standing_generic_detail": "",
                      "standing_generic_shift_degree": "", "standing_generic_bend_degree": "", "standing_generic_side": "",
                  "standing_generic_both_forward_flow": False, "standing_generic_forward_degree": "", "standing_generic_both_knee_bend": ""})
            u["standing_step_thigh_active"] = False
            u["standing_step_thigh_orientation"] = ""
            u["standing_knee_pop_thigh_active"] = False
            u["standing_knee_pop_thigh_orientation"] = ""
            u.update({"standing_stagger_active": False, "standing_stagger_tier": "", "standing_stagger_side": ""})
            u.update({"standing_split_tier": "", "standing_split_bend_active": False, "standing_split_bend": "",
                  "standing_split_raised_bend": "", "standing_split_torso_active": False, "standing_split_torso_direction": ""})
        elif node_id == "sitting_leg_details":
            u["sitting_crossed_flow"] = False
            u["crossed_legs_modifier"] = ""
    elif node_id == "standing_flush_knee_bend":
        u["standing_flush_knee_bend"] = ""
    elif node_id == "standing_side_sway_shift":
        u.update({"standing_side_sway_shift_tier": "unspecified", "standing_side_sway_shift_side": ""})
    elif node_id == "standing_side_sway_side":
        u["standing_side_sway_shift_side"] = "one"
    elif node_id == "standing_distal_orientation":
        u.update({"standing_distal_inward": "none", "standing_distal_outward": "none", "standing_distal_splayed": False, "standing_distal_angle_tier": "normal", "standing_toes_propped": "none", "standing_toe_in_combo": False, "propped_on_toes": False})
        u["standing_lifted_foot"] = state.get("standing_lifted_foot", "none")
        u["standing_lift_height_active"] = state.get("standing_lift_height_active", False)
    elif node_id == "standing_distal_angle_tier":
        u["standing_distal_angle_tier"] = "normal"
        u["standing_distal_degree_v2"] = True
    elif node_id == "standing_foot_stance":
        u["standing_foot_stance_clause"] = ""
    elif node_id == "crouching_foot_stance":
        u["crouching_foot_clause"] = ""
        u["crouch_foot_clause"] = ""
    elif node_id == "crouching_archetype":
        u.update({"pose_archetype": "crouching_squat", "crouch_mode": "squat", "crouch_flow": True,
                  "crouch_figure_relation": "", "crouch_rear_brace_clause": "",
                  **trees._CROUCH_ANSWER_RESET, **trees._SITTING_KNEE_ROTATION_RESET})
    elif node_id == "crouching_lower_figure":
        u["crouch_figure_relation"] = ""
    elif node_id == "crouching_thigh_angle":
        u.update({"crouch_depth": "", "crouch_heel_contact": False, "_silenced_leg_config": True})
    elif node_id == "crouching_heel_contact":
        u["crouch_heel_contact"] = False
    elif node_id == "crouching_leg_width":
        u["crouch_leg_width"] = ""
    elif node_id == "crouching_shin_angle":
        u["crouch_shin_inward"] = ""
    elif node_id in ("crouching_knee_rotation", "crouching_knee_rotation_tier"):
        u.update(trees._SITTING_KNEE_ROTATION_RESET)
    elif node_id == "kneeling_shin_details":
        u["kneeling_shin_clause"] = ""
    elif node_id == "sitting_surface":
        if trees._is_ledge_sit(state):
            u["sitting_surface_clause"] = " on a raised surface"
            u["sitting_surface_type"] = "raised_surface"
        else:
            u["sitting_surface_clause"] = ""
            u["sitting_surface_type"] = "floor"
            u["_direct_sitting_surface"] = True
            u["_seat_height_active"] = False
            u["sitting_seat_height"] = ""
            u[trees._surface_context_key("sitting_surface")] = ""
            u[trees._surface_object_key("sitting_surface")] = ""
            u[trees._surface_group_key("sitting_surface")] = ""
            u[trees._surface_detail_key("sitting_surface")] = ""
            u[trees._surface_category_key("sitting_surface")] = ""
    elif node_id == "pelvis_leg_regime":
        u["pelvis_side_stack"] = trees._has_camera_side_qualifier(state)
    elif node_id == "sitting_ledge_menu":
        u.update(trees._ledge_sit_archetype_option()["updates"])
    elif node_id == "sitting_archetype":
        u["pose_archetype"] = "sitting_standard"
        u["sitting_base_text"] = "Sitting"
        u["sitting_side_hip_stack"] = False
        u["sitting_recline_level"] = ""
        u["sitting_semi_reclined"] = False
        u["sitting_recline_flow"] = False
        u["sitting_rear_braced_flow"] = False
        u["sitting_knee_pop_flow"] = False
        u["sitting_knee_pop_upright"] = False
        u["sitting_rear_brace_clause"] = ""
        u["sitting_rear_braced_module"] = ""
        u["sitting_leg_lift_v2"] = False
        u["crossed_legs_modifier"] = ""
        u.update(trees._SITTING_CROSSED_RESET)
        u.update(trees._SITTING_STRUCTURED_LEG_RESET)
        u.update(trees._SITTING_KNEE_ROTATION_RESET)
    elif node_id in ("sitting_recline", "sitting_crossed_recline"):
        u["sitting_recline_level"] = ""
        u["sitting_semi_reclined"] = False
    elif node_id == "sitting_rear_brace":
        u["sitting_rear_brace_clause"] = ""
    elif node_id == "sitting_overhang_separation":
        u["sitting_overhang_inner"] = ""
        u["sitting_overhang_spread"] = ""
    elif node_id == "sitting_knee_up_module":
        u["sitting_rear_braced_module"] = "knee-up"
    elif node_id == "sitting_rear_braced_module":
        u["sitting_rear_braced_module"] = ""
    elif node_id == "sitting_lift_count":
        u["sitting_lift_count"] = "both"
        u["sitting_lift_side"] = ""
        u["sitting_side_hip_stack"] = False
    elif node_id == "sitting_lift_side":
        u["sitting_lift_side"] = "unspecified"
    elif node_id == "sitting_thigh_lift_other_thigh":
        u["sitting_thigh_lift_other_thigh"] = "level"
    elif node_id == "sitting_thigh_lift_other_thigh_direction":
        u["sitting_thigh_lift_other_thigh_direction"] = "neutral"
    elif node_id == "sitting_thigh_lift_other_thigh_degree":
        u["sitting_thigh_lift_other_thigh_degree"] = ""
    elif node_id == "sitting_thigh_lift_cross_over":
        u["sitting_thigh_lift_cross_over"] = "none"
        u["sitting_thigh_lift_cross_depth"] = ""
    elif node_id == "sitting_thigh_lift_cross_depth":
        u["sitting_thigh_lift_cross_depth"] = ""
    elif node_id == "sitting_thigh_lift_detail":
        u["sitting_thigh_lift_choice"] = ""
    elif node_id == "sitting_leg_lift_detail":
        u["sitting_leg_lift_shin_height"] = ""
        u["sitting_leg_lift_choice"] = ""
    elif node_id == "sitting_knee_pop_side":
        u["sitting_knee_pop_side"] = "unspecified"
    elif node_id == "sitting_knee_pop_detail":
        u["sitting_knee_pop_choice"] = ""
    elif node_id == "sitting_spread_detail":
        u["sitting_spread_choice"] = ""
    elif node_id == "sitting_spread_width":
        u["sitting_spread_width"] = "fully_apart"
    elif node_id == "sitting_spread_thigh_pitch":
        u["sitting_spread_thigh_pitch"] = "level"
    elif node_id == "sitting_spread_thigh_pitch_degree":
        u["sitting_spread_thigh_pitch_degree"] = "moderately"
    elif node_id == "sitting_spread_thigh_abduction":
        u["sitting_spread_thigh_abduction"] = "sharply_outward"
    elif node_id == "sitting_spread_bend":
        u["sitting_spread_bend"] = "moderately_bent"
    elif node_id == "sitting_spread_shin":
        u["sitting_spread_shin"] = "vertical"
    elif node_id == "sitting_spread_shin_degree":
        u["sitting_spread_shin_degree"] = "moderately"
    elif node_id == "sitting_half_tuck_thigh_angle":
        u["sitting_half_tuck_thigh_angle"] = "moderately_folded"
    elif node_id == "sitting_half_tuck_thigh_crossing":
        u["sitting_half_tuck_thigh_relation"] = "unspecified"
        u["sitting_half_tuck_cross_depth"] = ""
    elif node_id == "sitting_half_tuck_cross_depth":
        u["sitting_half_tuck_cross_depth"] = "moderately_crossed"
    elif node_id == "sitting_half_tuck_thigh_occlusion":
        u["sitting_half_tuck_thigh_occlusion"] = "none"
    elif node_id == "sitting_half_tuck_knee_bend":
        u["sitting_half_tuck_knee_bend"] = "moderately_folded"
    elif node_id == "sitting_half_tuck_shin_angle":
        u["sitting_half_tuck_shin_angle"] = "level"
    elif node_id == "sitting_half_tuck_shin_visibility":
        u["sitting_half_tuck_shin_visibility"] = "occluded"
    elif node_id == "sitting_l_tuck_thigh_fold":
        u["sitting_l_tuck_thigh_fold"] = "moderately_folded"
    elif node_id == "sitting_l_tuck_thigh_relation":
        u["sitting_l_tuck_thigh_relation"] = "unspecified"
        u["sitting_l_tuck_cross_depth"] = ""
    elif node_id == "sitting_l_tuck_cross_depth":
        u["sitting_l_tuck_cross_depth"] = "moderate"
    elif node_id == "sitting_l_tuck_thigh_occlusion":
        u["sitting_l_tuck_thigh_occlusion"] = "partially_occluded"
    elif node_id == "sitting_l_tuck_knee_bend":
        u["sitting_l_tuck_knee_bend"] = "moderately_bent"
    elif node_id == "sitting_l_tuck_shin_relation":
        u["sitting_l_tuck_shin_relation"] = "perfectly_together"
    elif node_id == "sitting_splay_mode":
        u.update({"sitting_splay_mode": "symmetrical", "sitting_splay_side": "", "sitting_splay_choice": "", "sitting_splay_thigh_spacing": "", "sitting_splay_thigh_angle": "", "sitting_splay_pattern": "", "sitting_splay_degree": "", "sitting_splay_foot_width": "", "sitting_splay_knee_rotation": "neutral"})
    elif node_id == "sitting_splay_side":
        u["sitting_splay_side"] = "unspecified"
    elif node_id == "sitting_splay_thigh_spacing":
        u["sitting_splay_thigh_spacing"] = "together"
    elif node_id == "sitting_splay_thigh_angle":
        u["sitting_splay_thigh_angle"] = "level"
    elif node_id == "sitting_splay_pattern":
        u["sitting_splay_pattern"] = "both_splayed"
    elif node_id == "sitting_splay_degree":
        u["sitting_splay_degree"] = ""
    elif node_id == "sitting_splay_knee_rotation":
        u["sitting_splay_knee_rotation"] = "neutral"
    elif node_id == "sitting_m_spread_width":
        u["sitting_m_spread_width"] = "wide"
    elif node_id == "sitting_m_spread_thigh_pitch":
        u["sitting_m_spread_thigh_pitch"] = "upward"
    elif node_id == "sitting_m_spread_thigh_abduction":
        u["sitting_m_spread_thigh_abduction"] = "outward"
    elif node_id == "sitting_m_spread_bend":
        u["sitting_m_spread_bend"] = "moderately_bent"
    elif node_id == "sitting_m_spread_shin":
        u["sitting_m_spread_shin"] = "vertical"
    elif node_id == "sitting_m_spread_shin_degree":
        u["sitting_m_spread_shin_degree"] = "moderately"
    elif node_id == "sitting_m_spread_detail":
        u["sitting_m_spread_choice"] = ""
    elif node_id == "sitting_hip_sit_detail":
        u["sitting_hip_sit_relation"] = ""
    elif node_id == "sitting_hip_sit_thigh_angle":
        u["sitting_hip_sit_thigh_angle"] = ""
    elif node_id == "sitting_hip_sit_thigh_angle_degree":
        u["sitting_hip_sit_thigh_angle_degree"] = ""
    elif node_id == "sitting_hip_sit_upper_knee":
        u["sitting_hip_sit_upper_knee"] = ""
    elif node_id == "sitting_hip_sit_lower_knee":
        u["sitting_hip_sit_lower_knee"] = ""
    elif node_id == "sitting_hip_sit_shin_direction":
        u["sitting_hip_sit_shin_direction"] = ""
    elif node_id == "sitting_perch_sit_detail":
        u["sitting_perch_sit_choice"] = ""
    elif node_id == "sitting_tilted_v_side":
        u["sitting_tilted_v_side"] = "unspecified"
    elif node_id == "sitting_tilted_v_width":
        u["sitting_tilted_v_width"] = "wide"
    elif node_id == "sitting_tilted_v_thigh":
        u["sitting_tilted_v_thigh_pitch"] = "upward"
    elif node_id == "sitting_tilted_v_direction":
        u["sitting_tilted_v_thigh_direction"] = "outward"
    elif node_id == "sitting_tilted_v_detail":
        u["sitting_tilted_v_shin_angle"] = "vertical"
    elif node_id == "sitting_tilted_v_lower_direction":
        u["sitting_tilted_v_lower_direction"] = "outward"
    elif node_id == "sitting_tilted_v_lower":
        u["sitting_tilted_v_lower_fold"] = "level"
    elif node_id == "sitting_tilted_v_feet":
        u["sitting_tilted_v_feet"] = "none"
    elif node_id == "sitting_knee_rotation":
        u.update(trees._SITTING_KNEE_ROTATION_RESET)
    elif node_id == "sitting_knee_rotation_tier":
        u["sitting_knee_rot_tier"] = "moderate"
    elif node_id == "sitting_crossed_over_leg":
        u["sitting_crossed_over_leg"] = ""
    elif node_id == "sitting_crossed_module":
        u["sitting_crossed_module"] = ""
        u["sitting_crossed_under_thigh"] = False
        u["sitting_crossed_recline_flow"] = False
        u["sitting_recline_level"] = ""
        u["sitting_semi_reclined"] = False
    elif node_id == "sitting_crossed_knee_gap":
        u["sitting_crossed_knee_gap"] = ""
    elif node_id == "sitting_crossed_thigh_pitch":
        u["sitting_crossed_thigh_pitch"] = ""
    elif node_id == "sitting_crossed_under_leg":
        u["sitting_crossed_under_state"] = ""
    elif node_id == "sitting_crossed_under_shin":
        u["sitting_crossed_under_shin"] = ""
    elif node_id == "sitting_crossed_over_shin":
        u["sitting_crossed_over_shin"] = ""
        u["sitting_crossed_over_foot"] = ""
    elif node_id == "sitting_crossed_over_foot":
        u["sitting_crossed_over_foot"] = ""
    elif node_id == "footwear":
        u["in_high_heels"] = False
        u["propped_on_toes"] = False
    elif node_id == "arm_configuration":
        u["arm_pose_clause"] = ""
        u["structural_arm_rule_a"] = ""
        u["unseen_support"] = False
    elif node_id == "arm_limb_holding":
        u["structural_arm_rule_bc"] = ""
    elif node_id == "torso_pitch":
        u["_silenced_torso_pitch"] = True
        u["torso_pitch_support_flow"] = False
        u["torso_side_support_flow"] = False
        u["torso_side_support_target"] = ""
    elif node_id == "torso_side_support":
        u["torso_side_support_target"] = ""
    elif node_id == "torso_lateral_and_arch":
        u["torso_lateral_mode"] = "none"
        u["torso_lateral_support"] = False
        u["torso_lateral_support_flow"] = False
        u["torso_slouch_arch_active"] = True
        u["_silenced_torso_lat"] = True
    elif node_id == "torso_support_type":
        u["torso_support_mode"] = "unspecified"
        u["torso_support_object"] = ""
        u["torso_support_object_text"] = ""
        u["torso_support_arm_count"] = ""
        u["torso_support_arm_part"] = ""
        u["torso_support_arm_target"] = ""
        u["torso_support_arm_target_text"] = ""
    elif node_id == "torso_support_object":
        u["torso_support_object"] = ""
        u["torso_support_object_text"] = ""
    elif node_id == "torso_support_arm_count":
        u["torso_support_arm_count"] = ""
        u["torso_support_arm_part"] = ""
        u["torso_support_arm_target"] = ""
        u["torso_support_arm_target_text"] = ""
    elif node_id == "torso_support_arm_part":
        u["torso_support_arm_part"] = ""
        u["torso_support_arm_target"] = ""
        u["torso_support_arm_target_text"] = ""
    elif node_id == "torso_support_arm_target":
        u["torso_support_arm_target"] = ""
        u["torso_support_arm_target_text"] = ""
    elif node_id == "torso_slouch_arch":
        u["torso_slouched"] = False
        u["torso_arched"] = False
        u["_silenced_torso_slouch_arch"] = True
    elif node_id == "torso_chest_pitch_degree":
        u["torso_decoupled_chest_degree"] = ""
    elif node_id == "torso_twist_direction":
        u["torso_axial_twist_direction"] = ""
    elif node_id == "torso_twist_degree":
        u["torso_axial_twist_degree"] = ""
    elif node_id == "torso_chest_and_twist":
        u["torso_decoupled_chest"] = "none"
        u["torso_axial_twist"] = False
        u["torso_decoupled_chest_degree"] = ""
        u["torso_axial_twist_direction"] = ""
        u["torso_axial_twist_degree"] = ""
        u["shoulder_tilt_active"] = True
        u["_silenced_torso_twist"] = True
    elif node_id == "pelvis_orientation":
        u["_silenced_pelvis"] = True
        u["pelvis_lateral_tilt"] = False
        u["pelvis_tilt_strength"] = "none"
        u["pelvis_hip_cocked"] = None
        u["pelvis_pose_module"] = None
        u["pelvis_lateral_hike"] = False
    elif node_id in ("secondary_figure", "secondary_figure_detail"):
        u["secondary_figure_mode"] = "none"
        u["secondary_figure_clause"] = ""
    elif node_id == "camera_tilt_direction":
        # Upright camera is the silent condition.
        u["camera_tilt_direction"] = "none"
        u["camera_tilt_strength"] = "normal"
        u["camera_tilt_clause"] = ""
    elif node_id == "camera_tilt_strength":
        # Normal is the silent strength tier: keep direction, drop strength word.
        direction = state.get("camera_tilt_direction", "")
        u["camera_tilt_strength"] = "normal"
        u["camera_tilt_clause"] = (
            f"Dutch angle {direction}" if direction in ("clockwise", "counterclockwise") else ""
        )
    elif node_id == "composition_placement":
        u["off_center_slot"] = ""
        u["_silenced_comp_placement"] = True

    return u


# ============================================================================
# 3. STANDING LEG DETAILS: INWARD KNEES & THIGH-CROPPED LEG SHIFTS
# ============================================================================
def _augment_standing_leg_details(node: Dict[str, Any], state: Dict[str, Any]) -> Dict[str, Any]:
    vis = trees.compute_visibility_flags(state)
    flush_side = trees.is_flush_side_view(state)
    if flush_side:
        return node

    leg1, leg2 = trees.get_leg_pair_labels(state, "first")
    options: List[Dict[str, Any]] = list(node.get("options", []))
    existing_ids = {opt.get("id") for opt in options}

    def _add(opt_id: str, label: str, clause: str, skip_feet: bool = False) -> None:
        if opt_id not in existing_ids:
            existing_ids.add(opt_id)
            options.append({
                "id": opt_id,
                "label": label,
                "updates": {
                    "standing_leg_clause": clause,
                    "standing_trailing_leg_clause": "",
                    "skip_standing_foot_stance": skip_feet,
                },
            })

    if not vis["knees_visible"]:
        # Thigh-cropped / knees-cropped: unlock leg-shifted & inward-angled thigh/knee options
        for leg in (leg1, leg2):
            for direction in ("forward", "to the side", "backward"):
                # Preserve the old IDs; standing's forward option describes
                # an angle, while the lateral option describes a shift.
                d_key = direction.replace(" ", "_")
                standing = state.get("root_posture", "standing") == "standing"
                if standing and direction == "forward":
                    clause = f"The legs are at hip width, with the {leg} leg angled forward"
                    heading = "Thigh-Cropped Forward Angle"
                else:
                    wording = "outward" if standing and direction == "to the side" else direction
                    clause = f"The legs are at hip width, with the {leg} leg shifted {wording}"
                    heading = "Thigh-Cropped Shift"
                _add(
                    f"thigh_crop_shift_{leg}_{d_key}",
                    f"{heading}: {clause}.",
                    clause,
                    skip_feet=True,
                )
        for sp_id, sp_txt in [
            ("hip", "at hip width"),
            ("apart", "spread apart"),
            ("wide", "spread wide apart"),
        ]:
            clause_both = f"The legs are {sp_txt}, with the knees angled inward"
            _add(
                f"thigh_crop_knees_in_{sp_id}",
                f"Inward-Angled Knees (Both): {clause_both}.",
                clause_both,
                skip_feet=True,
            )
            for leg in (leg1, leg2):
                clause_one = f"The legs are {sp_txt}, with the {leg} knee angled inward"
                _add(
                    f"thigh_crop_knee_in_{sp_id}_{leg}",
                    f"Inward-Angled Knee ({leg.capitalize()}): {clause_one}.",
                    clause_one,
                    skip_feet=True,
                )
    else:
        # Full-body / knees-visible: general inward-angled knee options (bilateral & unilateral)
        for sp_id, sp_txt in [
            ("together", "held together"),
            ("loosely_together", "loosely held together"),
            ("hip", "at hip width"),
            ("apart", "spread apart"),
            ("wide", "spread wide apart"),
        ]:
            for bend_id, bend_txt in [
                ("straight", "straight"),
                ("slight", "slightly bent"),
                ("bent", "bent"),
            ]:
                if sp_id != "together":
                    clause_both = f"The legs are {sp_txt} and {bend_txt}, with the knees angled inward"
                    _add(
                        f"gen_knees_in_both_{sp_id}_{bend_id}",
                        f"Inward-Angled Knees (Both): {clause_both}.",
                        clause_both,
                    )
                for leg in (leg1, leg2):
                    clause_one = f"The legs are {sp_txt} and {bend_txt}, with the {leg} knee angled inward"
                    _add(
                        f"gen_knee_in_{leg}_{sp_id}_{bend_id}",
                        f"Inward-Angled Knee ({leg.capitalize()}): {clause_one}.",
                        clause_one,
                    )
            # Asymmetrical one leg straight, one leg bent with knee angled inward
            for b_leg, s_leg in [(leg1, leg2), (leg2, leg1)]:
                if sp_id != "together":
                    clause_asym = (
                        f"The legs are {sp_txt}, with the {b_leg} leg bent at the knee "
                        f"and angled inward and the {s_leg} leg straight"
                    )
                    _add(
                        f"gen_knee_in_asym_{b_leg}_{sp_id}",
                        f"Asymmetrical Inward Knee ({b_leg.capitalize()} bent inward, {s_leg} straight): {clause_asym}.",
                        clause_asym,
                    )

    node["options"] = options
    return node


# ============================================================================
# 4. WRAPPED NODE BUILDER (SILENT DEFAULT + AUGMENTATIONS)
# ============================================================================
_ORIG_GET_NODE = trees.get_node


def get_node_extended(node_id: Optional[str], state: dict) -> dict:
    if not node_id:
        node_id = "primary_framing"
    raw_node = _ORIG_GET_NODE(node_id, state)
    node = copy.deepcopy(raw_node)

    # Clear previous silent flag for this node on normal options so re-selecting works cleanly
    silent_flag = f"_silenced_{node_id}"
    for opt in node.get("options", []):
        if "updates" in opt and isinstance(opt["updates"], dict):
            opt["updates"].setdefault(silent_flag, False)
            if node_id in ("camera_azimuth_bracket", "camera_vertical_facing", "camera_azimuth_detail", "camera_longitudinal_side"):
                opt["updates"].setdefault("_silenced_camera_azimuth", False)
            elif node_id in ("camera_elevation_group", "camera_elevation_tier"):
                opt["updates"].setdefault("_silenced_camera_elevation", False)
            elif node_id.endswith("_leg_details"):
                opt["updates"].setdefault("_silenced_leg_config", False)
            elif node_id == "torso_pitch":
                opt["updates"].setdefault("_silenced_torso_pitch", False)
            elif node_id == "torso_lateral_and_arch":
                opt["updates"].setdefault("_silenced_torso_lat", False)
            elif node_id == "torso_slouch_arch":
                opt["updates"].setdefault("_silenced_torso_slouch_arch", False)
            elif node_id == "torso_chest_and_twist":
                opt["updates"].setdefault("_silenced_torso_twist", False)
            elif node_id == "pelvis_orientation":
                opt["updates"].setdefault("_silenced_pelvis", False)
            elif node_id == "composition_placement":
                opt["updates"].setdefault("_silenced_comp_placement", False)

    if node_id == "standing_leg_details":
        # These named modules have their own compact, framing-aware tiers;
        # do not append unrelated generic leg configurations.
        if state.get("standing_mode") not in ("leg_lift", "knee_lift", "hip_dip_straddle", "standing_split", "standing_l_split", "standing_carry"):
            node = _augment_standing_leg_details(node, state)
        if state.get("root_posture", "standing") == "standing":
            node["options"] = [o for o in node["options"] if not o["id"].startswith(("thigh_crop_knee_in_", "thigh_crop_knees_in_", "gen_knee_in_", "gen_knees_in_"))]
        # Re-organize AFTER augmentation so the appended shift/inward-knee options
        # get leg-side tags and their left/right variants pair up too.
        node["options"] = trees.organize_leg_pair_options(node["options"])
        # A module shortcut advances to that module's own mechanics. Ordinary
        # selections clear the transient route so they can continue normally.
        for opt in node["options"]:
            updates = opt.setdefault("updates", {})
            if "standing_leg_clause" in updates:
                # Augmented options and hidden legacy options must not inherit
                # degree markers from a previously selected leg configuration.
                updates.setdefault("standing_leg_degree_v2", False)
                updates.setdefault("standing_bend_degree_v2", "")
                updates.setdefault("standing_step_distance_v2", "")
                updates.setdefault("standing_base_lift_degree_v2", False)
            updates.setdefault("_standing_module_next", "")
            updates.setdefault("standing_base_lift_tier", "")
            updates.setdefault("standing_split_tier", "")
            updates.setdefault("standing_split_bend_active", False)
            updates.setdefault("standing_split_bend", "")
            updates.setdefault("standing_split_raised_bend", "")
            updates.setdefault("standing_split_torso_active", False)
            updates.setdefault("standing_split_torso_direction", "")
            updates.setdefault("standing_step_knee_active", False)
            updates.setdefault("standing_step_knee_bend", "")
            updates.setdefault("standing_thigh_cross_knee_active", False)
            updates.setdefault("standing_thigh_cross_knee_bend", "")
            updates.setdefault("standing_cross_tier_active", False)
            updates.setdefault("standing_cross_tier", "")
            updates.setdefault("standing_thigh_contact_active", False)
            updates.setdefault("standing_thigh_contact", "")
            updates.setdefault("standing_side_sway_flow", False)
            updates.setdefault("standing_side_sway_shift_side", "")
            updates.setdefault("standing_generic_flow", False)
            updates.setdefault("standing_generic_width", "")
            updates.setdefault("standing_generic_spread", "")
            updates.setdefault("standing_generic_detail", "")
            updates.setdefault("standing_generic_bend_degree", "")
            updates.setdefault("standing_generic_shift_degree", "")
            updates.setdefault("standing_generic_side", "")
            updates.setdefault("standing_generic_both_forward_flow", False)
            updates.setdefault("standing_generic_forward_degree", "")
            updates.setdefault("standing_generic_both_knee_bend", "")
            updates.setdefault("standing_step_thigh_active", False)
            updates.setdefault("standing_step_thigh_orientation", "")
            updates.setdefault("standing_knee_pop_thigh_active", False)
            updates.setdefault("standing_knee_pop_thigh_orientation", "")
            updates.setdefault("standing_stagger_active", state.get("root_posture", "standing") == "standing" and "standing_leg_clause" in updates)
            updates.setdefault("standing_stagger_tier", "")
            updates.setdefault("standing_stagger_side", "")
            if state.get("root_posture", "standing") == "standing":
                updates.setdefault("standing_side_sway_shift_tier", "none")

    # Inject universal Silent Default at index 0
    opts = node.get("options", [])
    if node_id not in ("pose_action", "hip_up_leg_visibility", "foreshortened_extent", "camera_vertical_facing", "kneeling_sit_type", "kneeling_feet_cross", "kneeling_upright_type", "kneeling_glute_arch_type", "kneeling_upright_menu", "kneeling_dog_menu", "kneeling_prop_menu", "sitting_overhang_archetype", "sitting_knee_pop_bend", "torso_chest_pitch_degree", "torso_twist_direction", "torso_twist_degree", "sitting_thigh_lift_cross_over", "sitting_thigh_lift_cross_depth", "sitting_leg_lift_detail", "sitting_leg_lift_thigh_cross", "sitting_leg_lift_thigh_cross_depth", "full_alignment", "sitting_hip_sit_detail", "sitting_hip_sit_thigh_angle", "sitting_hip_sit_thigh_angle_degree", "sitting_hip_sit_upper_knee", "sitting_hip_sit_lower_knee", "sitting_hip_sit_shin_direction", "crouching_knee_rotation_side", "sitting_overhang_view") and not trees._secondary_node_id(node_id) and not node_id.startswith("support_surface_group__") and (not opts or opts[0].get("id") != "__silent_default__"):
        silent_opt = {
            "id": "__silent_default__",
            "label": "🔇 Silent Default (Omit this step's clause from caption)",
            "updates": _build_silent_updates(node_id, state),
        }
        if node_id == "standing_distal_angle_tier":
            silent_opt["label"] = "Moderate angle (default)"
        if node_id == "sitting_half_tuck_thigh_crossing":
            silent_opt["label"] = "Silent"
        if node_id == "sitting_l_tuck_thigh_relation":
            silent_opt["label"] = "Silent"
        node["options"] = [silent_opt] + opts

    return trees._thigh_only_shift_node(node_id, state, trees._walking_node(node_id, state, trees._cropped_visible_leg_options(node_id, state, node)))


def get_step_definition_extended(step_id: Optional[str], state: dict) -> dict:
    return get_node_extended(step_id, state)


# ============================================================================
# 5. ALIGNED DAG ROUTER (MATCHES BLOCK 1 & BLOCK 2 STATE KEYS)
# ============================================================================
def _is_torso_omitted_ext(state: dict) -> bool:
    vis = trees.compute_visibility_flags(state)
    if not vis["torso_visible"]:
        return True
    arch = state.get("pose_archetype", "")
    if arch in ("glute_crest", "glute_crest_undershot"):
        return True
    framing = state.get("primary_framing", "")
    if state.get("root_posture") == "pelvic_undershot" and framing in (
        "Close-up",
        "Close-up framing",
        "Thigh-up",
        "Thigh-up framing",
        "Thigh-cropped framing",
        "Foreshortened thigh-cropped framing",
    ):
        return True
    return False


def _is_pelvis_omitted_ext(state: dict) -> bool:
    vis = trees.compute_visibility_flags(state)
    if not vis["pelvis_visible"]:
        return True
    arch = state.get("pose_archetype", "")
    if arch in ("glute_crest", "glute_crest_undershot"):
        return True
    framing = state.get("primary_framing", "")
    if state.get("root_posture") == "pelvic_undershot" and framing in (
        "Close-up",
        "Close-up framing",
        "Thigh-up",
        "Thigh-up framing",
        "Thigh-cropped framing",
        "Foreshortened thigh-cropped framing",
    ):
        return True
    return False


def _resolve_pelvis_or_next_ext(state: dict) -> str:
    # A full-alignment answer already fixed the pelvis silently (aligned with
    # the torso); the pelvic orientation pages must not ask for it again.
    if state.get("_full_alignment_shape_selected") or _is_pelvis_omitted_ext(state):
        return "secondary_figure"
    return "pelvis_orientation"


def _resolve_torso_or_next_ext(state: dict) -> str:
    if state.get("full_alignment"):
        return "secondary_figure"
    if not state.get("_full_alignment_asked", False):
        return "full_alignment"
    if not _is_torso_omitted_ext(state):
        if state.get("root_posture") == "sitting" and trees._sitting_recline_prefix(state) in ("semi-reclined", "fully reclined"):
            return "torso_recline_side_lean"
        return "torso_pitch"
    return _resolve_pelvis_or_next_ext(state)


def _resolve_post_arm_phase_entry_ext(state: dict) -> str:
    if trees._is_pose_action_step_enabled(state):
        return "pose_action"
    return _resolve_torso_or_next_ext(state)


def _resolve_post_leg_phase3_entry_ext(state: dict) -> str:
    if trees.is_footwear_eligible(state):
        return "footwear"
    return trees._resolve_arm_phase_entry(state)


def resolve_next_node_id_extended(current_node_id: Optional[str], state: dict) -> str:
    if not current_node_id:
        return "primary_framing"

    if (current_node_id == "sitting_ledge_menu" and state.get("pose_archetype") == "sitting_ledge_overhang"
            and not state.get("sitting_overhang_tier")):
        return "sitting_overhang_archetype"
    # Only a full overhang shows the under-thigh, so only it asks about separation.
    if current_node_id == "sitting_overhang_archetype" and state.get("sitting_overhang_tier") == "full":
        return "sitting_overhang_view"
    if current_node_id == "sitting_overhang_view":
        return "sitting_overhang_separation"
    if current_node_id in ("sitting_overhang_archetype", "sitting_overhang_separation"):
        return resolve_next_node_id_extended("sitting_ledge_menu", state)

    hover_next = trees.crouching_overhang_route(current_node_id, state)
    if hover_next:
        return hover_next

    surface_next = trees._surface_route(current_node_id, state)
    if surface_next:
        return surface_next
    origin = trees._surface_any_node_origin(current_node_id)
    if origin:
        return resolve_next_node_id_extended(origin, {**state, trees._surface_context_key(origin): ""})

    vis = trees.compute_visibility_flags(state)
    root = state.get("root_posture", "standing")
    arch = state.get("pose_archetype", "")

    # PHASE 1: UPSTREAM GATEKEEPERS
    if current_node_id == "primary_framing":
        if state.get("primary_framing") == "Upper body framing":
            return "camera_azimuth_bracket"
        if state.get("primary_framing") == "Foreshortened framing":
            return "foreshortened_extent"
        return "hip_up_leg_visibility" if state.get("primary_framing") == "Hip-up framing" and state.get("hip_up_ask_legs") else "secondary_crop"
    if current_node_id == "hip_up_leg_visibility":
        return "secondary_crop"
    # The upper-body framings never list cutoffs, so they go straight to the angle.
    if current_node_id == "foreshortened_extent":
        upper = state.get("primary_framing") == "Foreshortened upper body framing"
        return "camera_azimuth_bracket" if upper else "secondary_crop"
    secondary_next = trees._secondary_next(current_node_id, state)
    if secondary_next:
        return secondary_next
    if current_node_id == "camera_azimuth_bracket":
        bracket = state.get("azimuth_bracket", "")
        if bracket == "silenced":
            return "camera_elevation_group"
        # Block 1 brackets that require camera_azimuth_detail:
        if bracket in (
            "upright_front",
            "upright_side",
            "upright_rear",
            "upright_head_end",
            "upright_bottom_end",
            "upright_front_undershot",
            "side_lying_azimuth",
            "reclining_head_end",
            "reclining_broadside",
            "reclining_bottom_end",
            # Legacy fallback names:
            "angled_front",
            "angled_rear",
            "side_left",
            "side_right",
            "head_angled_overhead",
            "foot_angled_overhead",
            "head_low_angle",
            "foot_low_angle",
        ):
            return "camera_azimuth_detail"
        # Brackets that already lock camera_elevation:
        if bracket in (
            "nadir_override",
            "zenith_upright",
            "zenith_reclining",
            "nadir_below",
            "zenith_nadir_reclining",
        ):
            return "camera_vertical_facing"
        if trees._needs_camera_longitudinal_side(state):
            return "camera_longitudinal_side"
        return "camera_elevation_group"

    if current_node_id == "camera_vertical_facing":
        return "camera_azimuth_detail" if state.get("camera_vertical") and state.get("vertical_detail") else "camera_perspective"

    if current_node_id == "camera_azimuth_detail":
        if state.get("camera_vertical"):
            return "camera_perspective"  # Elevation is already top-down or bottom-up.
        bracket = state.get("azimuth_bracket", "")
        if bracket in (
            "upright_front_undershot",
            "nadir_override",
            "zenith_upright",
            "zenith_reclining",
            "head_angled_overhead",
            "foot_angled_overhead",
            "head_low_angle",
            "foot_low_angle",
        ) and state.get("camera_elevation"):
            return "camera_perspective"
        if trees._needs_camera_longitudinal_side(state):
            return "camera_longitudinal_side"
        return "camera_elevation_group"

    if current_node_id == "camera_longitudinal_side":
        return "camera_elevation_group"

    if current_node_id == "camera_elevation_group":
        eg = state.get("elevation_group", "")
        if eg in ("silenced", "eye_level"):
            return "camera_perspective"
        return "camera_elevation_tier"

    if current_node_id == "camera_elevation_tier":
        return "camera_perspective"

    if current_node_id == "camera_perspective":
        posture_entry_map = {
            "standing": "standing_archetype",
            "bending_over": "bending_over_archetype",
            "pelvic_undershot": "nadir_undershot_archetype",
            "crouching": "crouching_archetype",
            "kneeling": "kneeling_archetype",
            "sitting": "sitting_archetype",
            "straddling": "straddling_archetype",
            "lying_on_back": "lying_on_back_archetype",
            "lying_on_side": "lying_on_side_archetype",
            "lying_on_stomach": "lying_on_stomach_archetype",
        }
        return posture_entry_map.get(root, "standing_archetype")

    walking_next = trees._walking_route(current_node_id, state)
    if walking_next:
        return walking_next

    # PHASE 2: POSTURE-SPECIFIC NODES
    # 1. Standing
    if current_node_id == "standing_archetype":
        if trees._is_leg_config_omitted(state):
            return _resolve_post_leg_phase3_entry_ext(state)
        mode = state.get("standing_mode", "")
        if mode == "hip_cock_base":
            # This archetype already specifies hip-cock; the toggle has no
            # choices for this mode. Go straight to the leg configurations.
            return "standing_leg_details"
        if mode in ("propped_surface", "propped"):
            return "standing_propped_surface"
        return "standing_leg_details"

    if current_node_id == "standing_hip_cock_toggle":
        if (state.get("standing_mode") == "crossed_regime_4"
                and arch == "standing_cross_step"):
            if trees._standing_soft_thigh_press(state) and vis["feet_visible"]:
                return "standing_foot_stance"
            return "standing_distal_orientation" if root == "standing" and vis["legs_visible"] != "none" else _resolve_post_leg_phase3_entry_ext(state)
        if state.get("standing_mode") in ("propped_surface", "propped"):
            return "standing_propped_surface"
        return "standing_leg_details"

    if current_node_id == "standing_propped_surface":
        return "standing_leg_details"

    if current_node_id == "standing_split_torso_direction":
        return resolve_next_node_id_extended("standing_leg_details", {**state, "standing_split_torso_active": False})

    if current_node_id == "standing_split_bend":
        return _resolve_post_leg_phase3_entry_ext(state)

    if current_node_id == "standing_carry_separation":
        return _resolve_post_leg_phase3_entry_ext(state)

    if current_node_id == "standing_cross_tier":
        return resolve_next_node_id_extended("standing_leg_details", {**state, "_standing_cross_tier_suppressed": True})

    if current_node_id == "standing_thigh_cross_knee_bend":
        return resolve_next_node_id_extended("standing_leg_details", {**state, "standing_thigh_cross_knee_active": False, "_standing_cross_tier_suppressed": True})

    if current_node_id == "standing_step_knee_bend":
        return resolve_next_node_id_extended("standing_leg_details", {**state, "standing_step_knee_active": False})

    if current_node_id == "standing_step_thigh_orientation":
        return resolve_next_node_id_extended("standing_leg_details", {**state, "standing_step_knee_active": False, "standing_step_thigh_active": False})

    if current_node_id == "standing_knee_pop_thigh_orientation":
        return resolve_next_node_id_extended("standing_leg_details", {**state, "standing_knee_pop_thigh_active": False})

    if current_node_id == "standing_side_sway_shift":
        if state.get("standing_side_sway_shift_tier") in ("slightly outward", "outward", "wide outward"):
            return "standing_side_sway_side"
        return resolve_next_node_id_extended("standing_leg_details", {**state, "_sway_flow_suppressed": True})
    if current_node_id == "standing_side_sway_side":
        return resolve_next_node_id_extended("standing_leg_details", {**state, "_sway_flow_suppressed": True})

    if current_node_id == "standing_generic_width":
        return "standing_generic_detail"
    if current_node_id == "standing_generic_detail":
        detail = state.get("standing_generic_detail", "")
        if (detail == "both_forward" and state.get("standing_mode") == "flush_wall_lean"
                and all(trees._generic_visible_side(state, side, "knee") for side in trees.get_leg_pair_labels(state))):
            return "standing_flush_knee_bend"
        if detail == "both_forward" and trees._generic_both_forward_active(state):
            return "standing_generic_forward_degree"
        if detail == "shift":
            return "standing_generic_shift"
        if detail == "one_bent":
            return "standing_generic_bend"
        if detail in ("forward", "forward_bent", "backward", "overlap"):
            return "standing_generic_side"
        return resolve_next_node_id_extended("standing_leg_details", {**state, "_standing_generic_suppressed": True})
    if current_node_id == "standing_generic_forward_degree":
        if trees._generic_both_knees_visible(state):
            return "standing_generic_both_knee_bend"
        return resolve_next_node_id_extended("standing_leg_details", {**state, "_standing_generic_suppressed": True})
    if current_node_id == "standing_generic_both_knee_bend":
        return resolve_next_node_id_extended("standing_leg_details", {**state, "_standing_generic_suppressed": True})
    if current_node_id == "standing_flush_knee_bend":
        return resolve_next_node_id_extended("standing_leg_details", {**state, "_standing_generic_suppressed": True})
    if current_node_id in ("standing_generic_shift", "standing_generic_bend"):
        return "standing_generic_side"
    if current_node_id == "standing_generic_side":
        if state.get("standing_generic_side") == "both" and state.get("standing_generic_detail") in ("forward", "forward_bent"):
            if state.get("standing_mode") == "flush_wall_lean":
                if all(trees._generic_visible_side(state, side, "knee") for side in trees.get_leg_pair_labels(state)):
                    return "standing_flush_knee_bend"
            elif trees._generic_both_forward_active(state):
                return "standing_generic_forward_degree"
        return resolve_next_node_id_extended("standing_leg_details", {**state, "_standing_generic_suppressed": True})

    if current_node_id == "standing_thigh_contact":
        return resolve_next_node_id_extended("standing_leg_details", {**state, "standing_stagger_active": False,
            "_standing_thigh_contact_suppressed": True, "_standing_generic_suppressed": True})

    if current_node_id in ("standing_stagger", "standing_stagger_side"):
        if current_node_id == "standing_stagger" and state.get("standing_stagger_tier") in trees._STANDING_STAGGER_LABELS:
            return "standing_stagger_side"
        return resolve_next_node_id_extended("standing_leg_details", {**state, "standing_stagger_active": False,
            "standing_knee_pop_thigh_active": False, "standing_step_knee_active": False, "standing_step_thigh_active": False,
            "standing_split_bend_active": False, "standing_thigh_cross_knee_active": False, "_standing_cross_tier_suppressed": True, "_standing_generic_suppressed": True, "_sway_flow_suppressed": True})

    if current_node_id == "standing_leg_details":
        if (root == "standing" and state.get("standing_mode") == "side_sway"
                and state.get("standing_side_sway_flow") and not state.get("_sway_flow_suppressed") and not state.get("_silenced_leg_config")):
            return "standing_side_sway_shift"
        module_next = state.get("_standing_module_next", "")
        if module_next in ("standing_leg_details", "standing_propped_surface"):
            return module_next
        if state.get("standing_mode") == "standing_carry" and root == "standing":
            return "standing_carry_separation"
        if state.get("standing_mode") in ("standing_split", "standing_l_split") and root == "standing":
            if trees._standing_split_torso_visible(state):
                return "standing_split_torso_direction"
            if trees._standing_split_knee_visible(state, "raised") or trees._standing_split_knee_visible(state, "supporting"):
                return "standing_split_bend"
            return _resolve_post_leg_phase3_entry_ext(state)
        if trees._generic_standing_active(state) and not state.get("_standing_generic_suppressed"):
            return "standing_generic_width" if state.get("standing_generic_width") == "spread" else "standing_generic_detail"
        if trees._standing_cross_tier_context(state)[0]:
            return "standing_cross_tier"
        if trees._standing_thigh_cross_knee_target(state):
            return "standing_thigh_cross_knee_bend"
        if trees._needs_standing_knee_pop_thigh(state):
            return "standing_knee_pop_thigh_orientation"
        if trees._needs_standing_step_knee(state):
            return "standing_step_knee_bend"
        if trees._needs_standing_step_thigh(state):
            return "standing_step_thigh_orientation"
        if trees._needs_standing_stagger(state):
            return "standing_stagger"
        if trees._needs_standing_thigh_contact(state):
            return "standing_thigh_contact"
        if (not state.get("standing_pelvis_posthoc")
                and state.get("standing_mode") == "crossed_regime_4"
                and arch == "standing_cross_step"
                and not state.get("_silenced_leg_config", False)):
            return "standing_hip_cock_toggle"
        if (
            vis["feet_visible"]
            and (not state.get("skip_standing_foot_stance", False) or trees._standing_soft_thigh_press(state))
            and not state.get("_silenced_leg_config", False)
            and root in ("standing", "bending_over")
        ):
            return "standing_foot_stance"
        if root == "standing" and vis["legs_visible"] != "none" and not state.get("_silenced_leg_config", False):
            return "standing_distal_orientation"
        return _resolve_post_leg_phase3_entry_ext(state)

    if current_node_id == "standing_foot_stance":
        return "standing_distal_orientation" if root == "standing" else _resolve_post_leg_phase3_entry_ext(state)

    if current_node_id == "standing_distal_orientation":
        if trees._standing_has_distal_angle(state):
            return "standing_distal_angle_tier"
        return "standing_lift_height" if trees._needs_standing_lift_height(state) else _resolve_post_leg_phase3_entry_ext(state)

    if current_node_id == "standing_distal_angle_tier":
        return "standing_lift_height" if trees._needs_standing_lift_height(state) else _resolve_post_leg_phase3_entry_ext(state)

    if current_node_id == "standing_lift_height":
        return _resolve_post_leg_phase3_entry_ext(state)

    # 2. Bending Over
    if current_node_id == "bending_over_archetype":
        if state.get("bending_over_needs_legs", True) and not trees._is_leg_config_omitted(state):
            return "standing_leg_details"
        return _resolve_post_leg_phase3_entry_ext(state)

    # 3. Pelvic Undershot
    if current_node_id == "nadir_undershot_archetype":
        if vis["knees_visible"] and not trees._is_leg_config_omitted(state):
            return "standing_leg_details"
        return _resolve_post_leg_phase3_entry_ext(state)

    # 4. Crouching
    if (current_node_id or "").startswith("crouching_"):
        return trees.crouching_next_node(current_node_id, state) or _resolve_post_leg_phase3_entry_ext(state)

    # 5. Kneeling
    if current_node_id == "kneeling_archetype" and trees.kneel_menu_page(state):
        return trees.kneel_menu_page(state)

    if (current_node_id == "kneeling_archetype" or current_node_id in trees.KNEEL_MENU_PAGES) and trees.kneel_group_page(state.get("pose_archetype")):
        return trees.kneel_group_page(state.get("pose_archetype"))

    if trees.is_kneel_page(current_node_id):
        if trees._is_leg_config_omitted(state) or state.get("kneeling_category") in ("cropped", "glute_crest"):
            return _resolve_post_leg_phase3_entry_ext(state)
        return "kneeling_leg_details"

    if current_node_id == "kneeling_leg_details" and trees._heel_sit_feet_asked(state):
        return "kneeling_feet_cross"

    if current_node_id in ("kneeling_leg_details", "kneeling_feet_cross"):
        if (
            vis["shins_visible"]
            and not state.get("kneeling_skip_shins", False)
            and not state.get("_silenced_leg_config", False)
        ):
            return "kneeling_shin_details"
        return _resolve_post_leg_phase3_entry_ext(state)

    if current_node_id == "kneeling_shin_details":
        return _resolve_post_leg_phase3_entry_ext(state)

    # 6. Sitting
    if current_node_id == "sitting_archetype" and trees.is_ledge_menu_pose(state):
        return "sitting_ledge_menu"
    if current_node_id in ("sitting_archetype", "sitting_ledge_menu"):
        if arch in ("sitting_straddling", "straddling"):
            return "straddling_archetype"
        if trees._is_knee_pop_ass_sit(state):
            return trees._raw_sitting_leg_entry(state, _resolve_post_leg_phase3_entry_ext)
        if arch == "sitting_rear_braced" and state.get("sitting_rear_braced_flow"):
            return "sitting_knee_up_module" if state.get("sitting_knee_pop_flow") else "sitting_rear_brace"
        if arch in ("sitting_ledge_overhang", "sitting_ledge_hover") or arch == "sitting_glute_shelf" and (
                trees._is_ledge_sit(state) or "lap-dance" in state.get("sitting_base_text", "")):
            return _resolve_post_leg_phase3_entry_ext(state)
        if state.get("sitting_recline_flow") and arch in trees._SITTING_NAMED_RECLINE_MODULES:
            return "sitting_recline"
        if arch in (
            "sitting_standard",
            "sitting_perch_sit",
            "sitting_crossed",
            "sitting_glute_shelf",
            "sitting_thigh_lift",
            "sitting_hip_sit",
            "sitting_tilted_v",
            "sitting_l_tuck",
            "sitting_half_tuck",
            "sitting_leg_lift",
            "sitting_high_cross",
        ):
            return "sitting_surface"
        if trees._is_leg_config_omitted(state):
            return _resolve_post_leg_phase3_entry_ext(state)
        return trees._resolve_sitting_post_surface_leg_entry(state, _resolve_post_leg_phase3_entry_ext)

    if current_node_id == "pelvis_leg_regime":
        if root == "lying_on_back":
            return "lying_on_back_leg_details"
        if root == "lying_on_stomach":
            return "lying_on_stomach_leg_details"
        return trees._raw_sitting_leg_entry(state, _resolve_post_leg_phase3_entry_ext)

    if current_node_id == "sitting_recline":
        return "sitting_surface"

    if current_node_id in ("sitting_rear_brace", "sitting_knee_up_module"):
        return "sitting_surface"

    if current_node_id == "sitting_rear_braced_module":
        return "sitting_surface"

    if current_node_id == "sitting_surface":
        if trees._sitting_seat_height_eligible(state):
            return "sitting_seat_height"
        return trees._resolve_sitting_post_surface_leg_entry(state, _resolve_post_leg_phase3_entry_ext)

    if current_node_id == "sitting_seat_height":
        return trees._resolve_sitting_post_surface_leg_entry(state, _resolve_post_leg_phase3_entry_ext)

    if current_node_id == "sitting_lift_count":
        cnt = state.get("sitting_lift_count", "both")
        if cnt == "single_side_hip":
            return "sitting_leg_details"
        if cnt == "single":
            return "sitting_lift_side"
        return "sitting_thigh_lift_spacing" if arch == "sitting_thigh_lift" else "sitting_leg_lift_detail"

    if current_node_id == "sitting_lift_side":
        if arch == "sitting_thigh_lift":
            return "sitting_thigh_lift_angle"
        return "sitting_leg_lift_detail"

    def _thigh_lift_next_after_detail():
        if arch == "sitting_thigh_lift" and trees.compute_visibility_flags(state)["legs_visible"] != "none":
            return "sitting_thigh_lift_cross_over"
        return trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)

    thigh_lift_flow = {
        "sitting_thigh_lift_spacing": "sitting_thigh_lift_angle",
        "sitting_thigh_lift_angle": "sitting_thigh_lift_direction",
        "sitting_thigh_lift_direction": "sitting_thigh_lift_bend",
        "sitting_thigh_lift_bend": "sitting_thigh_lift_shin",
        "sitting_thigh_lift_shin": "sitting_thigh_lift_other_leg",
        "sitting_thigh_lift_other_leg": "sitting_thigh_lift_other_shin_direction",
        "sitting_thigh_lift_other_shin_direction": "sitting_thigh_lift_other_shin_degree",
        "sitting_thigh_lift_other_shin_degree": "sitting_thigh_lift_other_thigh",
        "sitting_thigh_lift_other_thigh": "sitting_thigh_lift_other_thigh_direction",
        "sitting_thigh_lift_other_thigh_direction": "sitting_thigh_lift_other_thigh_degree",
    }
    if current_node_id in thigh_lift_flow:
        if current_node_id == "sitting_thigh_lift_bend" and state.get("sitting_lift_count") == "single":
            return "sitting_thigh_lift_other_leg"
        if current_node_id == "sitting_thigh_lift_direction" and not trees.compute_visibility_flags(state)["knees_visible"]:
            return "sitting_thigh_lift_other_thigh" if state.get("sitting_lift_count") == "single" else _thigh_lift_next_after_detail()
        if current_node_id in ("sitting_thigh_lift_bend", "sitting_thigh_lift_shin") and not trees.compute_visibility_flags(state)["knees_visible"]:
            return "sitting_thigh_lift_other_thigh" if state.get("sitting_lift_count") == "single" else _thigh_lift_next_after_detail()
        if current_node_id == "sitting_thigh_lift_shin" and state.get("sitting_lift_count") == "both":
            return _thigh_lift_next_after_detail()
        if current_node_id == "sitting_thigh_lift_other_leg" and state.get("sitting_thigh_lift_other_leg", "seated") != "seated":
            return _thigh_lift_next_after_detail()
        if current_node_id == "sitting_thigh_lift_other_shin_direction":
            if state.get("sitting_thigh_lift_other_shin_direction", "vertical") == "vertical":
                return "sitting_thigh_lift_other_thigh"
        if current_node_id == "sitting_thigh_lift_other_thigh_direction":
            if state.get("sitting_thigh_lift_other_thigh_direction", "neutral") != "outward":
                return _thigh_lift_next_after_detail()
        return thigh_lift_flow[current_node_id]

    if current_node_id in ("sitting_thigh_lift_detail", "sitting_thigh_lift_other_thigh_degree"):
        return _thigh_lift_next_after_detail() if arch == "sitting_thigh_lift" else trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)
    if current_node_id == "sitting_leg_lift_detail":
        if arch == "sitting_leg_lift" and state.get("sitting_lift_count", "both") == "both":
            return "sitting_stagger"
        return "sitting_leg_lift_thigh_cross" if arch == "sitting_leg_lift" else trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)
    if current_node_id == "sitting_leg_lift_thigh_cross":
        if state.get("sitting_leg_lift_thigh_cross_over") not in (None, "", "none"):
            return "sitting_leg_lift_thigh_cross_depth"
        return trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)
    if current_node_id == "sitting_leg_lift_thigh_cross_depth":
        return trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)

    if current_node_id == "sitting_thigh_lift_cross_over":
        if state.get("sitting_thigh_lift_cross_over") not in (None, "", "none"):
            return "sitting_thigh_lift_cross_depth"
        return trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)

    if current_node_id == "sitting_thigh_lift_cross_depth":
        return trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)

    if current_node_id == "sitting_knee_pop_side" and trees.compute_visibility_flags(state)["knees_visible"]:
        return "sitting_knee_pop_bend"

    if current_node_id in ("sitting_knee_pop_side", "sitting_knee_pop_bend"):
        if state.get("sitting_rear_braced_module") == "knee-pop":
            return "sitting_knee_pop_detail"
        return trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)

    if current_node_id == "sitting_knee_pop_detail":
        return trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)

    spread_flow = {
        "sitting_spread_width": "sitting_spread_thigh_pitch",
        "sitting_spread_thigh_pitch": "sitting_spread_thigh_pitch_degree",
        "sitting_spread_thigh_pitch_degree": "sitting_spread_thigh_abduction",
        "sitting_spread_thigh_abduction": "sitting_spread_bend",
        "sitting_spread_bend": "sitting_spread_shin",
        "sitting_spread_shin": "sitting_spread_shin_degree",
    }
    if current_node_id in spread_flow:
        vis = trees.compute_visibility_flags(state)
        if current_node_id == "sitting_spread_thigh_pitch":
            return ("sitting_spread_thigh_pitch_degree" if state.get("sitting_spread_thigh_pitch") == "upward"
                    else "sitting_spread_thigh_abduction")
        if current_node_id == "sitting_spread_thigh_abduction" and not vis["knees_visible"]:
            return "sitting_spread_shin" if vis["shins_visible"] else trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)
        if current_node_id == "sitting_spread_bend":
            if (not vis["knees_visible"] or not vis["shins_visible"]
                    or state.get("sitting_spread_bend") == "straight"):
                return trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)
        if current_node_id == "sitting_spread_shin" and state.get("sitting_spread_shin") == "vertical":
            return trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)
        return spread_flow[current_node_id]

    if current_node_id in ("sitting_spread_shin_degree", "sitting_spread_detail"):
        return trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)

    if current_node_id == "sitting_splay_mode":
        return "sitting_splay_side" if state.get("sitting_splay_mode") == "asymmetrical" else "sitting_splay_thigh_spacing"

    if current_node_id == "sitting_splay_side":
        return "sitting_splay_thigh_spacing"

    if current_node_id == "sitting_splay_thigh_spacing":
        return "sitting_splay_thigh_angle"

    if current_node_id == "sitting_splay_thigh_angle":
        if state.get("sitting_splay_mode") == "asymmetrical":
            return "sitting_splay_pattern"
        if trees.compute_visibility_flags(state)["feet_visible"]:
            return "sitting_splay_foot_width"
        return "sitting_splay_degree"

    if current_node_id == "sitting_splay_pattern":
        if state.get("sitting_splay_pattern") == "unseen":
            return trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)
        if state.get("sitting_splay_pattern") == "one_vertical":
            return "sitting_splay_vertical_side"
        if trees.compute_visibility_flags(state)["feet_visible"]:
            if state.get("sitting_splay_mode") == "asymmetrical" and trees.compute_visibility_flags(state)["knees_visible"]:
                return "sitting_splay_knee_rotation"
            return "sitting_splay_foot_width"
        return "sitting_splay_degree"

    if current_node_id == "sitting_splay_vertical_side":
        if trees.compute_visibility_flags(state)["feet_visible"]:
            return "sitting_splay_knee_rotation" if state.get("sitting_splay_mode") == "asymmetrical" and trees.compute_visibility_flags(state)["knees_visible"] else "sitting_splay_foot_width"
        return "sitting_splay_degree"

    if current_node_id == "sitting_splay_foot_width":
        return trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)

    if current_node_id in ("sitting_splay_degree", "sitting_splay_knee_rotation", "sitting_splay_detail"):
        if current_node_id == "sitting_splay_degree" and state.get("sitting_splay_mode") == "asymmetrical" and trees.compute_visibility_flags(state)["knees_visible"]:
            return "sitting_splay_knee_rotation"
        if current_node_id == "sitting_splay_knee_rotation" and trees.compute_visibility_flags(state)["feet_visible"]:
            return "sitting_splay_foot_width"
        return trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)

    m_spread_flow = {
        "sitting_m_spread_width": "sitting_m_spread_thigh_pitch",
        "sitting_m_spread_thigh_pitch": "sitting_m_spread_thigh_abduction",
        "sitting_m_spread_thigh_abduction": "sitting_m_spread_bend",
        "sitting_m_spread_bend": "sitting_m_spread_shin",
        "sitting_m_spread_shin": "sitting_m_spread_shin_degree",
    }
    if current_node_id in m_spread_flow:
        visibility = trees.compute_visibility_flags(state)
        if current_node_id == "sitting_m_spread_thigh_abduction" and not visibility["knees_visible"]:
            return "sitting_m_spread_shin" if visibility["shins_visible"] else trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)
        if current_node_id == "sitting_m_spread_bend" and (
            not visibility["knees_visible"] or not visibility["shins_visible"]
            or state.get("sitting_m_spread_bend") == "straight"):
            return trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)
        if current_node_id == "sitting_m_spread_shin" and state.get("sitting_m_spread_shin") == "vertical":
            return trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)
        return m_spread_flow[current_node_id]
    if current_node_id in ("sitting_m_spread_shin_degree", "sitting_m_spread_detail"):
        return trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)

    if current_node_id == "sitting_hip_sit_detail":
        return "sitting_hip_sit_thigh_angle"
    if current_node_id == "sitting_hip_sit_thigh_angle":
        if state.get("sitting_hip_sit_thigh_angle") == "downward":
            return "sitting_hip_sit_thigh_angle_degree"
        vis = trees.compute_visibility_flags(state)
        if vis["knees_visible"]:
            return "sitting_hip_sit_upper_knee"
        return "sitting_hip_sit_shin_direction" if vis["shins_visible"] else trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)
    if current_node_id == "sitting_hip_sit_thigh_angle_degree":
        vis = trees.compute_visibility_flags(state)
        if vis["knees_visible"]:
            return "sitting_hip_sit_upper_knee"
        return "sitting_hip_sit_shin_direction" if vis["shins_visible"] else trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)
    if current_node_id == "sitting_hip_sit_upper_knee":
        return "sitting_hip_sit_lower_knee"
    if current_node_id == "sitting_hip_sit_lower_knee":
        return "sitting_hip_sit_shin_direction" if trees.compute_visibility_flags(state)["shins_visible"] else trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)
    if current_node_id == "sitting_hip_sit_shin_direction":
        return trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)

    if current_node_id == "sitting_perch_sit_detail":
        return trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)

    if current_node_id == "sitting_tilted_v_side":
        return "sitting_tilted_v_width"

    if current_node_id == "sitting_tilted_v_width":
        return "sitting_tilted_v_thigh"

    if current_node_id == "sitting_tilted_v_thigh":
        return "sitting_tilted_v_direction"

    if current_node_id == "sitting_tilted_v_direction":
        return "sitting_tilted_v_detail"

    if current_node_id == "sitting_tilted_v_detail":
        if trees.compute_visibility_flags(state)["knees_visible"]:
            return "sitting_tilted_v_lower_direction"
        return trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)

    if current_node_id == "sitting_tilted_v_lower_direction":
        return "sitting_tilted_v_lower"

    if current_node_id == "sitting_tilted_v_lower":
        return trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)

    if current_node_id == "sitting_tilted_v_feet":
        return _resolve_post_leg_phase3_entry_ext(state)

    if current_node_id == "sitting_knee_rotation":
        if trees._sitting_has_knee_rotation(state):
            return "sitting_knee_rotation_tier"
        if trees._sitting_stagger_eligible(state):
            return "sitting_stagger"
        if trees._sitting_foot_stance_eligible(state):
            return "sitting_foot_stance"
        return _resolve_post_leg_phase3_entry_ext(state)

    if current_node_id == "sitting_knee_rotation_tier":
        if trees._sitting_stagger_eligible(state):
            return "sitting_stagger"
        if trees._sitting_foot_stance_eligible(state):
            return "sitting_foot_stance"
        return _resolve_post_leg_phase3_entry_ext(state)

    if current_node_id == "sitting_stagger":
        if arch == "sitting_leg_lift" and state.get("sitting_stagger_tier") not in trees._STANDING_STAGGER_LABELS:
            return "sitting_leg_lift_thigh_cross"
        if state.get("sitting_stagger_tier") in trees._STANDING_STAGGER_LABELS:
            return "sitting_stagger_side"
        if trees._sitting_foot_stance_eligible(state):
            return "sitting_foot_stance"
        return _resolve_post_leg_phase3_entry_ext(state)

    if current_node_id == "sitting_stagger_side":
        if arch == "sitting_leg_lift":
            return "sitting_leg_lift_thigh_cross"
        if trees._sitting_foot_stance_eligible(state):
            return "sitting_foot_stance"
        return _resolve_post_leg_phase3_entry_ext(state)

    if current_node_id == "sitting_foot_stance":
        if trees._sitting_foot_needs_lower_cross_tier(state):
            return "sitting_lower_cross_tier"
        if trees._sitting_foot_needs_side(state):
            return "sitting_foot_side"
        return _resolve_post_leg_phase3_entry_ext(state)

    if current_node_id == "sitting_lower_cross_tier":
        if trees._sitting_foot_needs_side(state):
            return "sitting_foot_side"
        return _resolve_post_leg_phase3_entry_ext(state)

    if current_node_id == "sitting_foot_side":
        return _resolve_post_leg_phase3_entry_ext(state)

    if current_node_id == "sitting_crossed_over_leg":
        return "sitting_crossed_module"

    if current_node_id == "sitting_crossed_module":
        # Recline is selected through torso orientation, not a crossed-leg
        # recline selector.
        return "sitting_crossed_knee_gap"

    if current_node_id == "sitting_crossed_recline":
        return "sitting_crossed_knee_gap"

    if current_node_id == "sitting_crossed_knee_gap":
        base_mod, _ = trees._split_sitting_crossed_module(state.get("sitting_crossed_module", ""))
        if trees._sitting_crossed_lower_legs_cropped(state):
            return "sitting_crossed_thigh_pitch"
        if base_mod in ("leg-hook cross", "leg-hook under-thigh cross"):
            return "sitting_crossed_under_shin"
        if trees.compute_visibility_flags(state)["feet_visible"]:
            return "sitting_crossed_under_leg"
        return "sitting_crossed_under_shin"

    if current_node_id == "sitting_crossed_thigh_pitch":
        return _resolve_post_leg_phase3_entry_ext(state)

    if current_node_id == "sitting_crossed_under_leg":
        if state.get("sitting_crossed_under_state") == "unseen":
            return "sitting_crossed_over_shin"
        return "sitting_crossed_under_shin"

    if current_node_id == "sitting_crossed_under_shin":
        return "sitting_crossed_over_shin"

    if current_node_id == "sitting_crossed_over_shin":
        if trees.compute_visibility_flags(state)["feet_visible"] and state.get("sitting_crossed_over_shin") != "hooked_ankle":
            return "sitting_crossed_over_foot"
        return _resolve_post_leg_phase3_entry_ext(state)

    if current_node_id == "sitting_crossed_over_foot":
        return _resolve_post_leg_phase3_entry_ext(state)

    if current_node_id == "sitting_l_tuck_thigh_fold":
        return "sitting_l_tuck_thigh_relation"
    if current_node_id == "sitting_l_tuck_thigh_relation":
        return "sitting_l_tuck_thigh_occlusion"
    if current_node_id == "sitting_l_tuck_cross_depth":
        return "sitting_l_tuck_thigh_occlusion"
    if current_node_id == "sitting_l_tuck_thigh_occlusion":
        return "sitting_l_tuck_knee_bend"
    if current_node_id == "sitting_l_tuck_knee_bend":
        return "sitting_l_tuck_shin_relation"
    if current_node_id == "sitting_l_tuck_shin_relation":
        return trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)

    if current_node_id == "sitting_half_tuck_thigh_angle":
        return "sitting_half_tuck_thigh_crossing"
    if current_node_id == "sitting_half_tuck_thigh_crossing":
        return "sitting_half_tuck_thigh_occlusion"
    if current_node_id == "sitting_half_tuck_cross_depth":
        return "sitting_half_tuck_thigh_occlusion"
    if current_node_id == "sitting_half_tuck_thigh_occlusion":
        return "sitting_half_tuck_knee_bend"
    if current_node_id == "sitting_half_tuck_knee_bend":
        return ("sitting_half_tuck_shin_visibility"
                if trees.compute_visibility_flags(state)["shins_visible"]
                else trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext))
    if current_node_id == "sitting_half_tuck_shin_visibility":
        return trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)

    if current_node_id == "sitting_leg_details":
        if state.get("sitting_crossed_flow"):
            return "sitting_crossed_over_leg"
        return trees._resolve_sitting_post_leg_entry(state, _resolve_post_leg_phase3_entry_ext)

    # 7. Straddling
    if current_node_id == "straddling_archetype":
        if trees._is_leg_config_omitted(state):
            return _resolve_post_leg_phase3_entry_ext(state)
        return "straddling_leg_details"

    if current_node_id == "straddling_leg_details":
        return _resolve_post_leg_phase3_entry_ext(state)

    # 8. Lying on Back
    if current_node_id == "lying_on_back_archetype":
        if trees._is_leg_config_omitted(state):
            return _resolve_post_leg_phase3_entry_ext(state)
        if trees._needs_pelvis_leg_regime(state):
            return "pelvis_leg_regime"
        return "lying_on_back_leg_details"

    if current_node_id == "lying_on_back_leg_details":
        return _resolve_post_leg_phase3_entry_ext(state)

    # 9. Lying on Side
    if current_node_id == "lying_on_side_archetype":
        if trees._is_leg_config_omitted(state):
            return _resolve_post_leg_phase3_entry_ext(state)
        return "lying_on_side_leg_details"

    if current_node_id == "lying_on_side_leg_details":
        return _resolve_post_leg_phase3_entry_ext(state)

    # 10. Lying on Stomach
    if current_node_id == "lying_on_stomach_archetype":
        if trees._is_leg_config_omitted(state):
            return _resolve_post_leg_phase3_entry_ext(state)
        if trees._needs_pelvis_leg_regime(state):
            return "pelvis_leg_regime"
        return "lying_on_stomach_leg_details"

    if current_node_id == "lying_on_stomach_leg_details":
        return _resolve_post_leg_phase3_entry_ext(state)

    # PHASE 3 & 4: SHARED ORTHOGONAL NODES & COMPOSITION
    if current_node_id == "footwear":
        if state.get("propped_on_toes") and not trees._toe_support_side_already_known(state):
            return "toe_support_side"
        return trees._resolve_arm_phase_entry(state)
    if current_node_id == "toe_support_side":
        return trees._resolve_arm_phase_entry(state)
    if current_node_id == "arm_configuration":
        if trees._is_leg_config_omitted(state):
            return _resolve_post_arm_phase_entry_ext(state)
        return "arm_limb_holding"
    if current_node_id == "arm_limb_holding":
        return _resolve_post_arm_phase_entry_ext(state)
    if current_node_id == "pose_action":
        return _resolve_torso_or_next_ext(state)
    if current_node_id == "full_alignment":
        if state.get("full_alignment"):
            return "secondary_figure"
        state["_full_alignment_asked"] = True
        if not _is_torso_omitted_ext(state):
            if state.get("root_posture") == "sitting" and trees._sitting_recline_prefix(state) in ("semi-reclined", "fully reclined"):
                return "torso_recline_side_lean"
            return "torso_pitch"
        return _resolve_pelvis_or_next_ext(state)
    if current_node_id == "torso_pitch":
        if state.get("torso_sideways_pair_flow"):
            return "torso_pitch_sideways_pair_tier"
        if trees._needs_side_support_choice(state):
            return "torso_side_support"
        if state.get("torso_lean_pending"):
            return "torso_lean_degree"
        if state.get("torso_bent_laterally") and not state.get("torso_lateral_bend_degree"):
            return "torso_lateral_bend_degree"
        if trees._needs_torso_support_flow(state):
            return "torso_support_type"
        return trees._torso_slouch_arch_next(state)
    if current_node_id == "torso_side_support":
        return trees._torso_slouch_arch_next(state)
    if current_node_id == "torso_recline_side_lean":
        return "torso_support_type" if trees._needs_torso_support_flow(state) else trees._torso_slouch_arch_next(state)
    if current_node_id == "torso_pitch_sideways_pair_tier":
        if state.get("torso_pair_sagittal_pending"):
            return "torso_pitch_pair_sagittal_lean_degree"
        return "torso_pitch_sideways_degree"
    if current_node_id == "torso_pitch_pair_sagittal_lean_degree":
        return "torso_pitch_sideways_degree"
    if current_node_id == "torso_pitch_sideways_degree":
        return "torso_support_type" if trees._needs_torso_support_flow(state) else trees._torso_slouch_arch_next(state)
    support_next = trees._resolve_torso_support_next(current_node_id, state)
    if support_next is not None:
        return trees._torso_slouch_arch_next(state) if support_next == "torso_slouch_arch" else support_next
    if current_node_id == "torso_slouch_arch":
        return "torso_chest_and_twist"
    if current_node_id == "torso_chest_and_twist":
        return (trees._torso_chest_twist_detail_entry(state)
                or ("shoulder_tilt" if trees._needs_shoulder_tilt(state) else _resolve_pelvis_or_next_ext(state)))
    if current_node_id == "torso_chest_pitch_degree":
        if state.get("torso_axial_twist") and not state.get("_silenced_torso_twist"):
            return "torso_twist_direction"
        return "shoulder_tilt" if trees._needs_shoulder_tilt(state) else _resolve_pelvis_or_next_ext(state)
    if current_node_id == "torso_twist_direction":
        return "torso_twist_degree"
    if current_node_id == "torso_twist_degree":
        return ("shoulder_tilt" if trees._needs_shoulder_tilt(state)
                else _resolve_pelvis_or_next_ext(state))
    if current_node_id == "shoulder_tilt":
        return _resolve_pelvis_or_next_ext(state)
    if current_node_id == "pelvis_orientation":
        return "secondary_figure"
    if current_node_id == "secondary_figure":
        if state.get("secondary_figure_mode") == "rule_b":
            return "secondary_figure_detail"
        return "camera_tilt_direction"
    if current_node_id == "secondary_figure_detail":
        return "camera_tilt_direction"
    if current_node_id == "camera_tilt_direction":
        if state.get("camera_tilt_direction") in ("clockwise", "counterclockwise"):
            return "camera_tilt_strength"
        return "composition_placement"
    if current_node_id == "camera_tilt_strength":
        return "composition_placement"
    if current_node_id == "composition_placement":
        return "DONE"
    return "DONE"


def get_next_step_extended(current_step: Optional[str], state: dict) -> str:
    return resolve_next_node_id_extended(current_step, state)


# ============================================================================
# 6. DETERMINISTIC COMPILER (ALIGNED WITH BLOCK 1 & BLOCK 2 STATE KEYS)
# ============================================================================
def _inject_heels_into_base(raw_base: str, heels_str: str) -> str:
    if not heels_str or "in high heels" in raw_base:
        return raw_base
    if "," in raw_base:
        head, tail = raw_base.split(",", 1)
        return f"{head}{heels_str},{tail}"
    return f"{raw_base}{heels_str}"


def _add_hip_tilt_module(base: str, primary_module: str = "") -> str:
    """Append hip-tilt to the primary pose, overriding hip-cock."""
    if re.search(r"\bhip[- ]tilt\b", base, re.IGNORECASE):
        # If a legacy caption contains both, drop the hip-cock token.
        return re.sub(r"\bhip[- ]cock\b\s*", "", base, flags=re.IGNORECASE)
    if re.search(r"\bhip[- ]cock\b", base, re.IGNORECASE):
        return re.sub(r"\bhip[- ]cock\b", "hip-tilt", base, flags=re.IGNORECASE)
    # The first comma starts an existing descriptive clause. Insert before it,
    # and before footwear, rather than modifying arms or a secondary figure.
    head, sep, tail = base.partition(",")
    if re.search(r"\bpose\b", head, re.IGNORECASE):
        head = re.sub(r"\bpose\b", "hip-tilt pose", head, count=1, flags=re.IGNORECASE)
    else:
        heels = re.search(r"\s+in high heels\b", head, re.IGNORECASE)
        at = heels.start() if heels else len(head)
        modules = f"{primary_module} hip-tilt" if primary_module else "hip-tilt"
        head = head[:at] + f" in a {modules} pose" + head[at:]
    return head + sep + tail


def _compile_pose_description_ext(state: dict) -> Optional[str]:
    state = trees._standing_cross_compile_state(trees._surface_compile_state(state))
    root = state.get("root_posture", "standing")
    arch = state.get("pose_archetype", "")
    # Preserve cropped squeeze selections made before they had their own
    # archetype. Their exact old clause and mode identify this UI choice;
    # ordinary hip-cock poses must retain their original description.
    if (root == "standing" and arch == "standing_hip_cock"
            and state.get("standing_mode") == "thigh_up_crossed"
            and not trees.compute_visibility_flags(state)["knees_visible"]):
        old_clauses = {
            f"The legs are pressed together at the upper thighs, with the {first} thigh vertical and the {second} thigh angled forward"
            for first, second in (("left", "right"), ("right", "left"),
                                  ("near", "far"), ("far", "near"),
                                  ("upper", "lower"), ("lower", "upper"))
        }
        if state.get("standing_leg_clause", "").rstrip(".") in old_clauses:
            arch = "standing_thigh_squeeze_hip_cock"
    heels_eligible = trees.is_footwear_eligible(state)
    heels_str = " in high heels" if (state.get("in_high_heels") and heels_eligible) else ""

    if root == "standing":
        if trees._standing_soft_thigh_press(state):
            base = "Standing in a soft thigh press" + (" hip-cock" if state.get("standing_hip_cock") or arch == "standing_cross_step_hip_cock" else "") + " pose"
        elif arch == "standing_glute_shelf":
            base = "Standing in a glute-shelf pose"
        elif arch == "standing_macro_thigh_slab":
            slab = state.get("macro_inner_thigh_state")
            base = state.get("standing_base_text") or (
                f"Standing, with the inner thighs {slab}" if slab else "Standing"
            )
        elif arch == "standing_propped_surface":
            base = state.get(
                "propped_pose_prefix",
                "Standing with one knee or foot on a raised surface",
            )
        elif arch == "standing_glute_pop":
            base = "Standing in a glute-pop pose"
        elif arch == "standing_bent_over_glute_arch":
            base = "Standing in a bent-over glute-arch pose"
        elif arch == "standing_knee_cross":
            base = "Standing in a knee-cross pose"
        elif arch == "standing_knee_cross_hip_tilt":
            # Legacy selections retain their distinct leg clause; the hip-tilt
            # module now comes exclusively from the pelvis strength selection.
            base = "Standing in a knee-cross pose"
        elif arch == "standing_cross_step":
            base = ("Standing in a cross-step hip-cock pose" if state.get("standing_hip_cock")
                    else "Standing in a cross-step pose")
        elif arch == "standing_cross_step_hip_cock":
            base = "Standing in a cross-step hip-cock pose"
        elif arch == "standing_thighs_crossed":
            base = ("Standing in a thigh-cross hip-cock pose" if state.get("standing_hip_cock")
                    else "Standing in a thigh-cross pose")
        else:
            # Named modular poses keyed on the archetype the builders actually emit.
            NOUN = {
                "standing_power_stance": "power-stance",
                "standing_semi_crouch": "semi-crouch",
                "standing_knee_bend": "semi-crouch",  # Legacy saved archetype.
                "standing_hip_dip_straddle": "hip-dip straddle",
                "standing_hip_hike": "hip-hike",
                "standing_knee_pop": "knee-pop",
                "standing_front_brace": "front-brace",
                "standing_front_step": "front-step",
                "standing_side_step": "side-step",
                "standing_side_step_hip_cock": "side-step",
                "standing_side_sway": "side-sway",
                "standing_side_sway_hip_cock": "side-sway",
                "standing_thigh_squeeze": "thigh-squeeze",
                "standing_thigh_squeeze_hip_cock": "thigh-squeeze",
                "standing_leg_lift": "leg-lift",
                "standing_split": "standing split",
                "standing_l_split": "standing L-split",
                "standing_carry": "carry",
                # Existing records with the old archetype use the new module.
                "standing_knee_lift": "leg-lift",
            }
            noun = NOUN.get(arch, "")
            hc_implied = arch in (
                "standing_hip_cock",
                "standing_side_step_hip_cock",
                "standing_side_sway_hip_cock",
                "standing_thigh_squeeze_hip_cock",
            )
            hc = bool(state.get("standing_hip_cock", False) or hc_implied)
            if noun:
                base = f"Standing in a {noun} pose"
            elif arch == "standing_hip_cock":
                base = "Standing in a hip-cock pose"
            else:
                base = state.get("standing_base_text", "Standing")
            if hc:
                if base == "Standing":
                    base = "Standing in a hip-cock pose"
                elif "hip-cock" not in base.lower():
                    base = base[:-5] + " hip-cock pose"  # swap trailing " pose"
        base = trees._standing_add_sway_side_step(base, state)
        base = trees._standing_add_toe_in(base, state)
        base = _inject_heels_into_base(base, heels_str)
    elif root == "bending_over":
        raw = state.get("bending_over_base_text") or state.get("bending_over_text", "Bending over")
        base = _inject_heels_into_base(raw, heels_str)
    elif root == "pelvic_undershot":
        base = state.get("nadir_base_text") or state.get("nadir_undershot_text", "Pelvic undershot")
    elif root == "crouching":
        CROUCH = {
            "crouching_base": "Crouching",
            "crouching_heel_squat": "Crouching in a heel squat pose",
            "crouching_frog_squat": "Crouching in a frog squat pose",
            "crouching_glute_shelf": "Crouching in a glute-shelf pose",
        }
        base = CROUCH.get(
            state.get("pose_archetype", "crouching_base"), "Crouching"
        )
        base = trees.crouching_pose_name(state) or base
        base = _inject_heels_into_base(base, heels_str)
        base = trees._crouching_figure_description(base, state)
        rear = state.get("crouch_rear_brace_clause", "")
        if rear and rear not in base:
            base += rear
    elif root == "kneeling":
        raw = state.get("kneeling_base_text", "Kneeling")
        base = _inject_heels_into_base(raw, heels_str)
    elif root == "sitting" and arch == "straddling":
        raw = state.get("straddling_base_text", "Straddling a raised surface")
        base = _inject_heels_into_base(raw, heels_str)
    elif root == "sitting":
        base = trees._compile_sitting_pose_head(state, heels_str)
    elif root == "straddling":
        raw = state.get("straddling_base_text", "Straddling a raised surface")
        base = _inject_heels_into_base(raw, heels_str)
    elif root == "lying_on_back":
        raw = state.get("supine_base_text", "Lying on back")
        base = _inject_heels_into_base(raw, heels_str)
    elif root == "lying_on_side":
        base = state.get("side_base_text", "Lying on side")
    elif root == "lying_on_stomach":
        base = state.get("prone_base_text", "Lying on stomach")
    else:
        base = "Standing"

    if root == "standing" and arch == "standing_flush_wall_lean":
        base = trees._standing_add_toe_in("Standing in a flush lean against the wall" + heels_str, state)
    if root == "standing":
        base = trees._add_standing_foot_lift_module(base, state)

    base = trees._bare_side_sway_if_no_shift(base, state)
    crossed_mod = state.get("crossed_legs_modifier", "")
    if (
        trees._standing_soft_thigh_press(state)
        or (root == "standing" and arch == "standing_thighs_crossed" and crossed_mod == ", with the thighs crossed")
        or (root == "sitting" and trees._is_sitting_crossed_active(state) and bool(trees._compose_sitting_crossed_core(state)))
    ):
        crossed_mod = ""
    base, crossed_mod = trees._apply_pelvis_hip_cock(base, crossed_mod, state)
    base = trees._add_pelvis_side_sway(base, state)
    base = trees._add_standing_cross_pose_tier(state, base)
    if crossed_mod and crossed_mod not in base:
        base = trees._append_pose_clause(base, crossed_mod)

    base = trees._motion_pose_head(state, base)

    if trees._is_leg_config_omitted(state):
        arm_clause = state.get("arm_pose_clause", "")
        if arch == "standing_flush_wall_lean" and arm_clause in (", with the back resting against a vertical surface", ", leaning back against a vertical surface"):
            arm_clause = ""
        base = trees._append_side_support_and_arms(base, state, arm_clause, "")
    else:
        rule_a = state.get("structural_arm_rule_a", "")
        rule_bc = state.get("structural_arm_rule_bc", "")
        base = trees._append_side_support_and_arms(base, state, rule_a, rule_bc)

    sec_fig = trees._crouching_secondary_figure_clause(state, state.get("secondary_figure_clause", ""))
    if sec_fig and sec_fig not in base and (not state.get("secondary_figure_embedded_in_root", False)
            or state.get("secondary_figure_mode") == "rule_a"):
        base = trees._append_pose_clause(base, sec_fig)

    return trees._append_head_tilt(state, base)


def _compile_leg_configuration_ext(state: dict) -> Optional[str]:
    state = trees._standing_cross_compile_state(trees._surface_compile_state(state))
    if trees._hidden_standing_base_foot(state):
        return None
    if (state.get("pose_archetype") in ("sitting_ledge_overhang", "crouching_hover_overhang")
            and state.get("sitting_air_gapped")
            and state.get("sitting_overhang_tier") == "full"
            and state.get("sitting_overhang_spread") and not state.get("_silenced_leg_config")):
        return f"The legs are {state['sitting_overhang_spread']}."
    if trees._is_leg_config_omitted(state) or state.get("_silenced_leg_config", False):
        return None
    if trees._standing_soft_thigh_press(state) and not trees._standing_cross_tier_context(state)[0]:
        return None

    vis = trees.compute_visibility_flags(state)
    root = state.get("root_posture", "standing")
    toe_str = trees._toe_support_caption_suffix(state)

    if root in ("standing", "bending_over", "pelvic_undershot"):
        clause = state.get("standing_leg_clause", "The legs are at hip width and straight.")
        if root == "standing" and state.get("standing_mode") == "standing_carry":
            clause = trees._standing_carry_leg_clause(state)
        trailing = state.get("standing_trailing_leg_clause", "")
        clause = trees._add_standing_step_knee_bend(state, clause)
        clause = trees._add_side_sway_shift(state, clause)
        clause, trailing = trees._assumptive_standing_leg_clause(state, clause, trailing)
        clause, trailing = trees._standing_unilateral_crop_clause(state, clause, trailing)
        if not clause and (state.get("pose_archetype") == "standing_knee_pop"
                           or state.get("standing_mode") == "standing_carry"):
            return None
        clause = trees._add_generic_standing_detail(state, clause)
        clause = trees._add_standing_cross_tier(state, clause)
        if trees._standing_soft_thigh_press(state):
            trailing = ""
        clause = trees._add_standing_thigh_cross_knee_bend(state, clause)
        clause = trees._add_standing_split_bend(state, clause)
        foot_state = trees._standing_visible_feet_state(state)
        if root == "standing" and ("standing_distal_inward" in state or foot_state is not state):
            toe_str = ""
        use_feet = (
            vis["feet_visible"]
            and (not state.get("skip_standing_foot_stance", False) or trees._standing_soft_thigh_press(state))
            and root in ("standing", "bending_over")
        )
        foot_clause = foot_state.get("standing_foot_stance_clause", "") if use_feet else ""
        if foot_clause:
            foot_clause = foot_clause.replace("__TOE_PROP__", toe_str)
            combined = clause.rstrip(".") + foot_clause.rstrip(".")
            if trailing:
                combined += trailing
            else:
                combined += "."
            clause = combined
        else:
            if trailing and not clause.endswith(trailing):
                clause = clause.rstrip(".") + trailing
            elif toe_str and "propped on the toes" not in clause:
                clause = clause.rstrip(".") + f"{toe_str}."
        clause = trees._standing_distal_clause(foot_state, clause)
        clause = trees._add_standing_lift_mechanics(state, clause)
        clause = trees._add_standing_wall_brace_clause(state, clause)
        clause = trees._add_standing_step_thigh_orientation(state, clause)
        clause = trees._add_standing_knee_pop_thigh_orientation(state, clause)
        clause = trees._add_standing_stagger(state, clause)
        clause = trees._standing_degree_wording(state, clause)
        clause = trees._add_standing_thigh_contact(state, clause)
    elif root == "crouching":
        if state.get("crouching_skip_legs", False) or state.get("pose_archetype") == "crouching_hover_overhang":
            return None
        if trees.uses_crouching_squat_clause(state):
            clause = trees.crouching_squat_clause(state)
            if not clause:
                return None
        else:
            clause = state.get("crouching_leg_clause") or state.get(
                "crouch_leg_clause",
                "The legs are at hip width and sharply bent, with the thighs angled upward and the shins angled forward.",
            )
        clause = trees._normalize_leg_with_chain(clause)
        skip_feet = state.get("crouching_skip_feet", state.get("crouch_skip_feet", False))
        if vis["feet_visible"] and not skip_feet:
            foot_clause = state.get("crouching_foot_clause") or state.get("crouch_foot_clause", "")
            if foot_clause:
                foot_clause = foot_clause.replace("__TOE_PROP__", toe_str)
                if foot_clause.startswith(", with "):
                    clause = trees._coordinate_leg_with_clause(clause, foot_clause)
                else:
                    clause = clause.rstrip(".") + foot_clause
            elif toe_str and "propped on the toes" not in clause:
                clause = clause.rstrip(".") + f"{toe_str}."
    elif root == "kneeling":
        clause = trees._normalize_leg_with_chain(state.get(
            "kneeling_leg_clause",
            "The legs are held together and bent at the knees, with the thighs vertical.",
        ))
        clause = trees._with_crossed_ankles(state, trees._assumptive_kneeling_leg_clause(state, clause))
        if vis["shins_visible"] and not state.get("kneeling_skip_shins", False):
            shin_clause = state.get("kneeling_shin_clause", "")
            if shin_clause:
                shin_clause = shin_clause.replace("__TOE_PROP__", toe_str)
                if shin_clause.startswith(", with "):
                    clause = trees._coordinate_leg_with_clause(clause, shin_clause)
                else:
                    clause = clause.rstrip(".") + shin_clause
    elif root == "sitting" and state.get("pose_archetype") == "straddling":
        clause = trees._normalize_leg_with_chain(
            state.get("straddling_leg_clause", "The legs are spread apart and bent, with the thighs level and angled outward and the shins vertical.")
        )
        clause = clause.replace("__TOE_PROP__", toe_str)
    elif root == "sitting" and trees._is_sitting_crossed_active(state):
        clause = trees._compile_sitting_crossed_legs(state)
    elif root == "sitting" and trees._is_sitting_structured_legs_active(state):
        clause = trees._normalize_leg_with_chain(trees._compile_sitting_structured_legs(state, toe_str))
        clause = trees._append_sitting_knee_rotation(state, clause)
        clause = trees._append_sitting_foot_stance(state, clause)
        clause = trees._add_sitting_stagger(state, clause)
    elif root == "sitting":
        clause = state.get(
            "sitting_leg_clause",
            "The legs are held together and bent, with the thighs level and the shins vertical.",
        )
        clause = trees._normalize_leg_with_chain(clause.replace("__TOE_PROP__", toe_str))
        clause = trees._append_sitting_knee_rotation(state, clause)
        clause = trees._append_sitting_foot_stance(state, clause)
        clause = trees._add_sitting_stagger(state, clause)
    elif root == "straddling":
        clause = trees._normalize_leg_with_chain(state.get(
            "straddling_leg_clause",
            "The legs are spread apart and bent, with the thighs level and angled outward and the shins vertical.",
        ))
        clause = clause.replace("__TOE_PROP__", toe_str)
    elif root == "lying_on_back":
        clause = trees._normalize_leg_with_chain(state.get(
            "supine_leg_clause",
            "The legs are held together and extended along the ground.",
        ))
        clause = clause.replace("__TOE_PROP__", toe_str)
    elif root == "lying_on_side":
        clause = trees._normalize_leg_with_chain(state.get(
            "side_leg_clause",
            "The legs are held together and extended, with the thighs inline with the torso.",
        ))
        clause = clause.replace("__TOE_PROP__", "")
    elif root == "lying_on_stomach":
        clause = trees._normalize_leg_with_chain(state.get(
            "prone_leg_clause",
            "The legs are held together and extended, with the thighs inline with the torso.",
        ))
        clause = clause.replace("__TOE_PROP__", "")
    else:
        clause = "The legs are at hip width and straight."

    clause = clause.replace("__TOE_PROP__", "").strip()
    if root in ("sitting", "straddling"):
        clause = trees._normalize_saved_visible_thigh_clause(clause)
    if not clause.endswith("."):
        clause += "."
    return trees._cropped_safe_leg_caption(state, clause)


def _compile_torso_orientation_ext(state: dict) -> Optional[str]:
    if _is_torso_omitted_ext(state):
        return None

    pitch_silenced = state.get("_silenced_torso_pitch", False)
    lat_silenced = state.get("_silenced_torso_lat", False)
    slouch_arch_active = bool(state.get("torso_slouch_arch_active", False))
    slouch_arch_silenced = (
        state.get("_silenced_torso_slouch_arch", False)
        or (lat_silenced and not slouch_arch_active)
    )
    twist_silenced = state.get("_silenced_torso_twist", False)

    if (pitch_silenced and lat_silenced and slouch_arch_silenced and twist_silenced
            and not trees._append_shoulder_tilt(state, "")
            and not trees._append_shoulder_rotation(state, "")
            and not trees._add_standing_split_torso_direction(state, "")):
        return None

    base = "" if pitch_silenced else state.get("torso_base_pitch", "Upright")
    lat_mode = "none" if lat_silenced else state.get("torso_lateral_mode", "none")
    arched = False if slouch_arch_silenced else state.get("torso_arched", False)
    slouched = False if slouch_arch_silenced else (bool(state.get("torso_slouched", False)) if state.get("torso_slouch_arch_active", True) else False)
    decoupled = "none" if twist_silenced else state.get("torso_decoupled_chest", "none")
    twist = False if twist_silenced else state.get("torso_axial_twist", False)

    torso_str = trees._compose_torso_orientation(state, base, lat_mode, arched, decoupled, twist, slouched)
    return torso_str if torso_str else None


def _compile_pelvis_orientation_ext(state: dict) -> Optional[str]:
    if _is_pelvis_omitted_ext(state) or state.get("_silenced_pelvis", False):
        return None
    return trees.format_pelvis_orientation(state)


def _compile_camera_details_ext(state: dict) -> Optional[str]:
    az_silenced = state.get("_silenced_camera_azimuth", False)
    el_silenced = state.get("_silenced_camera_elevation", False)
    persp = state.get("camera_perspective_suffix", "")

    parts: List[str] = []
    if not az_silenced:
        az = trees._vertical_azimuth(state, state.get("camera_azimuth", "Front view").rstrip("."))
        if az:
            parts.append(az)
    if not el_silenced:
        el = state.get("camera_elevation", trees._DEFAULT_ELEVATION).rstrip(".")
        if el:
            parts.append(el)

    shot = trees.CAMERA_SHOT_MODIFIERS.get(state.get("camera_shot_modifier"))
    if not parts and not persp and not shot:
        return None

    joined = ", ".join(parts)
    if persp:
        joined = f"{joined}{persp}" if joined else persp.lstrip(", ")
    joined = joined.rstrip(".")
    if shot: joined = f"{joined}, {shot.lower()}" if joined else shot
    return f"{joined}."


def _compile_composition_ext(state: dict) -> Optional[str]:
    return trees._format_composition(state)


def compile_all_fields_extended(state: dict) -> dict:
    state = trees._walking_caption_state(state)
    pose_desc = _compile_pose_description_ext(state)
    action = trees._compile_pose_action(state)
    leg_config = trees._cropped_safe_leg_caption(state, _compile_leg_configuration_ext(state))
    torso_orient = _compile_torso_orientation_ext(state)
    pelvis_orient = _compile_pelvis_orientation_ext(state)
    camera_details = _compile_camera_details_ext(state)
    composition = _compile_composition_ext(state)
    suggested_category = trees._check_suggested_pose_category(state)

    ordered_pairs = [
        ("POSE DESCRIPTION", pose_desc),
        ("ACTION", action),
        ("LEG CONFIGURATION", leg_config),
        ("TORSO ORIENTATION", torso_orient),
        ("PELVIS ORIENTATION", pelvis_orient),
        ("CAMERA DETAILS", camera_details),
        ("COMPOSITION", composition),
    ]
    result: Dict[str, Any] = {}
    lines: List[str] = []
    for key, val in ordered_pairs:
        if val is not None and val != "":
            result[key] = val
            lines.append(f"{key}: {val}")
        else:
            result[key] = None
    if suggested_category:
        result["SUGGESTED POSE CATEGORY"] = suggested_category
    # Subject annotations are optional and never alter existing pose/camera fields.
    import appearance
    for key, val in appearance.caption_fields(state):
        if val:
            result[key] = val
            lines.append(f"{key}: {val}")
    import production
    for key, val in production.caption_fields(state):
        if val:
            result[key] = val
            lines.append(f"{key}: {val}")
    identity_caption = state.get("identity_caption")
    if isinstance(identity_caption, str) and identity_caption.strip():
        result["IDENTITY"] = identity_caption.strip()
        lines.append(f"IDENTITY: {identity_caption.strip()}")
    result["formatted_text"] = "\n".join(lines)
    import group
    return trees.finalize_caption(state, group.apply_caption(state, result))


# ============================================================================
# 7. LEFT-PANEL SCROLL LOCK & LAST-USED BUCKET HIGHLIGHT INJECTION
# ============================================================================
_SCROLL_AND_HIGHLIGHT_SNIPPET = """
<style>
.cx-last-used-bucket {
    outline: 2px solid #f59e0b !important;
    box-shadow: 0 0 12px rgba(245, 158, 11, 0.45) !important;
    position: relative;
}
.cx-last-used-badge {
    display: inline-block;
    margin-left: 8px;
    padding: 1px 6px;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.04em;
    color: #111827;
    background: #f59e0b;
    border-radius: 4px;
    vertical-align: middle;
}
</style>
<script>
(function() {
    const SCROLL_KEY = "cx2_left_panel_scroll_top";
    const WIN_SCROLL_KEY = "cx2_window_scroll_top";
    const LAST_BUCKET_KEY = "cx2_last_used_bucket_id";

    function findLeftPanel() {
        return (
            document.querySelector(".left-panel") ||
            document.querySelector("#left-panel") ||
            document.querySelector(".sidebar") ||
            document.querySelector(".buckets-panel") ||
            document.querySelector("[data-panel='left']") ||
            document.querySelector("aside")
        );
    }

    function saveScroll() {
        const lp = findLeftPanel();
        if (lp) {
            sessionStorage.setItem(SCROLL_KEY, String(lp.scrollTop));
        }
        sessionStorage.setItem(WIN_SCROLL_KEY, String(window.scrollY || document.documentElement.scrollTop || 0));
    }

    function restoreScroll() {
        const lp = findLeftPanel();
        const savedLp = sessionStorage.getItem(SCROLL_KEY);
        if (lp && savedLp !== null) {
            lp.scrollTop = parseInt(savedLp, 10) || 0;
        }
        const savedWin = sessionStorage.getItem(WIN_SCROLL_KEY);
        if (savedWin !== null) {
            window.scrollTo(window.scrollX, parseInt(savedWin, 10) || 0);
        }
    }

    function markBucketUsed(el) {
        if (!el) return;
        const id =
            el.getAttribute("data-option-id") ||
            el.getAttribute("data-bucket-id") ||
            el.getAttribute("data-id") ||
            el.id ||
            (el.innerText ? el.innerText.trim().slice(0, 80) : "");
        if (id) {
            sessionStorage.setItem(LAST_BUCKET_KEY, id);
        }
        saveScroll();
        applyLastUsedHighlight();
    }

    function applyLastUsedHighlight() {
        const lastId = sessionStorage.getItem(LAST_BUCKET_KEY);
        if (!lastId) return;
        document.querySelectorAll(".cx-last-used-bucket").forEach(function(node) {
            node.classList.remove("cx-last-used-bucket");
        });
        document.querySelectorAll(".cx-last-used-badge").forEach(function(badge) {
            badge.remove();
        });
        const candidates = document.querySelectorAll(
            "[data-option-id], [data-bucket-id], [data-id], .bucket-card, .option-card, .option-btn, button"
        );
        for (let i = 0; i < candidates.length; i++) {
            const c = candidates[i];
            const cid =
                c.getAttribute("data-option-id") ||
                c.getAttribute("data-bucket-id") ||
                c.getAttribute("data-id") ||
                c.id ||
                (c.innerText ? c.innerText.trim().slice(0, 80) : "");
            if (cid && cid === lastId) {
                c.classList.add("cx-last-used-bucket");
                const badge = document.createElement("span");
                badge.className = "cx-last-used-badge";
                badge.textContent = "● LAST USED";
                c.appendChild(badge);
                break;
            }
        }
    }

    document.addEventListener("DOMContentLoaded", function() {
        restoreScroll();
        applyLastUsedHighlight();
        setTimeout(restoreScroll, 50);
        setTimeout(applyLastUsedHighlight, 60);

        const lp = findLeftPanel();
        if (lp) {
            lp.addEventListener("scroll", saveScroll, { passive: true });
        }
        window.addEventListener("scroll", saveScroll, { passive: true });

        document.addEventListener("drop", function(e) {
            const target = e.target.closest("[data-option-id], [data-bucket-id], [data-id], .bucket-card, .option-card, button");
            if (target) markBucketUsed(target);
            setTimeout(restoreScroll, 20);
            setTimeout(restoreScroll, 100);
        }, true);

        document.addEventListener("click", function(e) {
            const target = e.target.closest("[data-option-id], [data-bucket-id], [data-id], .bucket-card, .option-card, .option-btn");
            if (target) markBucketUsed(target);
            setTimeout(restoreScroll, 20);
        }, true);
    });
})();
</script>
"""


def _patch_flask_response_for_ui(app_module: Any) -> None:
    flask_app = getattr(app_module, "app", None)
    if flask_app is None or getattr(flask_app, "_cx2_ui_patched", False):
        return

    @flask_app.after_request
    def _inject_cx2_scroll_and_highlight(response: Any) -> Any:
        try:
            ctype = response.content_type or ""
            if "text/html" in ctype and not response.direct_passthrough:
                html = response.get_data(as_text=True)
                if "cx2_left_panel_scroll_top" not in html:
                    if "</body>" in html:
                        html = html.replace("</body>", _SCROLL_AND_HIGHLIGHT_SNIPPET + "</body>", 1)
                    else:
                        html += _SCROLL_AND_HIGHLIGHT_SNIPPET
                    response.set_data(html)
        except Exception:
            pass
        return response

    flask_app._cx2_ui_patched = True


# ============================================================================
# 8. APPLY EXTENSIONS HOOK
# ============================================================================
def apply_extensions() -> None:
    trees._is_torso_omitted = _is_torso_omitted_ext
    trees._is_pelvis_omitted = _is_pelvis_omitted_ext
    trees.get_node = get_node_extended
    trees.get_step_definition = get_step_definition_extended
    trees.resolve_next_node_id = resolve_next_node_id_extended
    trees.get_next_step = get_next_step_extended
    trees._compile_pose_description = _compile_pose_description_ext
    trees._compile_leg_configuration = _compile_leg_configuration_ext
    trees._compile_torso_orientation = _compile_torso_orientation_ext
    trees._compile_pelvis_orientation = _compile_pelvis_orientation_ext
    trees._compile_camera_details = _compile_camera_details_ext
    trees._compile_composition = _compile_composition_ext
    trees.compile_all_fields = compile_all_fields_extended

    # Sync any direct function references already imported into app / __main__
    for mod_name in ("app", "__main__"):
        mod = sys.modules.get(mod_name)
        if mod is not None:
            for attr in (
                "get_node",
                "get_step_definition",
                "resolve_next_node_id",
                "get_next_step",
                "compile_all_fields",
            ):
                if hasattr(mod, attr):
                    setattr(mod, attr, getattr(trees, attr))
            _patch_flask_response_for_ui(mod)


apply_extensions()
# === END EXTENSIONS_PY ===