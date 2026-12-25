"""App-wide concise UI labels and top-level scope headers for workflow plates.

Why this lives in the display layer (`display_label`, `hover_detail`,
`display_title`, `display_prompt`) rather than mutating raw `option['label']`:
- `production.py` stores `option['label']` directly as the compiled caption text.
- `trees.build_leg_pair_buckets` and `limb_counts.groups` pair Left/Right and
  One/Both options by matching anatomy words inside `option['label']`.
- `seated_leg_tiers.py` and `color_coding.py` classify tiers and semantic plate
  colors from keywords in `option['label']`.
- `_option_signature` / `_review_snapshot` and inline search rely on stable raw
  option definitions in `node['options']` / `node['category_options']`.

Decorating `buckets` and `ui_buckets` after grouping and color-coding gives
every page in Camera, Pose, Photo & Shoot, Inline Edit, Suggested Choices, and
HeadStart Leg Workflow ultra-concise visual labels without breaking any backend
contract, saved workspace, or search query.
"""

from __future__ import annotations

import trees
import copy
import re


# ---------------------------------------------------------------------------
# Top-level scope headers (`display_title` / `display_prompt`)
# ---------------------------------------------------------------------------

_NODE_HEADERS: dict[str, tuple[str, str | None]] = {
    # Camera
    "primary_framing": ("Primary Framing", "Visible body cutoff:"),
    "foreshortened_extent": ("Foreshortened — Cropping", "How much is in frame?"),
    "hip_up_leg_visibility": ("Hip-Up — Leg Visibility", "Are any upper thigh / leg contours visible?"),
    "secondary_crop": ("Secondary Cutoff & Occlusion", "Affected body area:"),
    "camera_vertical_facing": ("Top-down / Bottom-up — Side", "Which side of her is the camera on?"),
    "camera_azimuth_bracket": ("Camera Azimuth", "Horizontal viewing angle family:"),
    "camera_azimuth_detail": ("Camera Azimuth — Exact Angle", "Exact horizontal viewing angle:"),
    "camera_longitudinal_side": ("Camera Azimuth — Longitudinal Side", "Anterior (front) or posterior (back) side:"),
    "camera_elevation_group": ("Camera Elevation", "Vertical pitch direction:"),
    "camera_elevation_tier": ("Camera Elevation — Exact Level", "Camera height or vertical angle:"),
    "camera_perspective": ("Viewer Perspective", "Embodied perspective:"),
    "secondary_figure": ("Secondary Figure", "Other figure in frame:"),
    "secondary_figure_detail": ("Secondary Figure — Placement", "Posture and position relative to primary subject:"),
    "camera_tilt_direction": ("Dutch Angle / Camera Roll", "Tilt direction:"),
    "camera_tilt_strength": ("Dutch Angle — Strength", "Tilt intensity:"),
    "composition_placement": ("Canvas Placement", "Primary subject position in frame:"),

    # Entry & Archetypes
    "entry_profile": ("Primary Posture", "Overarching posture family:"),
    "standing_archetype": ("Standing — Pose", "Standing pose module:"),
    "bending_over_archetype": ("Bending Over — Pose", "Cropped forward-bend / glute-arch module:"),
    "nadir_undershot_archetype": ("Pelvic Undershot — Pose", "Undershot pose module:"),
    "crouching_archetype": ("Crouching / Squatting — Pose", "Which kind of crouch?"),
    "kneeling_archetype": ("Kneeling — Pose", "Kneeling or floor-fold module:"),
    "sitting_archetype": ("Sitting — Pose", "Seated pose module:"),
    "sitting_ledge_menu": ("Sitting — Ass sit", "Which pose?"),
    "sitting_overhang_archetype": ("Sitting — Overhang", "Partial or full overhang?"),
    "straddling_archetype": ("Straddling — Support", "Straddled prop or figure:"),
    "lying_on_back_archetype": ("Lying on Back — Pose", "Supine pose module:"),
    "lying_on_side_archetype": ("Lying on Side — Pose", "Side-lying pose module:"),
    "lying_on_stomach_archetype": ("Lying on Stomach — Pose", "Prone pose module:"),

    # Standing sub-steps
    "standing_hip_cock_toggle": ("Standing — Toe-In & Hip-Cock", "Module combination:"),
    "standing_propped_surface": ("Standing — Propped Knee / Foot", "Propped limb, surface, and torso state:"),
    "standing_step_knee_bend": ("Standing Step — Active Knee Bend", "Knee bend of the stepped leg:"),
    "standing_thigh_cross_knee_bend": ("Thigh-Cross — Crossed Knee Bend", "Knee bend of the crossed leg:"),
    "standing_cross_tier": ("Standing Cross — Depth", "Extent of crossing:"),
    "standing_split_bend": ("Standing Split — Knee Bends", "Raised and supporting knee bends:"),
    "standing_split_torso_direction": ("Standing Split — Torso Tilt", "Direction the torso tilts in the image:"),
    "standing_carry_separation": ("Standing Carry — Airborne Leg Separation", "How far apart are the carried legs in the air?"),
    "standing_step_thigh_orientation": ("Standing Step — Stepped Thigh Rotation", "Thigh display (closed front vs. open broadside):"),
    "standing_knee_pop_thigh_orientation": ("Knee-Pop — Bent Thigh Rotation", "Thigh display (closed front vs. open broadside):"),
    "standing_thigh_contact": ("Standing — Thigh Contact", "Inner-thigh contact:"),
    "standing_side_sway_shift": ("Side-Sway — Outward Leg Shift", "Degree of outward leg shift:"),
    "standing_side_sway_side": ("Side-Sway — Shifted Leg", "Which leg is shifted outward?"),
    "standing_flush_knee_bend": ("Flush Wall Lean — Both Knees", "Knee bend:"),
    "standing_generic_forward_degree": ("Standing — Both Thighs Forward", "Forward thigh angle:"),
    "standing_generic_both_knee_bend": ("Standing — Both Knees", "Knee bend:"),
    "standing_generic_width": ("Standing — Leg Spread", "How wide apart are the legs?"),
    "standing_generic_detail": ("Standing — Leg Detail", "Additional leg mechanics:"),
    "standing_generic_shift": ("Standing — Outward Leg Shift", "Degree of outward shift:"),
    "standing_generic_bend": ("Standing — One-Leg Knee Bend", "Knee bend degree:"),
    "standing_generic_side": ("Standing — Affected Leg", "Which leg?"),
    "standing_stagger": ("Standing — Leg Stagger", "Front-to-back leg offset:"),
    "standing_stagger_side": ("Standing — Forward Leg", "Which leg is positioned forward?"),
    "standing_leg_details": ("Standing — Legs", "Leg configuration:"),
    "standing_foot_stance": ("Standing — Feet", "Foot spacing or stacking:"),
    "standing_distal_orientation": ("Standing — Foot / Knee Direction & Toes", "Inward / outward angle and toe support:"),
    "standing_distal_angle_tier": ("Standing — Angle Degree", "Inward / outward rotation strength:"),
    "standing_lift_height": ("Standing — Lift Height", "How high is the lifted foot or shin?"),

    # Crouching & Kneeling sub-steps
    "crouching_leg_details": ("Crouching — Squat Depth & Width", "Squat tier and leg width:"),
    "crouching_foot_stance": ("Crouching — Feet", "Foot spacing & inward angle:"),
    "kneeling_sit_type": ("Kneeling — Kneel-Sit Type", "Which type of kneel-sit?"),
    "kneeling_upright_type": ("Kneeling — Type", "Which type of kneel?"),
    "kneeling_glute_arch_type": ("Kneeling — Glute-Arch Type", "Which type of glute-arch?"),
    "kneeling_upright_menu": ("Kneeling — Upright", "Which upright kneel?"),
    "kneeling_dog_menu": ("Kneeling — Dog Pose", "Which dog pose?"),
    "kneeling_prop_menu": ("Kneeling — Prop Variations", "Which prop variation?"),
    "kneeling_feet_cross": ("Kneeling — Feet", "Are the feet crossed?"),
    "kneeling_leg_details": ("Kneeling — Thighs & Knees", "Leg spacing, knee bend, and thigh pitch:"),
    "kneeling_shin_details": ("Kneeling — Shins & Ankles", "Shin elevation, toe prop, or ankle/foot state:"),
    "pelvis_leg_regime": ("Pelvis Stack — Leg Naming", "Left/right vs. upper/lower leg naming:"),

    # Sitting sub-steps
    "sitting_recline": ("Sitting — Recline", "Recline state:"),
    "sitting_rear_brace": ("Rear-Braced Sit — Arm / Elbow Support", "How is the backward lean braced?"),
    "sitting_rear_braced_module": ("Rear-Braced Sit — Pose Module", "Standard rear-braced sit or knee-pop:"),
    "sitting_surface": ("Sitting — Support Surface", "What is the figure sitting on?"),
    "sitting_seat_height": ("Sitting — Seat Height", "Support height (for floor-directed legs):"),
    "sitting_lift_count": ("Seated Lift — Single or Both", "How many thighs or shins are raised?"),
    "sitting_lift_side": ("Seated Lift — Raised Side", "Which thigh or shin is raised?"),
    "sitting_l_tuck_thigh_fold": ("L-Tuck — Shared Thigh Fold", "Shared thigh-fold tier:"),
    "sitting_l_tuck_thigh_relation": ("L-Tuck — Thigh Crossing", "How far do the thighs cross?"),
    "sitting_l_tuck_cross_depth": ("L-Tuck — Thigh Cross Depth", "How deeply do the thighs cross?"),
    "sitting_l_tuck_thigh_occlusion": ("L-Tuck — Thigh Occlusion", "Thigh visibility from the bottom-end view:"),
    "sitting_l_tuck_knee_bend": ("L-Tuck — Shared Knee Bend", "Shared knee-bend tier:"),
    "sitting_l_tuck_shin_relation": ("L-Tuck — Shin Alignment", "Are the shins perfectly together?"),
    "sitting_half_tuck_thigh_angle": ("Half-Tuck — Lower Thigh Fold", "Lower-thigh fold; upper leg extended:"),
    "sitting_half_tuck_thigh_crossing": ("Half-Tuck — Thigh Crossing", "How far does the extended upper thigh cross over the folded lower thigh?"),
    "sitting_half_tuck_cross_depth": ("Half-Tuck — Thigh Cross Depth", "Thigh cross-depth tier:"),
    "sitting_half_tuck_thigh_occlusion": ("Half-Tuck — Thigh Occlusion", "How much are the thighs occluded?"),
    "sitting_half_tuck_knee_bend": ("Half-Tuck — Lower Leg Fold", "Lower-leg fold-back tier:"),
    "sitting_half_tuck_shin_visibility": ("Half-Tuck — Lower Leg Visibility", "How much of the lower leg is occluded?"),
    "sitting_thigh_lift_detail": ("Seated Thigh-Lift — Legs", "Leg spacing, thigh pitch, and shin angle:"),
    "sitting_thigh_lift_cross_over": ("Thigh-Lift — Thigh Crossing", "Are the thighs crossed? If so, which thigh crosses over which?"),
    "sitting_thigh_lift_cross_depth": ("Thigh-Lift — Crossing Depth", "How deeply do the thighs cross?"),
    "sitting_leg_lift_detail": ("Seated Shin-Lift — Shin Height", "How high is the shin raised from its lowered position?"),
    "sitting_knee_pop_side": ("Knee-Up — Raised Leg", "Which leg has the raised knee?"),
    "sitting_knee_up_module": ("Knee-Up — Other Leg", "What is the other leg doing?"),
    "sitting_knee_pop_detail": ("Seated Knee-Pop — Legs", "Bent-leg and extended-leg geometry:"),
    "sitting_spread_detail": ("Seated Spread — Legs", "Spread width, knee bend, and shin angle:"),
    "sitting_splay_mode": ("Seated Splay-Sit — Symmetry", "Symmetrical vs. asymmetrical splay-sit:"),
    "sitting_splay_side": ("Asymmetrical Splay-Sit — Lower Leg", "Which leg is turned inward lower?"),
    "sitting_splay_detail": ("Seated Splay-Sit — Legs", "Thigh width and shin splay:"),
    "sitting_spread_width": ("Seated Spread — Leg Width", "Leg spacing:"),
    "sitting_spread_thigh_pitch": ("Seated Spread — Thigh Pitch", "Thigh-pitch direction:"),
    "sitting_spread_thigh_pitch_degree": ("Seated Spread — Thigh Pitch Degree", "Upward thigh-pitch tier:"),
    "sitting_spread_thigh_abduction": ("Seated Spread — Thigh Abduction", "Outward thigh angle:"),
    "sitting_spread_bend": ("Seated Spread — Knee Bend", "Knee-bend tier:"),
    "sitting_spread_shin": ("Seated Spread — Shin Direction", "Shin direction:"),
    "sitting_spread_shin_degree": ("Seated Spread — Shin Degree", "Shin-angle tier:"),
    "sitting_m_spread_width": ("Seated M-Spread — Thigh Width", "How wide apart are the thighs?"),
    "sitting_m_spread_thigh_pitch": ("Seated M-Spread — Thigh Pitch", "Shared thigh-pitch tier:"),
    "sitting_m_spread_thigh_abduction": ("Seated M-Spread — Thigh Angle", "Shared outward thigh angle:"),
    "sitting_m_spread_bend": ("Seated M-Spread — Knee Bend", "Shared knee-bend tier:"),
    "sitting_m_spread_shin": ("Seated M-Spread — Shin Direction", "Shin direction:"),
    "sitting_m_spread_shin_degree": ("Seated M-Spread — Shin Degree", "Shin-angle tier:"),
    "sitting_m_spread_detail": ("Seated M-Spread — Legacy Leg Detail", "Legacy saved geometry:"),
    "sitting_hip_sit_detail": ("Seated Hip-Sit — Leg Relationship", "How are the legs positioned relative to each other?"),
    "sitting_hip_sit_thigh_angle": ("Hip-Sit — Thigh Angle", "Thigh angle:"),
    "sitting_hip_sit_thigh_angle_degree": ("Hip-Sit — Thigh Angle Degree", "Downward-angle tier:"),
    "sitting_hip_sit_upper_knee": ("Hip-Sit — Upper Knee", "Upper-knee bend:"),
    "sitting_hip_sit_lower_knee": ("Hip-Sit — Lower Knee", "Lower-knee bend:"),
    "sitting_hip_sit_shin_direction": ("Hip-Sit — Shin Direction", "Visible shin direction:"),
    "sitting_perch_sit_detail": ("Seated Perch-Sit — Legs", "Leg width, knee bend, and shin angle:"),
    "sitting_tilted_v_side": ("Seated Tilted V — Raised Leg", "Which leg is angled upward?"),
    "sitting_tilted_v_width": ("Seated Tilted V — Spread Width", "How wide apart are the legs?"),
    "sitting_tilted_v_detail": ("Seated Tilted V — Raised Shin", "Raised-leg shin angle:"),
    "sitting_tilted_v_thigh": ("Seated Tilted V — Raised Thigh Angle", "Raised-thigh angle:"),
    "sitting_tilted_v_direction": ("Seated Tilted V — Thigh Direction", "Raised-thigh direction:",),
    "sitting_tilted_v_lower_direction": ("Seated Tilted V — Lower Thigh Direction", "Lower-thigh direction:"),
    "sitting_tilted_v_lower": ("Seated Tilted V — Lower Leg", "Lower-leg fold:"),
    "sitting_tilted_v_feet": ("Seated Tilted V — Feet", "Foot spacing:"),
    "sitting_knee_rotation": ("Sitting — Knee Rotation", "Inward / outward knee rotation:"),
    "sitting_knee_rotation_tier": ("Sitting — Knee Rotation Degree", "Strength of knee rotation:"),
    "sitting_stagger": ("Sitting — Leg Stagger", "Front-to-back leg offset:"),
    "sitting_stagger_side": ("Sitting — Forward Leg", "Which leg is positioned forward?"),
    "sitting_foot_stance": ("Sitting — Feet & Lower-Leg Cross", "Foot spacing, single-file line, or shin / ankle cross:"),
    "sitting_lower_cross_tier": ("Sitting Cross — Depth", "Extent of shin / ankle crossing:"),
    "sitting_foot_side": ("Sitting — Side", None),
    "sitting_crossed_over_leg": ("Crossed Legs — Top Leg", "Which leg is crossed on top?"),
    "sitting_crossed_module": ("Crossed Legs — Pose Module", "Seated crossed-leg module:"),
    "sitting_crossed_recline": ("Crossed Legs — Recline", "Recline state:"),
    "sitting_crossed_knee_gap": ("Crossed Legs — Cross Locus & Gap", "Crossed at the knees or at the thigh:"),
    "sitting_crossed_thigh_pitch": ("Crossed Legs — Crossed Thigh Pitch", "Upward angle of the crossed thigh:"),
    "sitting_crossed_under_leg": ("Crossed Legs — Lower Foot", "Lower foot grounding:"),
    "sitting_crossed_under_shin": ("Crossed Legs — Lower Shin", "Lower shin angle:"),
    "sitting_crossed_over_shin": ("Crossed Legs — Upper Shin", "Upper shin attitude:"),
    "sitting_crossed_over_foot": ("Crossed Legs — Upper Foot", "Upper foot attitude:"),
    "sitting_leg_details": ("Sitting — Legs", "Leg spacing or configuration:"),
    "straddling_leg_details": ("Straddling — Legs", "Visible leg configuration:"),

    # Supine / Side / Prone leg details
    "lying_on_back_leg_details": ("Lying on Back — Legs", "Supine leg configuration:"),
    "lying_on_side_leg_details": ("Lying on Side — Legs", "Side-lying leg configuration:"),
    "lying_on_stomach_leg_details": ("Lying on Stomach — Legs", "Prone leg configuration:"),

    # Phase 3: Footwear, Arms, Torso, Pelvis
    "footwear": ("Footwear & Tiptoe", "Heels and toe-prop state:"),
    "arm_configuration": ("Structural Arm Bracing", "Weight-bearing or surface-bracing contact:"),
    "arm_limb_holding": ("Active Hold & Camera Reach", "Limb hold, phone hold, or camera reach:"),
    "pose_action": ("Action Detail", "Optional deliberate gesture or action:"),
    "torso_pitch": ("Torso — Spine Pitch", "Sagittal spine pitch:"),
    "torso_side_support": ("Torso Side Lean — Hand Support", "Load-bearing hand contact:"),
    "torso_lateral_and_arch": ("Torso — Side Lean & Lateral Bend", "Side lean / pitch or lateral C-bend:"),
    "torso_support_type": ("Torso — Structural Support", "Support mode:"),
    "torso_support_object": ("Torso — Object Support", "Supporting object:"),
    "torso_support_arm_count": ("Arm Support — Limb Count", "How many limbs are bearing weight?"),
    "torso_support_arm_part": ("Arm Support — Bracing Contact", "Load-bearing anatomical contact:"),
    "torso_support_arm_target": ("Arm Support — Placement / Target", "Where the braced limb(s) make contact:"),
    "torso_slouch_arch": ("Torso — Slouch & Lumbar Arch", "Spine slouch or lower-back arch:"),
    "torso_chest_and_twist": ("Torso — Upper Chest & Twist", "Decoupled chest pitch and axial twist:"),
    "torso_chest_pitch_degree": ("Torso — Chest Pitch Degree", "How far upward is the chest pitched?"),
    "torso_twist_direction": ("Torso — Twist Direction", "Which way is the upper torso twisted?"),
    "torso_twist_degree": ("Torso — Twist Degree", "How strongly is the upper torso twisted?"),
    "shoulder_tilt": ("Shoulder Tilt", "Lower-shoulder side:"),
    "pelvis_orientation": ("Pelvis — Orientation", "Select base pelvic family:"),

    # Production
    "photo_hardware": ("1. Camera / Hardware", "Hardware / image-capture tier:"),
    "shoot_type": ("2. Shoot Type", "Production / shoot context:"),
}


# ---------------------------------------------------------------------------
# Direct per-option concise mappings where exact brevity shines
# ---------------------------------------------------------------------------

_ELEVATION_PLATES: dict[str, str] = {
    "upper_body_level": "High", "midsection_level": "Mid", "hip_level": "Low",
    "knee_level": "Knee", "ground_level": "Ground",
    "level_angle_horizontal_kneel": "Horizontal pose",
    "slightly_low": "Slight", "low": "Medium", "steeply_low": "Steep", "undershot": "Undershot",
    "slightly_elevated": "Slight", "elevated": "Medium", "steeply_elevated": "Steep",
}


_EXACT_BY_ID: dict[str, str] = {
    "sit_ledge_sit_glute_shelf": "Ass sit + glute shelf",
    "surfcat_soft": "Beds, sofas & cushions", "surfcat_seats": "Chairs & benches",
    "surfcat_tables": "Tables & counters", "surfcat_ledges": "Ledges, walls & steps",
    "surfcat_water": "Pool, bath & sink", "surfcat_outdoors": "Rock & car",
    "surfcat_figure": "Lower figure",
    "sit_ledge_sit_hover": "Ass hover + glute shelf",
    "sit_ledge_sit_overhang": "Ass sit overhang",
    "sit_overhang_partial": "Partial overhang",
    "sit_overhang_full": "Full overhang",
    "sit_lap_dance": "Lap-dance pose",
    "sit_lap_dance_glute_shelf": "Lap-dance pose + glute shelf",
    # Entry profile
    "standing": "Standing",
    "bending_over": "Bending over",
    "pelvic_undershot": "Pelvic undershot",
    "crouching": "Crouching / squatting",
    "kneeling": "Kneeling",
    "sitting": "Sitting",
    "lying_on_back": "Lying on back",
    "lying_on_side": "Lying on side",
    "lying_on_stomach": "Lying on stomach",

    # Primary framing
    "full_body": "Full-body",
    "lower_body": "Lower-body",
    "ankle_up": "Ankle-up",
    "knee_up": "Knee-up",
    "thigh_up": "Thigh-cropped",
    "hip_up": "Hip-up",
    "hip_cropped_macro": "Hip-cropped (macro)",
    "waist_up": "Waist-up",
    "chest_up": "Chest-up",
    "foreshortened": "Foreshortened",
    "foreshortened_full_body": "Full-body",
    "foreshortened_ankle": "Ankle-cropped",
    "foreshortened_knee": "Knee-cropped",
    "foreshortened_thigh": "Thigh-cropped",
    "foreshortened_hip": "Hip-cropped",
    "foreshortened_upper_body": "Upper body",
    "thigh_cropped_cross": "Thigh-cropped",
    "knee_cropped_cross": "Knee-cropped",
    "ankle_cropped": "Ankle-cropped",
    "knee_cropped": "Knee-cropped",
    "mixed_crop": "Mixed crop",
    "upper_body": "Upper body",

    # Hip-up leg visibility
    "hip_up_legs_visible": "Visible",
    "hip_up_legs_hidden": "Not visible",

    # Camera azimuth bracket
    "front_bracket": "Front",
    "three_quarter_front": "Three-quarter front",
    "side_bracket": "Side profile",
    "three_quarter_rear": "Three-quarter rear",
    "rear_bracket": "Rear",
    "head_end_override": "Head-end",
    "bottom_end_override": "Bottom-end",
    "broadside_override": "Broadside",
    "nadir_override": "Bottom-up (nadir)",
    "zenith_override": "Top-down (zenith)",
    "vertical_straight": "Straight down / up",
    "vertical_front": "Front",
    "vertical_3q_front": "Three-quarter front",
    "vertical_side": "Side",
    "vertical_3q_rear": "Three-quarter rear",
    "vertical_rear": "Rear",

    # Longitudinal side
    "anterior_side": "Anterior (front)",
    "posterior_side": "Posterior (back)",

    # Camera elevation group
    "level_upright": "Level",
    "low_group": "Low / looking up",
    "elevated_group": "Elevated / looking down",

    # Camera perspective
    "ots": "Over-the-shoulder",
    "pov": "POV",

    # Camera tilt direction
    "dutch_clockwise": "Clockwise",
    "dutch_counterclockwise": "Counterclockwise",

    # Composition placement
    "centered": "Centered",
    "off_center_left": "Left",
    "off_center_right": "Right",
    "off_center_top": "Top",
    "off_center_bottom": "Bottom",
    "off_center_top-left": "Top-left",
    "off_center_top-right": "Top-right",
    "off_center_bottom-left": "Bottom-left",
    "off_center_bottom-right": "Bottom-right",

    # Secondary figure
    "rule_a_already_in_prop": "Support figure (already in pose)",
    "limb_count_group__rule_a_braced_on_figure": "Braced on support figure",
    "rule_b_custom": "Contrasting secondary figure",

    # Standing archetype special IDs
    "standing_propped_surface": "Propped knee / foot",
    "standing_crossed_or_knee_cross": "Crossed / knee-cross",
    "standing_flush_wall_lean": "Flush wall lean",
    "standing_single_leg_occluded": "Single-leg occlusion",

    # Standing & Sitting foot stance (OMIT 'Feet'!)
    "omit_foot_stance": "Omit (cropped / occluded)",
    "stance_together": "Together",
    "stance_close_together": "Close together",
    "stance_in_a_line": "In a line",
    "stance_at_hip_width": "Hip width",
    "stance_wide_apart": "Wide apart",
    "stance_very_wide_apart": "Very wide apart",
    "sit_feet_together": "Together",
    "sit_feet_close": "Close together",
    "sit_feet_touching": "Touching",
    "sit_feet_in_a_line": "In a line",
    "sit_feet_hip": "Hip width",
    "sit_feet_wide": "Wide apart",
    "sit_feet_crossed_shins": "Crossed at shins",
    "sit_feet_crossed_feet": "Feet crossed",
    "sit_feet_crossed_ankles": "Crossed at ankles",
    "tilted_v_feet_close": "Close together",
    "tilted_v_feet_touching": "Touching",
    "tilted_v_feet_wide": "Wide apart",
    "feet_together": "Together",
    "feet_close_together": "Close together",
    "feet_hip_width": "Hip width",
    "feet_wide_apart": "Wide apart",
    "feet_inward_hip_width": "Hip width, angled inward",
    "omit_crouch_feet": "Omit (cropped / occluded)",

    # Stagger tiers (OMIT 'stagger'!)
    "stagger_slight": "Slight",
    "stagger_moderate": "Moderate",
    "stagger_long": "Long",
    "stagger_very_long": "Very long",

    # Cross tiers (OMIT 'cross' + prose essay!)
    "cross_tier_soft_press": "Soft press",
    "cross_tier_partial": "Partial",
    "cross_tier_moderate": "Moderate",
    "cross_tier_deep": "Deep",
    "standing_cross_soft_press": "Soft press",
    "standing_cross_partial": "Partial",
    "standing_cross_moderate": "Moderate",
    "standing_cross_deep": "Deep",

    # Knee bends (OMIT 'Active leg' / 'Crossed knee'!)
    "step_knee_straight": "Straight",
    "step_knee_slight": "Slightly bent",
    "step_knee_moderate": "Moderately bent",
    "step_knee_bent": "Sharply bent",
    "thigh_cross_knee_straight": "Straight",
    "thigh_cross_knee_slight": "Slightly bent",
    "thigh_cross_knee_moderate": "Moderately bent",
    "thigh_cross_knee_sharp": "Sharply bent",
    "generic_bend_slight": "Slightly bent",
    "generic_bend_moderate": "Moderately bent",
    "generic_bend_sharp": "Sharply bent",
    "flush_knee_unspecified": "Unspecified",
    "sway_side_unspecified": "Unspecified",

    # Thigh orientation
    "thigh_closed": "Closed (front shown)",
    "thigh_open": "Open (broadside shown)",

    # Outward shift
    "sway_no_shift": "None",
    "sway_shift_slight": "Slight",
    "sway_shift_moderate": "Moderate",
    "sway_shift_wide": "Wide",
    "generic_shift_slight": "Slight",
    "generic_shift_moderate": "Moderate",
    "generic_shift_wide": "Wide",

    # Generic width / M-spread width / Tilted-V width
    "generic_width_slight": "Slightly apart",
    "generic_width_moderate": "Moderately apart",
    "generic_width_wide": "Wide apart",
    "m_width_moderate": "Moderately apart",
    "m_width_full": "Fully apart (~180°)",
    "tilted_v_width_apart": "Apart (moderate)",
    "tilted_v_width_full": "Fully apart (~180°)",

    # Lift height
    "lift_low": "Low (foot-lift)",
    "lift_middle": "Moderate (shin-lift)",
    "lift_high": "High (sharp shin-lift)",

    # Kneeling shin details (OMIT 'Tier N ...: and the shins ')
    "sh_both_grounded": "Level along ground",
    "sh_both_grounded_propped_toes": "Level along ground, on toes",
    "sh_both_grounded_feet_close": "Level along ground, feet close",
    "sh_both_grounded_feet_touching": "Level along ground, feet touching",
    "sh_both_grounded_splayed": "Level along ground, splayed outward",
    "sh_both_grounded_crossed_ankles": "Level along ground, ankles crossed",
    "sh_both_slightly_up": "Slightly upward in air",
    "sh_both_up": "Upward in air",
    "sh_both_up_crossed_ankles": "Upward in air, ankles crossed",
    "sh_both_vert": "Vertical in air",
    "sh_occluded": "Omit (occluded / cropped)",

    # Sitting recline / seat height / splay / lift count / pelvis regime
    "recline_yes": "Semi-reclined",
    "recline_full": "Fully reclined",
    "seat_low": "Low",
    "seat_standard": "Standard",
    "seat_high": "High",
    "surf_floor": "Floor / ground",
    "surf_surface": "Unspecified surface",
    "custom_surface": "Custom object…",
    "rear_braced_knee_pop": "Knee-pop",
    "lift_single": "One leg",
    "lift_single_side_hip": "One leg (on side hip)",
    "splay_asymmetrical": "Asymmetrical",
    "side_stacked_upper_lower": "Side-stacked (upper / lower)",

    # Sitting knee-pop detail & tilted-V detail (preserve key parenthetical shin traits!)
    "kneepop_sharp_ext_straight": "Sharply bent (shin forward); other extended straight",
    "kneepop_outward_ext_straight": "Bent upward & slightly outward; other extended straight",
    "kneepop_planted_ext_soft": "Bent upward (shin vertical); other loosely extended",
    "tilted_v_vert_inline_level": "Raised leg forward (shin vertical); lower shin level",
    "tilted_v_vert_sharp_level": "Raised shin vertical; lower sharply bent, shin level",
    "tilted_v_vert_folded": "Raised shin vertical; lower leg tightly folded",
    "tilted_v_fwd_level": "Raised shin forward; lower shin level",
    "tilted_v_fwd_folded": "Raised shin forward; lower leg tightly folded",
    "tilted_v_bwd_level": "Raised shin backward; lower shin level",
    "tilted_v_bwd_folded": "Raised shin backward; lower leg tightly folded",

    # Sitting knee rotation (OMIT 'knee(s) rotated'!)
    "knee_rot_both_inward": "Both inward",
    "knee_rot_inward_unspecified": "One inward (unspecified)",
    "knee_rot_both_outward": "Both outward",
    "knee_rot_outward_unspecified": "One outward (unspecified)",
    "knee_rot_tier_slight": "Slightly",
    "knee_rot_tier_sharp": "Sharply",

    # Sitting crossed sub-steps
    "standard_cross": "Standard cross",
    "low_sit_cross": "Low-sit cross",
    "tilted_hip_cross": "Tilted hip cross",
    "edge_sit_cross": "Edge sit cross",
    "leg_hook_cross": "Leg-hook cross",
    "under_thigh_cross": "Under-thigh cross",
    "raised_thigh_cross": "Under-thigh cross",
    "high_thigh_cross": "Crossed at the thigh",
    "high_thigh_open_knee_gap": "Crossed at the thigh + open gap",
    "open_knee_gap": "Crossed at the knees + open gap",
    "upper_thigh_hovering": "Hovering above thigh",
    "thigh_up_slight": "Slightly upward",
    "thigh_up_moderate": "Moderately upward",
    "thigh_up_sharp": "Sharply upward",
    "under_unseen": "Not visible / occluded",
    "under_planted": "Planted flat",
    "under_resting_surface": "Resting on surface",
    "under_toes": "Propped on toes",
    "under_dangling": "Dangling",
    "under_vertical": "Vertical",
    "under_horizontal_ground": "Horizontal along the surface",
    "over_vertical": "Vertical",
    "hooked_ankle": "Hooked behind ankle",
    "over_foot_pointed": "Pointed",
    "over_foot_resting_surface": "Resting on surface",
    "over_foot_resting_higher": "Resting higher on surface",

    # Footwear
    "high_heels_planted": "High heels",
    "high_heels_tiptoe": "High heels — on toes",
    "barefoot_propped_on_toes": "Barefoot / flat — on toes",

    # Torso lateral & arch / chest & twist / side support
    "side_support_unspecified": "Unspecified / unseen",
    "side_support_hand_thigh": "Hand on thigh",
    "side_support_hand_knee": "Hand on knee",
    "side_lean": "Leaning to the side",
    "side_lean_support": "Leaning to the side with support",
    "side_pitch": "Pitched to the side",
    "side_pitch_support": "Pitched to the side with support",
    "side_sharp_pitch": "Sharply pitched to the side",
    "side_sharp_pitch_support": "Sharply pitched to the side with support",
    "lateral_bend_left": "Bent laterally left",
    "lateral_bend_right": "Bent laterally right",
    "lateral_bend_side": "Bent laterally to the side",
    "torso_slouched": "Slouched",
    "torso_arched": "Arched",
    "no_lateral_no_arch": "None",
    "no_lateral_with_arch": "Arched lower back",
    "no_lateral_slouched": "Slouched",
    "whole_torso_lean_no_arch": "Whole-torso side lean",
    "whole_torso_lean_with_arch": "Whole-torso side lean + arch",
    "and_to_the_side_no_arch": "Compound side lean",
    "and_to_the_side_with_arch": "Compound side lean + arch",
    "c_curve_leaning_no_arch": "Lateral C-curve",
    "c_curve_leaning_with_arch": "Lateral C-curve + arch",
    "angled_to_side_no_arch": "Diagonal side angle",
    "angled_to_side_with_arch": "Diagonal side angle + arch",
    "twist_only": "Upper torso twisted",
    "chest_upright": "Chest upright",
    "chest_upright_and_rotated": "Chest upright + twisted",
    "chest_pitched_upward": "Chest pitched upward",
    "chest_pitched_upward_and_rotated": "Chest pitched upward + twisted",

    # Production (Photo & Shoot)
    "professional_dslr": "Professional DSLR",
    "smartphone": "Smartphone",
    "low_quality_amateur": "Low-quality amateur",
    "analog_film": "Analog film",
    "ai_reimagined_video": "AI-reimagined video (DSLR)",
    "ai_reimagined_smartphone": "AI-reimagined smartphone (DSLR)",
    "ai_upscaled": "AI upscaled",
    "studio": "Studio",
    "on_location": "On-location",
    "interior": "Interior",
    "casting": "Casting",
    "editorial": "Editorial",
    "red_carpet": "Red carpet",
    "track_and_field": "Track & field",
    "lifestyle": "Lifestyle",
    "casual_snapshot": "Casual snapshot",
    "candid": "Candid",
    "self_timer": "Self-timer",
    "mirror_selfie": "Mirror selfie",
    "body_selfie": "Body selfie",
    "selfie": "Selfie",
}


def _cap(text: str) -> str:
    text = text.strip()
    return (text[0].upper() + text[1:]) if text else text


def _strip_parens_and_quotes(text: str) -> str:
    out = re.sub(r"\s*\([^()]*\)", "", text)
    out = re.sub(r"\s*\([^()]*\)", "", out)
    return out.strip()


def _concise_silent(node_id: str, label: str, state: dict) -> str:
    low = label.lower()
    if "omit this step's clause" in low:
        return "🔇 Silent"
    if node_id == "sitting_foot_stance" and "uncrossed" in low:
        return "Uncrossed"
    if node_id == "sitting_knee_pop_detail":
        return "Bent upward (shin vertical); other extended straight (default)"
    if node_id == "sitting_tilted_v_detail":
        return "Vertical"
    if node_id == "sitting_tilted_v_thigh":
        return "Upward"
    if node_id == "sitting_tilted_v_direction":
        return "Outward"
    if node_id == "sitting_tilted_v_lower_direction":
        return "Outward"
    if node_id == "sitting_tilted_v_lower":
        return "Level"
    if "silent / n/a" in low:
        return "🔇 Silent / N/A"
    if "shin not visible" in low or "shins not visible" in low:
        return "🔇 Silent (not visible)"
    if low.startswith("🔇 silent"):
        return "🔇 Silent"
    if node_id in ("standing_stagger", "sitting_stagger"):
        return "Aligned"
    if node_id in ("sitting_recline", "sitting_crossed_recline"):
        return "Upright (not reclined)"
    if node_id == "sitting_rear_braced_module":
        return "Standard rear-braced"
    if node_id == "sitting_lift_count":
        return "Both shins" if state.get("pose_archetype") == "sitting_leg_lift" else "Both thighs"
    if node_id == "sitting_splay_mode":
        return "Symmetrical"
    if node_id == "sitting_crossed_module":
        return "Generic crossed"
    if node_id == "sitting_crossed_knee_gap":
        return "Crossed at the knees"
    if node_id == "sitting_crossed_thigh_pitch":
        return "Level"
    if node_id == "sitting_knee_rotation":
        return "Neutral"
    if node_id == "sitting_knee_rotation_tier":
        return "Moderately (default)"
    if node_id == "standing_distal_angle_tier":
        return "Moderate (default)"
    if node_id in ("sitting_tilted_v_width", "sitting_m_spread_width"):
        return "Wide apart (default)"
    if node_id == "standing_generic_width":
        return "Apart (unspecified)"
    if node_id == "standing_generic_shift":
        return "Outward (unspecified)"
    if node_id == "standing_generic_bend":
        return "Bent (unspecified)"
    if node_id == "standing_generic_forward_degree":
        return "Forward (unspecified)"
    if node_id == "standing_generic_both_knee_bend":
        return "Unspecified"
    if node_id == "standing_generic_detail":
        return "None / unspecified"
    if node_id == "pelvis_leg_regime":
        return "Left / right (unstacked)"
    if node_id == "camera_longitudinal_side":
        return "Symmetrical / unqualified"
    if node_id.startswith("torso_support_"):
        return "Unspecified / unseen"
    if low == "unspecified / skip":
        return "Skip"
    if low.startswith(("unspecified", "unknown", "knee bend unspecified")):
        return "Unspecified"
    if low.startswith("level or unclear"):
        return "Level / unspecified"
    cleaned = _strip_parens_and_quotes(label)
    if "default" in low and "default" not in cleaned.lower():
        cleaned = f"{cleaned} (default)"
    return _cap(_shorten_leg_clause(node_id, cleaned))


def _concise_archetype(node_id: str, oid: str, label: str) -> str:
    if oid == "__silent_default__":
        return "🔇 Silent"
    if oid in _EXACT_BY_ID:
        return _EXACT_BY_ID[oid]
    base = _strip_parens_and_quotes(label)
    base = re.sub(r"\s*\[[^\]]*\]", "", base).strip()
    head, _, tail = base.partition(" — ")
    head = head.strip()
    tail = tail.strip()

    if node_id == "standing_archetype":
        if head.lower() == "standing":
            return _cap(tail) if tail else "Standard"
        s = re.sub(r"^Standing\s+in\s+an?\s+", "", head, flags=re.I)
        s = re.sub(r"^Standing\s+with\s+", "With ", s, flags=re.I)
        s = re.sub(r"^Standing\s+", "", s, flags=re.I)
        s = re.sub(r"\s+pose$", "", s, flags=re.I)
        return _cap(s)

    if node_id in ("sitting_archetype", "sitting_ledge_menu"):
        if oid == "sit_standard":
            return "Standard sit"
        if oid == "sit_crossed":
            return "Crossed legs"
        if oid == "sit_rear_braced":
            return "Rear-braced"
        if oid == "sit_straddling":
            return "Straddling"
        if oid in ("sit_ledge_sit", "sit_ledge_menu"):
            return "Ass sit"
        s = re.sub(r"^Sitting(?:\s+on\s+a\s+raised\s+surface)?\s+in\s+an?\s+", "", head, flags=re.I)
        s = re.sub(r"^Sitting,\s*", "", s, flags=re.I)
        s = re.sub(r"^Sitting\s+", "", s, flags=re.I)
        s = re.sub(r"\s+pose$", "", s, flags=re.I)
        return _cap(s)

    if trees.is_kneel_page(node_id):
        if oid == "kn_bare_base":
            return "Just kneeling"
        if oid == "kn_upright_menu":
            return "Upright kneeling"
        if oid == "kn_dog_menu":
            return "Dog pose"
        if oid == "kn_prop_menu":
            return "Prop variations"
        if oid == "kn_kneeling":
            return "Kneeling"
        if oid == "kn_glute_arch_group":
            return "Glute-arch"
        s = re.sub(r"^Kneeling\s+in\s+an?\s+", "", head, flags=re.I)
        s = re.sub(r"^Kneeling\s+on\s+", "On ", s, flags=re.I)
        s = re.sub(r"^Kneeling,\s*", "", s, flags=re.I)
        s = re.sub(r"^Kneeling\s+", "", s, flags=re.I)
        s = re.sub(r"\s+pose(?=,|$)", "", s, flags=re.I)
        s = re.sub(r"\bhand\s*/\s*hands\b", "hand(s)", s, flags=re.I)
        s = re.sub(r"\barm\s*/\s*arms\b", "arm(s)", s, flags=re.I)
        s = re.sub(r"\belbow\s*/\s*elbows\b", "elbow(s)", s, flags=re.I)
        return _cap(s)

    if node_id == "crouching_archetype":
        if oid == "crouching_base":
            return "Standard squat"
        s = re.sub(r"^Crouching\s+in\s+an?\s+", "", head, flags=re.I)
        s = re.sub(r"^Crouching\s+while\s+", "", s, flags=re.I)
        s = re.sub(r"^Crouching,\s*", "", s, flags=re.I)
        s = re.sub(r"^Crouching\s+", "", s, flags=re.I)
        s = re.sub(r"\s+pose(?=\s|,|$)", "", s, flags=re.I)
        s = re.sub(r"\bhand\s*/\s*hands\b", "hand(s)", s, flags=re.I)
        s = re.sub(r"\barm\s*/\s*arms\b", "arm(s)", s, flags=re.I)
        return _cap(s)

    if node_id == "bending_over_archetype":
        s = re.sub(r"^Bending\s+over\s+in\s+an?\s+", "", head, flags=re.I)
        s = re.sub(r"^Bending\s+over\s+", "", s, flags=re.I)
        s = re.sub(r"\s+pose(?=,|$)", "", s, flags=re.I)
        s = re.sub(r",\s*with\s+the\s+", " — ", s, flags=re.I)
        return _cap(s)

    if node_id == "nadir_undershot_archetype":
        s = re.sub(r"^Pelvic\s+undershot\s+in\s+an?\s+", "", head, flags=re.I)
        s = re.sub(r"\s+pelvic\s+undershot\s+pose$", "", s, flags=re.I)
        s = re.sub(r"^Pelvic\s+undershot\s+pose$", "Standard undershot", s, flags=re.I)
        s = re.sub(r"\s+pose$", "", s, flags=re.I)
        return _cap(s)

    if node_id == "straddling_archetype":
        s = re.sub(r"^Straddling\s+an?\s+", "", head, flags=re.I)
        s = re.sub(r"^Straddling\s+", "", s, flags=re.I)
        return _cap(s)

    if node_id == "lying_on_back_archetype":
        if oid == "supine_standard":
            return "Standard / hook-lying"
        s = re.sub(r"^Lying\s+on\s+back\s+in\s+an?\s+", "", head, flags=re.I)
        s = re.sub(r"^Lying\s+on\s+back,\s*", "", s, flags=re.I)
        s = re.sub(r"^Lying\s+on\s+back\s*", "", s, flags=re.I)
        s = re.sub(r"\s+pose(?=,|$)", "", s, flags=re.I)
        return _cap(s) or "Standard"

    if node_id == "lying_on_side_archetype":
        if head.lower() == "lying on side":
            return "Standard"
        s = re.sub(r"^Lying\s+on\s+side\s+in\s+an?\s+", "", head, flags=re.I)
        s = re.sub(r"^Lying\s+on\s+side,\s*", "", s, flags=re.I)
        s = re.sub(r"^Lying\s+on\s+side\s+", "", s, flags=re.I)
        s = re.sub(r"\s+pose(?=,|$)", "", s, flags=re.I)
        s = re.sub(r"\belbow\s*/\s*elbows\b", "elbow(s)", s, flags=re.I)
        s = re.sub(r"\bhand\s*/\s*hands\b", "hand(s)", s, flags=re.I)
        return _cap(s)

    if node_id == "lying_on_stomach_archetype":
        s = re.sub(r"^Lying\s+on\s+stomach(?:\s+in\s+an?\s+|\s*,\s*|\s*)", "", head, flags=re.I).strip()
        s = re.sub(r"\s+pose(?=,|$)", "", s, flags=re.I)
        s = re.sub(r"(?:^|,\s*)with\s+the\s+", ", ", s, flags=re.I).lstrip(", ").strip()
        s = re.sub(r"\belbow\s*/\s*elbows\b", "elbow(s)", s, flags=re.I)
        s = re.sub(r"\bhip\s*/\s*hips\b", "hip(s)", s, flags=re.I)
        s = re.sub(r"\bpropped\s+up\s+on\b", "propped on", s, flags=re.I)
        return _cap(s) if s else "Standard"

    return _cap(head)


def _shorten_leg_clause(node_id: str, text: str) -> str:
    s = text.strip().rstrip(".")
    if ": " in s:
        prefix, rest = s.split(": ", 1)
        p_low = prefix.lower()
        if p_low == "standing in a cross-step pose":
            return "Cross-step"
        if p_low in ("high thigh scissor cross", "low ankle scissor cross", "low foot lift"):
            return _cap(prefix)
        if node_id in ("kneeling_shin_details", "crouching_leg_details"):
            s = rest
        elif any(k in p_low for k in ("extended along ground", "extended inline", "hook-lying", "prone shin elevation", "bent seated legs", "extended straight legs", "tier 5", "divergent shins")):
            s = rest
    s = re.sub(r"^and\s+the\s+shins\s+", "", s, flags=re.I)
    s = re.sub(r"^the\s+legs\s+are\s+", "", s, flags=re.I)
    s = re.sub(r"^legs\s+", "", s, flags=re.I)
    s = re.sub(r",\s*with\s+the\s+thighs\s+", " — thighs ", s, flags=re.I)
    s = re.sub(r"\s+and\s+the\s+shins\s+", ", shins ", s, flags=re.I)
    if node_id == "sitting_m_spread_detail":
        s = re.sub(r"^spread\s+wide\s+apart\s+and\s+", "", s, flags=re.I)
    if node_id == "sitting_perch_sit_detail":
        s = re.sub(r"\s+towards\s+the\s+ground", "", s, flags=re.I)
    if node_id == "lying_on_stomach_leg_details":
        s = re.sub(r"\s+at\s+the\s+knees\b", "", s, flags=re.I)
        s = re.sub(r"\s*—\s*thighs\s+inline\s+with\s+the\s+torso(?:,\s*|$)", lambda m: " — " if "," in m.group(0) else "", s, flags=re.I)
        s = re.sub(r"^at\s+hip\s+width\b", "Hip width", s, flags=re.I)
    return _cap(s)


def _concise_side_option(node_id: str, oid: str, label: str) -> str | None:
    m_over = re.match(
        r"^(Left|Right|Near|Far|Upper|Lower)\s+(?:shin|ankle|leg|thigh)\s+crossed\s+(?:over|in front of)\s+(left|right|near|far|upper|lower)\s+(?:shin|ankle|leg|thigh)$",
        label.strip(),
        re.I,
    )
    if m_over:
        return f"{m_over.group(1).capitalize()} over {m_over.group(2).lower()}"

    m_krot2 = re.match(
        r"^(Left|Right|Near|Far|Upper|Lower)\s+knee\s+rotated\s+(inward|outward),\s*(left|right|near|far|upper|lower)\s+knee\s+rotated\s+(inward|outward)$",
        label.strip(),
        re.I,
    )
    if m_krot2:
        return f"{m_krot2.group(1).capitalize()} {m_krot2.group(2).lower()}, {m_krot2.group(3).lower()} {m_krot2.group(4).lower()}"

    m_krot1 = re.match(
        r"^(Left|Right|Near|Far|Upper|Lower)\s+knee\s+rotated\s+(inward|outward)$",
        label.strip(),
        re.I,
    )
    if m_krot1:
        return f"{m_krot1.group(1).capitalize()} {m_krot1.group(2).lower()}"

    m_comp = re.match(
        r"^(Left|Right|Near|Far|Upper|Lower)\s+(?:leg|shin|thigh|foot)\s+([^;]+);\s*(left|right|near|far|upper|lower)\s+(?:leg|shin|thigh|foot)\s+(.+)$",
        label.strip(),
        re.I,
    )
    if m_comp:
        return f"{m_comp.group(1).capitalize()} {m_comp.group(2).strip()}, {m_comp.group(3).lower()} {m_comp.group(4).strip()}"

    if node_id in (
        "standing_stagger_side", "sitting_stagger_side", "standing_side_sway_side",
        "standing_generic_side", "sitting_lift_side", "sitting_knee_pop_side",
        "sitting_splay_side", "sitting_tilted_v_side", "shoulder_tilt",
        "standing_split_torso_direction", "sitting_foot_side",
    ) or node_id.startswith("leg_side__"):
        cleaned = _strip_parens_and_quotes(label)
        m_side = re.match(
            r"^(?:Shoulders\s+tilted\s+|Torso\s+tilted\s+towards\s+the\s+)?(Left|Right|Near|Far|Upper|Lower)\b",
            cleaned,
            re.I,
        )
        if m_side and ";" not in cleaned:
            return m_side.group(1).capitalize()
        if cleaned.lower() in ("both legs forward", "both thighs forward"):
            return "Both forward"
    return None


def _concise_arm_label(node_id: str, oid: str, label: str) -> str:
    if oid == "none":
        return "None"
    if oid == "unseen_support":
        return "Unseen backrest / support"
    s = _strip_parens_and_quotes(label).lstrip(", ").strip()
    s = re.sub(r"^with\s+the\s+", "", s, flags=re.I)
    s = re.sub(r"^with\s+", "", s, flags=re.I)
    s = re.sub(r"\bthe\s+foot\s*/\s*feet\b", "foot / feet", s, flags=re.I)
    s = re.sub(r"\bfoot\s*/\s*feet\b", "foot / feet", s, flags=re.I)
    if node_id == "arm_limb_holding":
        s = re.sub(r"^(?:one\s+|both\s+)?hand\s*/\s*hands\s+", "", s, flags=re.I)
        s = re.sub(r"^(?:one\s+|both\s+)?hands?\s+", "", s, flags=re.I)
        s = re.sub(r"^arm\s*/\s*arms\s+", "Arm(s) ", s, flags=re.I)
        s = re.sub(r"\bthe\s+([a-z]+)\s*/\s*\1s\b", r"\1(s)", s, flags=re.I)
        s = re.sub(r"\ba\s+phone\b", "phone", s, flags=re.I)
        s = re.sub(r"\bthe\s+(shin\s+and\s+ankle|thigh|knee|shin|ankle|foot|feet)\b", r"\1", s, flags=re.I)
    else:
        s = re.sub(r"\bhand\s*/\s*hands\b", "hand(s)", s, flags=re.I)
        s = re.sub(r"\barm\s*/\s*arms\b", "arm(s)", s, flags=re.I)
        s = re.sub(r"\belbow\s*/\s*elbows\b", "elbow(s)", s, flags=re.I)
        s = re.sub(r"\bforearm\s*/\s*forearms\b", "forearm(s)", s, flags=re.I)
        s = re.sub(r"\bknee\s*/\s*knees\b", "knee(s)", s, flags=re.I)
        s = re.sub(r"^propped\s+up\s+on\s+", "Propped on ", s, flags=re.I)
    return _cap(s)


def _concise_seated_tier(node_id: str, prompt: str, oid: str, label: str, existing_disp: str | None) -> str:
    src = existing_disp or label
    p_low = (prompt or "").lower()
    if ": " in src and not existing_disp:
        src = _shorten_leg_clause(node_id, src)
    s = re.sub(r"^The\s+legs\s+are\s+", "", src, flags=re.I)
    if s.lower() == "at hip width":
        return "Hip width"
    if "seated leg style" in p_low and s.lower() == "bent seated legs":
        return "Bent"
    if "shin orientation" in p_low:
        s = re.sub(r"^Shins?\s+", "", s, flags=re.I)
        s = re.sub(r"^Angled\s+", "", s, flags=re.I)
        s = re.sub(r"\s+along\s+the\s+ground$", " along ground", s, flags=re.I)
        return _cap(s)
    if any(k in p_low for k in ("thigh pitch", "thigh elevation", "thigh splay", "thigh outward angle")):
        s = re.sub(r"^Angled\s+", "", s, flags=re.I)
        s = re.sub(r"\s+towards\s+the\s+ground$", "", s, flags=re.I)
        return _cap(s)
    return _cap(s)


def _concise_bucket_label(tab: str, node_id: str, node: dict, opt: dict, state: dict) -> str:
    oid = str(opt.get("id", ""))
    raw_label = str(opt.get("label", ""))

    if opt.get("custom_support_plate") and opt.get("display_label"):
        return str(opt["display_label"])

    if oid == "custom_surface" and node_id in ("torso_support_object", "torso_support_arm_target"):
        return "Custom (one-off)…"

    if oid == "__silent_default__":
        return _concise_silent(node_id, raw_label, state)

    if node_id == "sitting_leg_details" and oid.startswith("ltuck_"):
        match = re.match(r"ltuck_(slightly_folded|moderately_folded|drawn_up)_(.+)$", oid)
        if match:
            tiers = {"slightly_folded": "Slightly folded upward", "moderately_folded": "Moderately folded upward",
                     "drawn_up": "Drawn upward"}
            patterns = {"flush": "Stacked", "flush_tucked": "Tucked", "overlapped": "Overlapped",
                        "offset_higher": "Offset higher", "offset_fwd": "Offset forward",
                        "stagger_mod": "Moderate stagger", "stagger_wide": "Wide stagger"}
            suffix = match.group(2)
            pattern = next((label for key, label in patterns.items() if suffix == key or suffix.startswith(key + "_")), "L-tuck")
            return f"{tiers[match.group(1)]} · {pattern}"

    # Every elevation caption shares its opening words, so plates show only the difference.
    if node_id == "camera_elevation_tier" and oid in _ELEVATION_PLATES:
        return _ELEVATION_PLATES[oid]

    if node_id == "sitting_spread_width":
        return {"moderately_apart": "Moderately apart", "wide_apart": "Wide apart",
                "fully_apart": "Fully apart"}.get(oid, _cap(raw_label))
    if node_id == "sitting_m_spread_width":
        return {"m_width_moderate": "Moderately apart", "m_width_full": "Fully apart"}.get(oid, _cap(raw_label))

    if oid.startswith("seated_group__"):
        return _concise_seated_tier(node_id, node.get("prompt", ""), oid, raw_label, opt.get("display_label"))

    if oid.startswith("choose_module_"):
        return _concise_archetype("standing_archetype", oid.removeprefix("choose_module_"), raw_label)

    if oid == "none":
        if node_id == "secondary_figure":
            return "Single subject only"
        if node_id == "footwear":
            return "Barefoot / flat"
        return "None"

    if oid == "sit_feet_crossed_shins" and node_id == "sitting_foot_stance":
        vis = node.get("ui_buckets") or node.get("buckets") or node.get("options") or []
        if {o.get("id") for o in vis} <= {"__silent_default__", "sit_feet_crossed_shins"}:
            return "Crossed"
        return "Crossed at shins"

    if oid in _EXACT_BY_ID:
        return _EXACT_BY_ID[oid]

    if oid.startswith("leg_pair__foot_resting_on_"):
        return "Resting on other foot"

    if oid.startswith("leg_pair__sh_both_up_") and oid.endswith("_higher"):
        return "Upward in air, one shin higher"
    if oid.startswith("leg_pair__sh_split_"):
        return "One grounded, one upward in air"

    if node_id.endswith("_archetype") or node_id == "sitting_ledge_menu" or trees.is_kneel_page(node_id):
        return _concise_archetype(node_id, oid, raw_label)

    if node_id.startswith("limb_count__"):
        if oid == "one":
            return "One"
        if oid == "both":
            return "Both"

    side_lbl = _concise_side_option(node_id, oid, raw_label)
    if side_lbl:
        return side_lbl

    if node_id == "secondary_crop" or node_id.startswith("secondary_detail_region_"):
        s = re.sub(r"\s+occlusion\s+or\s+cutoff$", "", _strip_parens_and_quotes(raw_label), flags=re.I)
        s = re.sub(r"^No\s+secondary\s+cutoff\s+or\s+occlusion$", "None", s, flags=re.I)
        return _cap(s)

    if node_id.startswith("secondary_detail_count_"):
        if oid == "one":
            return "One (unspecified)"
        if oid in ("left", "right", "near", "far", "both"):
            return oid.capitalize()

    if node_id.startswith("secondary_detail_level_"):
        s = _strip_parens_and_quotes(raw_label)
        s = re.sub(r"^From\s+the\s+", "", s, flags=re.I)
        s = re.sub(r"^Entire\s+selected\s+area\s+hidden$", "Entire area", s, flags=re.I)
        return _cap(s)

    if node_id == "secondary_figure_detail":
        s = raw_label.lstrip(", ").strip()
        s = re.sub(r"^with\s+an?\s+", "", s, flags=re.I)
        s = re.sub(r"\bfigure\s+", "— ", s, count=1, flags=re.I)
        return _cap(s)

    if node_id == "camera_elevation_tier":
        s = _strip_parens_and_quotes(raw_label)
        s = re.sub(r"^approximately\s+at\s+", "", s, flags=re.I)
        s = re.sub(r"^from\s+an?\s+", "", s, flags=re.I)
        return _cap(s)

    if node_id in ("camera_azimuth_detail", "camera_tilt_strength", "camera_tilt_direction", "camera_perspective"):
        if oid == "standard":
            return "Standard"
        s = _strip_parens_and_quotes(raw_label).split(" — ", 1)[0]
        s = re.sub(r"\s+view$", "", s, flags=re.I)
        return _cap(s)

    if node_id.startswith("seated_leg_tier__"):
        import seated_leg_tiers
        parsed = seated_leg_tiers.parse(node_id)
        origin_t = parsed[0] if parsed else ""
        if oid.startswith("seated_group__") or opt.get("display_label"):
            return _concise_seated_tier(node_id, node.get("prompt", ""), oid, raw_label, opt.get("display_label"))
        if origin_t and origin_t not in ("sitting_leg_details", "straddling_leg_details"):
            return _concise_bucket_label(tab, origin_t, node, opt, state)
        return _concise_seated_tier(node_id, node.get("prompt", ""), oid, raw_label, opt.get("display_label"))

    if node_id in ("sitting_leg_details", "straddling_leg_details"):
        return _concise_seated_tier(node_id, node.get("prompt", ""), oid, raw_label, opt.get("display_label"))

    if node_id in ("sitting_crossed_under_shin", "sitting_crossed_over_shin"):
        s = _strip_parens_and_quotes(raw_label)
        s = re.sub(r"^Angled\s+", "", s, flags=re.I)
        return _cap(s)

    if node_id == "standing_distal_angle_tier":
        s = re.sub(r"^Angled\s+", "", _strip_parens_and_quotes(raw_label), flags=re.I)
        return _cap(s)

    if node_id == "standing_distal_orientation":
        s = raw_label.replace(" (silent default)", "")
        s = s.replace("no feet propped on the toes", "flat")
        s = s.replace("both feet propped on the toes", "both on toes")
        s = s.replace("foot propped on the toes", "one on toes")
        return _cap(s)

    if node_id == "standing_propped_surface":
        s = _strip_parens_and_quotes(raw_label)
        s = re.sub(r"^Standing\s+with\s+one\s+", "One ", s, flags=re.I)
        s = re.sub(r"\s+in\s+a\s+bent-over\s+glute-arch\s+pose$", " — bent-over glute-arch", s, flags=re.I)
        return _cap(s)

    if node_id in ("arm_configuration", "arm_limb_holding", "sitting_rear_brace"):
        return _concise_arm_label(node_id, oid, raw_label)

    if node_id in ("torso_pitch", "pelvis_orientation") or node_id.startswith("seated_leg_tier__pelvis_orientation__"):
        return _cap(_strip_parens_and_quotes(raw_label))

    if node_id.endswith(("_leg_details", "_shin_details", "_detail")):
        return _shorten_leg_clause(node_id, _strip_parens_and_quotes(raw_label))

    cleaned = _strip_parens_and_quotes(raw_label)
    if " — '" in cleaned:
        cleaned = cleaned.split(" — '", 1)[0].strip()
    return _cap(cleaned or raw_label)


def _dynamic_header(tab: str, node_id: str, node: dict, state: dict) -> tuple[str | None, str | None]:
    if node_id == "kneeling_leg_details" and state.get("kneeling_category") == "floor_fold_heel_sit":
        return ("Heel-Sit — Spacing", "How far apart are the legs?")

    if node_id == "standing_thigh_cross_knee_bend":
        if "soft" in (node.get("title") or "").lower():
            return ("Soft Thigh Press — Knee Bend", node.get("prompt"))
        return ("Thigh-Cross — Crossed Knee Bend", "Knee bend of the crossed leg:")

    if node_id.startswith("seated_leg_tier__pelvis_orientation__"):
        p_low = (node.get("prompt") or "").lower()
        if "direction" in p_low:
            return ("Pelvis — Direction", node.get("prompt"))
        if "horizontal" in p_low:
            return ("Pelvis — Horizontal Orientation", node.get("prompt"))
        return ("Pelvis — Specific Configuration", node.get("prompt"))

    if node_id.startswith("seated_leg_tier__"):
        import seated_leg_tiers
        parsed = seated_leg_tiers.parse(node_id)
        origin_t = parsed[0] if parsed else ""
        p_low = (node.get("prompt") or "").lower()
        origin_headers = {
            "sitting_crossed_under_shin": "Crossed Legs — Lower Shin",
            "sitting_crossed_over_shin": "Crossed Legs — Upper Shin",
            "torso_pitch": "Torso — Spine Pitch",
            "torso_lateral_and_arch": "Torso — Side Lean & Lateral Bend",
            "standing_leg_details": "Standing — Legs",
            "crouching_leg_details": "Crouching — Squat & Legs",
            "kneeling_leg_details": "Kneeling — Thighs & Knees",
            "kneeling_shin_details": "Kneeling — Shins & Feet",
            "sitting_perch_sit_detail": "Perch-Sit — Legs",
            "sitting_spread_detail": "Sitting Spread — Legs",
            "sitting_m_spread_detail": "Sitting M-Spread — Legs",
            "sitting_hip_sit_detail": "Hip-Sit — Legs",
            "sitting_tilted_v_detail": "Tilted V — Legs",
            "sitting_thigh_lift_detail": "Thigh-Lift — Legs",
            "sitting_leg_lift_detail": "Shin-Lift — Height",
            "lying_on_back_leg_details": "Supine — Legs",
            "lying_on_stomach_leg_details": "Prone — Legs",
            "lying_on_side_leg_details": "Side-Lying — Legs",
        }
        if origin_t in origin_headers:
            return (origin_headers[origin_t], node.get("prompt"))
        prefix = "Straddling" if "straddling" in node_id else "Sitting"
        if "shin orientation" in p_low:
            return (f"{prefix} — Shin Orientation", node.get("prompt"))
        if "knee bend" in p_low:
            return (f"{prefix} — Knee Bend", node.get("prompt"))
        if "thigh elevation" in p_low or "thigh pitch" in p_low:
            return (f"{prefix} — Thigh Elevation", node.get("prompt"))
        if "thigh outward" in p_low or "thigh splay" in p_low:
            return (f"{prefix} — Thigh Outward Angle", node.get("prompt"))
        if "seated leg style" in p_low:
            return (f"{prefix} — Leg Style", node.get("prompt"))
        return (f"{prefix} — Legs", node.get("prompt"))

    if node_id == "sitting_foot_stance":
        opts = node.get("ui_buckets") or node.get("buckets") or node.get("options") or []
        ids = {o.get("id") for o in opts}
        if ids <= {"__silent_default__", "sit_feet_crossed_shins"}:
            return ("Sitting — Shin Cross", "Are the visible shins crossed?")
        return ("Sitting — Feet & Lower-Leg Cross", "Foot spacing, single-file line, or shin / ankle cross:")

    if node_id == "sitting_lower_cross_tier":
        is_shins = state.get("sitting_foot_stance") == "crossed_shins"
        part = "Shin Cross" if is_shins else "Ankle Cross"
        return (f"Sitting {part} — Depth", f"Extent of {part.lower()}:")

    if node_id == "sitting_foot_side":
        stance = state.get("sitting_foot_stance")
        if stance == "crossed_shins":
            return ("Sitting Shin Cross — Top Shin", "Which shin is crossed on top?")
        if stance == "crossed_ankles":
            return ("Sitting Ankle Cross — Top Ankle", "Which ankle is crossed on top?")
        return ("Sitting — Forward Foot", "Which foot is positioned forward?")

    if node_id.startswith("limb_count__"):
        opts = node.get("options") or []
        both_lbl = next((o.get("label", "") for o in opts if o.get("id") == "both"), "")
        unit_plural = both_lbl.removeprefix("Both ").strip().capitalize() or "Limbs"
        return (f"Count — {unit_plural}", f"One or both {unit_plural.lower()}?")

    if node_id.startswith("leg_side__"):
        opts = [o for o in (node.get("options") or []) if o.get("id") != "__silent_default__"]
        sample = opts[0].get("label", "").lower() if opts else ""
        part = "Shin" if "shin" in sample else "Foot" if "foot" in sample else "Knee" if "knee" in sample else "Thigh" if "thigh" in sample else "Leg"
        raw_prompt = node.get("prompt") or ""
        if "no longer available" in raw_prompt:
            return (f"Choose Side — {part}", raw_prompt)
        ctx = (node.get("side_context") or {}).get("selected_template", "")
        return (f"Choose Side — {part}", f"{ctx}" if ctx else f"Select the {part.lower()} side:")

    if node_id.startswith("secondary_detail_"):
        m = re.fullmatch(r"secondary_detail_(region|count|level|source|more)_(\d+)", node_id)
        if m:
            stage, idx = m.group(1), int(m.group(2))
            reg = str(state.get(f"secondary_detail_{idx}_region", "") or "area").replace("_", " ").capitalize()
            if stage == "region":
                return ("Cutoff / Occlusion — Area", "Affected body area:")
            if stage == "count":
                return (f"{reg} — Affected Side / Count", f"Which {reg.lower()} are affected?")
            if stage == "level":
                return (f"{reg} — Hidden Extent", "Where does the cutoff or occlusion start?")
            if stage == "source":
                return (f"{reg} — Cause", "Frame edge, mirror edge, or occluding object:")
            if stage == "more":
                return ("Cutoff / Occlusion — Add Another?", node.get("prompt"))

    return _NODE_HEADERS.get(node_id, (None, None))


def _disambiguate_collection(items: list[dict]) -> None:
    """Guarantee no two distinct buttons on the same page share a display_label."""
    by_disp: dict[str, list[dict]] = {}
    for item in items:
        disp = item.get("display_label")
        if disp:
            by_disp.setdefault(disp, []).append(item)
    for disp, group in by_disp.items():
        if len(group) <= 1:
            continue
        for item in group:
            oid = str(item.get("id", ""))
            alt = _cap(_strip_parens_and_quotes(item.get("label", "")))
            if alt and alt != disp and sum(1 for g in group if _cap(_strip_parens_and_quotes(g.get("label", ""))) == alt) == 1:
                item["display_label"] = alt
            elif oid.startswith("generic_stance_"):
                item["display_label"] = f"{disp} (modular)"
            else:
                full = item.get("label", disp)
                item["display_label"] = full if sum(1 for g in group if g.get("label", disp) == full) == 1 else f"{disp} [{oid}]"


def _hover_origin(node_id: str) -> str:
    import limb_counts
    import seated_leg_tiers
    import trees

    parsed = seated_leg_tiers.parse(node_id)
    if parsed:
        return parsed[0]
    origin = node_id
    if origin.startswith("leg_side__"):
        origin = origin.removeprefix("leg_side__")
    elif origin.startswith(limb_counts.COUNT_PREFIX):
        origin = origin.removeprefix(limb_counts.COUNT_PREFIX)
    surf = trees._surface_any_node_origin(origin)
    if surf:
        return surf
    if origin.startswith(("secondary_crop__", "secondary_detail_")):
        return "secondary_crop"
    return origin


def _hover_target_field(tab: str, origin: str) -> str:
    if tab == "production":
        return "PHOTO HARDWARE" if origin == "photo_hardware" else "SHOOT TYPE"
    if tab == "camera":
        if origin in (
            "camera_azimuth_bracket",
            "camera_azimuth_detail",
            "camera_longitudinal_side",
            "camera_elevation_group",
            "camera_elevation_tier",
            "camera_perspective",
        ):
            return "CAMERA DETAILS"
        return "COMPOSITION"
    if origin == "pose_action":
        return "ACTION"
    if origin.startswith("torso_support_"):
        return "POSE DESCRIPTION"
    if origin.startswith("torso_") or origin == "shoulder_tilt":
        return "TORSO ORIENTATION"
    if origin in ("pelvis_orientation", "pelvis_leg_regime"):
        return "PELVIS ORIENTATION"
    if (
        origin in (
            "entry_profile",
            "arm_configuration",
            "arm_limb_holding",
            "sitting_surface",
            "sitting_seat_height",
            "sitting_recline",
            "sitting_crossed_module",
            "sitting_crossed_recline",
            "sitting_rear_brace",
            "sitting_rear_braced_module",
            "standing_propped_surface",
            "standing_hip_cock_toggle",
            "footwear",
            "secondary_figure",
            "secondary_figure_detail",
        )
        or origin.endswith("_archetype") or origin == "sitting_ledge_menu" or trees.is_kneel_page(origin)
    ):
        return "POSE DESCRIPTION"
    return "LEG CONFIGURATION"


_IMPLIED_SITTING_ARCHETYPES = {
    "sitting_perch_sit_detail": "sitting_perch_sit",
    "sitting_spread_detail": "sitting_spread",
    "sitting_splay_mode": "sitting_splay_sit",
    "sitting_splay_side": "sitting_splay_sit",
    "sitting_splay_detail": "sitting_splay_sit",
    "sitting_m_spread_width": "sitting_m_spread",
    "sitting_m_spread_detail": "sitting_m_spread",
    "sitting_hip_sit_detail": "sitting_hip_sit",
    "sitting_tilted_v_side": "sitting_tilted_v",
    "sitting_tilted_v_width": "sitting_tilted_v",
    "sitting_tilted_v_detail": "sitting_tilted_v",
    "sitting_tilted_v_feet": "sitting_tilted_v",
    "sitting_thigh_lift_detail": "sitting_thigh_lift",
    "sitting_leg_lift_detail": "sitting_leg_lift",
    "sitting_lift_count": "sitting_leg_lift",
    "sitting_lift_side": "sitting_leg_lift",
    "sitting_knee_pop_side": "sitting_rear_braced",
    "sitting_knee_pop_detail": "sitting_rear_braced",
}


def _implied_compile_state(origin: str, state: dict) -> dict:
    st = {k: v for k, v in state.items() if k not in ("suggestion_locks", "group_suggestion_locks")}
    if not st.get("root_posture"):
        for prefix, root in (
            ("standing_", "standing"),
            ("bending_over_", "bending_over"),
            ("nadir_undershot_", "pelvic_undershot"),
            ("crouching_", "crouching"),
            ("kneeling_", "kneeling"),
            ("straddling_", "straddling"),
            ("sitting_", "sitting"),
            ("lying_on_back_", "lying_on_back"),
            ("lying_on_side_", "lying_on_side"),
            ("lying_on_stomach_", "lying_on_stomach"),
        ):
            if origin.startswith(prefix):
                st["root_posture"] = root
                break
    if origin.startswith("sitting_crossed_") and st.get("pose_archetype") not in ("sitting_crossed", "sitting_high_cross"):
        st["pose_archetype"] = "sitting_crossed"
        st["sitting_crossed_flow"] = True
        st.setdefault("sitting_crossed_module", "standard cross")
    elif origin in _IMPLIED_SITTING_ARCHETYPES and not st.get("pose_archetype"):
        st["pose_archetype"] = _IMPLIED_SITTING_ARCHETYPES[origin]
        if origin in ("sitting_knee_pop_side", "sitting_knee_pop_detail"):
            st.setdefault("sitting_rear_braced_module", "knee-pop")
    if origin.startswith("standing_side_sway_"):
        st.setdefault("root_posture", "standing")
        st.setdefault("standing_mode", "side_sway")
        st.setdefault("pose_archetype", "standing_hip_cock")
    if origin.startswith("torso_support_"):
        st.setdefault("root_posture", "standing")
        if not (st.get("torso_pitch_support_flow") or st.get("torso_side_support_flow")):
            st["torso_pitch_support_flow"] = True
            st.setdefault("torso_base_pitch", "Upright with support")
    return st


def _summarize_compiled_variants(sentences: list[str]) -> str:
    unique: list[str] = []
    for s in sentences:
        if s and s not in unique:
            unique.append(s)
    if not unique:
        return ""
    if len(unique) == 1:
        return unique[0]

    stripped = [u[:-1] if u.endswith(".") else u for u in unique]
    words = [s.split() for s in stripped]
    p = 0
    while all(p < len(w) and w[p] == words[0][p] for w in words):
        p += 1
    s_len = 0
    while all(len(w) - 1 - s_len >= p and w[len(w) - 1 - s_len] == words[0][len(words[0]) - 1 - s_len] for w in words):
        s_len += 1

    if p > 0 or s_len > 0:
        mids: list[str] = []
        for w in words:
            mid = " ".join(w[p : len(w) - s_len]).strip()
            if mid not in mids:
                mids.append(mid)
        prefix = " ".join(words[0][:p])
        suffix = " ".join(words[0][len(words[0]) - s_len :]) if s_len else ""
        if len(mids) == 2 and "" in mids:
            extra = next(m for m in mids if m)
            parts = [x for x in (prefix, f"[{extra}]", suffix) if x]
            text = " ".join(parts)
            return re.sub(r"\s+([,.;:])", r"\1", text).rstrip(".") + "."
        non_empty = [m for m in mids if m]
        if non_empty and all(len(m.split()) <= 8 for m in non_empty):
            shown = non_empty[:4] + (["…"] if len(non_empty) > 4 else [])
            bracket = "[" + " / ".join(shown) + "]"
            parts = [x for x in (prefix, bracket, suffix) if x]
            text = " ".join(parts)
            return re.sub(r"\s+([,.;:])", r"\1", text).rstrip(".") + "."

    shown_examples = unique[:2] + (["…"] if len(unique) > 2 else [])
    return " / ".join(shown_examples)


def _compile_single_field(field_name: str, state: dict) -> str | None:
    import production
    import trees

    if field_name in ("PHOTO HARDWARE", "SHOOT TYPE"):
        return dict(production.caption_fields(state)).get(field_name)

    st = trees._walking_caption_state(state)
    if field_name == "POSE DESCRIPTION":
        return trees._compile_pose_description(st)
    if field_name == "ACTION":
        return trees._compile_pose_action(st)
    if field_name == "LEG CONFIGURATION":
        return trees._cropped_safe_leg_caption(st, trees._compile_leg_configuration(st))
    if field_name == "TORSO ORIENTATION":
        return trees._compile_torso_orientation(st)
    if field_name == "PELVIS ORIENTATION":
        return trees._compile_pelvis_orientation(st)
    if field_name == "CAMERA DETAILS":
        return trees._compile_camera_details(st)
    if field_name == "COMPOSITION":
        return trees._compile_composition(st)
    return None


def _format_hover_sentence(text: str) -> str:
    import trees

    s = (trees._punctuate_caption_section(text) or text or "").strip()
    if s and s[0].islower():
        s = s[0].upper() + s[1:]
    return s


def _compile_hover_for_updates(
    tab: str,
    node_id: str,
    origin: str,
    target_field: str,
    base_state: dict,
    updates: dict,
    opt_id: str = "",
) -> str:
    import trees

    cand = {**base_state, **copy.deepcopy(updates or {})}

    if opt_id == "sit_straddling":
        return "Sitting straddling [surface / object]."

    if opt_id == "custom_surface":
        if origin == "torso_support_object":
            cand["torso_support_object"] = "custom_surface"
            cand["torso_support_object_text"] = "[custom object]"
        elif origin == "torso_support_arm_target":
            cand["torso_support_arm_target"] = "custom_surface"
            cand["torso_support_arm_target_text"] = "[custom target]"
        elif origin == "sitting_surface":
            cand["sitting_surface_object"] = "custom:[custom object]"
        else:
            surf = trees._surface_any_node_origin(node_id) or origin
            is_detail = bool(trees._surface_detail_node_origin(node_id))
            key = trees._surface_detail_key(surf) if is_detail else trees._surface_object_key(surf)
            cand[key] = "custom:[custom object]"

    def _stripped_base_pose(st_dict: dict) -> str:
        no_sup = {
            **st_dict,
            "torso_support_mode": "",
            "torso_support_object": "",
            "torso_support_arm_target": "",
        }
        raw_p = (_compile_single_field("POSE DESCRIPTION", no_sup) or "Standing").rstrip(".")
        return raw_p[0].upper() + raw_p[1:] if raw_p else "Standing"

    if origin == "torso_support_type" and opt_id != "__silent_default__":
        base_pose = _stripped_base_pose(cand)
        mode = cand.get("torso_support_mode")
        if mode == "object":
            stem = trees._torso_object_support_stem(cand)
            return f"{base_pose}{stem}[object]."
        if mode == "arm":
            return f"{base_pose}, with [one / both] [hand / forearm / elbow / arm] braced [on surface]."

    if origin == "torso_support_arm_count" and opt_id != "__silent_default__":
        base_pose = _stripped_base_pose(cand)
        cnt = cand.get("torso_support_arm_count", "one")
        nouns = "[hand / forearm / elbow / arm]" if cnt == "one" else "[hands / forearms / elbows / arms]"
        return f"{base_pose}, with {cnt} {nouns} braced […]."

    if origin == "torso_support_arm_part" and opt_id != "__silent_default__":
        base_pose = _stripped_base_pose(cand)
        cnt = trees._effective_torso_arm_count(cand) or "one"
        part = cand.get("torso_support_arm_part", "hand")
        prefix = trees._torso_arm_brace_prefix(cnt, part)
        return f"{base_pose}{prefix}[…]."

    if node_id.startswith("secondary_detail_") and opt_id not in ("__silent_default__", "none", "done"):
        m = re.fullmatch(r"secondary_detail_(region|count|level|source|more)_(\d+)", node_id)
        if m:
            idx = int(m.group(2))
            reg = cand.get(f"secondary_detail_{idx}_region")
            if reg and not cand.get(f"secondary_detail_{idx}_source"):
                cand.setdefault(f"secondary_detail_{idx}_count", "both" if reg in ("feet", "head_and_shoulders", "upper_torso", "torso", "lower_body") else "left")
                cand.setdefault(f"secondary_detail_{idx}_source", "frame")

    if origin == "footwear" and opt_id != "__silent_default__" and (updates or {}).get("propped_on_toes"):
        pose_s = _format_hover_sentence(_compile_single_field("POSE DESCRIPTION", cand) or "")
        leg_s = _format_hover_sentence(_compile_single_field("LEG CONFIGURATION", cand) or "")
        if pose_s and leg_s and "propped on the toes" in leg_s:
            return f"{pose_s} {leg_s}"

    if origin == "bending_over_archetype" and opt_id != "__silent_default__":
        pose_raw = _compile_single_field("POSE DESCRIPTION", cand) or ""
        pose_s = _format_hover_sentence(pose_raw)
        if opt_id == "bo_glute_arch_undershot":
            cam_s = _format_hover_sentence(_compile_single_field("CAMERA DETAILS", cand) or "")
            return f"{pose_s} {cam_s}".strip()
        if "glute_crest" in opt_id:
            slab = str((updates or {}).get("macro_inner_thigh_state", "")).strip()
            comp_s = _format_hover_sentence(_compile_single_field("COMPOSITION", cand) or "")
            head = _format_hover_sentence(pose_raw + slab) or pose_s
            return f"{head} {comp_s}".strip()
        torso_s = _format_hover_sentence(_compile_single_field("TORSO ORIENTATION", cand) or "")
        if torso_s and "arched" in torso_s:
            return f"{pose_s} {torso_s}".strip()

    field_lookup = "POSE DESCRIPTION" if opt_id.startswith("choose_module_") else target_field
    val = _compile_single_field(field_lookup, cand)
    base_val = _compile_single_field(field_lookup, base_state)
    if (
        opt_id not in ("__silent_default__", "none", "sway_no_shift", "generic_detail_straight", "tilt_none")
        and val == base_val
        and updates
        and any(base_state.get(k) != v for k, v in updates.items())
    ):
        next_nid = ""
        lookup_nid = node_id if tab == "camera" else origin
        if lookup_nid in trees.NODE_BUILDERS:
            try:
                next_nid = trees.resolve_next_node_id(lookup_nid, cand)
            except Exception:
                next_nid = ""
        next_builder = trees.NODE_BUILDERS.get(next_nid)
        if (
            next_builder is not None
            and next_nid not in ("", "DONE", node_id, origin)
            and next_nid.endswith(("_side", "_tier", "_strength", "_detail", "_bend", "_shift"))
        ):
            try:
                next_raw = next_builder(cand)
            except Exception:
                next_raw = None
            if isinstance(next_raw, dict):
                child_opts = [
                    co for co in next_raw.get("options", [])
                    if co.get("id") not in ("__silent_default__", "none")
                ]
                if 1 <= len(child_opts) <= 8:
                    base_fmt = _format_hover_sentence(base_val or "")
                    child_sentences = []
                    for co in child_opts:
                        cv = _compile_single_field(field_lookup, {**cand, **copy.deepcopy(co.get("updates", {}))})
                        if cv:
                            cf = _format_hover_sentence(cv)
                            if cf and cf != base_fmt:
                                child_sentences.append(cf)
                    if child_sentences:
                        return _summarize_compiled_variants(child_sentences)

    if val:
        return _format_hover_sentence(val)

    if opt_id in ("__silent_default__", "none", "omit_foot_stance", "omit_shins"):
        return f"(Omitted — no {field_lookup.lower()} caption)"

    for k in ("POSE DESCRIPTION", "LEG CONFIGURATION", "TORSO ORIENTATION", "PELVIS ORIENTATION", "CAMERA DETAILS", "COMPOSITION"):
        if k == field_lookup:
            continue
        v_after = _compile_single_field(k, cand)
        if v_after and v_after != _compile_single_field(k, base_state):
            return _format_hover_sentence(v_after)
    return ""


def _generated_caption_hover(
    tab: str,
    node_id: str,
    node: dict,
    item: dict,
    state: dict,
    options_by_id: dict[str, dict],
    categories_by_id: dict[str, dict],
    sample_leaves: list[dict] | None = None,
) -> str:
    import limb_counts
    import trees

    oid = str(item.get("id", ""))
    origin = _hover_origin(node_id)
    target_field = _hover_target_field(tab, origin)
    base_state = _implied_compile_state(origin, state)

    if sample_leaves:
        sentences = [
            _compile_hover_for_updates(tab, origin, origin, target_field, base_state, leaf.get("updates", {}), str(leaf.get("id", "")))
            for leaf in sample_leaves
        ]
        summary = _summarize_compiled_variants(sentences)
        if summary:
            return summary

    if oid.startswith("limb_count_group__") and oid in categories_by_id:
        cat = categories_by_id[oid]
        sel = (cat.get("updates") or {}).get(limb_counts.key(origin))
        if isinstance(sel, dict):
            sentences = [
                _compile_hover_for_updates(tab, origin, origin, target_field, base_state, sel[cnt].get("updates", {}), str(sel[cnt].get("id", "")))
                for cnt in ("one", "both")
                if isinstance(sel.get(cnt), dict)
            ]
            summary = _summarize_compiled_variants(sentences)
            if summary:
                return summary

    if item.get("leg_split"):
        variants = item.get("variants") or []
        if variants:
            sentences = [
                _compile_hover_for_updates(tab, origin, origin, target_field, base_state, options_by_id[v["id"]].get("updates", {}), str(v["id"]))
                for v in variants
                if isinstance(v, dict) and v.get("id") in options_by_id
            ]
            summary = _summarize_compiled_variants(sentences)
            if summary:
                return summary
        if oid.startswith("independent_distal__"):
            stem = oid.removeprefix("independent_distal__")
            prefix = stem.rsplit("_", 1)[0] + "_"
            matches = [o for k, o in options_by_id.items() if k.startswith(prefix)][:4]
            sentences = [
                _compile_hover_for_updates(tab, origin, origin, target_field, base_state, m.get("updates", {}), str(m.get("id", "")))
                for m in matches
            ]
            summary = _summarize_compiled_variants(sentences)
            if summary:
                return summary

    opt = options_by_id.get(oid) or categories_by_id.get(oid) or item
    updates = opt.get("updates") or {}

    if tab == "camera" and origin in ("camera_azimuth_bracket", "camera_elevation_group", "camera_tilt_direction") and oid not in ("__silent_default__", "none"):
        cand = {**base_state, **copy.deepcopy(updates)}
        try:
            nxt = trees.resolve_next_node_id(origin, cand)
            if nxt in ("camera_azimuth_detail", "camera_elevation_tier", "camera_tilt_strength"):
                child_node = trees.get_node(nxt, cand)
                child_opts = [o for o in child_node.get("options", []) if o.get("id") != "__silent_default__"][:6]
                if child_opts:
                    sentences = [
                        _compile_hover_for_updates(tab, nxt, nxt, target_field, cand, co.get("updates", {}), str(co.get("id", "")))
                        for co in child_opts
                    ]
                    summary = _summarize_compiled_variants(sentences)
                    if summary:
                        return summary
        except Exception:
            pass

    compiled_hover = _compile_hover_for_updates(tab, node_id, origin, target_field, base_state, updates, oid)
    return compiled_hover or item.get("hover_detail") or item.get("description") or item.get("label", "")


def decorate_node(tab: str, node_id: str, node: dict, state: dict) -> dict:
    """Attach concise `display_label` / generated-caption `hover_detail` + scope headers without mutating `options`."""
    if not isinstance(node, dict) or node_id == "DONE":
        return node

    # Never share list/dict references between `options` and `buckets`/`ui_buckets`
    if "buckets" not in node and "options" in node:
        node["buckets"] = copy.deepcopy(node["options"])
    elif node.get("buckets") is node.get("options"):
        node["buckets"] = copy.deepcopy(node["options"])

    if "ui_buckets" in node:
        node["ui_buckets"] = copy.deepcopy(node["ui_buckets"])

    d_title, d_prompt = _dynamic_header(tab, node_id, node, state)
    if d_title:
        node["display_title"] = d_title
    if d_prompt is not None:
        if "Colors group the leg-width choices." in (node.get("prompt") or "") and "Colors group" not in d_prompt:
            d_prompt = f"{d_prompt} Colors group the leg-width choices."
        node["display_prompt"] = d_prompt

    # Pose action tags already have user-curated short plate names
    if tab == "pose" and node_id == "pose_action":
        return node

    options_by_id = {str(o.get("id")): o for o in (node.get("options") or []) if isinstance(o, dict) and "id" in o}
    categories_by_id = {str(c.get("id")): c for c in (node.get("category_options") or []) if isinstance(c, dict) and "id" in c}
    has_distinct_ui = isinstance(node.get("ui_buckets"), list) and node.get("ui_buckets") is not node.get("buckets")
    skip_hover = bool(state.get("_skip_hover_compile"))
    hover_cache: dict[str, str] = {}

    for key in ("ui_buckets", "buckets"):
        collection = node.get(key)
        if not isinstance(collection, list):
            continue
        for item in collection:
            if not isinstance(item, dict) or "label" not in item:
                continue
            oid = str(item.get("id", ""))
            sample_leaves = item.pop("_sample_leaf_options", None)
            concise = _concise_bucket_label(tab, node_id, node, item, state)
            if concise:
                item["display_label"] = concise
            if skip_hover or (key == "buckets" and has_distinct_ui):
                item["hover_detail"] = item.get("hover_detail") or item.get("description") or item.get("label", "")
            elif oid in hover_cache:
                item["hover_detail"] = hover_cache[oid]
            else:
                caption_hover = _generated_caption_hover(
                    tab, node_id, node, item, state, options_by_id, categories_by_id, sample_leaves
                )
                if caption_hover:
                    hover_cache[oid] = caption_hover
                    item["hover_detail"] = caption_hover
        _disambiguate_collection(collection)

    return node
