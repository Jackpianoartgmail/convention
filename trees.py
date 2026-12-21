import copy
import re
from typing import Any, Dict, List, Optional, Set, Tuple
# Optional single-subject verbs. These never set structural arm mechanics.
POSE_ACTIONS = (
    ('none', 'None / Skip', ''),
    ('peace_sign', 'Peace sign', 'throwing a peace sign'),
    ('waving', 'Waving', 'waving'),
    ('thumbs_up', 'Thumbs up', 'giving a thumbs-up'),
    ('pointing_camera', 'Pointing at camera', 'pointing at the camera'),
    ('pointing_upward', 'Pointing upward', 'pointing upward'),
    ('beckoning', 'Beckoning', 'beckoning'),
    ('blowing_kiss', 'Blowing a kiss', 'blowing a kiss'),
    ('heart_gesture', 'Making a heart', 'making a heart gesture with the hands'),
    ('flexing', 'Flexing', 'flexing the biceps'),
    ('touching_hair', 'Touching hair', 'touching the hair'),
    ('adjusting_glasses', 'Adjusting glasses', 'adjusting the glasses'),
    ('holding_clothing', 'Holding clothing', 'holding the clothing'),
)


def _build_pose_action_node(state):
    return {'id': 'pose_action', 'title': 'Action Detail (optional)',
            'prompt': 'Choose a deliberate action, not a structural support; skip if none is visible.',
            'options': [{'id': ident, 'label': label,
                         'updates': {'pose_action_id': ident, 'pose_action_text': text}}
                        for ident, label, text in POSE_ACTIONS] +
                       [{'id': 'continue_actions', 'label': 'Continue', 'updates': {}}]}


def pose_action_entries(state):
    """Read current snapshots or the single-action format from older workspaces."""
    saved = state.get('pose_actions')
    if isinstance(saved, list):
        return [item for item in saved if isinstance(item, dict) and isinstance(item.get('id'), str)
                and isinstance(item.get('caption'), str)
                and (item['caption'].strip() or isinstance(item.get('label'), str) and item['label'].strip())]
    text = state.get('pose_action_text', '')
    if not isinstance(text, str) or not text.strip():
        return []
    ident = state.get('pose_action_id') or 'legacy_action'
    label = next((label for key, label, _ in POSE_ACTIONS if key == ident), text)
    return [{'id': ident, 'label': label, 'caption': text}]


def _compile_pose_action(state):
    """Compile saved solo action snapshots independently of the pose text."""
    if state.get('group_mode'):
        return None
    phrases = []
    for item in pose_action_entries(state):
        text = item['caption'].strip().strip(',').strip()
        raw_label = item.get('label')
        label = raw_label.strip().strip(',.').strip() if isinstance(raw_label, str) and item.get('silent_name') is not True else ''
        # Legacy records may retain only a caption and no recoverable plate name.
        # Do not fabricate a name by repeating the fallback caption.
        if not isinstance(state.get('pose_actions'), list) and item['id'] not in {ident for ident, _, _ in POSE_ACTIONS} and label == text:
            label = ''
        if label and text:
            phrases.append(label + ', ' + text)
        elif text or label:
            phrases.append(text or label)
    return ', '.join(phrases) or None


# ============================================================================
# 1. GLOBAL CONSTANTS & QUARANTINE REGISTRIES
# ============================================================================

UPRIGHT_ROOT_POSTURES = {
    "standing",
    "bending_over",
    "crouching",
    "kneeling",
    "sitting",
    "straddling",
}

RECLINING_ROOT_POSTURES = {
    "lying_on_back",
    "lying_on_side",
    "lying_on_stomach",
}

NADIR_ROOT_POSTURES = {
    "pelvic_undershot",
}

# Pose archetypes where "in high heels" is strictly omitted by convention
FOOTWEAR_QUARANTINED_ARCHETYPES = {
    "kneeling_base",
    "kneeling_high_kneel",
    "kneeling_glute_arch",
    "kneeling_w_sit",
    "kneeling_heel_sit",
    "kneeling_birds_eye_heel_sit",
    "kneeling_sole_sit",
    "kneeling_heel_hover",
    "kneeling_birds_eye_heel_hover",
    "kneeling_low_kneel",
    "kneeling_straddle_kneel",
    "kneeling_frog_glute_arch",
    "kneeling_low_glute_arch",
    "kneeling_frog_glute_crest_undershot",
    "kneeling_straddle_glute_crest_undershot",
    "kneeling_glute_crest_undershot",
    "kneeling_all_fours",
    "kneeling_all_fours_elbow",
    "kneeling_hand_braced",
    "kneeling_low_elbow_propped",
    "kneeling_chest_down_hip_lift",
    "kneeling_chest_down",
    "sitting_butterfly",
    "sitting_straddle_sit",
    "sitting_side_tuck",
    "sitting_tailor_cross",
    "lying_back_butterfly",
    "lying_back_pike",
    "lying_back_half_pike",
    "lying_back_tuck",
    "lying_back_V_spread",
    "lying_back_straddle_split",
    "lying_back_frog_straddle",
    "lying_back_straddle",
    "lying_back_leg_lift",
    "lying_side_base",
    "lying_side_leg_lift",
    "lying_side_L_tuck",
    "lying_side_glute_shelf",
    "lying_side_prone_twist",
    "lying_side_prone_twist_L_tuck",
    "lying_stomach_base",
    "lying_stomach_glute_shelf",
    "lying_stomach_frog",
    "lying_stomach_W_spread",
    "lying_stomach_reverse_butterfly",
    "lying_stomach_L_split",
    "lying_stomach_half_frog",
}

# Azimuths that trigger 0°–25° viewer-relative "left / right" leg anchors
LEFT_RIGHT_AZIMUTHS = {
    "Direct front view",
    "Front view",
    "Direct rear view",
    "Rear view",
    "Direct head-end view",
    "Off-axis head-end view",
    "Head-end view",
    "Head-end view, with an anterior bias",
    "Head-end view, with a posterior bias",
    "Direct bottom-end view",
    "Off-axis bottom-end view",
    "Bottom-end view",
    "Bottom-end view, with an anterior bias",
    "Bottom-end view, with a posterior bias",
    "Top-down view, from directly above",
    "Bottom-up view, from an undershot angle.",
}

# Current and legacy names for diagonal front/rear camera angles (~30°–55°).
# All non-stacked postures use camera-relative near/far anchors here.
STANDING_THREE_QUARTER_AZIMUTHS = {
    "Three-quarter front view", "Three-quarter rear view",
    "Angled front view", "Angled rear view",
    "Angled front view (left)", "Angled front view (right)",
    "Angled rear view (left)", "Angled rear view (right)",
}

# Azimuths that trigger Flush 90° Side / Broadside Quarantine
FLUSH_90_SIDE_AZIMUTHS = {
    "Side view",
    "Broadside view",
    "Broadside view, on the anterior side",
    "Broadside view, on the posterior side",
}


# ============================================================================
# 2. ENTRY PROFILES
# ============================================================================

ENTRY_PROFILES: List[Dict[str, Any]] = [
    {
        "id": "standing",
        "label": "Standing",
        "description": "Upright standing poses, contrapposto hip-cock, power-stance, semi-crouch, hip-dip straddle, knee-pop, leg-lift, stepped stances, crossed legs, propped knee/foot, glute-pop, bent-over glute-arch, and overhead standing glute-shelf.",
        "initial_state": {
            "root_posture": "standing",
            "posture_group": "upright",
        },
    },
    {
        "id": "bending_over",
        "label": "Bending Over (Cropped / Macro Glute-Arch & Glute-Crest)",
        "description": "Distal-unseen cropped forward bends: Bending over in a glute-arch pose, glute-arch undershot pose, or macro torso-occluded glute-crest pose.",
        "initial_state": {
            "root_posture": "bending_over",
            "posture_group": "upright",
        },
    },
    {
        "id": "pelvic_undershot",
        "label": "Pelvic Undershot (Nadir / Steep Anterior Undershot)",
        "description": "Thigh-cropped or macro hip-cropped nadir/steep undershot poses: Pelvic undershot pose, Straddle pelvic undershot pose, or Pelvic undershot in a glute-crest pose.",
        "initial_state": {
            "root_posture": "pelvic_undershot",
            "posture_group": "nadir",
        },
    },
    {
        "id": "crouching",
        "label": "Crouching / Squatting",
        "description": "Crouching across the 4-tier squat scale (half squat, parallel squat, deep squat, squat on the heels), heel squat, frog squat, rear-view glute-shelf, rear-braced crouching, and asymmetrical crouches.",
        "initial_state": {
            "root_posture": "crouching",
            "posture_group": "upright",
        },
    },
    {
        "id": "kneeling",
        "label": "Kneeling & Collapsed Floor-Folds",
        "description": "Two-knee and one-knee kneeling: high kneel, low kneel, straddle kneel, W-sit, heel-sit, sole-sit, heel-hover, glute-arch, frog/low glute-arch, glute-crest undershot, all-fours, and chest-down hip-lift.",
        "initial_state": {
            "root_posture": "kneeling",
            "posture_group": "upright",
        },
    },
    {
        "id": "sitting",
        "label": "Sitting (Floor, Surface, Side-Tuck & Semi-Reclined)",
        "description": "Floor and prop-seated poses: straddling a prop or figure, low/raised surface, ledge-sit, block/stool/chair, glute-shelf, butterfly, tilted V, straddle-sit, side-tuck, and upright/semi-reclined L-tuck, half-tuck, leg-lift, and high-cross.",
        "initial_state": {
            "root_posture": "sitting",
            "posture_group": "upright",
        },
    },
    {
        "id": "lying_on_back",
        "label": "Lying on Back (Supine)",
        "description": "Supine poses: butterfly, half-butterfly, M-spread, V-spread, pike, half-pike, tuck, straddle split, frog straddle, straddle, leg-lift, hook-lying, and macro inner-thigh slab crops.",
        "initial_state": {
            "root_posture": "lying_on_back",
            "posture_group": "reclining",
        },
    },
    {
        "id": "lying_on_side",
        "label": "Lying on Side (Lateral / Side-Stacked)",
        "description": "Side-lying poses across the 4-tier longitudinal hip scale and 5 leg-stacking states: inline, shallow bend, L-tuck, leg-lift, posterior glute-shelf, and prone-twist [L-tuck].",
        "initial_state": {
            "root_posture": "lying_on_side",
            "posture_group": "reclining",
        },
    },
    {
        "id": "lying_on_stomach",
        "label": "Lying on Stomach (Prone)",
        "description": "Prone poses (grounded or with raised hips): standard prone, glute-shelf, bilateral frog, W-spread, reverse butterfly, unilateral L-split, and half-frog.",
        "initial_state": {
            "root_posture": "lying_on_stomach",
            "posture_group": "reclining",
        },
    },
]


def get_entry_profiles() -> List[Dict[str, Any]]:
    """Return a deep copy of all available entry profiles."""
    return copy.deepcopy(ENTRY_PROFILES)


# ============================================================================
# 3. HELPER FUNCTIONS: VISIBILITY FLAGS, LEG ANCHORS & VERTICAL CASCADE
# ============================================================================

def compute_visibility_flags(state: Dict[str, Any]) -> Dict[str, Any]:
    """
    Derive deterministic visibility flags from primary framing, secondary crop,
    and occlusion selections:
      - legs_visible: "full" | "shins_cropped" | "thighs_only" | "none"
      - feet_visible: bool
      - knees_visible: bool
      - torso_visible: bool
      - pelvis_visible: bool
    """
    framing = state.get("primary_framing", "Full-body framing")
    sec_crop = state.get("secondary_crop", "none")
    occlusion = state.get("prop_occlusion", "none")
    root = state.get("root_posture", "standing")

    legs_visible = "full"
    feet_visible = True
    knees_visible = True
    torso_visible = True
    pelvis_visible = True

    # Evaluate primary framing cutoff
    if framing in ("Full-body framing", "Foreshortened framing", "Foreshortened full-body framing"):
        legs_visible = "full"
        feet_visible = True
        knees_visible = True
    elif framing == "Lower-body framing":
        # The upper body is outside the frame; the lower-body cutoff remains
        # unspecified until a separate crop/occlusion detail is selected.
        torso_visible = False
    elif framing in ("Ankle-up framing", "Ankle-cropped framing"):
        legs_visible = "shins_cropped"
        feet_visible = False
        knees_visible = True
    elif framing in ("Knee-up framing", "Knee-cropped framing", "Foreshortened knee-cropped framing"):
        legs_visible = "shins_cropped"
        feet_visible = False
        knees_visible = True
    elif framing in ("Thigh-up framing", "Thigh-cropped framing", "Foreshortened thigh-cropped framing"):
        legs_visible = "thighs_only"
        feet_visible = False
        knees_visible = False
    elif framing in ("Hip-up framing", "Hip-cropped framing", "Foreshortened hip-cropped framing", "Close-up framing"):
        legs_visible = "thighs_only" if framing == "Hip-up framing" and state.get("hip_up_legs_visible") is True else "none"
        feet_visible = False
        knees_visible = False
    elif framing in ("Waist-up framing", "Waist-cropped framing"):
        if state.get("waist_crop_direction") == "lower_body_only":
            legs_visible = "full"
            feet_visible = True
            knees_visible = True
            torso_visible = False
            pelvis_visible = True
        else:
            legs_visible = "none"
            feet_visible = False
            knees_visible = False
            pelvis_visible = False
            torso_visible = True
    elif framing in ("Chest-up framing", "Chest-cropped framing"):
        legs_visible = "none"
        feet_visible = False
        knees_visible = False
        pelvis_visible = False
        torso_visible = True

    # Knee-up sometimes ends above the knees. This explicit per-image choice
    # changes visibility only for that framing; older records default visible.
    if framing == "Knee-up framing" and state.get("knee_up_knees_visible", True) is False:
        knees_visible = False
        feet_visible = False
        legs_visible = "thighs_only"

    # Evaluate secondary crop overrides
    if sec_crop == "feet_cropped":
        feet_visible = False
        if legs_visible == "full":
            legs_visible = "shins_cropped"
    elif sec_crop == "lower_legs_cropped":
        feet_visible = False
        if legs_visible == "full":
            legs_visible = "shins_cropped"
    elif sec_crop == "upper_torso_cropped":
        pass

    # Evaluate total leg occlusion (e.g. glute-shelf, glute-crest, hand-braced/low elbow-propped with occluded legs)
    if occlusion in ("legs_100_occluded_pelvis_prop", "glute_crest_torso_and_legs_occluded"):
        legs_visible = "none"
        feet_visible = False
        knees_visible = False

    if occlusion == "glute_crest_torso_and_legs_occluded":
        torso_visible = False
        pelvis_visible = False
    elif occlusion == "glute_crest_undershot_torso_occluded":
        torso_visible = False
    elif occlusion == "nadir_torso_pelvis_eclipsed":
        torso_visible = False
        pelvis_visible = False

    if root == "pelvic_undershot" and framing in ("Hip-cropped framing", "Foreshortened hip-cropped framing"):
        legs_visible = "none"
        feet_visible = False
        knees_visible = False
        torso_visible = False
        pelvis_visible = False

    for region, count, level, source in _secondary_details(state):
        if region == "legs" and count == "both" and not level.startswith("partial"):
            if level == "hip":
                legs_visible, knees_visible, feet_visible = "none", False, False
            elif level in ("thigh", "knee") and legs_visible != "none":
                legs_visible, knees_visible, feet_visible = "thighs_only", False, False
            elif level == "ankle":
                feet_visible = False
                if legs_visible == "full":
                    legs_visible = "shins_cropped"
        elif region == "feet" and count == "both" and level == "entire":
            feet_visible = False
        elif region in ("torso", "torso_pelvis") and level == "entire":
            torso_visible = False
            if region == "torso_pelvis":
                pelvis_visible = False
        elif region == "pelvis" and level == "entire":
            pelvis_visible = False
        elif region == "lower_body" and level == "entire":
            legs_visible, knees_visible, feet_visible, pelvis_visible = "none", False, False, False

    # Independent one-leg selections can together hide both sides. Combine
    # only matching explicit anchors; never infer an unspecified side or map
    # anatomical left/right onto camera-relative near/far.
    pair = set(get_leg_pair_labels(state))
    if pair.issubset(_secondary_hidden_leg_parts(state, "foot")):
        feet_visible = False
    if pair.issubset(_secondary_hidden_leg_parts(state, "knee")):
        knees_visible = False
        # A knee-only cutoff can leave shins and feet in frame; do not treat
        # it as the usual linear thigh-only crop.
        if legs_visible != "none" and not feet_visible:
            legs_visible = "thighs_only"
        hip_hidden = {count for region, count, level, _ in _secondary_details(state)
                      if region == "legs" and level == "hip"}
        if "both" in hip_hidden or pair.issubset(hip_hidden):
            legs_visible = "none"

    knee_only_sides = {count for region, count, level, _ in _secondary_details(state)
                       if region == "knees" and level == "entire"}
    knee_only = "both" in knee_only_sides or pair.issubset(knee_only_sides)
    shins_visible = bool(knees_visible or (knee_only and feet_visible)) and legs_visible != "none"

    return {
        "legs_visible": legs_visible,
        "feet_visible": feet_visible,
        "knees_visible": knees_visible,
        "shins_visible": shins_visible,
        "torso_visible": torso_visible,
        "pelvis_visible": pelvis_visible,
    }


def _strip_longitudinal_side_qualifier(az: str) -> str:
    if not az:
        return ""
    return re.sub(r",\s*on the (?:anterior|posterior) side\b", "", az)


def _apply_longitudinal_side_qualifier(base_az: str, facing: str) -> str:
    clean = _strip_longitudinal_side_qualifier(base_az)
    if not facing:
        return clean
    if clean.startswith("Broadside view, with a "):
        return clean.replace("Broadside view, ", f"Broadside view, {facing}, ", 1)
    return f"{clean}, {facing}"


def _is_longitudinal_or_broadside_azimuth(az: str) -> bool:
    if not az:
        return False
    low = az.lower()
    return ("bottom-end" in low) or ("head-end" in low) or low.startswith("broadside view")


def _has_camera_side_qualifier(state: Dict[str, Any]) -> bool:
    if state.get("_silenced_camera_azimuth", False):
        return False
    az = state.get("camera_azimuth", "")
    return ("on the anterior side" in az) or ("on the posterior side" in az)


def _needs_camera_longitudinal_side(state: Dict[str, Any]) -> bool:
    if state.get("_silenced_camera_azimuth", False):
        return False
    bracket = state.get("azimuth_bracket", "")
    if bracket in ("reclining_3q_head", "reclining_3q_bottom"):
        return True
    if bracket in (
        "upright_head_end",
        "upright_bottom_end",
        "reclining_head_end",
        "reclining_bottom_end",
        "reclining_broadside",
    ):
        az = state.get("camera_azimuth", "")
        if "with an anterior bias" in az or "with a posterior bias" in az:
            return False
        return _is_longitudinal_or_broadside_azimuth(az)
    return False


def _non_stacked_leg_anchor_mode(state: Dict[str, Any]) -> str:
    az = _strip_longitudinal_side_qualifier(state.get("camera_azimuth", "Front view"))
    if az in STANDING_THREE_QUARTER_AZIMUTHS:
        return "near_far"
    if az in LEFT_RIGHT_AZIMUTHS or az.startswith("Top-down view"):
        return "left_right"
    return "near_far"


def resolve_leg_anchor_mode(state: Dict[str, Any]) -> str:
    """
    Determine the canonical Hip-Origin Leg Identification Anchor mode:
      - 'upper_lower': Side-lying poses, seated side-hip poses, or longitudinal/reclined poses with side-stacked pelvis
      - 'left_right': front/rear and 0°–25° longitudinal views with unstacked pelvis
      - 'near_far': three-quarter views and side/broadside views with unstacked pelvis
    """
    root = state.get("root_posture", "standing")
    if root == "lying_on_side":
        return "upper_lower"

    if root == "sitting" and state.get("sitting_side_hip_stack", False):
        return "upper_lower"

    if state.get("pelvis_sagittal") == "Horizontal, fully on its side":
        return "upper_lower"

    explicit_stack = state.get("pelvis_side_stack")
    if explicit_stack is True and root in ("sitting", "lying_on_back", "lying_on_stomach"):
        return "upper_lower"
    if explicit_stack is False and root in ("sitting", "lying_on_back", "lying_on_stomach"):
        return _non_stacked_leg_anchor_mode(state)

    if _has_camera_side_qualifier(state):
        return "upper_lower"

    return _non_stacked_leg_anchor_mode(state)


def get_leg_pair_labels(state: Dict[str, Any], primary_choice: str = "first") -> Tuple[str, str]:
    """
    Return the (first_leg_label, second_leg_label) pair matching the active leg_anchor_mode.
    """
    mode = resolve_leg_anchor_mode(state)
    if mode == "upper_lower":
        return ("upper", "lower") if primary_choice == "first" else ("lower", "upper")
    if mode == "left_right":
        return ("left", "right") if primary_choice == "first" else ("right", "left")
    return ("near", "far") if primary_choice == "first" else ("far", "near")


def _crossed_leg_pairs(pair_labels: Tuple[str, str]) -> List[Tuple[str, str]]:
    """Crossed-over choices for the active leg-anchor frame only.

    Only side-stacked poses (where pair_labels is already upper/lower) use
    upper/lower; upright and front/side seated poses use left/right or near/far.
    """
    if set(pair_labels) == {"upper", "lower"}:
        return [("upper", "lower")]
    return [pair_labels, pair_labels[::-1]]


def is_flush_side_view(state: Dict[str, Any]) -> bool:
    """Return True if the selected camera azimuth is an unbiased 90° Side or Broadside view."""
    az = state.get("camera_azimuth", "")
    return az in FLUSH_90_SIDE_AZIMUTHS


# ----------------------------------------------------------------------------
# 3A. LEG-PAIR UI ORGANIZATION
# ----------------------------------------------------------------------------
# Hip-Origin Leg Identification Anchor pairs and their UI color classes:
#   first  -> "left leg" / "near leg" / "lower leg"   (orange in the sidebar)
#   second -> "right leg" / "far leg" / "upper leg"   (yellow in the sidebar)
LEG_SIDE_CLASSES: Dict[str, str] = {
    "left": "first",
    "near": "first",
    "lower": "first",
    "right": "second",
    "far": "second",
    "upper": "second",
}

_LEG_SIDE_TOKENS = ("left", "right", "near", "far", "upper", "lower")
_LEG_NOUN_RE = re.compile(
    r"\b(left|right|near|far|upper|lower)\s+"
    r"(?:leg|legs|foot|feet|shin|shins|thigh|thighs|knee|knees|heel|heels|sole|soles|calf|calves|ankle|ankles|toe|toes)\b",
    re.IGNORECASE,
)
_LEG_BARE_RE = re.compile(r"\b(left|right|near|far|upper|lower)\b", re.IGNORECASE)


def _leg_option_signature(opt: Dict[str, Any]) -> Tuple[Optional[str], Optional[str]]:
    """
    Detect the leg side of a pose option and a leg-agnostic pairing key.

    Returns (side, key) where side is "first"/"second" (or None) and key groups
    the left/right (near/far, upper/lower) variants of the same pose together.
    """
    oid = (opt.get("id") or "").lower()
    label = opt.get("label") or ""

    # 1) Structured id scan: the first leg token appearing in the id wins, so
    #    ids like "kp_near_far_..." tag by the discriminating (active) leg.
    segments = [s for s in re.split(r"[^a-z0-9]+", oid) if s]
    id_token_idx: Optional[int] = None
    for i, seg in enumerate(segments):
        if seg in LEG_SIDE_CLASSES:
            id_token_idx = i
            break

    if id_token_idx is not None:
        # Some legacy IDs name the supporting leg; an explicit anchor lets a
        # split button instead identify the foreground/active thigh in its label.
        anchor = opt.get("leg_anchor", segments[id_token_idx])
        side = LEG_SIDE_CLASSES.get(anchor, LEG_SIDE_CLASSES[segments[id_token_idx]])
        # Strip the leading run of leg tokens (e.g. "kp_near_far_..." encodes both
        # sides adjacently), but keep later ones so compounds like
        # "stepped_far_forward" (distance, not the far-leg anchor) stay distinct.
        end = id_token_idx
        while end + 1 < len(segments) and segments[end + 1] in LEG_SIDE_CLASSES:
            end += 1
        key = "_".join(segments[:id_token_idx] + segments[end + 1:])
        return side, key or None

    # 2) Label scan: prefer "<token> <body noun>" phrases, then any bare token.
    match = _LEG_NOUN_RE.search(label) or _LEG_BARE_RE.search(label)
    if match:
        token = match.group(1).lower()
        side = LEG_SIDE_CLASSES[token]
        key = re.sub(r"[\s_]+", " ", _LEG_BARE_RE.sub("", label.lower())).strip()
        return side, key or None

    return None, None


def organize_leg_pair_options(options: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Clean up leg-pair variant lists for display:
      1. Tag every option that references a Hip-Origin leg anchor with
         "leg_side" ("first" = left/near/lower -> orange, "second" = right/far/upper -> yellow).
      2. Re-order variants so BOTH leg variations of the same pose sit together
         (first-side before second-side), instead of one whole leg block followed
         by the other. Pose order itself is preserved.

    Purely presentational: option ids, labels, and updates are untouched.
    """
    tagged: List[Tuple[int, Dict[str, Any], Optional[str], Optional[str]]] = []
    for idx, opt in enumerate(options):
        side, key = _leg_option_signature(opt)
        if side:
            opt = dict(opt)
            opt["leg_side"] = side
        tagged.append((idx, opt, side, key))

    first_rank: Dict[str, int] = {}
    for idx, _, _, key in tagged:
        if key and key not in first_rank:
            first_rank[key] = idx

    def sort_key(item: Tuple[int, Dict[str, Any], Optional[str], Optional[str]]):
        idx, _, side, key = item
        if key is None:
            return (idx, 0, idx)
        return (first_rank[key], 0 if side == "first" else 1, idx)

    return [opt for _, opt, _, _ in sorted(tagged, key=sort_key)]


def build_leg_pair_buckets(options: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Compact exact mirrored leg variants without changing assignable options.

    Swap body-part anchors and ID-confirmed title/shorthand anchors together,
    never distances ("far forward") or upper-body directions. Unpaired and
    non-mirrored configurations stay intact.
    """
    # "Upper thighs" describes an anatomical region, not one leg's anchor.
    noun_pattern = re.compile(r"\b(?!(?:upper|lower)\s+thighs\b)" + _LEG_NOUN_RE.pattern,
                              re.IGNORECASE)
    shorthand_pattern = re.compile(
        _LEG_BARE_RE.pattern +
        r"(?=\s+(?:straight|vertical|slightly|sharply|bent|raised|extended|crossed|forward|backward|outward|higher|angled)\b)",
        re.IGNORECASE,
    )
    modes = (("left_right", "left", "right"),
             ("near_far", "near", "far"),
             ("upper_lower", "lower", "upper"))
    by_label: Dict[str, List[int]] = {}
    for i, opt in enumerate(options):
        by_label.setdefault(opt.get("label", ""), []).append(i)
    used: Set[int] = set()
    buckets = []
    for i, opt in enumerate(options):
        if i in used:
            continue
        label = opt.get("label", "")
        paired = False
        for mode, first, second in modes:
            id_anchors = [token for token in re.split(r"[^a-z]+", opt.get("id", "").lower())
                          if token in (first, second)]
            # Titles can repeat the anchor as "(Left)" or "Left bent inward"
            # while the description uses "left knee" / "left leg". Mirror ALL
            # of these together, not just body nouns (or shorthand as a fallback).
            # Bare title/shorthand anchors require confirmation from the id.
            pattern = noun_pattern
            if id_anchors:
                shorthand = shorthand_pattern.pattern
                if any(m.group(1).lower() in (first, second)
                       for m in noun_pattern.finditer(label)):
                    # With a full body-part description, bare anchors belong
                    # to the title before ':', not distances in the prose.
                    shorthand += r"(?=[^:]*:)"
                pattern = re.compile(
                    noun_pattern.pattern + "|" + shorthand +
                    r"|(?<=\()" + _LEG_BARE_RE.pattern + r"(?=\s*\))",
                    re.IGNORECASE,
                )
            # Some option IDs use numeric variants instead of leg names, and
            # their labels use shorthand such as "left vertical, right angled".
            # Allow that form only when the actual updates prove that the two
            # options are mirrored leg configurations, not directions or torsos.
            patterns = [(pattern, False)]
            if not id_anchors:
                fallback_shorthand = re.compile(
                    _LEG_BARE_RE.pattern +
                    r"(?=\s+(?:straight|vertical|slightly|sharply|bent|raised|extended|crossed|higher|angled)\b)",
                    re.IGNORECASE,
                )
                fallback = re.compile(noun_pattern.pattern + "|" + fallback_shorthand.pattern,
                                      re.IGNORECASE)
                patterns.append((fallback, True))

            def anchor_token(match):
                return next(group for group in match.groups() if group is not None)

            def mirror(match):
                original = anchor_token(match)
                token = original.lower()
                if token not in (first, second):
                    return match.group(0)
                replacement = second if token == first else first
                if original[0].isupper():
                    replacement = replacement.capitalize()
                return replacement + match.group(0)[len(original):]

            def mirror_updates(value):
                if isinstance(value, str):
                    return noun_pattern.sub(mirror, value)
                if isinstance(value, dict):
                    return {key: mirror_updates(item) for key, item in value.items()}
                if isinstance(value, list):
                    return [mirror_updates(item) for item in value]
                return value

            for candidate_pattern, confirm_updates in patterns:
                anchors = [anchor_token(m).lower() for m in candidate_pattern.finditer(label)
                           if anchor_token(m).lower() in (first, second)]
                if not anchors or (confirm_updates and set(anchors) != {first, second}):
                    continue
                mirrored = candidate_pattern.sub(mirror, label)
                mirrored_updates = mirror_updates(opt.get("updates", {})) if confirm_updates else None
                if confirm_updates and mirrored_updates == opt.get("updates", {}):
                    continue
                partner = next((j for j in by_label.get(mirrored, [])
                                if j != i and j not in used and
                                (not confirm_updates or options[j].get("updates", {}) == mirrored_updates)), None)
                if partner is None:
                    continue
                # Prefer the structured id's discriminating leg, which may be
                # mentioned second in the label (e.g. crossed-leg configurations).
                explicit_anchor = opt.get("leg_anchor")
                primary = (explicit_anchor if explicit_anchor in (first, second)
                           else id_anchors[0] if id_anchors else anchors[0])

                def neutral(match):
                    original = anchor_token(match)
                    token = original.lower()
                    if token not in (first, second):
                        return match.group(0)
                    noun = match.group(0)[len(original):].lstrip() or "leg"
                    return noun if token == primary else "other " + noun

                shared = candidate_pattern.sub(neutral, label)
                variants = [
                    {"id": opt["id"], "anchor": primary, "label": label},
                    {"id": options[partner]["id"],
                     "anchor": second if primary == first else first,
                     "label": mirrored},
                ]
                variants.sort(key=lambda v: v["anchor"] != first)
                buckets.append({"label": shared, "leg_split": mode, "variants": variants})
                used.update((i, partner))
                paired = True
                break
            if paired:
                break
        if not paired:
            buckets.append(dict(opt))
    return buckets


# ============================================================================
# 4. PHASE 1: UPSTREAM GATEKEEPER NODES
# ============================================================================

def _build_hip_up_leg_visibility_node(state: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": "hip_up_leg_visibility", "title": "Hip-up framing — Are the legs visible?",
            "prompt": "Are any thigh or leg contours visible? Knees and feet are not assumed visible. Mark any separately hidden thigh in the next cutoff or occlusion step.",
            "options": [
                {"id": "hip_up_legs_visible", "label": "Yes — legs or upper thighs visible",
                 "updates": {"hip_up_legs_visible": True}},
                {"id": "hip_up_legs_hidden", "label": "No — legs not visible",
                 "updates": {"hip_up_legs_visible": False}},
            ]}


def _build_framing_node(state: Dict[str, Any]) -> Dict[str, Any]:
    root = state.get("root_posture", "standing")
    posture_group = state.get("posture_group", "upright")

    options: List[Dict[str, Any]] = []

    if root == "pelvic_undershot":
        options = [
            {
                "id": "thigh_cropped",
                "label": "Thigh-cropped framing (Separate thigh shafts visible above bottom border)",
                "updates": {"primary_framing": "Thigh-cropped framing"},
            },
            {
                "id": "hip_cropped",
                "label": "Hip-cropped framing (Macro glute-crest / posterior hip slab; no separate leg shafts)",
                "updates": {
                    "primary_framing": "Hip-cropped framing",
                    "prop_occlusion": "glute_crest_torso_and_legs_occluded",
                },
            },
            {
                "id": "foreshortened_full",
                "label": "Foreshortened framing (Uncropped longitudinal nadir foreshortening)",
                "updates": {"primary_framing": "Foreshortened framing"},
            },
            {
                "id": "full_body",
                "label": "Full-body framing (Knees, shins, and feet visible from steep undershot)",
                "updates": {"primary_framing": "Full-body framing"},
            },
        ]
    elif posture_group == "upright":
        options = [
            {
                "id": "full_body",
                "label": "Full-body framing (Entire lower body through feet inside canvas)",
                "updates": {"primary_framing": "Full-body framing"},
            },
            {
                "id": "ankle_up",
                "label": "Ankle-up framing (Feet cut off at ankles; knees and shins visible)",
                "updates": {"primary_framing": "Ankle-up framing"},
            },
            {
                "id": "knee_up",
                "label": "Knee-up framing (Cut off at knees or through shins/calves below knees)",
                "updates": {"primary_framing": "Knee-up framing"},
            },
            {
                "id": "thigh_up",
                "label": "Thigh-up framing (Cut off across thigh shafts above knees)",
                "updates": {"primary_framing": "Thigh-up framing"},
            },
            {
                "id": "hip_up",
                "label": "Hip-up framing (Hips visible; upper thighs may or may not be visible)",
                "updates": {"primary_framing": "Hip-up framing", "hip_up_ask_legs": True},
            },
            {
                "id": "hip_cropped_macro",
                "label": "Hip-cropped framing (Macro inner-thigh slab or torso-occluded glute-crest slab)",
                "updates": {"primary_framing": "Hip-cropped framing"},
            },
            {
                "id": "waist_up",
                "label": "Waist-up framing (Cut off at waist/navel above pelvis)",
                "updates": {"primary_framing": "Waist-up framing"},
            },
            {
                "id": "chest_up",
                "label": "Chest-up framing (Cut off at chest/ribcage)",
                "updates": {"primary_framing": "Chest-up framing"},
            },
            {
                "id": "foreshortened",
                "label": "Foreshortened framing (0°–25° head-end / bottom-end / overhead longitudinal recession)",
                "updates": {"primary_framing": "Foreshortened framing"},
            },
            {
                "id": "thigh_cropped_cross",
                "label": "Thigh-cropped framing (Horizontal torso-down kneel with thighs clipping border)",
                "updates": {"primary_framing": "Thigh-cropped framing"},
            },
            {
                "id": "knee_cropped_cross",
                "label": "Knee-cropped framing (Horizontal torso-down kneel with knees/shins clipping border)",
                "updates": {"primary_framing": "Knee-cropped framing"},
            },
        ]
    else:
        # Reclining (lying_on_back, lying_on_side, lying_on_stomach)
        options = [
            {
                "id": "full_body",
                "label": "Full-body framing (Entire body inside frame borders)",
                "updates": {"primary_framing": "Full-body framing"},
            },
            {
                "id": "foreshortened",
                "label": "Foreshortened framing (0°–25° longitudinal head-end/bottom-end view inside frame)",
                "updates": {"primary_framing": "Foreshortened framing"},
            },
            {
                "id": "ankle_cropped",
                "label": "Ankle-cropped framing (Feet clipped at ankles by frame edge)",
                "updates": {"primary_framing": "Ankle-cropped framing"},
            },
            {
                "id": "knee_cropped",
                "label": "Knee-cropped framing (Cut off at knees or mid-shin/calf by frame edge)",
                "updates": {"primary_framing": "Knee-cropped framing"},
            },
            {
                "id": "thigh_cropped",
                "label": "Thigh-cropped framing (Cut off across thigh shafts above both knees)",
                "updates": {"primary_framing": "Thigh-cropped framing"},
            },
            {
                "id": "hip_cropped",
                "label": "Hip-cropped framing (Macro pelvic / inner-thigh slab; outer thighs clip border)",
                "updates": {"primary_framing": "Hip-cropped framing"},
            },
            {
                "id": "waist_cropped",
                "label": "Waist-cropped framing (Sliced at the waist)",
                "updates": {"primary_framing": "Waist-cropped framing"},
            },
            {
                "id": "chest_cropped",
                "label": "Chest-cropped framing (Sliced at the chest)",
                "updates": {"primary_framing": "Chest-cropped framing"},
            },
        ]

    # Camera framing is selected before pose, so this also applies to sitting.
    full_index = next((i for i, opt in enumerate(options) if opt["id"] == "full_body"), -1)
    options.insert(full_index + 1, {"id": "lower_body", "label": "Lower-body framing (Upper body outside the frame)",
                                    "updates": {"primary_framing": "Lower-body framing"}})
    # Available before a pose is chosen: irregular crops also occur outside sitting.
    options.append({"id": "mixed_crop", "label": "Mixed crop (Uneven or non-linear cutoff)",
                    "updates": {"primary_framing": "Mixed crop"}})
    return {
        "id": "primary_framing",
        "title": "Phase 1.1 — Primary Framing Cutoff",
        "prompt": "Select the primary framing cutoff based on upright [-up framing] vs. reclining/nadir/macro [-cropped framing] rules:",
        "options": options,
    }


# Phase 1.2 keeps each detail in separately keyed slots. Distinct node IDs
# let the existing choice editor, replay, and undo handle an arbitrary number.
_SECONDARY_REGIONS = {
    "legs": "Leg occlusion or cutoff", "knees": "Knee occlusion or cutoff", "feet": "Feet occlusion or cutoff",
    "arms": "Arm occlusion or cutoff", "hands": "Hand occlusion or cutoff",
    "head": "Head occlusion or cutoff", "head_shoulders": "Head and shoulders occlusion or cutoff",
    "upper_torso": "Upper torso occlusion or cutoff", "torso": "Torso occlusion or cutoff",
    "pelvis": "Pelvis or hip occlusion or cutoff", "lower_body": "Lower body occlusion or cutoff",
    "torso_pelvis": "Torso and pelvis occlusion", "background": "Lower body in the background",
}
_SECONDARY_SOURCES = {
    "frame": "Image frame edge", "mirror": "Mirror edge (outside the reflection)",
    "chair": "Chair", "stool": "Stool", "table": "Table or desk", "bed": "Bed",
    "sofa": "Sofa or couch", "wall": "Wall", "door": "Door or doorway",
    "counter": "Counter or ledge", "railing": "Railing", "furniture": "Other furniture",
    "person": "Another person", "self_pelvis": "Own pelvis or glutes", "self_thighs": "Own thighs", "self_body": "Own body",
    "prop": "Other foreground object or prop",
}


# Named support surfaces are selected independently for each use. A seated
# surface, a leg prop, and a braced hand can be different objects.
_SURFACE_ORIGINS = {"arm_configuration", "standing_propped_surface", "kneeling_archetype",
                    "sitting_archetype", "sitting_surface", "straddling_archetype"}
_SUPPORT_SURFACES = {
    "bed": ("Bed", "bed"), "sofa": ("Sofa / couch", "sofa"),
    "chair": ("Chair", "chair"), "bench": ("Bench", "bench"),
    "stool": ("Stool", "stool"), "table": ("Table", "table"),
    "desk": ("Desk", "desk"), "counter": ("Countertop", "countertop"),
    "window_ledge": ("Window ledge", "window ledge"), "ledge": ("Ledge", "ledge"),
    "step": ("Step / stair", "step"), "kerb": ("Kerb", "kerb"),
    "low_wall": ("Low wall", "low wall"), "railing": ("Railing", "railing"),
    "block": ("Block", "block"), "platform": ("Platform / plinth", "platform"),
    "armrest": ("Armrest", "armrest"), "rock": ("Rock / boulder", "rock"),
    "car_hood": ("Car bonnet / hood", "car bonnet"),
    "other": ("Other raised surface (unspecified object)", "raised surface"),
}
_SUPPORT_SURFACE_SUBTYPES = {
    "sofa": (
        "Choose the sofa / couch type",
        "Specify the type of sofa or lounge platform, or keep generic 'a sofa'.",
        {
            "modular_sofa": ("Modular sofa (low square-block luxury sofa)", "modular sofa"),
            "platform_sofa": ("Platform sofa (low architectural platform couch)", "platform sofa"),
            "sectional_sofa": ("Sectional / L-shaped sofa", "sectional sofa"),
            "daybed": ("Daybed (flat backless lounge platform)", "daybed"),
            "ottoman": ("Ottoman / pouf (square cushioned island)", "ottoman"),
            "chaise_lounge": ("Chaise lounge", "chaise lounge"),
            "loveseat": ("Loveseat (compact two-seater)", "loveseat"),
            "booth_seat": ("Booth / banquette seat", "booth seat"),
            "futon": ("Futon / sofa bed", "futon"),
        },
    ),
    "chair": (
        "Choose the chair type",
        "Specify the type of chair or single seat, or keep generic 'a chair'.",
        {
            "armchair": ("Armchair", "armchair"),
            "lounge_chair": ("Lounge / accent chair", "lounge chair"),
            "dining_chair": ("Dining chair", "dining chair"),
            "office_chair": ("Office / swivel chair", "office chair"),
            "folding_chair": ("Folding chair", "folding chair"),
            "reclining_chair": ("Reclining chair", "reclining chair"),
            "sun_lounger": ("Sun lounger / deck chair", "sun lounger"),
            "patio_chair": ("Patio / outdoor chair", "patio chair"),
            "transit_seat": ("Transit seat (bus / train / tram)", "transit seat"),
            "terminal_seat": ("Terminal seat (airport / station)", "terminal seat"),
            "car_seat": ("Car seat", "car seat"),
        },
    ),
    "bench": (
        "Choose the bench type",
        "Specify the type of bench, or keep generic 'a bench'.",
        {
            "transit_bench": ("Transit bench (bus / subway / tram)", "transit bench"),
            "terminal_bench": ("Terminal bench (airport / station)", "terminal bench"),
            "park_bench": ("Park bench", "park bench"),
            "wooden_bench": ("Wooden bench", "wooden bench"),
            "piano_bench": ("Piano bench", "piano bench"),
            "backless_bench": ("Backless bench", "backless bench"),
            "stone_bench": ("Stone / concrete bench", "stone bench"),
            "padded_bench": ("Padded / upholstered bench", "padded bench"),
            "weight_bench": ("Gym / weight bench", "weight bench"),
            "picnic_bench": ("Picnic bench", "picnic bench"),
        },
    ),
    "stool": (
        "Choose the stool type",
        "Specify the type of stool, or keep generic 'a stool'.",
        {
            "bar_stool": ("Bar stool (tall / counter height)", "bar stool"),
            "wooden_stool": ("Wooden stool", "wooden stool"),
            "vanity_stool": ("Padded / vanity stool", "vanity stool"),
            "step_stool": ("Step stool", "step stool"),
            "footstool": ("Footstool / low stool", "footstool"),
        },
    ),
}
_SUPPORT_SURFACE_DETAIL_WORDS = {
    sub_id: word
    for _, _, entries in _SUPPORT_SURFACE_SUBTYPES.values()
    for sub_id, (_, word) in entries.items()
}


def _surface_context_key(origin: str) -> str:
    return "_surface_context_" + origin


def _surface_object_key(origin: str) -> str:
    return "support_surface_" + origin


def _surface_group_key(origin: str) -> str:
    return "_surface_group_" + origin


def _surface_detail_key(origin: str) -> str:
    return "support_surface_detail_" + origin


def _surface_node_origin(node_id: str):
    prefix = "support_surface__"
    origin = node_id[len(prefix):] if node_id.startswith(prefix) else ""
    return origin if origin in _SURFACE_ORIGINS else None


def _surface_detail_node_origin(node_id: str):
    prefix = "support_surface_detail__"
    origin = node_id[len(prefix):] if node_id.startswith(prefix) else ""
    return origin if origin in _SURFACE_ORIGINS else None


def _surface_any_node_origin(node_id: str):
    return _surface_node_origin(node_id) or _surface_detail_node_origin(node_id)


_SITTING_SEAT_HEIGHT_VALUES = ("low", "standard-height", "high")


def _sitting_seat_height_eligible(state: Dict[str, Any]) -> bool:
    if state.get("root_posture") != "sitting" or state.get("pose_archetype") == "sitting_ledge_sit":
        return False
    if compute_visibility_flags(state)["legs_visible"] != "full":
        return False
    return state.get("sitting_surface_type") not in ("", "floor", "figure")


def _is_sitting_crossed_active(state: Dict[str, Any]) -> bool:
    return state.get("pose_archetype") == "sitting_crossed" or bool(state.get("sitting_crossed_flow"))


def _annotate_surface_options(origin: str, node: dict) -> dict:
    if origin not in _SURFACE_ORIGINS:
        return node
    for option in node.get("options", []):
        updates = option.get("updates", {})
        if origin == "sitting_surface" and updates.get("_direct_sitting_surface"):
            continue
        choice = ""
        if origin == "arm_configuration":
            clause = updates.get("structural_arm_rule_a", updates.get("arm_pose_clause", ""))
            choice = "raised" if "on a raised surface" in clause else "behind" if "braced behind the body" in clause else ""
        elif origin == "standing_propped_surface":
            choice = "raised" if "on a raised surface" in updates.get("propped_pose_prefix", "") else ""
        elif origin == "kneeling_archetype":
            choice = "raised" if "on a raised surface" in updates.get("kneeling_base_text", "") else ""
        elif origin == "sitting_archetype":
            choice = "raised" if updates.get("pose_archetype") == "sitting_ledge_sit" else ""
        elif origin == "sitting_surface":
            choice = {"raised_surface": "raised", "low_surface": "low"}.get(updates.get("sitting_surface_type"), "")
        elif origin == "straddling_archetype":
            choice = "raised" if "a raised surface" in updates.get("straddling_base_text", "") else ""
        updates[_surface_context_key(origin)] = choice
        updates[_surface_object_key(origin)] = ""
        updates[_surface_group_key(origin)] = ""
        updates[_surface_detail_key(origin)] = ""
        if origin == "arm_configuration":
            updates["_surface_source_arm_configuration"] = option.get("id", "") if choice else ""
    return node


def _build_support_surface_node(origin: str, state: dict) -> dict:
    context = state.get(_surface_context_key(origin), "")
    key = _surface_object_key(origin)
    group_key = _surface_group_key(origin)
    detail_key = _surface_detail_key(origin)
    signature = [context, state.get("_surface_source_arm_configuration", "") if origin == "arm_configuration" else ""]
    custom = ""
    options = [{"id": "__silent_default__", "label": "Unknown — keep the existing wording",
                "surface_context": signature, "updates": {key: "", group_key: "", detail_key: ""}},
               {"id": "custom_surface", "label": "Unspecified — enter the object",
                "surface_context": signature, "updates": {key: custom, group_key: "", detail_key: ""}}]
    if context == "behind":
        options.extend([
            {"id": "ground", "label": "Ground / floor", "surface_context": signature,
             "updates": {key: "ground", group_key: "", detail_key: ""}},
            {"id": "raised", "label": "Raised surface (object unspecified)", "surface_context": signature,
             "updates": {key: "raised", group_key: "", detail_key: ""}},
        ])
    options.extend(
        {"id": name, "label": label, "surface_context": signature,
         "updates": {key: name, group_key: name if name in _SUPPORT_SURFACE_SUBTYPES else "", detail_key: ""}}
        for name, (label, _) in _SUPPORT_SURFACES.items()
    )
    target = {"behind": "the support behind the body", "low": "the low surface"}.get(context, "the raised surface")
    return {"id": "support_surface__" + origin, "title": "Choose the support surface",
            "prompt": f"What is {target}? Choose unspecified if it cannot be identified.", "options": options}


def _build_support_surface_detail_node(origin: str, state: dict) -> dict:
    context = state.get(_surface_context_key(origin), "")
    group = state.get(_surface_group_key(origin), "")
    if group not in _SUPPORT_SURFACE_SUBTYPES:
        raise ValueError(f"Unknown support surface subtype group: {group!r}")
    title, prompt, subtypes = _SUPPORT_SURFACE_SUBTYPES[group]
    base_word = _SUPPORT_SURFACES[group][1]
    detail_key = _surface_detail_key(origin)
    signature = [context, state.get("_surface_source_arm_configuration", "") if origin == "arm_configuration" else "", group]
    options = [
        {"id": "__silent_default__", "label": f"Generic {base_word} — keep 'a {base_word}'",
         "surface_context": signature, "updates": {detail_key: ""}},
        {"id": "custom_surface", "label": f"Other {base_word} — enter the object",
         "surface_context": signature, "updates": {detail_key: ""}},
    ]
    options.extend(
        {"id": sub_id, "label": sub_label, "surface_context": signature, "updates": {detail_key: sub_id}}
        for sub_id, (sub_label, _) in subtypes.items()
    )
    return {"id": "support_surface_detail__" + origin, "title": title, "prompt": prompt, "options": options}


def _surface_route(node_id: str, state: dict):
    if node_id == "sitting_surface" and state.get("_direct_sitting_surface"):
        if (state.get(_surface_context_key("sitting_surface")) in ("raised", "low")
                and state.get(_surface_group_key("sitting_surface")) in _SUPPORT_SURFACE_SUBTYPES):
            return "support_surface_detail__sitting_surface"
        return None
    if node_id in _SURFACE_ORIGINS and state.get(_surface_context_key(node_id)) in ("raised", "behind", "low"):
        return "support_surface__" + node_id
    origin = _surface_node_origin(node_id)
    if (origin and state.get(_surface_context_key(origin)) in ("raised", "behind", "low")
            and state.get(_surface_group_key(origin)) in _SUPPORT_SURFACE_SUBTYPES):
        return "support_surface_detail__" + origin
    return None


def _resolve_sitting_object_core(state: dict) -> str:
    group = state.get(_surface_group_key("sitting_surface"), "")
    detail = state.get(_surface_detail_key("sitting_surface"), "")
    valid_detail = (
        group in _SUPPORT_SURFACE_SUBTYPES
        and isinstance(detail, str)
        and bool(detail)
        and (detail in _SUPPORT_SURFACE_SUBTYPES[group][2] or detail.startswith("custom:"))
    )
    name = detail if valid_detail else state.get(_surface_object_key("sitting_surface"), "")
    if isinstance(name, str) and name.startswith("custom:"):
        match = re.fullmatch(r"(?:a|an)\s+(.+)", name[len("custom:"):], flags=re.IGNORECASE)
        return match.group(1) if match else "surface"
    if name == "surface":
        return "surface"
    if name in _SUPPORT_SURFACE_DETAIL_WORDS:
        return _SUPPORT_SURFACE_DETAIL_WORDS[name]
    if name in _SUPPORT_SURFACES:
        return _SUPPORT_SURFACES[name][1]
    st_type = state.get("sitting_surface_type", "")
    if st_type in ("chair", "stool", "block"):
        return st_type
    return "surface"


def _surface_compile_state(state: dict) -> dict:
    """Render selected object nouns only in the matching support's clauses."""
    result = dict(state)
    fields = {"standing_propped_surface": ("propped_pose_prefix", "standing_leg_clause", "standing_trailing_leg_clause"),
              "kneeling_archetype": ("kneeling_base_text",),
              "sitting_archetype": ("sitting_surface_clause", "sitting_leg_clause"),
              "sitting_surface": ("sitting_surface_clause", "sitting_leg_clause"),
              "straddling_archetype": ("straddling_base_text", "straddling_leg_clause"),
              "arm_configuration": ("arm_pose_clause", "structural_arm_rule_a")}
    root = state.get("root_posture", "standing")
    for origin, keys in fields.items():
        context = state.get(_surface_context_key(origin))
        group = state.get(_surface_group_key(origin), "")
        detail = state.get(_surface_detail_key(origin), "")
        valid_detail = (
            group in _SUPPORT_SURFACE_SUBTYPES
            and isinstance(detail, str)
            and bool(detail)
            and (detail in _SUPPORT_SURFACE_SUBTYPES[group][2] or detail.startswith("custom:"))
        )
        name = detail if valid_detail else state.get(_surface_object_key(origin), "")
        if origin == "sitting_surface" and not name:
            if (root == "sitting" and state.get("pose_archetype") != "sitting_ledge_sit"
                    and _sitting_seat_height_eligible(state) and "sitting_seat_height" in state):
                seat_height = state.get("sitting_seat_height", "")
                st_type = state.get("sitting_surface_type", "")
                if st_type in ("chair", "stool", "block") and seat_height in _SITTING_SEAT_HEIGHT_VALUES:
                    for key in keys:
                        txt = result.get(key)
                        if isinstance(txt, str):
                            result[key] = txt.replace(f"a {st_type}", f"a {seat_height} {st_type}").replace(
                                f"the {st_type}", f"the {seat_height} {st_type}")
                elif st_type in ("raised_surface", "low_surface") and seat_height in _SITTING_SEAT_HEIGHT_VALUES:
                    for key in keys:
                        txt = result.get(key)
                        if isinstance(txt, str):
                            for gen in ("raised surface", "low surface", "surface"):
                                txt = txt.replace("a " + gen, f"a {seat_height} surface").replace(
                                    "the " + gen, f"the {seat_height} surface")
                            result[key] = txt
            continue
        if context not in ("behind", "raised", "low") or not name:
            continue
        if origin == "sitting_archetype" and (root != "sitting" or state.get("pose_archetype") != "sitting_ledge_sit"):
            continue
        if origin == "sitting_surface" and (root != "sitting" or state.get("sitting_surface_type") in ("", "floor", "figure") or state.get("pose_archetype") == "sitting_ledge_sit"):
            continue
        if origin == "kneeling_archetype" and root != "kneeling":
            continue
        if origin == "straddling_archetype" and not (root == "straddling" or (root == "sitting" and state.get("pose_archetype") == "straddling")):
            continue
        if origin == "standing_propped_surface" and root != "standing":
            continue
        seat_height = (
            state.get("sitting_seat_height", "")
            if origin == "sitting_surface" and _sitting_seat_height_eligible(state)
            else ""
        )
        if name == "ground":
            noun, definite = "the ground", "the ground"
        elif name == "raised":
            noun, definite = "a raised surface", "the raised surface"
        elif name == "surface":
            word = f"{seat_height} surface" if seat_height in _SITTING_SEAT_HEIGHT_VALUES else "surface"
            noun, definite = "a " + word, "the " + word
        elif isinstance(name, str) and name.startswith("custom:"):
            noun = name[len("custom:"):]
            match = re.fullmatch(r"(?:a|an)\s+(.+)", noun, flags=re.IGNORECASE)
            if not match:
                continue
            core = match.group(1)
            if seat_height in _SITTING_SEAT_HEIGHT_VALUES and not core.lower().startswith(("low ", "high ", "standard-height ")):
                core = f"{seat_height} {core}"
                noun = "a " + core
            definite = "the " + core
        elif name in _SUPPORT_SURFACE_DETAIL_WORDS:
            word = _SUPPORT_SURFACE_DETAIL_WORDS[name]
            if seat_height in _SUPPORT_SURFACE_DETAIL_WORDS or seat_height in _SITTING_SEAT_HEIGHT_VALUES:
                if seat_height in _SITTING_SEAT_HEIGHT_VALUES:
                    word = f"{seat_height} {word}"
            noun = ("an " if word[0] in "aeiou" else "a ") + word
            definite = "the " + word
        elif name in _SUPPORT_SURFACES:
            word = "low surface" if name == "other" and context == "low" else _SUPPORT_SURFACES[name][1]
            if seat_height in _SITTING_SEAT_HEIGHT_VALUES and not word.startswith(("low ", "high ", "standard-height ")):
                word = f"{seat_height} {word}"
            noun = ("an " if word[0] in "aeiou" else "a ") + word
            definite = "the " + word
        else:
            continue
        for key in keys:
            text = result.get(key)
            if not isinstance(text, str):
                continue
            if context == "behind":
                if key in ("arm_pose_clause", "structural_arm_rule_a") and text.endswith("braced behind the body"):
                    result[key] = text + " on " + noun
            else:
                generic = "low surface" if context == "low" else "raised surface"
                updated = text.replace("a " + generic, noun).replace("the " + generic, definite)
                if origin == "sitting_surface" and updated == text and ("a surface" in text or "the surface" in text):
                    updated = text.replace("a surface", noun).replace("the surface", definite)
                result[key] = updated
            if origin == "arm_configuration" and result[key] != text:
                # If the same brace was already encoded by a rear-braced
                # archetype, name its support there instead of appending a
                # duplicate arm clause to the pose.
                old_phrase, new_phrase = text.lstrip(", "), result[key].lstrip(", ")
                for base_key in ("sitting_base_text", "crouch_rear_brace_clause"):
                    base = result.get(base_key)
                    if isinstance(base, str) and old_phrase in base:
                        result[base_key] = base.replace(old_phrase, new_phrase, 1)
    return result


def _secondary_key(index: int, field: str) -> str:
    return f"secondary_detail_{index}_{field}"


def _secondary_region_options(index: int, state: dict, first: bool = False) -> list:
    opts = []
    if first:
        # Preserve special pose-driven visibility overrides, while replacing
        # legacy values belonging to the old secondary cutoff picker.
        old = state.get("prop_occlusion", "none")
        retained = old if old in ("glute_crest_torso_and_legs_occluded", "glute_crest_undershot_torso_occluded") else "none"
        reset = {"secondary_workflow": "structured", "secondary_crop": "none", "prop_occlusion": retained,
                 "composition_crop_clause": "", "composition_occlusion_clause": "", _secondary_key(index, "shortcut"): False}
        opts.append({"id": "none", "label": ("No details — leave as Mixed crop" if state.get("primary_framing") == "Mixed crop"
                                                    else "No secondary cutoff or occlusion"), "updates": {
            **reset, _secondary_key(index, "region"): "none", _secondary_key(index, "more"): False}})
    else:
        reset = {}
    if first and state.get("primary_framing") == "Mixed crop":
        for option_id, label, region, level in (
            ("mixed_one_knee", "One knee outside the frame", "knees", "entire"),
            ("mixed_one_leg", "One leg partially outside the frame", "legs", "partial"),
            ("mixed_one_lower_leg", "Lower part of one leg partially outside the frame", "legs", "partial_lower"),
        ):
            opts.append({"id": option_id, "label": label, "updates": {
                **reset, _secondary_key(index, "region"): region, _secondary_key(index, "count"): "one",
                _secondary_key(index, "level"): level, _secondary_key(index, "source"): "frame",
                _secondary_key(index, "shortcut"): True, _secondary_key(index, "more"): False}})
    if state.get("primary_framing") == "Mixed crop":
        for region, label in (("visible_thighs_feet", "Thighs and feet visible"),
                              ("visible_thighs", "Thighs visible"), ("visible_feet", "Feet visible")):
            opts.append({"id": region, "label": label, "updates": {
                **reset, _secondary_key(index, "region"): region, _secondary_key(index, "count"): "",
                _secondary_key(index, "level"): "", _secondary_key(index, "source"): "",
                _secondary_key(index, "more"): False}})
    for region, label in _SECONDARY_REGIONS.items():
        opts.append({"id": region, "label": label, "updates": {
            **reset, _secondary_key(index, "region"): region, _secondary_key(index, "count"): "",
            _secondary_key(index, "level"): "", _secondary_key(index, "source"): "",
            _secondary_key(index, "more"): False}})
    return opts


def _build_secondary_crop_and_occlusion_node(state: Dict[str, Any]) -> Dict[str, Any]:
    mixed = state.get("primary_framing") == "Mixed crop"
    return {"id": "secondary_crop", "title": "Phase 1.2 — Secondary Cutoff & Occlusion",
            "prompt": ("Optional: choose no secondary cutoff to leave the crop as Mixed crop, pick a quick detail, or choose anatomy for more options."
                       if mixed else "Choose the affected anatomy. Details and the cause come next; you can add more than one."),
            "options": _secondary_region_options(0, state, True)}


def _secondary_node_id(node_id: str):
    match = re.fullmatch(r"secondary_detail_(region|count|level|source|more)_(\d+)", node_id)
    return (match.group(1), int(match.group(2))) if match else None


def _secondary_levels(region: str):
    if region == "legs":
        return [("hip", "From the hip downward (entire leg)"), ("thigh", "From the thigh downward"),
                ("knee", "From the knee downward"), ("ankle", "From the ankle downward"),
                ("partial", "Part of the leg hidden; lower parts may still be visible"),
                ("partial_lower", "Part of the lower leg hidden; feet may still be visible")]
    if region == "arms":
        return [("shoulder", "From the shoulder downward (entire arm)"), ("upper_arm", "From the upper arm downward"),
                ("elbow", "From the elbow downward"), ("wrist", "From the wrist downward"),
                ("partial", "Part of the arm hidden; lower parts may still be visible")]
    return [("entire", "Entire selected area hidden"), ("partial", "Partially hidden")]


def _build_secondary_detail_node(node_id: str, state: dict) -> dict:
    stage, i = _secondary_node_id(node_id)
    region = state.get(_secondary_key(i, "region"), "")
    label = _SECONDARY_REGIONS.get(region, "Anatomy")
    if stage == "region":
        options = _secondary_region_options(i, state)
        title, prompt = "Affected anatomy", "Choose another cutoff or occlusion."
    elif stage == "count":
        noun = {"legs": "leg", "knees": "knee", "feet": "foot", "arms": "arm", "hands": "hand"}[region]
        plural = {"leg": "legs", "knee": "knees", "foot": "feet", "arm": "arms", "hand": "hands"}[noun]
        values = [("one", f"One {noun} (side unspecified)"), ("left", f"Left {noun}"),
                  ("right", f"Right {noun}"), ("near", f"Near {noun}"), ("far", f"Far {noun}"),
                  ("both", f"Both {plural}")]
        options = [{"id": x, "label": y, "updates": {_secondary_key(i, "count"): x}} for x, y in values]
        title, prompt = "How many?", f"Choose which {plural} are affected."
    elif stage == "level":
        options = [{"id": x, "label": y, "updates": {_secondary_key(i, "level"): x}} for x, y in _secondary_levels(region)]
        title, prompt = "Where is the cutoff or occlusion?", f"{label}: choose the hidden area."
    elif stage == "source":
        options = [{"id": x, "label": y, "updates": {_secondary_key(i, "source"): x}} for x, y in _SECONDARY_SOURCES.items()]
        title, prompt = "Cause of cutoff or occlusion", "Choose the image edge, mirror edge, or object hiding the selected area."
    else:
        options = [
            {"id": "done", "label": "No — continue", "updates": {_secondary_key(i, "more"): False}},
            {"id": "add_another", "label": "Yes — add another cutoff or occlusion", "updates": {
                _secondary_key(i, "more"): True, _secondary_key(i+1, "region"): "",
                _secondary_key(i+1, "count"): "", _secondary_key(i+1, "level"): "",
                _secondary_key(i+1, "source"): "", _secondary_key(i+1, "more"): False}},
        ]
        summary = "; ".join(_secondary_clause(*detail) for detail in _secondary_details(state))
        title = "Add another?"
        prompt = (f"So far: {summary}. " if summary else "") + "Add another affected area, or continue to the camera angle."
    return {"id": node_id, "title": f"Phase 1.2.{i+1} — {title}", "prompt": prompt, "options": options}


def _secondary_next(node_id: str, state: dict):
    if node_id == "secondary_crop":
        if state.get("secondary_workflow") != "structured" or state.get(_secondary_key(0, "region")) in ("", "none", None):
            return "camera_azimuth_bracket"
        region, i = state.get(_secondary_key(0, "region")), 0
        # Mixed-crop shortcuts already specify count, extent and frame edge.
        if (state.get("primary_framing") == "Mixed crop" and state.get(_secondary_key(0, "shortcut")) is True) or region in _SECONDARY_VISIBLE:
            return "secondary_detail_more_0"
        return f"secondary_detail_{'more' if region == 'background' or region in _SECONDARY_VISIBLE else 'count' if region in ('legs', 'knees', 'feet', 'arms', 'hands') else 'level'}_{i}"
    parsed = _secondary_node_id(node_id)
    if not parsed:
        return None
    stage, i = parsed
    region = state.get(_secondary_key(i, "region"), "")
    if stage == "region":
        return f"secondary_detail_{'more' if region == 'background' or region in _SECONDARY_VISIBLE else 'count' if region in ('legs', 'knees', 'feet', 'arms', 'hands') else 'level'}_{i}"
    if stage == "count":
        return f"secondary_detail_level_{i}"
    if stage == "level":
        return f"secondary_detail_source_{i}"
    if stage == "source":
        return f"secondary_detail_more_{i}"
    return f"secondary_detail_region_{i+1}" if state.get(_secondary_key(i, "more")) else "camera_azimuth_bracket"


def _secondary_details(state: dict):
    if state.get("secondary_workflow") != "structured":
        return
    i = 0
    while True:
        region = state.get(_secondary_key(i, "region"), "")
        if not region or region == "none":
            return
        level = state.get(_secondary_key(i, "level"), "")
        source = state.get(_secondary_key(i, "source"), "")
        count = state.get(_secondary_key(i, "count"), "")
        if region == "background" or region in _SECONDARY_VISIBLE or (level and source and (region not in ("legs", "knees", "feet", "arms", "hands") or count)):
            yield region, count, level, source
        if not state.get(_secondary_key(i, "more")):
            return
        i += 1


_SECONDARY_VISIBLE = {"visible_thighs_feet": "the thighs and feet visible",
                      "visible_thighs": "the thighs visible", "visible_feet": "the feet visible"}


def _secondary_clause(region: str, count: str, level: str, source: str) -> str:
    if region in _SECONDARY_VISIBLE:
        return _SECONDARY_VISIBLE[region]
    if region == "background":
        return "the lower body in the background"
    singular = {"legs": "leg", "knees": "knee", "feet": "foot", "arms": "arm", "hands": "hand"}
    plural = {"legs": "legs", "knees": "knees", "feet": "feet", "arms": "arms", "hands": "hands"}
    other = {"head": "head", "head_shoulders": "head and shoulders", "upper_torso": "upper torso",
             "torso": "torso", "pelvis": "pelvis", "lower_body": "lower body", "torso_pelvis": "torso and pelvis"}
    if region in singular:
        subject = (f"one {singular[region]}" if count == "one" else
                   f"the {count} {singular[region]}" if count != "both" else f"the {plural[region]}")
    else:
        subject = "the " + other[region]
    if region == "legs" and level == "partial_lower":
        subject = "the lower legs" if count == "both" else f"the lower part of {subject}"
    at = {"hip": "hip", "thigh": "thigh", "knee": "knee", "ankle": "ankle",
          "shoulder": "shoulder", "upper_arm": "upper arm", "elbow": "elbow", "wrist": "wrist"}.get(level)
    if source in ("frame", "mirror"):
        if at:
            boundary = "the frame edge" if source == "frame" else "the edge of the mirror's reflection"
            return f"{subject} cut off at the {at} by {boundary}"
        boundary = "the frame" if source == "frame" else "the mirror's reflection"
        return f"{subject} {'partially ' if level.startswith('partial') else ''}outside {boundary}"
    object_text = {"chair": "the chair", "stool": "the stool", "table": "the table or desk", "bed": "the bed",
                   "sofa": "the sofa", "wall": "the wall", "door": "the door or doorway", "counter": "the counter or ledge",
                   "railing": "the railing", "furniture": "the furniture", "person": "another person",
                   "self_pelvis": "the pelvis or glutes", "self_thighs": "the thighs", "self_body": "the subject's body", "prop": "a foreground object or prop"}[source]
    suffix = f" from the {at} downward" if at else ""
    partial = "partially " if level.startswith("partial") else ""
    return f"{subject} {partial}occluded by {object_text}{suffix}"



def _secondary_hidden_leg_parts(state: dict, part: str) -> set:
    """Known sides hidden by completed secondary selections; never guess a side.

    Camera-relative and anatomical anchors are intentionally not mapped onto
    one another: the camera state does not establish which left/right leg is
    nearer. An unspecified one-leg selection likewise identifies no side.
    """
    hidden = set()
    pair = get_leg_pair_labels(state)
    for region, count, level, _source in _secondary_details(state):
        is_hidden = ((region == "legs" and level in
                      (("hip", "thigh", "knee") if part == "knee" else ("hip", "thigh", "knee", "ankle")))
                     or (part == "knee" and region == "knees" and level == "entire")
                     or (part == "foot" and region == "feet" and level == "entire"))
        if is_hidden:
            if count == "both":
                hidden.update(pair)
            elif count in ("left", "right", "near", "far", "lower", "upper"):
                hidden.add(count)
    return hidden


def _standing_unilateral_crop_clause(state: dict, clause: str, trailing: str) -> Tuple[str, str]:
    """Convert exact generated standing mechanics only, at caption time.

    A thigh-level or knee-level secondary cutoff hides the knee but leaves a
    visible thigh. Do not rewrite unknown/custom text, a hip-level cutoff (no
    thigh visible), a different leg, or an unidentified leg.
    """
    if state.get("root_posture", "standing") != "standing":
        return clause, trailing
    hidden = {count for region, count, level, _ in _secondary_details(state)
              if region == "legs" and level in ("thigh", "knee")
              and count in ("left", "right", "near", "far", "lower", "upper")}
    side = r"(?:left|right|near|far|lower|upper)"
    width = r"(?:held together|loosely held together|at hip width|spread apart|spread wide apart)"
    text = clause.rstrip(".")
    arch = state.get("pose_archetype", "")
    if arch == "standing_knee_pop" and not compute_visibility_flags(state)["knees_visible"] and not trailing:
        match = re.fullmatch(rf"The legs are {width}, with (?:the ({side})|one) thigh vertical and (?:the ({side})|the other) thigh angled (forward|outward)", text)
        if match:
            hidden_hips = {count for region, count, level, _ in _secondary_details(state) if region == "legs" and level == "hip"}
            if "both" in hidden_hips or "one" in hidden_hips:
                return "", ""
            if match[1] in hidden_hips:
                return f"The {match[2]} thigh is angled {match[3]}" if match[2] else "One thigh is angled " + match[3], ""
            if match[2] in hidden_hips:
                return f"The {match[1]} thigh is vertical" if match[1] else "One thigh is vertical", ""
        short = re.fullmatch(rf"The legs are {width}, with (?:the ({side})|one) thigh angled (forward|outward)", text)
        if short:
            hidden_hips = {count for region, count, level, _ in _secondary_details(state) if region == "legs" and level == "hip"}
            if "both" in hidden_hips or "one" in hidden_hips or short[1] in hidden_hips:
                return "", ""
            if hidden_hips:
                return (f"The {short[1]} thigh is angled {short[2]}" if short[1] else f"One thigh is angled {short[2]}"), ""
    if arch in ("standing_split", "standing_l_split"):
        neutral = re.fullmatch(r"One leg is (raised vertically|raised past vertical|drawn towards the chest|raised to the side (?:below|at|above) hip level)", text)
        ambiguous_crop = any(region == "legs" and level in ("thigh", "knee")
                             and count in ("left", "right", "near", "far", "lower", "upper", "one", "both")
                             for region, count, level, _ in _secondary_details(state))
        if neutral and ambiguous_crop:
            return f"One thigh is {neutral[1]}", trailing
        m = re.fullmatch(rf"The ({side}) leg is (raised vertically|raised past vertical|drawn towards the chest|raised to the side (?:below|at|above) hip level)", text)
        if m and m[1] in hidden:
            return f"The {m[1]} thigh is {m[2]}", trailing
    if arch in ("standing_knee_cross", "standing_knee_cross_hip_tilt") and not trailing:
        m = re.fullmatch(rf"(?:The ({side}) leg|One leg) is ((?:slightly )?bent) at the knee, with the thigh angled forward and inward across the midline and the knee (?:(?:partially|moderately|fully) overlapping|overlapping) the other knee(?: from the front)?", text)
        if m:
            ambiguous_knee_crop = any(region == "legs" and level in ("thigh", "knee") and count in ("one", "both")
                                      for region, count, level, _ in _secondary_details(state))
            if (not compute_visibility_flags(state)["knees_visible"] or m[1] in hidden
                    or ambiguous_knee_crop or (not m[1] and hidden)):
                subject = f"The {m[1]} thigh" if m[1] else "One thigh"
                return f"{subject} is angled forward and inward across the midline", ""
            opposite = {"left": "right", "right": "left", "near": "far", "far": "near", "lower": "upper", "upper": "lower"}
            if m[1] and opposite[m[1]] in hidden:
                return f"The {m[1]} leg is {m[2]} at the knee, with the thigh angled forward and inward across the midline", ""
    if not hidden:
        return clause, trailing
    if arch in ("standing_side_step", "standing_side_step_hip_cock"):
        m = re.fullmatch(rf"The legs are {width}, with the ({side}) leg stepped (outward|wide outward)(?: and (?:straight|(?:slightly bent|moderately bent|sharply bent|bent) at the knee))?", text)
        if m and m[1] in hidden and not trailing:
            return f"The {m[1]} thigh is stepped {m[2]}", ""
    if arch == "standing_front_step":
        m = re.fullmatch(rf"The legs are {width}, with the ({side}) leg (stepped (?:far )?forward)(?: and (?:straight|(?:slightly bent|moderately bent|sharply bent|bent) at the knee))? with the thigh angled forward", text)
        if m and m[1] in hidden and (not trailing or re.fullmatch(rf", and the {side} leg straight and vertical", trailing)):
            return f"The {m[1]} thigh is {m[2]}", ""
    if arch in ("standing_knee_pop", "standing_glute_pop"):
        m = re.fullmatch(rf"The legs are {width}, with the ({side}) knee (?:slightly bent|bent) and the thigh angled (forward|outward)", text)
        if m and m[1] in hidden and not trailing:
            return f"The {m[1]} thigh is angled {m[2]}", ""
        m = re.fullmatch(rf"The legs are {width}, with the ({side}) leg straight and vertical, and the ({side}) leg (?:slightly bent|bent) at the knee with the thigh angled (forward|outward)", text)
        if m and m[2] in hidden and not trailing:
            return f"The {m[2]} thigh is angled {m[3]}", ""
    if arch == "standing_front_brace":
        m = re.fullmatch(rf"The legs are {width}, with the ({side}) leg (?:slightly bent|bent) behind the ({side}) leg", text)
        if m and m[1] in hidden and not trailing:
            return f"The {m[1]} thigh is vertical", ""
    if arch in ("standing_thigh_squeeze", "standing_thigh_squeeze_hip_cock"):
        m = re.fullmatch(rf"(The legs are pressed together at the upper thighs, with the ({side}) thigh squeezed over the {side} thigh) and the ({side}) knee (?:slightly bent|bent)", text)
        if m and m[2] == m[3] and m[2] in hidden and not trailing:
            return m[1], ""
    if arch in ("standing_cross_step", "standing_cross_step_hip_cock"):
        m = re.fullmatch(rf"The legs are crossed, with the ({side}) leg stepped forward across the {side} leg", text)
        if m and m[1] in hidden and not trailing:
            return f"The {m[1]} thigh is stepped forward", ""
    return clause, trailing


def _standing_visible_feet_state(state: dict) -> dict:
    """Drop hidden distal facts, retaining explicitly selected visible-side facts."""
    if state.get("root_posture", "standing") != "standing":
        return state
    pair = get_leg_pair_labels(state)
    vis = compute_visibility_flags(state)
    # Distal choices describe feet in full views and knees when feet are
    # cropped; do not hide a visible knee just because that foot is hidden.
    part = "foot" if vis["feet_visible"] else "knee" if vis["knees_visible"] else None
    if part is None:
        return state
    hidden = _secondary_hidden_leg_parts(state, part).intersection(pair)
    if len(hidden) != 1:
        return state
    visible = next(side for side in pair if side not in hidden)
    adjusted = dict(state)
    stance = state.get("standing_foot_stance_clause", "")
    # Only omit known generated bilateral foot spacing; custom clauses are not
    # rewritten. The remaining visible foot can still be described separately.
    stance_match = re.fullmatch(
        r", with the feet (?:together|close together|in a line|at hip width|wide apart|very wide apart)"
        r"(?: and (?:the (?P<side>left|right|near|far|lower|upper) foot )?(?P<angle>angled inward))?(?:__TOE_PROP__)?\.?", stance)
    if stance_match:
        adjusted["standing_foot_stance_clause"] = ""
        # Before the independent distal phase, angle was bundled into foot
        # spacing. Preserve that angle when it belongs to the visible foot.
        if (part == "foot" and "standing_distal_inward" not in state and stance_match["angle"]
                and stance_match["side"] in (None, visible)):
            adjusted["standing_distal_inward"] = visible
    for key in ("standing_distal_inward", "standing_distal_outward", "standing_toes_propped"):
        target = state.get(key)
        if target == "both":
            adjusted[key] = visible
        elif target in hidden:
            adjusted[key] = "none"
    adjusted["standing_distal_splayed"] = False
    adjusted["propped_on_toes"] = False
    return adjusted

def _build_camera_azimuth_bracket_node(state: Dict[str, Any]) -> Dict[str, Any]:
    root = state.get("root_posture", "standing")
    posture_group = state.get("posture_group", "upright")

    if root == "pelvic_undershot":
        options = [
            {
                "id": "nadir_bottom_up",
                "label": "True Nadir (~85°–90° directly underneath): Bottom-up view, from an undershot angle.",
                "updates": {
                    "azimuth_bracket": "nadir_override",
                    "camera_azimuth": "Bottom-up view",
                    "camera_elevation": "from an undershot angle",
                },
            },
            {
                "id": "steep_front_undershot",
                "label": "Steep Anterior / Oblique Undershot (~60°–80°): Front / Three-quarter front / Side-front bias",
                "updates": {"azimuth_bracket": "upright_front_undershot"},
            },
        ]
    elif posture_group == "upright":
        options = [
            {
                "id": "front_bracket",
                "label": "Bracket 1 — Front (0°–25° off midline: Direct front view / Front view)",
                "updates": {"azimuth_bracket": "upright_front"},
            },
            {
                "id": "three_quarter_front",
                "label": "Bracket 2 — Three-Quarter Front (~30°–60° diagonal oblique)",
                "updates": {
                    "azimuth_bracket": "upright_3q_front",
                    "camera_azimuth": "Three-quarter front view",
                },
            },
            {
                "id": "side_bracket",
                "label": "Bracket 3 — Side Profile (~65°–90°: Front-biased / Flush 90° Side / Rear-biased)",
                "updates": {"azimuth_bracket": "upright_side"},
            },
            {
                "id": "three_quarter_rear",
                "label": "Bracket 2 — Three-Quarter Rear (~30°–60° diagonal oblique)",
                "updates": {
                    "azimuth_bracket": "upright_3q_rear",
                    "camera_azimuth": "Three-quarter rear view",
                },
            },
            {
                "id": "rear_bracket",
                "label": "Bracket 1 — Rear (0°–25° off midline: Direct rear view / Rear view)",
                "updates": {"azimuth_bracket": "upright_rear"},
            },
            {
                "id": "head_end_override",
                "label": "Longitudinal Head-End Override (For semi-reclined sitting, torso-down kneeling, or overhead longitudinal views)",
                "updates": {"azimuth_bracket": "upright_head_end"},
            },
            {
                "id": "bottom_end_override",
                "label": "Longitudinal Bottom-End Override (For semi-reclined / floor sitting or longitudinal bottom-end views)",
                "updates": {"azimuth_bracket": "upright_bottom_end"},
            },
            {
                "id": "broadside_override",
                "label": "Longitudinal Broadside Override (Broadside view with head-end / bottom-end bias or flush broadside)",
                "updates": {"azimuth_bracket": "reclining_broadside"},
            },
            {
                "id": "nadir_override",
                "label": "Nadir Override (~85°–90° directly underneath: Bottom-up view, from an undershot angle.)",
                "updates": {
                    "azimuth_bracket": "nadir_override",
                    "camera_azimuth": "Bottom-up view",
                    "camera_elevation": "from an undershot angle",
                },
            },
            {
                "id": "zenith_override",
                "label": "Zenith Override (~85°–90° directly overhead: Top-down view, from directly above.)",
                "updates": {
                    "azimuth_bracket": "zenith_upright",
                    "camera_azimuth": "Top-down view, from directly above",
                    "camera_elevation": "",
                },
            },
        ]
    elif root == "lying_on_side":
        options = [
            {
                "id": "side_lying_anterior",
                "label": "Anterior Side (Camera faces front of pelvis/stomach/chest: ', on the anterior side')",
                "updates": {
                    "azimuth_bracket": "side_lying_azimuth",
                    "side_lying_facing": "on the anterior side",
                },
            },
            {
                "id": "side_lying_posterior",
                "label": "Posterior Side (Camera faces back of pelvis/glutes/spine: ', on the posterior side')",
                "updates": {
                    "azimuth_bracket": "side_lying_azimuth",
                    "side_lying_facing": "on the posterior side",
                },
            },
            {
                "id": "side_lying_top_down",
                "label": "Zenith Override (~85°–90° directly overhead: Top-down view, from directly above...)",
                "updates": {
                    "azimuth_bracket": "zenith_reclining",
                    "side_lying_facing": "",
                },
            },
        ]
    else:
        # Supine (lying_on_back) & Prone (lying_on_stomach)
        options = [
            {
                "id": "reclining_head_end",
                "label": "Head-End Bracket (0°–25° longitudinal: Direct / Off-axis / Biased head-end view)",
                "updates": {"azimuth_bracket": "reclining_head_end"},
            },
            {
                "id": "reclining_3q_head_end",
                "label": "Three-Quarter Head-End (~30°–60° diagonal oblique)",
                "updates": {
                    "azimuth_bracket": "reclining_3q_head",
                    "camera_azimuth": "Three-quarter head-end view",
                },
            },
            {
                "id": "reclining_broadside",
                "label": "Broadside Bracket (~65°–90°: Head-end bias / Flush 90° Broadside / Bottom-end bias)",
                "updates": {"azimuth_bracket": "reclining_broadside"},
            },
            {
                "id": "reclining_3q_bottom_end",
                "label": "Three-Quarter Bottom-End (~30°–60° diagonal oblique)",
                "updates": {
                    "azimuth_bracket": "reclining_3q_bottom",
                    "camera_azimuth": "Three-quarter bottom-end view",
                },
            },
            {
                "id": "reclining_bottom_end",
                "label": "Bottom-End Bracket (0°–25° longitudinal: Direct / Off-axis / Biased bottom-end view)",
                "updates": {"azimuth_bracket": "reclining_bottom_end"},
            },
            {
                "id": "zenith_reclining",
                "label": "Zenith Override (~85°–90° directly overhead: Top-down view, from directly above...)",
                "updates": {"azimuth_bracket": "zenith_reclining"},
            },
        ]

    return {
        "id": "camera_azimuth_bracket",
        "title": "Phase 1.3a — Camera Azimuth Bracket",
        "prompt": "Select the primary camera azimuth family:",
        "options": options,
    }


def _build_camera_azimuth_detail_node(state: Dict[str, Any]) -> Dict[str, Any]:
    bracket = state.get("azimuth_bracket", "upright_front")
    facing = state.get("side_lying_facing", "on the anterior side")

    if bracket == "upright_front":
        options = [
            {
                "id": "direct_front",
                "label": "Direct front view (0°–10° dead-on symmetric)",
                "updates": {"camera_azimuth": "Direct front view"},
            },
            {
                "id": "front",
                "label": "Front view (~10°–25° slight oblique bias)",
                "updates": {"camera_azimuth": "Front view"},
            },
        ]
    elif bracket == "upright_rear":
        options = [
            {
                "id": "direct_rear",
                "label": "Direct rear view (0°–10° dead-on symmetric)",
                "updates": {"camera_azimuth": "Direct rear view"},
            },
            {
                "id": "rear",
                "label": "Rear view (~10°–25° slight oblique bias)",
                "updates": {"camera_azimuth": "Rear view"},
            },
        ]
    elif bracket == "upright_side":
        options = [
            {
                "id": "side_front_bias",
                "label": "Side view, with a front bias (~65°–80° front-biased profile)",
                "updates": {"camera_azimuth": "Side view, with a front bias"},
            },
            {
                "id": "side_flush",
                "label": "Side view (~85°–90° flush profile — activates Flush 90° Side Quarantine)",
                "updates": {"camera_azimuth": "Side view"},
            },
            {
                "id": "side_rear_bias",
                "label": "Side view, with a rear bias (~65°–80° rear-biased profile)",
                "updates": {"camera_azimuth": "Side view, with a rear bias"},
            },
        ]
    elif bracket == "upright_head_end":
        options = [
            {
                "id": "direct_head_end",
                "label": "Direct head-end view (0°–10° dead-on longitudinal)",
                "updates": {"camera_azimuth": "Direct head-end view"},
            },
            {
                "id": "off_axis_head_end",
                "label": "Off-axis head-end view (~10°–25° slight oblique longitudinal)",
                "updates": {"camera_azimuth": "Off-axis head-end view"},
            },
            {
                "id": "head_end_generic",
                "label": "Head-end view",
                "updates": {"camera_azimuth": "Head-end view"},
            },
            {
                "id": "three_quarter_head_end",
                "label": "Three-quarter head-end view (~30°–55° diagonal longitudinal)",
                "updates": {"camera_azimuth": "Three-quarter head-end view"},
            },
            {
                "id": "head_end_ant_bias",
                "label": "Head-end view, with an anterior bias",
                "updates": {"camera_azimuth": "Head-end view, with an anterior bias"},
            },
            {
                "id": "head_end_post_bias",
                "label": "Head-end view, with a posterior bias",
                "updates": {"camera_azimuth": "Head-end view, with a posterior bias"},
            },
        ]
    elif bracket == "upright_bottom_end":
        options = [
            {
                "id": "direct_bottom_end",
                "label": "Direct bottom-end view (0°–10° dead-on longitudinal)",
                "updates": {"camera_azimuth": "Direct bottom-end view"},
            },
            {
                "id": "off_axis_bottom_end",
                "label": "Off-axis bottom-end view (~10°–25° slight oblique longitudinal)",
                "updates": {"camera_azimuth": "Off-axis bottom-end view"},
            },
            {
                "id": "bottom_end_generic",
                "label": "Bottom-end view",
                "updates": {"camera_azimuth": "Bottom-end view"},
            },
            {
                "id": "three_quarter_bottom_end",
                "label": "Three-quarter bottom-end view (~30°–55° diagonal longitudinal)",
                "updates": {"camera_azimuth": "Three-quarter bottom-end view"},
            },
            {
                "id": "bottom_end_ant_bias",
                "label": "Bottom-end view, with an anterior bias",
                "updates": {"camera_azimuth": "Bottom-end view, with an anterior bias"},
            },
            {
                "id": "bottom_end_post_bias",
                "label": "Bottom-end view, with a posterior bias",
                "updates": {"camera_azimuth": "Bottom-end view, with a posterior bias"},
            },
        ]
    elif bracket == "upright_front_undershot":
        options = [
            {
                "id": "direct_front_us",
                "label": "Direct front view, from an undershot angle",
                "updates": {
                    "camera_azimuth": "Direct front view",
                    "camera_elevation": "from an undershot angle",
                },
            },
            {
                "id": "front_us",
                "label": "Front view, from an undershot angle",
                "updates": {
                    "camera_azimuth": "Front view",
                    "camera_elevation": "from an undershot angle",
                },
            },
            {
                "id": "3q_front_us",
                "label": "Three-quarter front view, from an undershot angle",
                "updates": {
                    "camera_azimuth": "Three-quarter front view",
                    "camera_elevation": "from an undershot angle",
                },
            },
            {
                "id": "side_front_bias_us",
                "label": "Side view, with a front bias, from an undershot angle",
                "updates": {
                    "camera_azimuth": "Side view, with a front bias",
                    "camera_elevation": "from an undershot angle",
                },
            },
        ]
    elif bracket == "reclining_head_end":
        options = [
            {
                "id": "direct_head_end",
                "label": "Direct head-end view (0°–10° dead-on longitudinal)",
                "updates": {"camera_azimuth": "Direct head-end view"},
            },
            {
                "id": "off_axis_head_end",
                "label": "Off-axis head-end view (~10°–25° slight oblique longitudinal)",
                "updates": {"camera_azimuth": "Off-axis head-end view"},
            },
            {
                "id": "head_end_generic",
                "label": "Head-end view",
                "updates": {"camera_azimuth": "Head-end view"},
            },
            {
                "id": "head_end_ant_bias",
                "label": "Head-end view, with an anterior bias",
                "updates": {"camera_azimuth": "Head-end view, with an anterior bias"},
            },
            {
                "id": "head_end_post_bias",
                "label": "Head-end view, with a posterior bias",
                "updates": {"camera_azimuth": "Head-end view, with a posterior bias"},
            },
        ]
    elif bracket == "reclining_bottom_end":
        options = [
            {
                "id": "direct_bottom_end",
                "label": "Direct bottom-end view (0°–10° dead-on longitudinal)",
                "updates": {"camera_azimuth": "Direct bottom-end view"},
            },
            {
                "id": "off_axis_bottom_end",
                "label": "Off-axis bottom-end view (~10°–25° slight oblique longitudinal)",
                "updates": {"camera_azimuth": "Off-axis bottom-end view"},
            },
            {
                "id": "bottom_end_generic",
                "label": "Bottom-end view",
                "updates": {"camera_azimuth": "Bottom-end view"},
            },
            {
                "id": "bottom_end_ant_bias",
                "label": "Bottom-end view, with an anterior bias",
                "updates": {"camera_azimuth": "Bottom-end view, with an anterior bias"},
            },
            {
                "id": "bottom_end_post_bias",
                "label": "Bottom-end view, with a posterior bias",
                "updates": {"camera_azimuth": "Bottom-end view, with a posterior bias"},
            },
        ]
    elif bracket == "reclining_broadside":
        options = [
            {
                "id": "broadside_head_bias",
                "label": "Broadside view, with a head-end bias (~65°–80°)",
                "updates": {"camera_azimuth": "Broadside view, with a head-end bias"},
            },
            {
                "id": "broadside_flush",
                "label": "Broadside view (~85°–90° flush broadside — activates Flush 90° Quarantine)",
                "updates": {"camera_azimuth": "Broadside view"},
            },
            {
                "id": "broadside_bottom_bias",
                "label": "Broadside view, with a bottom-end bias (~65°–80°)",
                "updates": {"camera_azimuth": "Broadside view, with a bottom-end bias"},
            },
        ]
    elif bracket == "side_lying_azimuth":
        options = [
            {
                "id": "sl_direct_head",
                "label": f"Direct head-end view, {facing}",
                "updates": {"camera_azimuth": f"Direct head-end view, {facing}"},
            },
            {
                "id": "sl_off_axis_head",
                "label": f"Off-axis head-end view, {facing}",
                "updates": {"camera_azimuth": f"Off-axis head-end view, {facing}"},
            },
            {
                "id": "sl_3q_head",
                "label": f"Three-quarter head-end view, {facing}",
                "updates": {"camera_azimuth": f"Three-quarter head-end view, {facing}"},
            },
            {
                "id": "sl_broadside_head_bias",
                "label": f"Broadside view, {facing}, with a head-end bias",
                "updates": {"camera_azimuth": f"Broadside view, {facing}, with a head-end bias"},
            },
            {
                "id": "sl_broadside_flush",
                "label": f"Broadside view, {facing} (Flush 90° broadside)",
                "updates": {"camera_azimuth": f"Broadside view, {facing}"},
            },
            {
                "id": "sl_broadside_bottom_bias",
                "label": f"Broadside view, {facing}, with a bottom-end bias",
                "updates": {"camera_azimuth": f"Broadside view, {facing}, with a bottom-end bias"},
            },
            {
                "id": "sl_3q_bottom",
                "label": f"Three-quarter bottom-end view, {facing}",
                "updates": {"camera_azimuth": f"Three-quarter bottom-end view, {facing}"},
            },
            {
                "id": "sl_off_axis_bottom",
                "label": f"Off-axis bottom-end view, {facing}",
                "updates": {"camera_azimuth": f"Off-axis bottom-end view, {facing}"},
            },
            {
                "id": "sl_direct_bottom",
                "label": f"Direct bottom-end view, {facing}",
                "updates": {"camera_azimuth": f"Direct bottom-end view, {facing}"},
            },
        ]
    elif bracket == "zenith_reclining":
        directions = [
            ("none", "Top-down view, from directly above (No head-direction suffix)", "Top-down view, from directly above"),
            ("top", "oriented with the head toward the top", "Top-down view, from directly above, oriented with the head toward the top"),
            ("bottom", "oriented with the head toward the bottom", "Top-down view, from directly above, oriented with the head toward the bottom"),
            ("left", "oriented with the head toward the left", "Top-down view, from directly above, oriented with the head toward the left"),
            ("right", "oriented with the head toward the right", "Top-down view, from directly above, oriented with the head toward the right"),
            ("top_left", "oriented with the head toward the top-left", "Top-down view, from directly above, oriented with the head toward the top-left"),
            ("top_right", "oriented with the head toward the top-right", "Top-down view, from directly above, oriented with the head toward the top-right"),
            ("bottom_left", "oriented with the head toward the bottom-left", "Top-down view, from directly above, oriented with the head toward the bottom-left"),
            ("bottom_right", "oriented with the head toward the bottom-right", "Top-down view, from directly above, oriented with the head toward the bottom-right"),
        ]
        options = [
            {
                "id": f"zenith_{d_id}",
                "label": label,
                "updates": {
                    "camera_azimuth": val,
                    "camera_elevation": "",
                },
            }
            for d_id, label, val in directions
        ]
    else:
        options = [
            {
                "id": "keep_azimuth",
                "label": state.get("camera_azimuth", "Front view"),
                "updates": {},
            }
        ]

    return {
        "id": "camera_azimuth_detail",
        "title": "Phase 1.3b — Exact Camera Azimuth",
        "prompt": "Select the exact camera azimuth string:",
        "options": options,
    }


def _build_camera_longitudinal_side_node(state: Dict[str, Any]) -> Dict[str, Any]:
    raw_az = state.get("camera_azimuth", "")
    base_az = (
        _strip_longitudinal_side_qualifier(raw_az)
        if _is_longitudinal_or_broadside_azimuth(raw_az)
        else "Off-axis bottom-end view"
    )
    ant_az = _apply_longitudinal_side_qualifier(base_az, "on the anterior side")
    post_az = _apply_longitudinal_side_qualifier(base_az, "on the posterior side")

    return {
        "id": "camera_longitudinal_side",
        "title": "Phase 1.3c — Longitudinal Anterior / Posterior Side",
        "prompt": "Specify anterior / posterior side for side-lying or side-pelvis shots, or keep unqualified for symmetrical supine / prone shots:",
        "options": [
            {
                "id": "__silent_default__",
                "label": f"Unqualified / Symmetrical — {base_az} (supine, prone, or level pelvis)",
                "updates": {
                    "camera_azimuth": base_az,
                    "side_lying_facing": "",
                },
            },
            {
                "id": "anterior_side",
                "label": f"Anterior side — {ant_az} (camera faces front of pelvis / stomach)",
                "updates": {
                    "camera_azimuth": ant_az,
                    "side_lying_facing": "on the anterior side",
                },
            },
            {
                "id": "posterior_side",
                "label": f"Posterior side — {post_az} (camera faces back of pelvis / glutes)",
                "updates": {
                    "camera_azimuth": post_az,
                    "side_lying_facing": "on the posterior side",
                },
            },
        ],
    }


def _build_camera_elevation_group_node(state: Dict[str, Any]) -> Dict[str, Any]:
    posture_group = state.get("posture_group", "upright")

    if posture_group == "reclining":
        options = [
            {
                "id": "level_reclining",
                "label": "Level (0°–10° pitch: ', from a level angle')",
                "updates": {
                    "elevation_group": "level_reclining",
                    "camera_elevation": "from a level angle",
                },
            },
            {
                "id": "elevated_group",
                "label": "Elevated / Looking Down (~15°–80° above subject)",
                "updates": {"elevation_group": "elevated"},
            },
            {
                "id": "low_group",
                "label": "Low / Looking Up (~15°–80° below subject)",
                "updates": {"elevation_group": "low"},
            },
        ]
    else:
        options = [
            {
                "id": "level_upright",
                "label": "Level (0°–10° pitch: approximately at [eye/chest/waist/hip/knee/ground] level OR from a level angle)",
                "updates": {"elevation_group": "level_upright"},
            },
            {
                "id": "low_group",
                "label": "Low / Looking Up / Sub-Plane Undershot (~15°–80° below subject)",
                "updates": {"elevation_group": "low"},
            },
            {
                "id": "elevated_group",
                "label": "Elevated / Looking Down (~15°–80° above subject)",
                "updates": {"elevation_group": "elevated"},
            },
        ]

    return {
        "id": "camera_elevation_group",
        "title": "Phase 1.4a — Camera Elevation Direction",
        "prompt": "Select the camera vertical pitch direction:",
        "options": options,
    }


def _build_camera_elevation_tier_node(state: Dict[str, Any]) -> Dict[str, Any]:
    group = state.get("elevation_group", "level_upright")

    if group == "level_upright":
        options = [
            {
                "id": "eye_level",
                "label": "approximately at eye level",
                "updates": {"camera_elevation": "approximately at eye level"},
            },
            {
                "id": "chest_level",
                "label": "approximately at chest level",
                "updates": {"camera_elevation": "approximately at chest level"},
            },
            {
                "id": "torso_level",
                "label": "approximately at torso level",
                "updates": {"camera_elevation": "approximately at torso level"},
            },
            {
                "id": "waist_level",
                "label": "approximately at waist level",
                "updates": {"camera_elevation": "approximately at waist level"},
            },
            {
                "id": "hip_level",
                "label": "approximately at hip level",
                "updates": {"camera_elevation": "approximately at hip level"},
            },
            {
                "id": "knee_level",
                "label": "approximately at knee level",
                "updates": {"camera_elevation": "approximately at knee level"},
            },
            {
                "id": "ground_level",
                "label": "approximately at ground level (Lens directly on floor plane)",
                "updates": {"camera_elevation": "approximately at ground level"},
            },
            {
                "id": "level_angle_horizontal_kneel",
                "label": "from a level angle (For semi-reclined / longitudinal / horizontal torso-down poses)",
                "updates": {"camera_elevation": "from a level angle"},
            },
        ]
    elif group == "low":
        options = [
            {
                "id": "slightly_low",
                "label": "from a slightly low angle (~15°–25°)",
                "updates": {"camera_elevation": "from a slightly low angle"},
            },
            {
                "id": "low",
                "label": "from a low angle (~35°–55°)",
                "updates": {"camera_elevation": "from a low angle"},
            },
            {
                "id": "steeply_low",
                "label": "from a steeply low angle (~60°–80°)",
                "updates": {"camera_elevation": "from a steeply low angle"},
            },
            {
                "id": "undershot",
                "label": "from an undershot angle (Sub-plane undershot looking up under overarching glute/pelvic plane)",
                "updates": {"camera_elevation": "from an undershot angle"},
            },
        ]
    else:
        options = [
            {
                "id": "slightly_elevated",
                "label": "from a slightly elevated angle (~15°–25°)",
                "updates": {"camera_elevation": "from a slightly elevated angle"},
            },
            {
                "id": "elevated",
                "label": "from an elevated angle (~35°–55°)",
                "updates": {"camera_elevation": "from an elevated angle"},
            },
            {
                "id": "steeply_elevated",
                "label": "from a steeply elevated angle (~60°–80°)",
                "updates": {"camera_elevation": "from a steeply elevated angle"},
            },
        ]

    return {
        "id": "camera_elevation_tier",
        "title": "Phase 1.4b — Exact Camera Elevation Tier",
        "prompt": "Select the exact camera elevation clause:",
        "options": options,
    }


def _build_camera_perspective_node(state: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": "camera_perspective",
        "title": "Phase 1.5 — Embodied Viewer Perspective",
        "prompt": "Does the frame include an embodied viewer perspective (over-the-shoulder or POV)?",
        "options": [
            {
                "id": "standard",
                "label": "Standard camera perspective (No embodied suffix)",
                "updates": {"camera_perspective_suffix": ""},
            },
            {
                "id": "ots",
                "label": ", from an over-the-shoulder perspective.",
                "updates": {"camera_perspective_suffix": ", from an over-the-shoulder perspective"},
            },
            {
                "id": "pov",
                "label": ", from a POV perspective.",
                "updates": {"camera_perspective_suffix": ", from a POV perspective"},
            },
        ],
    }


# ============================================================================
# 5. PHASE 3: SHARED ORTHOGONAL NODES (FOOTWEAR, ARMS, TORSO, PELVIS)
# ============================================================================

def is_footwear_eligible(state: Dict[str, Any]) -> bool:
    """
    Check whether the shared footwear node should be visited.
    Omitted if feet_visible is False OR if the pose archetype is on the quarantine list
    OR if only an airborne foot is visible.
    """
    vis = compute_visibility_flags(state)
    if not vis["feet_visible"]:
        return False
    archetype = state.get("pose_archetype", "")
    if archetype in FOOTWEAR_QUARANTINED_ARCHETYPES:
        return False
    if archetype == "sitting_leg_lift" and state.get("sitting_lift_count") == "both":
        return False
    if state.get("grounded_foot_cropped_out", False):
        return False
    if state.get("root_posture", "standing") == "standing":
        lifted = _standing_visible_lifted_foot(state)
        if lifted not in ("none", "unspecified"):
            pair = get_leg_pair_labels(state)
            hidden = _secondary_hidden_leg_parts(state, "foot")
            if any(anchor != lifted and anchor in hidden for anchor in pair):
                return False
    return True


def _build_footwear_node(state: Dict[str, Any]) -> Dict[str, Any]:
    node = {
        "id": "footwear",
        "title": "Phase 3.1 — Structural Footwear & Tiptoe State",
        "prompt": "Is the model wearing planted/anchored high heels and/or balancing propped on the toes?",
        "options": [
            {
                "id": "none",
                "label": "Barefoot or flat footwear with flat/standard foot contact (No footwear/tiptoe modifier)",
                "updates": {
                    "in_high_heels": False,
                    "propped_on_toes": False,
                },
            },
            {
                "id": "high_heels_planted",
                "label": "Wearing high heels, planted normally ('in high heels' in POSE DESCRIPTION; no ', propped on the toes')",
                "updates": {
                    "in_high_heels": True,
                    "propped_on_toes": False,
                },
            },
            {
                "id": "high_heels_tiptoe",
                "label": "Wearing high heels AND shoe heel lifted onto toe tip ('in high heels' + ', propped on the toes')",
                "updates": {
                    "in_high_heels": True,
                    "propped_on_toes": True,
                },
            },
            {
                "id": "barefoot_propped_on_toes",
                "label": "Barefoot / flat footwear propped on the toes (', propped on the toes' in LEG CONFIGURATION only)",
                "updates": {
                    "in_high_heels": False,
                    "propped_on_toes": True,
                },
            },
        ],
    }
    if ((state.get("root_posture", "standing") == "standing" and "standing_distal_inward" in state)
            or (state.get("root_posture") == "sitting" and _is_sitting_crossed_active(state))):
        node["title"] = "Phase 3.1 — Structural Footwear"
        node["prompt"] = "Is the model wearing high heels?"
        node["options"] = [opt for opt in node["options"] if opt["id"] in ("none", "high_heels_planted")]
        node["options"][0]["label"] = "Barefoot or flat footwear"
        node["options"][1]["label"] = "Wearing high heels"
    return node


def _arm_figure_options(field: str) -> List[Dict[str, Any]]:
    entries = (
        ("hands_braced_figure", ", with the hands braced on the figure"),
        ("one_hand_braced_figure", ", with one hand braced on the figure"),
        ("elbows_braced_figure", ", with the elbows braced on the figure"),
        ("one_elbow_braced_figure", ", with one elbow braced on the figure"),
        ("arms_braced_figure", ", with the arms braced on the figure"),
        ("one_arm_braced_figure", ", with one arm braced on the figure"),
        ("hands_resting_figure", ", with the hands resting on the figure"),
        ("one_hand_resting_figure", ", with one hand resting on the figure"),
        ("elbows_resting_figure", ", with the elbows resting on the figure"),
        ("one_elbow_resting_figure", ", with one elbow resting on the figure"),
        ("arms_resting_figure", ", with the arms resting on the figure"),
        ("one_arm_resting_figure", ", with one arm resting on the figure"),
        ("chest_resting_figure", ", with the chest resting on the figure"),
    )
    return [
        {"id": oid, "label": clause, "updates": {field: clause, "unseen_support": False}}
        for oid, clause in entries
    ]


def _build_arm_configuration_node(state: Dict[str, Any]) -> Dict[str, Any]:
    vis = compute_visibility_flags(state)
    legs_vis = vis["legs_visible"]

    if legs_vis == "none":
        # Legless / Leg-Occluded Crops: Explicit arm/hand placement is mandatory
        return {
            "id": "arm_configuration",
            "title": "Phase 3.2 — Explicit Arm/Hand Placement (LEG CONFIGURATION Omitted)",
            "prompt": "Because LEG CONFIGURATION is omitted, select the primary visual arm/hand anchor for POSE DESCRIPTION:",
            "options": [
                {
                    "id": "hands_on_hips",
                    "label": ", with the hands resting on the hips",
                    "updates": {"arm_pose_clause": ", with the hands resting on the hips"},
                },
                {
                    "id": "one_hand_on_hip",
                    "label": ", with one hand resting on the hip",
                    "updates": {"arm_pose_clause": ", with one hand resting on the hip"},
                },
                {
                    "id": "hands_on_glutes",
                    "label": ", with the hands resting on the glutes",
                    "updates": {"arm_pose_clause": ", with the hands resting on the glutes"},
                },
                {
                    "id": "hands_spreading_glutes",
                    "label": ", with the hands spreading the glutes",
                    "updates": {"arm_pose_clause": ", with the hands spreading the glutes"},
                },
                {
                    "id": "hands_squeezing_breasts",
                    "label": ", with the hands squeezing the breasts",
                    "updates": {"arm_pose_clause": ", with the hands squeezing the breasts"},
                },
                {
                    "id": "arms_pushing_breasts",
                    "label": ", with the arms pushing the breasts together",
                    "updates": {"arm_pose_clause": ", with the arms pushing the breasts together"},
                },
                {
                    "id": "arms_raised_overhead",
                    "label": ", with the arms raised overhead",
                    "updates": {"arm_pose_clause": ", with the arms raised overhead"},
                },
                {
                    "id": "hand_to_head_hand_on_chest",
                    "label": ", with one hand raised to the head and the other hand resting on the chest",
                    "updates": {"arm_pose_clause": ", with one hand raised to the head and the other hand resting on the chest"},
                },
                {
                    "id": "hands_behind_head",
                    "label": ", with the hands behind the head",
                    "updates": {"arm_pose_clause": ", with the hands behind the head"},
                },
                {
                    "id": "one_hand_holding_phone",
                    "label": ", with one hand holding a phone",
                    "updates": {"arm_pose_clause": ", with one hand holding a phone"},
                },
                {
                    "id": "both_hands_holding_phone",
                    "label": ", with both hands holding a phone",
                    "updates": {"arm_pose_clause": ", with both hands holding a phone"},
                },
                {
                    "id": "arms_crossed_under_breasts",
                    "label": ", with the arms crossed under the breasts",
                    "updates": {"arm_pose_clause": ", with the arms crossed under the breasts"},
                },
                {
                    "id": "propped_on_elbows",
                    "label": ", propped up on the elbows",
                    "updates": {"arm_pose_clause": ", propped up on the elbows"},
                },
                {
                    "id": "propped_on_one_elbow",
                    "label": ", propped up on one elbow",
                    "updates": {"arm_pose_clause": ", propped up on one elbow"},
                },
                {
                    "id": "propped_on_one_hand",
                    "label": ", propped up on one hand",
                    "updates": {"arm_pose_clause": ", propped up on one hand"},
                },
                {
                    "id": "head_propped_on_hand",
                    "label": ", with the head propped on the hand",
                    "updates": {"arm_pose_clause": ", with the head propped on the hand"},
                },
                {
                    "id": "one_hand_braced_ground",
                    "label": ", with one hand braced on the ground",
                    "updates": {"arm_pose_clause": ", with one hand braced on the ground"},
                },
                {
                    "id": "one_hand_braced_raised_surface",
                    "label": ", with one hand braced on a raised surface",
                    "updates": {"arm_pose_clause": ", with one hand braced on a raised surface", "unseen_support": False},
                },
                {
                    "id": "elbows_braced_raised_surface",
                    "label": ", with the elbows braced on a raised surface",
                    "updates": {"arm_pose_clause": ", with the elbows braced on a raised surface"},
                },
                {
                    "id": "forearms_braced_raised_surface",
                    "label": ", with the forearms braced on a raised surface",
                    "updates": {"arm_pose_clause": ", with the forearms braced on a raised surface"},
                },
                {
                    "id": "arms_braced_raised_surface",
                    "label": ", with the arms braced on a raised surface",
                    "updates": {"arm_pose_clause": ", with the arms braced on a raised surface"},
                },
                *_arm_figure_options("arm_pose_clause"),
                {
                    "id": "one_hand_braced_behind_body",
                    "label": ", with one hand braced behind the body",
                    "updates": {"arm_pose_clause": ", with one hand braced behind the body", "unseen_support": False},
                },
                {
                    "id": "hands_braced_behind_body",
                    "label": ", with the hands braced behind the body",
                    "updates": {"arm_pose_clause": ", with the hands braced behind the body", "unseen_support": False},
                },
                {
                    "id": "arms_braced_behind_body",
                    "label": ", with the arms braced behind the body (hands/elbows occluded)",
                    "updates": {"arm_pose_clause": ", with the arms braced behind the body", "unseen_support": False},
                },
                {
                    "id": "one_arm_braced_behind_body",
                    "label": ", with one arm braced behind the body (hand/elbow occluded)",
                    "updates": {"arm_pose_clause": ", with one arm braced behind the body", "unseen_support": False},
                },
                {
                    "id": "one_arm_extended_camera",
                    "label": ", with one arm extended toward the camera",
                    "updates": {"arm_pose_clause": ", with one arm extended toward the camera"},
                },
                {
                    "id": "arms_at_sides_none",
                    "label": "No additional arm clause (Already locked by macro glute-crest or preset modifier)",
                    "updates": {"arm_pose_clause": ""},
                },
            ],
        }

    # Legs are at least partially visible: Structural Arms Only (Rule A: Weight-Bearing/Bracing)
    return {
        "id": "arm_configuration",
        "title": "Phase 3.2a — Structural Arm Bracing & Support (Rule A)",
        "prompt": "Select any structural weight-bearing or surface-bracing arm interaction (omit passive hands on thighs/hips/body):",
        "options": [
            {
                "id": "none",
                "label": "No structural weight-bearing/bracing arms (or already set by posture archetype)",
                "updates": {
                    "structural_arm_rule_a": "",
                    "unseen_support": False,
                },
            },
            {
                "id": "unseen_support",
                "label": "Upright, reclining, or leaning against an unseen backrest/support with zero weight-bearing arm bracing (Adds 'with support' to compatible TORSO ORIENTATION choices)",
                "updates": {
                    "structural_arm_rule_a": "",
                    "unseen_support": True,
                },
            },
            {
                "id": "propped_elbows",
                "label": ", propped up on the elbows",
                "updates": {"structural_arm_rule_a": ", propped up on the elbows", "unseen_support": False},
            },
            {
                "id": "propped_one_elbow",
                "label": ", propped up on one elbow",
                "updates": {"structural_arm_rule_a": ", propped up on one elbow", "unseen_support": False},
            },
            {
                "id": "propped_one_hand",
                "label": ", propped up on one hand",
                "updates": {"structural_arm_rule_a": ", propped up on one hand", "unseen_support": False},
            },
            {
                "id": "leaning_forward_elbows",
                "label": ", leaning forward on the elbows",
                "updates": {"structural_arm_rule_a": ", leaning forward on the elbows", "unseen_support": False},
            },
            {
                "id": "head_propped_hand",
                "label": ", with the head propped on the hand",
                "updates": {"structural_arm_rule_a": ", with the head propped on the hand", "unseen_support": False},
            },
            {
                "id": "head_resting_hands",
                "label": ", with the head resting on the hands",
                "updates": {"structural_arm_rule_a": ", with the head resting on the hands", "unseen_support": False},
            },
            {
                "id": "head_resting_forearms",
                "label": ", with the head resting on the forearms",
                "updates": {"structural_arm_rule_a": ", with the head resting on the forearms", "unseen_support": False},
            },
            {
                "id": "head_resting_ground",
                "label": ", with the head resting on the ground",
                "updates": {"structural_arm_rule_a": ", with the head resting on the ground", "unseen_support": False},
            },
            {
                "id": "chest_resting_ground",
                "label": ", with the chest resting on the ground",
                "updates": {"structural_arm_rule_a": ", with the chest resting on the ground", "unseen_support": False},
            },
            {
                "id": "hands_braced_ground",
                "label": ", with the hands braced on the ground",
                "updates": {"structural_arm_rule_a": ", with the hands braced on the ground", "unseen_support": False},
            },
            {
                "id": "one_hand_braced_ground",
                "label": ", with one hand braced on the ground",
                "updates": {"structural_arm_rule_a": ", with one hand braced on the ground", "unseen_support": False},
            },
            {
                "id": "hands_braced_surface",
                "label": ", with the hands braced on the surface",
                "updates": {"structural_arm_rule_a": ", with the hands braced on the surface", "unseen_support": False},
            },
            {
                "id": "one_hand_braced_surface",
                "label": ", with one hand braced on the surface",
                "updates": {"structural_arm_rule_a": ", with one hand braced on the surface", "unseen_support": False},
            },
            {
                "id": "elbows_braced_surface",
                "label": ", with the elbows braced on the surface",
                "updates": {"structural_arm_rule_a": ", with the elbows braced on the surface", "unseen_support": False},
            },
            {
                "id": "hands_braced_raised_surface",
                "label": ", with the hands braced on a raised surface",
                "updates": {"structural_arm_rule_a": ", with the hands braced on a raised surface", "unseen_support": False},
            },
            {
                "id": "one_hand_braced_raised_surface",
                "label": ", with one hand braced on a raised surface",
                "updates": {"structural_arm_rule_a": ", with one hand braced on a raised surface", "unseen_support": False},
            },
            {
                "id": "elbows_braced_raised_surface",
                "label": ", with the elbows braced on a raised surface",
                "updates": {"structural_arm_rule_a": ", with the elbows braced on a raised surface", "unseen_support": False},
            },
            {
                "id": "arms_braced_raised_surface",
                "label": ", with the arms braced on a raised surface",
                "updates": {"structural_arm_rule_a": ", with the arms braced on a raised surface", "unseen_support": False},
            },
            {
                "id": "hands_braced_knees",
                "label": ", with the hands braced on the knees",
                "updates": {"structural_arm_rule_a": ", with the hands braced on the knees", "unseen_support": False},
            },
            {
                "id": "hands_braced_thighs",
                "label": ", with the hands braced on the thighs",
                "updates": {"structural_arm_rule_a": ", with the hands braced on the thighs", "unseen_support": False},
            },
            {
                "id": "one_hand_braced_knee",
                "label": ", with one hand braced on the knee",
                "updates": {"structural_arm_rule_a": ", with one hand braced on the knee", "unseen_support": False},
            },
            {
                "id": "one_hand_braced_thigh",
                "label": ", with one hand braced on the thigh",
                "updates": {"structural_arm_rule_a": ", with one hand braced on the thigh", "unseen_support": False},
            },
            *_arm_figure_options("structural_arm_rule_a"),
            {
                "id": "one_hand_braced_behind_body",
                "label": ", with one hand braced behind the body",
                "updates": {"structural_arm_rule_a": ", with one hand braced behind the body", "unseen_support": False},
            },
            {
                "id": "hands_braced_behind_body",
                "label": ", with the hands braced behind the body",
                "updates": {"structural_arm_rule_a": ", with the hands braced behind the body", "unseen_support": False},
            },
            {
                "id": "arms_braced_behind_body",
                "label": ", with the arms braced behind the body (Load-bearing hands/elbows occluded behind legs/pelvis)",
                "updates": {"structural_arm_rule_a": ", with the arms braced behind the body", "unseen_support": False},
            },
            {
                "id": "one_arm_braced_behind_body",
                "label": ", with one arm braced behind the body (Load-bearing hand/elbow occluded behind legs/pelvis)",
                "updates": {"structural_arm_rule_a": ", with one arm braced behind the body", "unseen_support": False},
            },
            {
                "id": "one_arm_braced_vertical",
                "label": ", with one arm braced against a vertical surface",
                "updates": {"structural_arm_rule_a": ", with one arm braced against a vertical surface", "unseen_support": False},
            },
            {
                "id": "arms_braced_vertical",
                "label": ", with the arms braced against a vertical surface",
                "updates": {"structural_arm_rule_a": ", with the arms braced against a vertical surface", "unseen_support": False},
            },
            {
                "id": "hands_braced_vertical",
                "label": ", with the hands braced against a vertical surface",
                "updates": {"structural_arm_rule_a": ", with the hands braced against a vertical surface", "unseen_support": False},
            },
            {
                "id": "one_hand_braced_vertical",
                "label": ", with one hand braced against a vertical surface",
                "updates": {"structural_arm_rule_a": ", with one hand braced against a vertical surface", "unseen_support": False},
            },
            {
                "id": "back_resting_vertical",
                "label": ", with the back resting against a vertical surface (Upright torso)",
                "updates": {"structural_arm_rule_a": ", with the back resting against a vertical surface", "unseen_support": False},
            },
            {
                "id": "leaning_back_vertical",
                "label": ", leaning back against a vertical surface (Backward-leaning torso)",
                "updates": {"structural_arm_rule_a": ", leaning back against a vertical surface", "unseen_support": False},
            },
            {
                "id": "leaning_vertical",
                "label": ", leaning against a vertical surface (Lateral shoulder/hip contact)",
                "updates": {"structural_arm_rule_a": ", leaning against a vertical surface", "unseen_support": False},
            },
        ],
    }


def _build_arm_limb_holding_and_reach_node(state: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": "arm_limb_holding",
        "title": "Phase 3.2b — Active Limb-Holding (Rule B), Phone Holding & Camera Reach (Rule C)",
        "prompt": "Select an active limb or phone hold, or an arm extended toward the camera:",
        "options": [
            {
                "id": "none",
                "label": "None",
                "updates": {"structural_arm_rule_bc": ""},
            },
            {
                "id": "one_hand_holding_phone",
                "label": ", with one hand holding a phone",
                "updates": {"structural_arm_rule_bc": ", with one hand holding a phone"},
            },
            {
                "id": "both_hands_holding_phone",
                "label": ", with both hands holding a phone",
                "updates": {"structural_arm_rule_bc": ", with both hands holding a phone"},
            },
            {
                "id": "one_hand_holding_thigh",
                "label": ", with one hand holding the thigh",
                "updates": {"structural_arm_rule_bc": ", with one hand holding the thigh"},
            },
            {
                "id": "hands_holding_thighs",
                "label": ", with the hands holding the thighs",
                "updates": {"structural_arm_rule_bc": ", with the hands holding the thighs"},
            },
            {
                "id": "one_hand_holding_knee",
                "label": ", with one hand holding the knee",
                "updates": {"structural_arm_rule_bc": ", with one hand holding the knee"},
            },
            {
                "id": "hands_holding_knees",
                "label": ", with the hands holding the knees",
                "updates": {"structural_arm_rule_bc": ", with the hands holding the knees"},
            },
            {
                "id": "one_hand_holding_shin",
                "label": ", with one hand holding the shin",
                "updates": {"structural_arm_rule_bc": ", with one hand holding the shin"},
            },
            {
                "id": "hands_holding_shins",
                "label": ", with the hands holding the shins",
                "updates": {"structural_arm_rule_bc": ", with the hands holding the shins"},
            },
            {
                "id": "one_hand_holding_ankle",
                "label": ", with one hand holding the ankle",
                "updates": {"structural_arm_rule_bc": ", with one hand holding the ankle"},
            },
            {
                "id": "hands_holding_ankles",
                "label": ", with the hands holding the ankles",
                "updates": {"structural_arm_rule_bc": ", with the hands holding the ankles"},
            },
            {
                "id": "one_hand_holding_foot",
                "label": ", with one hand holding the foot",
                "updates": {"structural_arm_rule_bc": ", with one hand holding the foot"},
            },
            {
                "id": "hands_holding_feet",
                "label": ", with the hands holding the feet",
                "updates": {"structural_arm_rule_bc": ", with the hands holding the feet"},
            },
            {
                "id": "one_hand_holding_shin_and_ankle",
                "label": ", with one hand holding the shin and ankle",
                "updates": {"structural_arm_rule_bc": ", with one hand holding the shin and ankle"},
            },
            {
                "id": "one_arm_wrapped_thigh",
                "label": ", with one arm wrapped around the thigh",
                "updates": {"structural_arm_rule_bc": ", with one arm wrapped around the thigh"},
            },
            {
                "id": "arms_wrapped_thighs",
                "label": ", with the arms wrapped around the thighs",
                "updates": {"structural_arm_rule_bc": ", with the arms wrapped around the thighs"},
            },
            {
                "id": "arms_wrapped_knees",
                "label": ", with the arms wrapped around the knees",
                "updates": {"structural_arm_rule_bc": ", with the arms wrapped around the knees"},
            },
            {
                "id": "arms_wrapped_shins",
                "label": ", with the arms wrapped around the shins",
                "updates": {"structural_arm_rule_bc": ", with the arms wrapped around the shins"},
            },
            {
                "id": "arms_wrapped_legs",
                "label": ", with the arms wrapped around the legs",
                "updates": {"structural_arm_rule_bc": ", with the arms wrapped around the legs"},
            },
            {
                "id": "one_arm_extended_camera",
                "label": ", with one arm extended toward the camera (Rule C: Foreshortened POV/selfie reach)",
                "updates": {"structural_arm_rule_bc": ", with one arm extended toward the camera"},
            },
            {
                "id": "arms_extended_camera",
                "label": ", with the arms extended toward the camera (Rule C: Foreshortened POV/selfie reach)",
                "updates": {"structural_arm_rule_bc": ", with the arms extended toward the camera"},
            },
        ],
    }


def _build_full_alignment_node(state: dict) -> dict:
    return {"id": "full_alignment", "title": "Full Alignment?",
            "prompt": "Is everything from the pelvis through the torso upright and aligned, with no twist or back arch?",
            "options": [
                {"id": "full_alignment_yes", "label": "Yes — Full alignment",
                 "updates": {"full_alignment": True, "torso_base_pitch": "Upright",
                             "torso_lateral_mode": "none", "torso_arched": False,
                             "torso_slouched": False, "torso_slouch_arch_active": False,
                             "torso_decoupled_chest": "none", "torso_axial_twist": False,
                             "pelvis_sagittal": "Upright", "pelvis_lateral_tilt": False,
                             "_silenced_torso_pitch": True, "_silenced_torso_lat": True,
                             "_silenced_torso_slouch_arch": True, "_silenced_torso_twist": True,
                             "_silenced_pelvis": True}},
                {"id": "full_alignment_no", "label": "No / not sure — Describe alignment separately",
                 "updates": {"full_alignment": False}},
            ]}


def _build_torso_pitch_node(state: Dict[str, Any]) -> Dict[str, Any]:
    unseen_support = state.get("unseen_support", False)
    support_suffix = " with support" if unseen_support else ""

    node = {
        "id": "torso_pitch",
        "title": "Torso — Base Orientation",
        "prompt": "Choose the torso’s base orientation relative to gravity:",
        "options": [
            {
                "id": "upright",
                "label": f"Upright{support_suffix} (~80°–90° vertical)",
                "updates": {"torso_base_pitch": f"Upright{support_suffix}"},
            },
            {
                "id": "upright_support",
                "label": "Upright with support (~80°–90° vertical; back against a wall, object, or braced arm/hand)",
                "updates": {"torso_base_pitch": "Upright with support"},
            },
            {
                "id": "upright_leaning_forward",
                "label": "Upright and leaning forward",
                "updates": {"torso_base_pitch": "Upright", "torso_lean_base": "Upright", "torso_lean_direction": "forward", "torso_lean_pending": True},
            },
            {
                "id": "upright_leaning_forward_support",
                "label": "Upright and leaning forward with support",
                "updates": {"torso_base_pitch": "Upright with support", "torso_lean_base": "Upright with support", "torso_lean_direction": "forward", "torso_lean_pending": True},
            },
            {
                "id": "pitched_forward",
                "label": "Pitched forward (~30°–55° diagonal forward hinge)",
                "updates": {"torso_base_pitch": "Pitched forward"},
            },
            {
                "id": "pitched_forward_support",
                "label": "Pitched forward with support (~30°–55° diagonal forward hinge with support)",
                "updates": {"torso_base_pitch": "Pitched forward with support"},
            },
            {
                "id": "sharply_pitched_forward",
                "label": "Sharply pitched forward (~15°–30° deep near-horizontal forward hinge)",
                "updates": {"torso_base_pitch": "Sharply pitched forward"},
            },
            {
                "id": "sharply_pitched_forward_support",
                "label": "Sharply pitched forward with support (~15°–30° deep forward hinge with support)",
                "updates": {"torso_base_pitch": "Sharply pitched forward with support"},
            },
            {
                "id": "upright_leaning_backward",
                "label": f"Upright and leaning backward{support_suffix}",
                "updates": {"torso_base_pitch": f"Upright{support_suffix}", "torso_lean_base": f"Upright{support_suffix}", "torso_lean_direction": "backward", "torso_lean_pending": True},
            },
            {
                "id": "upright_leaning_backward_support",
                "label": "Upright and leaning backward with support",
                "updates": {"torso_base_pitch": "Upright with support", "torso_lean_base": "Upright with support", "torso_lean_direction": "backward", "torso_lean_pending": True},
            },
            {
                "id": "pitched_backward",
                "label": f"Pitched backward{support_suffix} (~30°–55° diagonal backward hinge)",
                "updates": {"torso_base_pitch": f"Pitched backward{support_suffix}"},
            },
            {
                "id": "pitched_backward_support",
                "label": "Pitched backward with support (~30°–55° diagonal backward hinge with support)",
                "updates": {"torso_base_pitch": "Pitched backward with support"},
            },
            {
                "id": "sharply_pitched_backward",
                "label": f"Sharply pitched backward{support_suffix} (~15°–30° deep near-horizontal backward hinge)",
                "updates": {"torso_base_pitch": f"Sharply pitched backward{support_suffix}"},
            },
            {
                "id": "sharply_pitched_backward_support",
                "label": "Sharply pitched backward with support (~15°–30° deep backward hinge with support)",
                "updates": {"torso_base_pitch": "Sharply pitched backward with support"},
            },
            {
                "id": "horizontal_downward",
                "label": "Horizontal, facing downward (0°–15° prone / horizontal all-fours / 90° standing bend)",
                "updates": {"torso_base_pitch": "Horizontal, facing downward"},
            },
            {
                "id": "horizontal_upward",
                "label": "Horizontal, facing upward (0°–15° supine)",
                "updates": {"torso_base_pitch": "Horizontal, facing upward"},
            },
            {
                "id": "horizontal_on_side",
                "label": "Horizontal, on its side (0°–15° side-lying flank)",
                "updates": {"torso_base_pitch": "Horizontal, on its side"},
            },
            {
                "id": "pitched_downward",
                "label": "Pitched downward (< 0° inverted: shoulders below hip level)",
                "updates": {"torso_base_pitch": "Pitched downward"},
            },
            # Side-lean combinations apply only to vertical/diagonal base orientations.
            {"id": "upright_side_lean", "label": "Upright and leaning to the side", "updates": {"torso_base_pitch": "Upright", "torso_lean_base": "Upright", "torso_lean_direction": "side", "torso_lean_pending": True}},
            {"id": "forward_side_lean", "label": "Forward and leaning to the side", "updates": {"torso_base_pitch": "Pitched forward", "torso_lean_base": "Pitched forward", "torso_lean_direction": "side", "torso_lean_pending": True}},
            {"id": "backward_side_lean", "label": "Backward and leaning to the side", "updates": {"torso_base_pitch": "Pitched backward", "torso_lean_base": "Pitched backward", "torso_lean_direction": "side", "torso_lean_pending": True}},
            {"id": "side_lean_moderate", "label": "Side lean — moderate (moderate lateral lean; torso remains mostly upright)", "updates": {"torso_base_pitch": "Leaning to the side (moderate)"}},
            {"id": "side_lean_sharp", "label": "Side lean — sharp (deep lateral hinge)", "updates": {"torso_base_pitch": "Leaning sharply to the side"}},
            # Legacy inline side-lean options on torso_pitch preserved for saved workspaces
            {
                "id": "upright_leaning_side",
                "label": f"Upright, leaning to the side{support_suffix} (~55°–75° mild lateral tilt)",
                "legacy_torso_pitch": True,
                "updates": {"torso_base_pitch": f"Upright, leaning to the side{support_suffix}"},
            },
            {
                "id": "upright_leaning_side_support",
                "label": "Upright, leaning to the side with support (Choose visible hand support next, or leave support unspecified)",
                "legacy_torso_pitch": True,
                "updates": {"torso_base_pitch": "Upright, leaning to the side with support"},
            },
            {
                "id": "pitched_side",
                "label": f"Pitched to the side{support_suffix} (~20°–50° steep lateral hinge)",
                "legacy_torso_pitch": True,
                "updates": {"torso_base_pitch": f"Pitched to the side{support_suffix}"},
            },
            {
                "id": "pitched_side_support",
                "label": "Pitched to the side with support (Choose visible hand support next, or leave support unspecified)",
                "legacy_torso_pitch": True,
                "updates": {"torso_base_pitch": "Pitched to the side with support"},
            },
        ],
    }

    node["modifiers"] = [{"id": "torso_bent_laterally", "label": "Bent laterally", "description": "Independent lateral C-bend; after choosing the base orientation, choose slight, moderate, or sharp bend."}]

    support_ids = {
        "upright_support",
        "upright_leaning_forward_support",
        "pitched_forward_support",
        "sharply_pitched_forward_support",
        "upright_leaning_backward_support",
        "pitched_backward_support",
        "sharply_pitched_backward_support",
    }
    for option in node["options"]:
        option["updates"].setdefault("torso_slouch_arch_active", True)
        option["updates"]["_silenced_torso_pitch"] = False
        option["updates"]["_silenced_torso_lat"] = False
        option["updates"]["torso_lateral_mode"] = "none"
        option["updates"]["torso_lateral_bend_degree"] = ""
        option["updates"]["torso_lean_degree"] = ""
        option["updates"].setdefault("torso_lean_pending", False)
        option["updates"]["torso_pitch_support_flow"] = option["id"] in support_ids
        option["updates"]["torso_side_support_flow"] = option["id"] in ("upright_leaning_side_support", "pitched_side_support")
        option["updates"]["torso_side_support_target"] = ""
        option["updates"]["torso_sideways_pair_flow"] = False
        option["updates"]["torso_sideways_pair_base"] = ""

    # Drop a base-axis family onto Sideways to start an orthogonal combination.
    # These choices are API-addressable but are never shown as ordinary plates.
    pair_updates = {
        "torso_sideways_pair_flow": True,
        "torso_lean_degree": "",
        "torso_lean_pending": False,
        "torso_lateral_mode": "none",
        "torso_lateral_bend_degree": "",
        "torso_lateral_support_flow": False,
        "torso_pitch_support_flow": False,
        "torso_side_support_flow": False,
        "torso_side_support_target": "",
        "torso_slouch_arch_active": True,
        "_silenced_torso_pitch": False,
        "_silenced_torso_lat": False,
    }
    node["category_options"] = [
        {"id": "torso_sideways_pair_upright", "label": "Combine Upright with Sideways",
         "updates": {**pair_updates, "torso_sideways_pair_base": "upright", "torso_base_pitch": "Upright",
                     "torso_lean_base": "Upright", "torso_lean_direction": "side", "torso_lean_pending": True}},
        {"id": "torso_sideways_pair_forward", "label": "Combine Forward with Sideways",
         "updates": {**pair_updates, "torso_sideways_pair_base": "forward", "torso_base_pitch": "Upright",
                     "torso_lean_base": "", "torso_lean_direction": "side"}},
        {"id": "torso_sideways_pair_backward", "label": "Combine Backward with Sideways",
         "updates": {**pair_updates, "torso_sideways_pair_base": "backward", "torso_base_pitch": "Upright",
                     "torso_lean_base": "", "torso_lean_direction": "side"}},
    ]
    node["prompt"] += " Drag Upright, Forward, or Backward onto Sideways to combine the axes."
    node["sideways_pair_drop"] = {
        "source_labels": ["Upright", "Forward", "Backward"],
        "target_label": "Sideways",
        "options": {"Upright": "torso_sideways_pair_upright",
                    "Forward": "torso_sideways_pair_forward",
                    "Backward": "torso_sideways_pair_backward"},
    }
    return node


def _build_torso_pitch_sideways_pair_tier_node(state: dict) -> dict:
    base = state.get("torso_sideways_pair_base")
    directions = {
        "upright": (
            ("upright", "Upright", "Upright"),
            ("upright_support", "Upright with support", "Upright with support"),
            ("lean_forward", "Leaning forward", "Upright and leaning forward"),
            ("lean_forward_support", "Leaning forward with support", "Upright and leaning forward with support"),
            ("lean_backward", "Leaning backward", "Upright and leaning backward"),
            ("lean_backward_support", "Leaning backward with support", "Upright and leaning backward with support"),
            ("upright_side", "Leaning to the side", "Upright"),
        ),
        "forward": (
            ("upright_lean", "Upright and leaning forward", "Upright and leaning forward"),
            ("pitched", "Pitched forward", "Pitched forward"),
            ("sharp", "Sharply pitched forward", "Sharply pitched forward"),
        ),
        "backward": (
            ("upright_lean", "Upright and leaning backward", "Upright and leaning backward"),
            ("pitched", "Pitched backward", "Pitched backward"),
            ("sharp", "Sharply pitched backward", "Sharply pitched backward"),
        ),
    }
    options = []
    fallback = ("Upright and leaning forward" if base == "forward" else
                "Upright and leaning backward" if base == "backward" else "Upright")
    options = [{
        "id": "__silent_default__",
        "label": "Silent default — keep the paired orientation unspecified",
        "updates": {
            "torso_base_pitch": fallback,
            "torso_lean_base": fallback,
            "torso_lean_direction": "side",
            "torso_lean_pending": False,
            "torso_pitch_support_flow": False,
        },
    }]
    for suffix, label, base_text in directions.get(base, ()):
        sagittal_direction = ("forward" if suffix.startswith("lean_forward") else
                              "backward" if suffix.startswith("lean_backward") else "")
        if sagittal_direction:
            lean_base = "Upright with support" if base_text.endswith(" with support") else "Upright"
            initial_pitch = lean_base
        else:
            lean_base = base_text
            initial_pitch = base_text
        options.append({
            "id": f"sideways_pair_{base}_{suffix}",
            "label": label,
            "updates": {
                "torso_base_pitch": initial_pitch,
                "torso_lean_base": lean_base,
                "torso_lean_direction": "side",
                "torso_lean_pending": False,
                "torso_pair_sagittal_direction": sagittal_direction,
                "torso_pair_sagittal_pending": bool(sagittal_direction),
                "torso_pitch_support_flow": base_text.endswith(" with support"),
            },
        })
    return {
        "id": "torso_pitch_sideways_pair_tier",
        "title": "Torso Pitch Pair Choice",
        "prompt": f"Sort the {base or 'paired'} torso orientation first; sideways sorting comes next:",
        "options": options,
    }


def _build_torso_pitch_pair_sagittal_lean_degree_node(state: dict) -> dict:
    direction = state.get("torso_pair_sagittal_direction", "backward")
    base = state.get("torso_lean_base", "Upright")
    supported = base.endswith(" with support")
    clean_base = base[:-len(" with support")].rstrip() if supported else base
    options = [{
        "id": "__silent_default__",
        "label": "Silent default — leave the forward/backward lean degree unspecified",
        "updates": {
            "torso_base_pitch": f"{clean_base} and leaning {direction}" + (" with support" if supported else ""),
            "torso_lean_base": f"{clean_base} and leaning {direction}" + (" with support" if supported else ""),
            "torso_pair_sagittal_pending": False,
        },
    }]
    for key, label in (("slightly", "Slightly"), ("moderately", "Moderately"), ("sharply", "Sharply")):
        phrase = f"{clean_base} and {key} leaning {direction}"
        if supported:
            phrase += " with support"
        options.append({
            "id": f"pair_lean_{key}",
            "label": label,
            "updates": {
                "torso_base_pitch": phrase,
                "torso_lean_base": phrase,
                "torso_pair_sagittal_pending": False,
            },
        })
    return {
        "id": "torso_pitch_pair_sagittal_lean_degree",
        "title": "Forward / Backward Lean Degree",
        "prompt": f"How far is the torso leaning {direction}? The sideways axis will be sorted next:",
        "options": options,
    }


def _compose_sideways_pair(base_text: str, degree: str) -> str:
    base = (base_text or "Upright").strip()
    supported = base.endswith(" with support")
    if supported:
        base = base[:-len(" with support")].rstrip()
    phrase = {"slight": "leaning slightly to the side",
              "moderate": "leaning moderately to the side",
              "sharp": "leaning sharply to the side"}.get(degree, "leaning to the side")
    if base == "Upright":
        combined = f"Upright, {phrase}"
    elif base.startswith("Upright and leaning"):
        combined = f"{base}, {phrase}"
    else:
        combined = f"{base} and {phrase}"
    return combined + (" with support" if supported else "")


def _build_torso_pitch_sideways_degree_node(state: dict) -> dict:
    base = state.get("torso_lean_base", "Upright")
    options = [{
        "id": "__silent_default__",
        "label": "Silent default — omit the sideways degree",
        "updates": {
            "torso_base_pitch": base,
            "torso_lean_degree": "",
            "torso_lean_pending": False,
            "torso_sideways_pair_flow": False,
            "torso_sideways_pair_base": "",
        },
    }]
    for key, label in (("slight", "Side lean — slight"), ("moderate", "Side lean — moderate"), ("sharp", "Side lean — sharp")):
        options.append({
            "id": f"sideways_pair_degree_{key}",
            "label": label,
            "updates": {
                "torso_base_pitch": _compose_sideways_pair(base, key),
                "torso_lean_degree": key,
                "torso_lean_pending": False,
                "torso_lateral_mode": "none",
                "torso_sideways_pair_flow": False,
                "torso_sideways_pair_base": "",
            },
        })
    return {
        "id": "torso_pitch_sideways_degree",
        "title": "Sideways Tier",
        "prompt": "How much does the torso lean sideways?",
        "options": options,
    }


def _side_support_target_visible(state: Dict[str, Any], target: str) -> bool:
    vis = compute_visibility_flags(state)
    if _is_torso_omitted(state) or _is_leg_config_omitted(state) or state.get("_silenced_torso_pitch"):
        return False
    if target == "thigh" and vis["legs_visible"] == "none":
        return False
    if target == "knee" and not vis["knees_visible"]:
        return False
    # Both hands hidden, or both arms cut off before the hands, cannot show
    # a load-bearing hand. Do not guess the side when only one is hidden.
    hidden_hands = set()
    for region, count, level, _ in _secondary_details(state):
        hidden = ((region == "hands" and level == "entire")
                  or (region == "arms" and level in ("shoulder", "upper_arm", "elbow", "wrist")))
        if hidden and count == "both":
            return False
        if hidden and count in ("left", "right", "near", "far"):
            hidden_hands.add(count)
    if {"left", "right"}.issubset(hidden_hands) or {"near", "far"}.issubset(hidden_hands):
        return False
    return target in ("thigh", "knee")


def _needs_side_support_choice(state: Dict[str, Any]) -> bool:
    return (state.get("torso_side_support_flow") is True
            and state.get("torso_base_pitch") in ("Upright, leaning to the side with support", "Pitched to the side with support")
            and _side_support_target_visible(state, "thigh"))


def _build_torso_side_support_node(state: Dict[str, Any]) -> Dict[str, Any]:
    options = [{"id": "side_support_unspecified", "label": "Support unspecified / unseen",
                "updates": {"torso_side_support_target": ""}}]
    for target in ("thigh", "knee"):
        if _side_support_target_visible(state, target):
            options.append({"id": "side_support_hand_" + target, "label": "One hand braced on the " + target,
                            "updates": {"torso_side_support_target": target}})
    if _torso_arm_part_visible(state, "one", "arm"):
        options.append({"id": "side_support_arm_hooked_backrest",
                        "label": "One arm hooked over the backrest (behind the torso)",
                        "updates": {"torso_side_support_target": "hooked_over_backrest"}})
    return {"id": "torso_side_support", "title": "Side lean — support",
            "prompt": "Choose a visible load-bearing hand contact, or leave the support unspecified.", "options": options}


def _side_support_clause(state: Dict[str, Any]) -> str:
    target = state.get("torso_side_support_target", "")
    if not _needs_side_support_choice(state):
        return ""
    if target == "hooked_over_backrest" and _torso_arm_part_visible(state, "one", "arm"):
        return ", with one arm hooked over the backrest"
    if not _side_support_target_visible(state, target):
        return ""
    return ", with one hand braced on the " + target


_TORSO_SUPPORT_NODES = (
    "torso_support_type",
    "torso_support_object",
    "torso_support_arm_count",
    "torso_support_arm_part",
    "torso_support_arm_target",
)

_TORSO_SUPPORT_OBJECTS = {
    "wall": ("Wall", "a wall"),
    "chair": ("Chair", "a chair"),
    "backrest": ("Backrest", "the backrest"),
    "chair_arm": ("Arm of a chair", "the arm of a chair"),
    "armrest": ("Armrest", "an armrest"),
    "sofa": ("Sofa / couch", "a sofa"),
    "headboard": ("Headboard", "a headboard"),
    "cushion": ("Cushion / pillow", "a cushion"),
    "table": ("Table / desk", "a table"),
    "countertop": ("Countertop / bar", "a countertop"),
    "ledge": ("Ledge / windowsill", "a ledge"),
    "railing": ("Railing / balustrade", "a railing"),
    "doorframe": ("Doorframe", "a doorframe"),
    "pillar": ("Pillar / column", "a pillar"),
    "vertical_surface": ("Vertical surface (unspecified)", "a vertical surface"),
    "raised_surface": ("Raised surface (unspecified)", "a raised surface"),
}

_TORSO_ARM_SUPPORT_TARGETS = (
    ("behind_body", "Behind the body", "behind the body", "behind the body"),
    ("behind_body_ground", "Behind the body on the ground", "behind the body on the ground", "behind the body on the ground"),
    ("in_front_body", "In front of the body", "in front of the body", "in front of the body"),
    ("to_side", "To the side", "to the side", "to the sides"),
    ("ground", "On the ground / floor", "on the ground", "on the ground"),
    ("surface", "On the surface (seated / lying surface)", "on the surface", "on the surface"),
    ("thigh", "On the thigh", "on the thigh", "on the thighs"),
    ("knee", "On the knee", "on the knee", "on the knees"),
    ("wall", "Against a wall", "against a wall", "against a wall"),
    ("armrest", "On an armrest", "on an armrest", "on the armrests"),
    ("chair_arm", "On the arm of a chair", "on the arm of a chair", "on the arms of a chair"),
    ("backrest", "On the backrest", "on the backrest", "on the backrest"),
    ("hooked_over_backrest", "Hooked over the backrest (behind the torso)", "hooked over the backrest", "hooked over the backrest"),
    ("chair", "On a chair", "on a chair", "on a chair"),
    ("sofa", "On a sofa / couch", "on a sofa", "on a sofa"),
    ("bed", "On a bed", "on a bed", "on a bed"),
    ("table", "On a table", "on a table", "on a table"),
    ("desk", "On a desk", "on a desk", "on a desk"),
    ("countertop", "On a countertop", "on a countertop", "on a countertop"),
    ("ledge", "On a ledge", "on a ledge", "on a ledge"),
    ("railing", "On a railing", "on a railing", "on a railing"),
    ("doorframe", "Against a doorframe", "against a doorframe", "against a doorframe"),
    ("vertical_surface", "Against a vertical surface", "against a vertical surface", "against a vertical surface"),
    ("raised_surface", "On a raised surface", "on a raised surface", "on a raised surface"),
)


def _torso_is_side_tilted(state: Dict[str, Any]) -> bool:
    lat_mode = "none" if state.get("_silenced_torso_lat") else state.get("torso_lateral_mode", "none")
    base_pitch = "" if state.get("_silenced_torso_pitch") else state.get("torso_base_pitch", "")
    return (
        lat_mode in (
            "side_lean",
            "side_pitch",
            "side_sharp_pitch",
            "comma_leaning_side",
            "and_to_the_side",
            "and_leaning_side",
            "and_angled_side",
        )
        or "side" in base_pitch.lower()
    )


def _needs_torso_support_flow(state: Dict[str, Any]) -> bool:
    if _is_torso_omitted(state) or _walking_active(state):
        return False
    pitch_sup = (
        bool(state.get("torso_pitch_support_flow"))
        and not state.get("_silenced_torso_pitch")
        and state.get("torso_base_pitch", "").endswith(" with support")
    )
    lat_sup = (
        bool(state.get("torso_lateral_support_flow"))
        and not state.get("_silenced_torso_lat")
        and bool(state.get("torso_lateral_support"))
    )
    return pitch_sup or lat_sup


def _post_torso_support_node(state: Dict[str, Any]) -> str:
    return "torso_slouch_arch" if state.get("torso_slouch_arch_active") else "torso_chest_and_twist"


def _resolve_torso_support_next(current_node_id: Optional[str], state: dict) -> Optional[str]:
    if current_node_id in ("torso_lean_degree", "torso_lateral_bend_degree"):
        if current_node_id == "torso_lean_degree" and state.get("torso_bent_laterally") and not state.get("torso_lateral_bend_degree"):
            return "torso_lateral_bend_degree"
        return "torso_support_type" if _needs_torso_support_flow(state) else "torso_slouch_arch"
    if current_node_id == "torso_lateral_and_arch":
        return "torso_support_type" if _needs_torso_support_flow(state) else _post_torso_support_node(state)
    if current_node_id == "torso_support_type":
        mode = state.get("torso_support_mode", "")
        if mode == "object":
            return "torso_support_object"
        if mode == "arm" and _torso_arm_support_any_visible(state):
            if _torso_is_side_tilted(state) or not _torso_arm_support_both_available(state):
                return "torso_support_arm_part"
            return "torso_support_arm_count"
        return _post_torso_support_node(state)
    if current_node_id == "torso_support_object":
        return _post_torso_support_node(state)
    if current_node_id == "torso_support_arm_count":
        if state.get("torso_support_arm_count") in ("one", "both"):
            return "torso_support_arm_part"
        return _post_torso_support_node(state)
    if current_node_id == "torso_support_arm_part":
        count = _effective_torso_arm_count(state) or "one"
        part = state.get("torso_support_arm_part", "")
        if part in ("hand", "forearm", "elbow", "arm", "mixed") and _torso_arm_part_visible(state, count, part):
            return "torso_support_arm_target_category"
        return _post_torso_support_node(state)
    if current_node_id == "torso_support_arm_target_category":
        return "torso_support_arm_target"
    if current_node_id == "torso_support_arm_target":
        return _post_torso_support_node(state)
    return None


def _torso_hidden_arm_counts(state: Dict[str, Any], part: str) -> tuple[bool, bool]:
    """Return (any_side_hidden, both_sides_hidden) for an arm bracing contact part."""
    hidden_sides = set()
    any_hidden = False
    for region, count, level, _ in _secondary_details(state):
        if part == "hand":
            hidden = (
                (region == "hands" and level == "entire")
                or (region == "arms" and level in ("entire", "shoulder", "upper_arm", "elbow", "wrist"))
            )
        elif part == "forearm":
            hidden = region == "arms" and level in ("entire", "shoulder", "upper_arm", "elbow")
        elif part == "elbow":
            hidden = region == "arms" and level in ("entire", "shoulder", "upper_arm", "elbow")
        else:  # "arm" (distal unseen; only completely hidden if entire arm / shoulder cut off)
            hidden = region == "arms" and level in ("entire", "shoulder")
        if not hidden:
            continue
        any_hidden = True
        if count == "both":
            return True, True
        if count in ("left", "right", "near", "far", "upper", "lower"):
            hidden_sides.add(count)
    both_hidden = (
        {"left", "right"}.issubset(hidden_sides)
        or {"near", "far"}.issubset(hidden_sides)
        or {"upper", "lower"}.issubset(hidden_sides)
    )
    return any_hidden, both_hidden


def _torso_arm_part_visible(state: Dict[str, Any], count: str, part: str) -> bool:
    if part == "mixed":
        visible_points = sum(
            _torso_arm_part_visible(state, "both", candidate)
            for candidate in ("hand", "forearm", "elbow")
        )
        return count == "both" and visible_points >= 2
    if _is_torso_omitted(state) or part not in ("hand", "forearm", "elbow", "arm"):
        return False
    any_hidden, both_hidden = _torso_hidden_arm_counts(state, part)
    if count == "both":
        return not any_hidden and not _torso_is_side_tilted(state)
    return not both_hidden


def _torso_arm_support_both_available(state: Dict[str, Any]) -> bool:
    if _torso_is_side_tilted(state):
        return False
    return any(_torso_arm_part_visible(state, "both", p) for p in ("hand", "forearm", "elbow", "arm"))


def _torso_arm_support_any_visible(state: Dict[str, Any]) -> bool:
    return any(_torso_arm_part_visible(state, "one", p) for p in ("hand", "forearm", "elbow", "arm"))


def _effective_torso_arm_count(state: Dict[str, Any]) -> str:
    raw = state.get("torso_support_arm_count", "")
    if _torso_is_side_tilted(state):
        return "one" if raw in ("", "one") else ""
    if raw == "both":
        return "both" if _torso_arm_support_both_available(state) else ""
    if raw == "one":
        return "one"
    if not _torso_arm_support_both_available(state) and _torso_arm_support_any_visible(state):
        return "one"
    return ""


def _torso_arm_target_visible(state: Dict[str, Any], count: str, part: str, target: str) -> bool:
    if not _torso_arm_part_visible(state, count, part):
        return False
    if target == "hooked_over_backrest":
        return count == "one" and part == "arm"
    vis = compute_visibility_flags(state)
    if target == "thigh":
        if _is_leg_config_omitted(state) or vis["legs_visible"] == "none":
            return False
        if count == "both":
            hidden_legs = _secondary_hidden_leg_parts(state, "hip")
            return vis["legs_visible"] == "both" and not hidden_legs
        return True
    if target == "knee":
        if _is_leg_config_omitted(state) or not vis["knees_visible"]:
            return False
        hidden_knees = _secondary_hidden_leg_parts(state, "knee")
        if count == "both":
            return not hidden_knees
        return (
            "both" not in hidden_knees
            and not {"left", "right"}.issubset(hidden_knees)
            and not {"near", "far"}.issubset(hidden_knees)
            and not {"upper", "lower"}.issubset(hidden_knees)
        )
    if target == "surface":
        return state.get("root_posture", "standing") in (
            "sitting",
            "straddling",
            "kneeling",
            "lying_on_back",
            "lying_on_side",
            "lying_on_stomach",
        )
    return True


def _build_torso_support_type_node(state: Dict[str, Any]) -> Dict[str, Any]:
    reset = {
        "torso_support_object": "",
        "torso_support_object_text": "",
        "torso_support_arm_count": "",
        "torso_support_arm_part": "",
        "torso_support_arm_target": "",
        "torso_support_arm_target_text": "",
    }
    options = [
        {
            "id": "__silent_default__",
            "label": "Unspecified / unseen support (keep '… with support' in Torso Orientation)",
            "updates": {"torso_support_mode": "unspecified", **reset},
        },
        {
            "id": "support_object",
            "label": "Object support (torso supported directly against a wall, chair, backrest, etc.)",
            "updates": {"torso_support_mode": "object", **reset},
        },
    ]
    if _torso_arm_support_any_visible(state):
        auto_single = _torso_is_side_tilted(state) or not _torso_arm_support_both_available(state)
        options.append(
            {
                "id": "support_arm",
                "label": "Arm support (weight-bearing hand, forearm, elbow, or arm brace)",
                "updates": {
                    "torso_support_mode": "arm",
                    **reset,
                    "torso_support_arm_count": "one" if auto_single else "",
                },
            }
        )
    return {
        "id": "torso_support_type",
        "title": "Torso — Structural Support",
        "prompt": "Select the structural support mode (or keep support unspecified / unseen):",
        "options": options,
    }


def _torso_object_support_stem(state: Dict[str, Any]) -> str:
    base_pitch = "" if state.get("_silenced_torso_pitch") else state.get("torso_base_pitch", "")
    low = base_pitch.lower()
    if _torso_is_side_tilted(state) or "forward" in low or "downward" in low:
        return ", leaning against "
    if "backward" in low:
        return ", leaning back against "
    return ", with the back resting against "


def _build_torso_support_object_node(state: Dict[str, Any]) -> Dict[str, Any]:
    stem = _torso_object_support_stem(state).lstrip(", ")
    options = [
        {
            "id": "__silent_default__",
            "label": "Unspecified / unseen support (keep '… with support' in Torso Orientation)",
            "updates": {"torso_support_object": "", "torso_support_object_text": ""},
        },
    ]
    for obj_id, (title_lbl, phrase) in _TORSO_SUPPORT_OBJECTS.items():
        options.append(
            {
                "id": obj_id,
                "label": f"{title_lbl} ('{stem}{phrase}')",
                "updates": {"torso_support_object": obj_id, "torso_support_object_text": phrase},
            }
        )
    options.append(
        {
            "id": "custom_surface",
            "label": "Custom (one-off)…",
            "updates": {"torso_support_object": "custom_surface", "torso_support_object_text": ""},
        }
    )
    return {
        "id": "torso_support_object",
        "title": "Torso — Object Support",
        "prompt": "Select the object supporting the torso, use a saved plate, or enter a custom one-off:",
        "options": options,
    }


def _build_torso_support_arm_count_node(state: Dict[str, Any]) -> Dict[str, Any]:
    reset = {
        "torso_support_arm_part": "",
        "torso_support_arm_target": "",
        "torso_support_arm_target_text": "",
    }
    options = [
        {
            "id": "__silent_default__",
            "label": "Unspecified / unseen support (keep '… with support' in Torso Orientation)",
            "updates": {"torso_support_arm_count": "", **reset},
        },
        {
            "id": "arm_count_one",
            "label": "One (single-limb brace)",
            "updates": {"torso_support_arm_count": "one", **reset},
        },
    ]
    if _torso_arm_support_both_available(state):
        options.append(
            {
                "id": "arm_count_both",
                "label": "Both (matching two-limb brace)",
                "updates": {"torso_support_arm_count": "both", **reset},
            }
        )
    return {
        "id": "torso_support_arm_count",
        "title": "Arm Support — Limb Count",
        "prompt": "Select how many limbs are bearing weight:",
        "options": options,
    }


def _torso_arm_brace_prefix(count: str, part: str) -> str:
    if count == "both" and part == "mixed":
        return ", with both arms braced at different contact points "
    if count == "both":
        noun = {"hand": "the hands", "forearm": "the forearms", "elbow": "the elbows", "arm": "the arms"}.get(part, "the arms")
    else:
        noun = {"hand": "one hand", "forearm": "one forearm", "elbow": "one elbow", "arm": "one arm"}.get(part, "one arm")
    return f", with {noun} braced "


def _build_torso_support_arm_part_node(state: Dict[str, Any]) -> Dict[str, Any]:
    count = _effective_torso_arm_count(state) or "one"
    reset = {"torso_support_arm_target": "", "torso_support_arm_target_text": ""}
    options = [
        {
            "id": "__silent_default__",
            "label": "Unspecified / unseen support (keep '… with support' in Torso Orientation)",
            "updates": {"torso_support_arm_part": "", **reset},
        },
    ]
    part_specs = (
        ("hand", "One hand" if count == "one" else "Both hands", "palm/fingers planted"),
        ("forearm", "One forearm" if count == "one" else "Both forearms", "flat linear forearm contact"),
        ("elbow", "One elbow" if count == "one" else "Both elbows", "bent-elbow point contact"),
        ("arm", "One arm" if count == "one" else "Both arms", "distal contact unseen / occluded"),
    )
    for part_id, short_lbl, detail in part_specs:
        if _torso_arm_part_visible(state, count, part_id):
            sample = _torso_arm_brace_prefix(count, part_id).lstrip(", ")
            options.append(
                {
                    "id": f"arm_part_{part_id}",
                    "label": f"{short_lbl} ('{sample}…' — {detail})",
                    "updates": {"torso_support_arm_part": part_id, **reset},
                }
            )
    if count == "both" and _torso_arm_part_visible(state, count, "mixed"):
        options.append({
            "id": "arm_part_mixed",
            "label": "Mixed contact points (different parts of each arm)",
            "hover_detail": "Use when the two arms brace at different points, such as one forearm and the opposite elbow, without specifying exact anatomy in the caption.",
            "updates": {"torso_support_arm_part": "mixed", **reset},
        })
    return {
        "id": "torso_support_arm_part",
        "title": "Arm Support — Bracing Contact",
        "prompt": "Select the anatomical contact point bearing weight:",
        "options": options,
    }


_TORSO_ARM_TARGET_GROUPS = {
    "position": {"behind_body", "behind_body_ground", "in_front_body", "to_side"},
    "ground_body": {"ground", "surface", "thigh", "knee"},
    "seating": {"armrest", "chair_arm", "backrest", "hooked_over_backrest", "chair", "sofa", "bed"},
    "surfaces": {"table", "desk", "countertop", "ledge", "raised_surface", "wall", "railing", "doorframe", "pillar", "vertical_surface", "custom_surface", "__silent_default__"},
}


def _build_torso_support_arm_target_category_node(state: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": "torso_support_arm_target_category",
        "title": "Arm Support — Placement Category",
        "prompt": "Where is the supporting arm placed? Choose a category; the next page shows the specific targets:",
        "options": [
            {"id": "arm_target_group_position", "label": "Behind, in front, or to the side", "updates": {"torso_support_arm_target_category": "position"}},
            {"id": "arm_target_group_ground_body", "label": "Ground or body contact", "updates": {"torso_support_arm_target_category": "ground_body"}},
            {"id": "arm_target_group_seating", "label": "Chair, seating, or backrest", "updates": {"torso_support_arm_target_category": "seating"}},
            {"id": "arm_target_group_surfaces", "label": "Tables, walls, or other surfaces", "updates": {"torso_support_arm_target_category": "surfaces"}},
        ],
    }


def _build_torso_support_arm_target_node(state: Dict[str, Any]) -> Dict[str, Any]:
    count = _effective_torso_arm_count(state) or "one"
    part = state.get("torso_support_arm_part", "hand") or "hand"
    prefix = _torso_arm_brace_prefix(count, part).lstrip(", ")
    options = [
        {
            "id": "__silent_default__",
            "label": "Unspecified / unseen support (keep '… with support' in Torso Orientation)",
            "updates": {"torso_support_arm_target": "", "torso_support_arm_target_text": ""},
        },
    ]
    selected_group = state.get("torso_support_arm_target_category")
    allowed_targets = _TORSO_ARM_TARGET_GROUPS.get(selected_group) if selected_group else None
    for tid, single_lbl, single_phrase, both_phrase in _TORSO_ARM_SUPPORT_TARGETS:
        if allowed_targets is not None and tid not in allowed_targets:
            continue
        if not _torso_arm_target_visible(state, count, part, tid):
            continue
        phrase = both_phrase if count == "both" else single_phrase
        disp_lbl = single_lbl
        detail = f"{prefix}{phrase}"
        if tid == "hooked_over_backrest":
            disp_lbl = "One arm hooked over the backrest"
            detail = "one arm hooked over the backrest"
        elif count == "both" and single_phrase != both_phrase:
            disp_lbl = both_phrase[0].upper() + both_phrase[1:]
        options.append(
            {
                "id": f"arm_target_{tid}",
                "label": disp_lbl if tid == "hooked_over_backrest" else f"{disp_lbl} ('{detail}')",
                "updates": {"torso_support_arm_target": tid, "torso_support_arm_target_text": phrase},
            }
        )
    if allowed_targets is None or "custom_surface" in allowed_targets:
        options.append(
            {
                "id": "custom_surface",
                "label": "Custom (one-off)…",
                "updates": {"torso_support_arm_target": "custom_surface", "torso_support_arm_target_text": ""},
            }
        )
    return {
        "id": "torso_support_arm_target",
        "title": "Arm Support — Placement / Target",
        "prompt": "Select where the braced limb(s) make contact, use a saved plate, or enter a custom one-off:",
        "options": options,
    }


def _torso_support_clause(state: Dict[str, Any]) -> str:
    if not _needs_torso_support_flow(state):
        return ""
    mode = state.get("torso_support_mode", "")
    if mode == "object":
        obj_id = state.get("torso_support_object", "")
        if not obj_id:
            return ""
        if obj_id in _TORSO_SUPPORT_OBJECTS:
            phrase = _TORSO_SUPPORT_OBJECTS[obj_id][1]
        else:
            phrase = str(state.get("torso_support_object_text", "")).strip()
        if not phrase:
            return ""
        return _torso_object_support_stem(state) + phrase
    if mode == "arm":
        count = _effective_torso_arm_count(state)
        part = state.get("torso_support_arm_part", "")
        target = state.get("torso_support_arm_target", "")
        if not count or not part or not target:
            return ""
        if target == "hooked_over_backrest":
            if count != "one" or part != "arm" or not _torso_arm_target_visible(state, count, part, target):
                return ""
            return ", with one arm hooked over the backrest"
        target_map = {tid: (sp, bp) for tid, _, sp, bp in _TORSO_ARM_SUPPORT_TARGETS}
        if target in target_map:
            if not _torso_arm_target_visible(state, count, part, target):
                return ""
            phrase = target_map[target][1 if count == "both" else 0]
        else:
            if not _torso_arm_part_visible(state, count, part):
                return ""
            phrase = str(state.get("torso_support_arm_target_text", "")).strip()
        if not phrase:
            return ""
        return _torso_arm_brace_prefix(count, part) + phrase
    return ""


def _upgrade_shared_support_article(base: str, clause: str) -> str:
    """Use definite 'the <noun>' when the primary pose already introduced that object."""
    m = re.search(r"\b(a|an)\s+([a-z][a-z -]*)$", clause)
    if not m:
        return clause
    core = m.group(2)
    if core in ("vertical surface", "raised surface", "low surface"):
        return clause
    if re.search(rf"\b(?:a|an|the)\s+{re.escape(core)}\b", base, re.IGNORECASE):
        return clause[:m.start()] + "the " + core
    return clause


def _append_side_support_and_arms(base: str, state: Dict[str, Any], rule_a: str, rule_bc: str) -> str:
    brace = _torso_support_clause(state) or _side_support_clause(state)
    if brace:
        brace = _upgrade_shared_support_article(base, brace)
        if re.search(r"\bagainst (?:a|the) wall\b", base, re.IGNORECASE) and brace in (
            ", with the back resting against a wall",
            ", with the back resting against the wall",
            ", leaning back against a wall",
            ", leaning back against the wall",
            ", leaning against a wall",
            ", leaning against the wall",
        ):
            brace = ""
    bilateral = {", with one hand braced on the thigh": ", with the hands braced on the thighs",
                 ", with one hand braced on the knee": ", with the hands braced on the knees"}
    if not brace or brace == rule_a or bilateral.get(brace) == rule_a or brace.lstrip(", ") in base:
        return _append_structural_arm_clauses(base, rule_a, rule_bc)
    if not rule_a:
        return _append_structural_arm_clauses(base, brace, rule_bc)
    if not re.search(r"\b(?:hand|hands|arm|arms|forearm|forearms|elbow|elbows)\b", brace):
        base = _append_pose_clause(base, brace)
        return _append_structural_arm_clauses(base, rule_a, rule_bc)
    # Preserve separately selected structural contacts; do not guess whether
    # they use the same hand or whether a third action uses the other hand.
    base = _append_structural_arm_clauses(base, rule_a, "")
    base = _append_structural_arm_clauses(base, brace, "")
    return _append_pose_clause(base, rule_bc)


def _build_torso_lateral_and_arch_node(state: Dict[str, Any]) -> Dict[str, Any]:
    unseen_support = state.get("unseen_support", False)
    node = {
        "id": "torso_lateral_and_arch",
        "title": "Torso — Side Lean & Lateral Bend",
        "prompt": "Select any whole-torso side lean/pitch or lateral spine C-bend:",
        "options": [
            {
                "id": "__silent_default__",
                "label": "No side lean or lateral spine bend",
                "updates": {
                    "torso_lateral_mode": "none",
                    "torso_lateral_support": False,
                    "torso_slouch_arch_active": True,
                    "_silenced_torso_lateral_and_arch": True,
                    "_silenced_torso_lat": True,
                },
            },
            {
                "id": "side_lean",
                "label": f"Leaning to the side{' with support' if unseen_support else ''} (~55°–75° mild lateral tilt)",
                "updates": {
                    "torso_lateral_mode": "side_lean",
                    "torso_lateral_support": bool(unseen_support),
                    "torso_slouch_arch_active": True,
                },
            },
            {
                "id": "side_lean_support",
                "label": "Leaning to the side with support (~55°–75° mild lateral tilt with support)",
                "updates": {
                    "torso_lateral_mode": "side_lean",
                    "torso_lateral_support": True,
                    "torso_slouch_arch_active": True,
                },
            },
            {
                "id": "side_pitch",
                "label": f"Pitched to the side{' with support' if unseen_support else ''} (~30°–55° diagonal lateral hinge)",
                "updates": {
                    "torso_lateral_mode": "side_pitch",
                    "torso_lateral_support": bool(unseen_support),
                    "torso_slouch_arch_active": True,
                },
            },
            {
                "id": "side_pitch_support",
                "label": "Pitched to the side with support (~30°–55° diagonal lateral hinge with support)",
                "updates": {
                    "torso_lateral_mode": "side_pitch",
                    "torso_lateral_support": True,
                    "torso_slouch_arch_active": True,
                },
            },
            {
                "id": "side_sharp_pitch",
                "label": f"Sharply pitched to the side{' with support' if unseen_support else ''} (~15°–30° deep near-horizontal lateral hinge)",
                "updates": {
                    "torso_lateral_mode": "side_sharp_pitch",
                    "torso_lateral_support": bool(unseen_support),
                    "torso_slouch_arch_active": True,
                },
            },
            {
                "id": "side_sharp_pitch_support",
                "label": "Sharply pitched to the side with support (~15°–30° deep lateral hinge with support)",
                "updates": {
                    "torso_lateral_mode": "side_sharp_pitch",
                    "torso_lateral_support": True,
                    "torso_slouch_arch_active": True,
                },
            },
            {
                "id": "lateral_bend_left",
                "label": "Bent laterally left ('… and bent laterally left' — lateral C-bend)",
                "updates": {
                    "torso_lateral_mode": "bent_laterally_left",
                    "torso_lateral_support": False,
                    "torso_slouch_arch_active": True,
                },
            },
            {
                "id": "lateral_bend_right",
                "label": "Bent laterally right ('… and bent laterally right' — lateral C-bend)",
                "updates": {
                    "torso_lateral_mode": "bent_laterally_right",
                    "torso_lateral_support": False,
                    "torso_slouch_arch_active": True,
                },
            },
            {
                "id": "lateral_bend_side",
                "label": "Bent laterally to the side ('… and bent laterally to the side' — side/profile C-bend)",
                "updates": {
                    "torso_lateral_mode": "bent_laterally_side",
                    "torso_lateral_support": False,
                    "torso_slouch_arch_active": True,
                },
            },
            # Legacy combined lateral+arch options preserved for saved workspaces
            {
                "id": "no_lateral_no_arch",
                "label": "No lateral bend, no lumbar arch",
                "legacy_torso_lateral": True,
                "updates": {"torso_lateral_mode": "none", "torso_arched": False, "torso_slouched": False, "torso_slouch_arch_active": False},
            },
            {
                "id": "no_lateral_with_arch",
                "label": "No lateral bend + ', with the lower back arched'",
                "legacy_torso_lateral": True,
                "updates": {"torso_lateral_mode": "none", "torso_arched": True, "torso_slouched": False, "torso_slouch_arch_active": False},
            },
            {
                "id": "no_lateral_slouched",
                "label": "No lateral bend + slouched ('and slouched' / 'Slouched')",
                "legacy_torso_lateral": True,
                "updates": {"torso_lateral_mode": "slouched", "torso_arched": False, "torso_slouched": False, "torso_slouch_arch_active": False},
            },
            {
                "id": "whole_torso_lean_no_arch",
                "label": "Whole-torso lateral lean (', leaning to the side' — for Pitched forward/backward, no arch)",
                "legacy_torso_lateral": True,
                "updates": {"torso_lateral_mode": "comma_leaning_side", "torso_arched": False, "torso_slouched": False, "torso_slouch_arch_active": False},
            },
            {
                "id": "whole_torso_lean_with_arch",
                "label": "Whole-torso lateral lean (', leaning to the side, with the lower back arched')",
                "legacy_torso_lateral": True,
                "updates": {"torso_lateral_mode": "comma_leaning_side", "torso_arched": True, "torso_slouched": False, "torso_slouch_arch_active": False},
            },
            {
                "id": "and_to_the_side_no_arch",
                "label": "Compound upright lean ('and to the side' — for Upright, leaning forward/backward and to the side, no arch)",
                "legacy_torso_lateral": True,
                "updates": {"torso_lateral_mode": "and_to_the_side", "torso_arched": False, "torso_slouched": False, "torso_slouch_arch_active": False},
            },
            {
                "id": "and_to_the_side_with_arch",
                "label": "Compound upright lean ('and to the side, with the lower back arched')",
                "legacy_torso_lateral": True,
                "updates": {"torso_lateral_mode": "and_to_the_side", "torso_arched": True, "torso_slouched": False, "torso_slouch_arch_active": False},
            },
            {
                "id": "c_curve_leaning_no_arch",
                "label": "Lateral Spine C-Curve ('and leaning to the side', no arch)",
                "legacy_torso_lateral": True,
                "updates": {"torso_lateral_mode": "and_leaning_side", "torso_arched": False, "torso_slouched": False, "torso_slouch_arch_active": False},
            },
            {
                "id": "c_curve_leaning_with_arch",
                "label": "Lateral Spine C-Curve ('and leaning to the side, with the lower back arched')",
                "legacy_torso_lateral": True,
                "updates": {"torso_lateral_mode": "and_leaning_side", "torso_arched": True, "torso_slouched": False, "torso_slouch_arch_active": False},
            },
            {
                "id": "angled_to_side_no_arch",
                "label": "Diagonal Floor Angle ('and angled to the side' — for Horizontal/Pitched downward, no arch)",
                "legacy_torso_lateral": True,
                "updates": {"torso_lateral_mode": "and_angled_side", "torso_arched": False, "torso_slouched": False, "torso_slouch_arch_active": False},
            },
            {
                "id": "angled_to_side_with_arch",
                "label": "Diagonal Floor Angle ('and angled to the side, with the lower back arched')",
                "legacy_torso_lateral": True,
                "updates": {"torso_lateral_mode": "and_angled_side", "torso_arched": True, "torso_slouched": False, "torso_slouch_arch_active": False},
            },
        ],
    }
    for opt in node["options"]:
        opt["updates"].setdefault("torso_lateral_support", False)
        opt["updates"]["torso_lateral_support_flow"] = opt["id"] in (
            "side_lean_support",
            "side_pitch_support",
            "side_sharp_pitch_support",
        )
    return node


def _build_torso_lean_degree_node(state: Dict[str, Any]) -> Dict[str, Any]:
    direction = state.get("torso_lean_direction", "side")
    phrase = {"side": "to the side", "forward": "forward", "backward": "backward"}.get(direction, "to the side")
    base = state.get("torso_lean_base", "Upright")
    options = []
    for key, label in (("slightly", "Slightly"), ("moderately", "Moderately"), ("sharply", "Sharply")):
        supported = base.endswith(" with support")
        clean_base = base[:-len(" with support")] if supported else base
        lean_phrase = f"{key} leaning {phrase}"
        separator = ", " if clean_base == "Upright" else " and "
        base_text = f"{clean_base}{separator}{lean_phrase}" if clean_base else lean_phrase.capitalize()
        if supported:
            base_text += " with support"
        options.append({"id": "lean_" + key, "label": label, "updates": {
            "torso_base_pitch": base_text, "torso_lean_degree": key, "torso_lean_pending": False,
            "torso_sideways_pair_flow": False,
        }})
    return {
        "id": "torso_lean_degree",
        "title": "Torso — Lean Degree",
        "prompt": f"How much is the torso leaning {phrase}?",
        "options": [{"id": "__silent_default__", "label": "Unspecified lean degree", "updates": {"torso_lean_pending": False}}, *options],
    }


def _build_torso_lateral_bend_degree_node(state: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": "torso_lateral_bend_degree",
        "title": "Torso — Lateral Bend Degree",
        "prompt": "How strongly is the spine bent laterally?",
        "options": [
            {"id": "__silent_default__", "label": "No lateral bend / leave unspecified", "updates": {"torso_bent_laterally": False, "torso_lateral_bend_degree": "none", "torso_lateral_mode": "none"}},
            {"id": "bend_slight", "label": "Slightly bent laterally", "updates": {"torso_lateral_bend_degree": "slightly", "torso_lateral_mode": "bent_laterally_slightly", "_silenced_torso_lat": False}},
            {"id": "bend_moderate", "label": "Moderately bent laterally", "updates": {"torso_lateral_bend_degree": "moderately", "torso_lateral_mode": "bent_laterally_moderately", "_silenced_torso_lat": False}},
            {"id": "bend_sharp", "label": "Sharply bent laterally", "updates": {"torso_lateral_bend_degree": "sharply", "torso_lateral_mode": "bent_laterally_sharply", "_silenced_torso_lat": False}},
        ],
    }


def _build_torso_slouch_arch_node(state: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": "torso_slouch_arch",
        "title": "Torso — Slouch & Lumbar Arch",
        "prompt": "Select whether the spine is slouched or the lower back is arched:",
        "options": [
            {
                "id": "__silent_default__",
                "label": "Neutral — neither slouched nor arched",
                "updates": {
                    "torso_slouched": False,
                    "torso_arched": False,
                    "_silenced_torso_slouch_arch": True,
                },
            },
            {
                "id": "torso_slouched",
                "label": "Slouched ('… and slouched' / 'Slouched')",
                "updates": {
                    "torso_slouched": True,
                    "torso_arched": False,
                },
            },
            {
                "id": "torso_arched",
                "label": "Arched ('…, with the back arched')",
                "updates": {
                    "torso_slouched": False,
                    "torso_arched": True,
                },
            },
        ],
    }


def _build_torso_chest_and_twist_node(state: Dict[str, Any]) -> Dict[str, Any]:
    node = {
        "id": "torso_chest_and_twist",
        "title": "Torso — Upper Chest & Twist",
        "prompt": "Select any decoupled upper chest hinge or axial shoulder-to-pelvis twist (>= 20°–30°):",
        "options": [
            {
                "id": "none",
                "label": "No decoupled chest attitude, no axial twist",
                "updates": {
                    "torso_decoupled_chest": "none",
                    "torso_axial_twist": False,
                },
            },
            {
                "id": "twist_only",
                "label": "Axial twist only ('with the upper torso twisted')",
                "updates": {
                    "torso_decoupled_chest": "none",
                    "torso_axial_twist": True,
                },
            },
            {
                "id": "chest_upright",
                "label": "Decoupled chest upright ('with the chest upright')",
                "updates": {
                    "torso_decoupled_chest": "upright",
                    "torso_axial_twist": False,
                },
            },
            {
                "id": "chest_upright_and_rotated",
                "label": "Decoupled chest upright + axial twist ('with the chest upright and the upper torso twisted')",
                "updates": {
                    "torso_decoupled_chest": "upright",
                    "torso_axial_twist": True,
                },
            },
            {
                "id": "chest_pitched_upward",
                "label": "Decoupled chest pitched upward ('with the chest pitched upward')",
                "updates": {
                    "torso_decoupled_chest": "pitched upward",
                    "torso_axial_twist": False,
                },
            },
            {
                "id": "chest_pitched_upward_and_rotated",
                "label": "Decoupled chest pitched upward + axial twist ('with the chest pitched upward and the upper torso twisted')",
                "updates": {
                    "torso_decoupled_chest": "pitched upward",
                    "torso_axial_twist": True,
                },
            },
        ],
    }

    # Keep child dimensions separate; switching a parent mode off clears only its
    # inactive detail, while existing active selections survive edits.
    for option in node["options"]:
        updates = option["updates"]
        updates["shoulder_tilt_active"] = True
        if updates.get("torso_decoupled_chest") == "pitched upward":
            updates.setdefault("torso_decoupled_chest_degree", "")
        if updates.get("torso_axial_twist"):
            updates.setdefault("torso_axial_twist_direction", "")
            updates.setdefault("torso_axial_twist_degree", "")
    return node

def _build_torso_chest_pitch_degree_node(state: Dict[str, Any]) -> Dict[str, Any]:
    tiers = [("slightly_upward", "Slightly pitched upward"),
             ("moderately_upward", "Moderately pitched upward"),
             ("sharply_upward", "Sharply pitched upward"),
             ("unspecified", "Upward pitch present; degree unclear")]
    return {"id": "torso_chest_pitch_degree", "title": "Torso — Upward Chest Pitch Degree",
            "prompt": "How far upward is the chest pitched?",
            "options": [{"id": value, "label": label,
                         "updates": {"torso_decoupled_chest_degree": value}}
                        for value, label in tiers]}

def _torso_twist_uses_vertical_direction(state: Dict[str, Any]) -> bool:
    return (state.get("root_posture") == "lying_on_side"
            and state.get("azimuth_bracket") == "side_lying_azimuth"
            and state.get("side_lying_facing") in ("on the anterior side", "on the posterior side"))

def _build_torso_twist_direction_node(state: Dict[str, Any]) -> Dict[str, Any]:
    vertical = _torso_twist_uses_vertical_direction(state)
    directions = (("upward", "Twisted upward"), ("downward", "Twisted downward")) if vertical else (
        ("towards_camera", "Twisted towards the camera"),
        ("away_from_camera", "Twisted away from the camera"),
    )
    return {"id": "torso_twist_direction", "title": "Torso — Twist Direction",
            "prompt": "Which way is the upper torso twisted?" if vertical else
                      "Is the upper torso twisted towards or away from the camera?",
            "options": [{"id": value, "label": label,
                         "updates": {"torso_axial_twist_direction": value}}
                        for value, label in directions]}

def _build_torso_twist_degree_node(state: Dict[str, Any]) -> Dict[str, Any]:
    tiers = [("slight", "Slightly twisted"),
             ("moderate", "Moderately twisted"),
             ("strong", "Strongly twisted"),
             ("unspecified", "Twist present; degree unclear")]
    return {"id": "torso_twist_degree", "title": "Torso — Twist Degree",
            "prompt": "How strongly is the upper torso twisted?",
            "options": [{"id": value, "label": label,
                         "updates": {"torso_axial_twist_degree": value}}
                        for value, label in tiers]}

def _torso_chest_twist_detail_entry(state: Dict[str, Any]) -> Optional[str]:
    if not state.get("_silenced_torso_twist", False):
        if state.get("torso_decoupled_chest") == "pitched upward":
            return "torso_chest_pitch_degree"
        if state.get("torso_axial_twist"):
            return "torso_twist_direction"
    return None

def _shoulder_tilt_available(state: Dict[str, Any]) -> bool:
    """Ask only when shoulder geometry and a supported side pair are visible."""
    if _is_torso_omitted(state) or resolve_leg_anchor_mode(state) == "upper_lower":
        return False
    if state.get("secondary_crop") == "upper_torso_cropped":
        return False
    if any(region in ("head_shoulders", "upper_torso", "torso", "torso_pelvis") and level == "entire"
           for region, _count, level, _source in _secondary_details(state)):
        return False
    return True


def _needs_shoulder_tilt(state: Dict[str, Any]) -> bool:
    return bool(state.get("shoulder_tilt_active")) and _shoulder_tilt_available(state)


def _shoulder_rotation_available(state: Dict[str, Any]) -> bool:
    """Subtle shoulder rotation only applies when no explicit torso twist is selected."""
    return _needs_shoulder_tilt(state) and not (
        state.get("torso_axial_twist") and not state.get("_silenced_torso_twist", False)
    )


def _build_shoulder_tilt_node(state: Dict[str, Any]) -> Dict[str, Any]:
    anchors = get_leg_pair_labels(state) if _shoulder_tilt_available(state) else ()
    options = [{"id": "__silent_default__", "label": "Level or unclear — do not describe shoulder tilt",
                "shoulder_tilt_context": list(anchors), "updates": {"shoulder_tilt_side": ""}}]
    options.extend({"id": "shoulder_tilt_" + side, "label": "Shoulders tilted " + side,
                    "shoulder_tilt_context": list(anchors), "updates": {"shoulder_tilt_side": side}}
                   for side in anchors)
    modifiers = [{"id": "head_tilted", "label": "Tilted head",
                  "description": "Optionally note a tilted head independently of shoulder tilt; no direction is inferred."}]
    return {"id": "shoulder_tilt", "title": "Shoulder Tilt",
            "prompt": "Choose the side toward the lower shoulder.",
            "options": options, "modifiers": modifiers}


def _build_shoulder_rotation_node(state: Dict[str, Any]) -> Dict[str, Any]:
    options = [{"id": "shoulder_rotation_none", "label": "No rotation",
                "updates": {"shoulder_rotation_direction": "none", "shoulder_rotation_degree": "none"}}]
    for direction, direction_label in (("towards_camera", "Towards the camera"), ("away_from_camera", "Away from the camera")):
        for degree, degree_label in (("slight", "Slight"), ("moderate", "Moderate"), ("strong", "Strong")):
            options.append({
                "id": f"shoulder_rotation_{direction}_{degree}",
                "label": f"{direction_label} — {degree_label.lower()}",
                "updates": {"shoulder_rotation_direction": direction, "shoulder_rotation_degree": degree},
            })
    return {"id": "shoulder_rotation", "title": "Upper Torso — Camera-Relative Rotation",
            "prompt": "Choose upper-torso rotation relative to the model’s underlying body orientation. This is rotation direction, not which surface faces the camera.",
            "options": options}


def _append_head_tilt(state: Dict[str, Any], text: str) -> str:
    cleaned = text.rstrip(".")
    if not state.get("head_tilted"):
        return cleaned
    return _append_pose_clause(cleaned, ", with the head tilted")


def _append_shoulder_tilt(state: Dict[str, Any], text: str) -> str:
    side = state.get("shoulder_tilt_side", "")
    if not _needs_shoulder_tilt(state) or side not in get_leg_pair_labels(state):
        return text
    return (text + ", with the shoulders tilted " + side) if text else "With the shoulders tilted " + side


def _append_shoulder_rotation(state: Dict[str, Any], text: str) -> str:
    if not _shoulder_rotation_available(state):
        return text
    direction = state.get("shoulder_rotation_direction", "")
    degree = state.get("shoulder_rotation_degree", "")
    degree_word = {"slight": "slightly", "moderate": "moderately", "strong": "strongly"}.get(degree)
    direction_phrase = {"towards_camera": "towards", "away_from_camera": "away from"}.get(direction)
    if degree_word and direction_phrase:
        rotation = (f"the upper torso rotated {degree_word} {direction_phrase} the camera "
                    "relative to the model’s underlying body orientation")
        details = [text[5:] if text.startswith("With ") else text, rotation]
        details = [item for item in details if item]
        return "With " + _join_parallel_details(details)
    # Preserve captions in older saved workspaces created with the former toggle.
    if state.get("shoulder_rotated"):
        legacy = "the shoulders rotated slightly to the side"
        return "With " + _join_parallel_details([text[5:] if text.startswith("With ") else text, legacy])
    return text


def _build_pelvis_orientation_node(state: Dict[str, Any]) -> Dict[str, Any]:
    node = {
        "id": "pelvis_orientation",
        "title": "Pelvis — Orientation",
        "prompt": "Select the 3D pelvic orientation (combining sagittal pitch and lateral pelvic tilt where applicable):",
        "options": [
            {
                "id": "upright",
                "label": "Upright",
                "updates": {"pelvis_sagittal": "Upright", "pelvis_lateral_tilt": False},
            },
            {
                "id": "upright_tilted_side",
                "label": "Upright, tilted to the side",
                "updates": {"pelvis_sagittal": "Upright", "pelvis_lateral_tilt": True},
            },
            {
                "id": "rolled_forward",
                "label": "Rolled forward (Front-view anterior pelvic roll over unseen back arch)",
                "updates": {"pelvis_sagittal": "Rolled forward", "pelvis_lateral_tilt": False},
            },
            {
                "id": "rolled_forward_tilted_side",
                "label": "Rolled forward and tilted to the side",
                "updates": {"pelvis_sagittal": "Rolled forward", "pelvis_lateral_tilt": True},
            },
            {
                "id": "tilted_forward",
                "label": "Tilted forward (~20°–55° anterior tilt)",
                "updates": {"pelvis_sagittal": "Tilted forward", "pelvis_lateral_tilt": False},
            },
            {
                "id": "tilted_forward_and_side",
                "label": "Tilted forward and to the side",
                "updates": {"pelvis_sagittal": "Tilted forward", "pelvis_lateral_tilt": True},
            },
            {
                "id": "tilted_backward",
                "label": "Tilted backward (~20°–55° posterior tilt)",
                "updates": {"pelvis_sagittal": "Tilted backward", "pelvis_lateral_tilt": False},
            },
            {
                "id": "tilted_backward_and_side",
                "label": "Tilted backward and to the side",
                "updates": {"pelvis_sagittal": "Tilted backward", "pelvis_lateral_tilt": True},
            },
            {
                "id": "pitched_forward",
                "label": "Pitched forward (~30°–55° diagonal anterior hip hinge)",
                "updates": {"pelvis_sagittal": "Pitched forward", "pelvis_lateral_tilt": False},
            },
            {
                "id": "pitched_forward_and_side",
                "label": "Pitched forward and to the side",
                "updates": {"pelvis_sagittal": "Pitched forward", "pelvis_lateral_tilt": True},
            },
            {
                "id": "sharply_pitched_forward",
                "label": "Sharply pitched forward (~15°–30° deep near-horizontal anterior hip hinge)",
                "updates": {"pelvis_sagittal": "Sharply pitched forward", "pelvis_lateral_tilt": False},
            },
            {
                "id": "sharply_pitched_forward_and_side",
                "label": "Sharply pitched forward and to the side",
                "updates": {"pelvis_sagittal": "Sharply pitched forward", "pelvis_lateral_tilt": True},
            },
            {
                "id": "pitched_backward",
                "label": "Pitched backward (~30°–55° diagonal posterior recline)",
                "updates": {"pelvis_sagittal": "Pitched backward", "pelvis_lateral_tilt": False},
            },
            {
                "id": "pitched_backward_and_side",
                "label": "Pitched backward and to the side",
                "updates": {"pelvis_sagittal": "Pitched backward", "pelvis_lateral_tilt": True},
            },
            {
                "id": "sharply_pitched_backward",
                "label": "Sharply pitched backward (~15°–30° deep near-horizontal posterior recline)",
                "updates": {"pelvis_sagittal": "Sharply pitched backward", "pelvis_lateral_tilt": False},
            },
            {
                "id": "sharply_pitched_backward_and_side",
                "label": "Sharply pitched backward and to the side",
                "updates": {"pelvis_sagittal": "Sharply pitched backward", "pelvis_lateral_tilt": True},
            },
            {
                "id": "pitched_downward",
                "label": "Pitched downward (> 60° inverted kneeling pelvic pitch)",
                "updates": {"pelvis_sagittal": "Pitched downward", "pelvis_lateral_tilt": False},
            },
            {
                "id": "pitched_downward_tilted_side",
                "label": "Pitched downward, tilted to the side",
                "updates": {"pelvis_sagittal": "Pitched downward", "pelvis_lateral_tilt": True},
            },
            {
                "id": "sharply_pitched_downward",
                "label": "Sharply pitched downward (Steep near-vertical jackknife kneeling pelvic inversion)",
                "updates": {"pelvis_sagittal": "Sharply pitched downward", "pelvis_lateral_tilt": False},
            },
            {
                "id": "sharply_pitched_downward_tilted_side",
                "label": "Sharply pitched downward, tilted to the side",
                "updates": {"pelvis_sagittal": "Sharply pitched downward", "pelvis_lateral_tilt": True},
            },
            {
                "id": "horizontal_upward",
                "label": "Horizontal, facing upward (Supine or high-bridged crouch)",
                "updates": {"pelvis_sagittal": "Horizontal, facing upward", "pelvis_lateral_tilt": False},
            },
            {
                "id": "horizontal_downward",
                "label": "Horizontal, facing downward (Prone or unarched all-fours)",
                "updates": {"pelvis_sagittal": "Horizontal, facing downward", "pelvis_lateral_tilt": False},
            },
            {
                "id": "horizontal_fully_on_side",
                "label": "Horizontal, fully on its side (Full 90° vertical hip stack)",
                "updates": {"pelvis_sagittal": "Horizontal, fully on its side", "pelvis_lateral_tilt": False},
            },
            {
                "id": "horizontal_slightly_rotated",
                "label": "Horizontal, slightly rotated to the side (~20°–60° oblique pelvic roll)",
                "updates": {"pelvis_sagittal": "Horizontal, slightly rotated to the side", "pelvis_lateral_tilt": False},
            },
        ],
    }

    # Horizontal orientations are not valid sitting-pose choices.
    if state.get("root_posture") == "sitting":
        node["options"] = [o for o in node["options"] if not o["id"].startswith("horizontal_")]

    # Keep existing IDs as the normal tier for saved data and clients. Every
    # choice explicitly resets strength so a previous strong selection cannot
    # leak into a newly selected level orientation.
    options = []
    for option in node["options"]:
        # Hike is distinct from the lateral tilt tiers. Every selection clears
        # it unless the new hiked orientation is explicitly chosen.
        updates = {**option["updates"], "pelvis_lateral_hike": False,
                   "pelvis_hip_cocked": False, "pelvis_pose_module": "none",
                   "pelvis_sagittal_strength": ""}
        option = {**option, "updates": updates}
        if option["id"] in ("tilted_forward", "tilted_backward"):
            direction = "forward" if option["id"] == "tilted_forward" else "backward"
            for tier, display in (("slight", "Slightly"), ("moderate", "Moderately"), ("sharp", "Sharply")):
                tier_id = option["id"] if tier == "moderate" else option["id"] + "_" + tier
                options.append({**option, "id": tier_id,
                                "label": f"{display} tilted {direction}",
                                "updates": {**updates, "pelvis_lateral_tilt": False,
                                            "pelvis_tilt_strength": "none",
                                            "pelvis_sagittal_strength": tier}})
            continue
        pitch_tiers = {
            "pitched_forward": ("Pitched forward", "forward"),
            "pitched_backward": ("Pitched backward", "backward"),
            "pitched_downward": ("Pitched downward", "downward"),
        }
        if option["id"] in pitch_tiers:
            base_sag, direction = pitch_tiers[option["id"]]
            for tier, display in (("slight", "Slightly"), ("moderate", "Moderately")):
                tier_id = option["id"] if tier == "moderate" else option["id"] + "_slight"
                options.append({**option, "id": tier_id,
                                "label": f"{display} pitched {direction}",
                                "updates": {**updates, "pelvis_sagittal": base_sag,
                                            "pelvis_lateral_tilt": False, "pelvis_tilt_strength": "none",
                                            "pelvis_sagittal_strength": tier}})
            continue
        sharp_pitch_tiers = {
            "sharply_pitched_forward": ("Pitched forward", "forward"),
            "sharply_pitched_backward": ("Pitched backward", "backward"),
            "sharply_pitched_downward": ("Pitched downward", "downward"),
        }
        if option["id"] in sharp_pitch_tiers:
            base_sag, direction = sharp_pitch_tiers[option["id"]]
            options.append({**option,
                            "label": f"Sharply pitched {direction}",
                            "updates": {**updates, "pelvis_sagittal": base_sag,
                                        "pelvis_lateral_tilt": False, "pelvis_tilt_strength": "none",
                                        "pelvis_sagittal_strength": "sharp"}})
            continue
        if updates["pelvis_lateral_tilt"]:
            sag = updates.get("pelvis_sagittal", "")
            if sag not in ("Upright", "Tilted forward", "Tilted backward"):
                # Side-only tilt is covered under Upright. Combined forward /
                # backward + side tilt is offered only through Dual tilt.
                continue
            lateral = option
        else:
            options.append({**option, "updates": {**updates, "pelvis_tilt_strength": "none"}})
            if option["id"] == "upright":
                options.append({
                    "id": "upright_hip_cocked",
                    "label": "Upright and cocked",
                    "updates": {"pelvis_sagittal": "Upright", "pelvis_lateral_tilt": False,
                                "pelvis_lateral_hike": False, "pelvis_tilt_strength": "none",
                                "pelvis_hip_cocked": True, "pelvis_pose_module": "hip-cock"},
                })
                options.append({
                    "id": "upright_hiked_side",
                    "label": "Upright, hiked to the side",
                    "updates": {"pelvis_sagittal": "Upright", "pelvis_lateral_hike": True,
                                "pelvis_lateral_tilt": False, "pelvis_tilt_strength": "none",
                                "pelvis_hip_cocked": False, "pelvis_pose_module": "none"},
                })
            if not option["id"].startswith("horizontal_"):
                continue
            lateral = {
                "id": option["id"] + "_tilted_side",
                "label": updates["pelvis_sagittal"] + ", tilted to the side",
                "updates": {**updates, "pelvis_lateral_tilt": True},
            }
        sag = lateral["updates"]["pelvis_sagittal"]
        lateral_tiers = (("mild", "slightly", "_mild"),
                         ("normal", "moderately", ""),
                         ("strong", "sharply", "_strong"))
        if sag in ("Tilted forward", "Tilted backward"):
            direction = sag.removeprefix("Tilted ").lower()
            for sagittal_tier, sagittal_label in (("slight", "Slightly"),
                                                   ("moderate", "Moderately"),
                                                   ("sharp", "Sharply")):
                for lateral_strength, lateral_label, suffix in lateral_tiers:
                    tier_id = (lateral["id"] + suffix if sagittal_tier == "moderate"
                               else f"tilted_{direction}_{sagittal_tier}_and_side{suffix}")
                    options.append({
                        "id": tier_id,
                        "label": f"{sagittal_label} tilted {direction}, {lateral_label} tilted to the side",
                        "updates": {**lateral["updates"], "pelvis_lateral_tilt": True,
                                    "pelvis_sagittal_strength": sagittal_tier,
                                    "pelvis_tilt_strength": lateral_strength,
                                    "pelvis_degree_v2": state.get("root_posture", "standing") == "standing",
                                    "pelvis_hip_cocked": True, "pelvis_pose_module": "hip-cock"},
                    })
        else:
            for strength, modifier, suffix in lateral_tiers:
                options.append({
                    "id": lateral["id"] + suffix,
                    "label": f"{sag}, {modifier} tilted to the side",
                    "updates": {**lateral["updates"], "pelvis_degree_v2": state.get("root_posture", "standing") == "standing",
                                "pelvis_tilt_strength": strength, "pelvis_hip_cocked": True,
                                "pelvis_pose_module": "hip-cock"},
                })
    node["options"] = options
    # This independent pose modifier is not a pelvis-orientation answer: the
    # user can toggle it and still choose any ordinary pelvis bucket.
    node["modifiers"] = [{"id": "pelvis_side_sway", "label": "Side-sway",
                          "description": "Adds side-sway to the pose description without changing pelvis orientation; turning it off preserves any existing side-sway pose."}]
    node["prompt"] = ("Select pelvic pitch, hip-cock, or lateral tilt strength. Hip-cock and every "
                      "lateral tilt tier add hip-cock to the pose description. "
                      "Side-sway is an optional independent pose modifier.")
    return node


def pelvis_tilt_strength(state: Dict[str, Any]) -> str:
    """Return the selected lateral tier; old boolean tilt means normal."""
    if not state.get("pelvis_lateral_tilt", False):
        return "none"
    strength = state.get("pelvis_tilt_strength", "normal")
    return strength if strength in ("none", "mild", "normal", "strong") else "normal"


def format_pelvis_orientation(state: Dict[str, Any]) -> str:
    sag = state.get("pelvis_sagittal", "Neutral")
    sagittal_tier = state.get("pelvis_sagittal_strength", "")
    if sag in ("Tilted forward", "Tilted backward", "Pitched forward", "Pitched backward", "Pitched downward") and sagittal_tier in ("slight", "moderate", "sharp"):
        prefix = {"slight": "Slightly", "moderate": "Moderately", "sharp": "Sharply"}[sagittal_tier]
        sag = f"{prefix} {sag[0].lower() + sag[1:]}"
    if sag == "Upright" and state.get("pelvis_lateral_hike", False):
        return "Upright, hiked to the side"
    strength = pelvis_tilt_strength(state)
    if sag == "Upright" and state.get("pelvis_pose_module") == "hip-cock" and strength == "none":
        return "Upright and cocked"
    if strength == "none":
        return sag.rstrip(".")
    sitting_upright_side = state.get("root_posture") == "sitting" and sag == "Upright"
    modifier = ({"mild": "slightly ", "normal": "moderately ", "strong": "sharply "}
                if (state.get("root_posture", "standing") == "standing" and state.get("pelvis_degree_v2"))
                or sitting_upright_side
                else {"mild": "mildly ", "normal": "", "strong": "strongly "})[strength]
    joiner = " and " if sag.startswith(("Slightly tilted ", "Moderately tilted ", "Sharply tilted ")) else ", "
    return f"{sag}{joiner}{modifier}tilted to the side".rstrip(".")

# ============================================================================
# 6. PHASE 4: PURE ORTHOGONAL TAIL NODES (SECONDARY FIGURE, CAMERA TILT & PLACEMENT)
# ============================================================================

def _build_secondary_figure_node(state: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": "secondary_figure",
        "title": "Phase 4.1 — Multi-Subject & Secondary-Figure Quarantine",
        "prompt": "Is a secondary figure present in the frame?",
        "options": [
            {
                "id": "none",
                "label": "Single subject only (No secondary figure)",
                "updates": {
                    "secondary_figure_mode": "none",
                    "secondary_figure_clause": "",
                },
            },
            {
                "id": "rule_a_already_in_prop",
                "label": "Rule A — Figure already selected as support in the pose (adds no separate caption text)",
                "updates": {
                    "secondary_figure_mode": "rule_a",
                    "secondary_figure_clause": "",
                },
            },
            {
                "id": "rule_a_braced_on_figure",
                "label": "Rule A — Primary model braced on support figure (', with the hands braced on the figure')",
                "updates": {
                    "secondary_figure_mode": "rule_a",
                    "secondary_figure_clause": ", with the hands braced on the figure",
                },
            },
            {
                "id": "rule_a_one_hand_braced_on_figure",
                "label": "Rule A — Primary model braced with one hand on figure (', with one hand braced on the figure')",
                "updates": {
                    "secondary_figure_mode": "rule_a",
                    "secondary_figure_clause": ", with one hand braced on the figure",
                },
            },
            {
                "id": "rule_b_custom",
                "label": "Rule B — Contrasting secondary figure (Select posture adjective, spatial slot, and attachment zone next)",
                "updates": {
                    "secondary_figure_mode": "rule_b",
                },
            },
        ],
    }


def _build_secondary_figure_rule_b_detail_node(state: Dict[str, Any]) -> Dict[str, Any]:
    presets = [
        ("bg_behind_hips", ", with a background figure behind the hips"),
        ("upright_bg_behind_hips", ", with an upright background figure behind the hips"),
        ("upright_bg_behind_torso", ", with an upright background figure behind the torso"),
        ("seated_bg_behind_hips", ", with a seated background figure behind the hips"),
        ("reclining_lower_beneath_hips", ", with a reclining lower figure behind the hips"),
        ("fg_in_front_of_hips", ", with a foreground figure in front of the hips"),
        ("fg_between_legs", ", with a foreground figure between the legs"),
        ("lower_between_legs", ", with a lower figure between the legs"),
        ("left_beside_torso", ", with a left figure beside the torso"),
        ("right_beside_torso", ", with a right figure beside the torso"),
        ("upright_left_beside_hips", ", with an upright left figure beside the hips"),
        ("upright_right_beside_hips", ", with an upright right figure beside the hips"),
        ("fg_in_front_of_head", ", with a foreground figure in front of the head"),
    ]
    return {
        "id": "secondary_figure_detail",
        "title": "Phase 4.1b — Secondary Figure Rule B Clause",
        "prompt": "Select the pre-bound attributive adjective + spatial slot + macro-zone attachment point:",
        "options": [
            {
                "id": pid,
                "label": clause,
                "updates": {"secondary_figure_clause": clause},
            }
            for pid, clause in presets
        ],
    }


def _build_camera_tilt_direction_node(state: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": "camera_tilt_direction",
        "title": "Phase 4.2 — Camera Tilt Direction",
        "prompt": "Select the camera tilt direction (None assumes an upright camera):",
        "options": [
            {
                "id": "none",
                "label": "None — Upright camera (No tilt clause)",
                "updates": {
                    "camera_tilt_direction": "none",
                    "camera_tilt_strength": "normal",
                    "camera_tilt_clause": "",
                },
            },
            {
                "id": "dutch_clockwise",
                "label": "Dutch angle clockwise",
                "updates": {
                    "camera_tilt_direction": "clockwise",
                    "camera_tilt_strength": "normal",
                    "camera_tilt_clause": "Dutch angle clockwise",
                },
            },
            {
                "id": "dutch_counterclockwise",
                "label": "Dutch angle counterclockwise",
                "updates": {
                    "camera_tilt_direction": "counterclockwise",
                    "camera_tilt_strength": "normal",
                    "camera_tilt_clause": "Dutch angle counterclockwise",
                },
            },
        ],
    }


def _build_camera_tilt_strength_node(state: Dict[str, Any]) -> Dict[str, Any]:
    direction = state.get("camera_tilt_direction", "clockwise")
    if direction not in ("clockwise", "counterclockwise"):
        direction = "clockwise"
    return {
        "id": "camera_tilt_strength",
        "title": "Phase 4.2b — Camera Tilt Strength Tier",
        "prompt": f"Select the strength tier for the dutch angle {direction}:",
        "options": [
            {
                "id": "mild",
                "label": f"Mild — 'Mild dutch angle {direction}'",
                "updates": {
                    "camera_tilt_strength": "mild",
                    "camera_tilt_clause": f"Mild dutch angle {direction}",
                },
            },
            {
                "id": "normal",
                "label": f"Normal (silent) — 'Dutch angle {direction}' (No strength word)",
                "updates": {
                    "camera_tilt_strength": "normal",
                    "camera_tilt_clause": f"Dutch angle {direction}",
                },
            },
            {
                "id": "strong",
                "label": f"Strong — 'Strong dutch angle {direction}'",
                "updates": {
                    "camera_tilt_strength": "strong",
                    "camera_tilt_clause": f"Strong dutch angle {direction}",
                },
            },
        ],
    }


def _build_composition_placement_node(state: Dict[str, Any]) -> Dict[str, Any]:
    rule_b_active = state.get("secondary_figure_mode") == "rule_b"
    options: List[Dict[str, Any]] = []

    if not rule_b_active:
        options.append(
            {
                "id": "centered",
                "label": "Centered in the frame (No off-center clause)",
                "updates": {"off_center_slot": ""},
            }
        )

    shifts = [
        ("left", "and off-center to the left"),
        ("right", "and off-center to the right"),
        ("top", "and off-center to the top"),
        ("bottom", "and off-center to the bottom"),
        ("top-left", "and off-center to the top-left"),
        ("top-right", "and off-center to the top-right"),
        ("bottom-left", "and off-center to the bottom-left"),
        ("bottom-right", "and off-center to the bottom-right"),
    ]
    for slot_id, label in shifts:
        options.append(
            {
                "id": f"off_center_{slot_id}",
                "label": label,
                "updates": {"off_center_slot": slot_id},
            }
        )

    return {
        "id": "composition_placement",
        "title": "Phase 4.3 — Canvas Placement (Centered vs. Off-Center)",
        "prompt": "Select the primary model's 2D canvas placement (off-center mandatory when Secondary Figure Rule B is active):",
        "options": options,
    }



def _order_standing_archetypes(options: List[Dict[str, Any]], generic: Set[str]) -> List[Dict[str, Any]]:
    """Put named poses first and clear modifiers from a previous selection."""
    for opt in options:
        updates = opt["updates"]
        updates.setdefault("standing_hip_cock", False)
        updates.setdefault("standing_wall_braced", False)
        updates.setdefault("standing_lift_thigh", "")
        updates.setdefault("standing_lift_knee_bend", "")
        updates.setdefault("standing_pelvis_posthoc", True)
        updates.setdefault("standing_side_sway_shift_tier", "none")
        updates.setdefault("standing_side_sway_flow", False)
        updates.setdefault("standing_side_sway_shift_side", "")
        updates.setdefault("standing_toe_in_combo", False)
        updates.setdefault("standing_distal_inward", "none")
        updates.setdefault("standing_distal_outward", "none")
        updates.setdefault("standing_distal_splayed", False)
        updates.setdefault("standing_distal_angle_tier", "normal")
        updates.setdefault("standing_toes_propped", "none")
        updates.setdefault("standing_lifted_foot", "none")
        updates.setdefault("standing_lift_height_active", False)
        updates.setdefault("standing_lift_height", "")
        updates.setdefault("standing_base_lift_tier", "")
        updates.setdefault("standing_step_knee_active", False)
        updates.setdefault("standing_step_knee_bend", "")
        updates.setdefault("standing_thigh_cross_knee_active", False)
        updates.setdefault("standing_thigh_cross_knee_bend", "")
        updates.setdefault("standing_cross_tier_active", False)
        updates.setdefault("standing_cross_tier", "")
        updates.setdefault("standing_thigh_contact_active", False)
        updates.setdefault("standing_thigh_contact", "")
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
        updates.setdefault("standing_stagger_active", False)
        updates.setdefault("standing_stagger_tier", "")
        updates.setdefault("standing_stagger_side", "")
        updates.setdefault("standing_split_tier", "")
        updates.setdefault("standing_split_bend_active", False)
        updates.setdefault("standing_split_bend", "")
        updates.setdefault("standing_split_raised_bend", "")
        updates.setdefault("standing_split_torso_active", False)
        updates.setdefault("standing_split_torso_direction", "")
        updates.setdefault("standing_leg_degree_v2", False)
        updates.setdefault("standing_bend_degree_v2", "")
        updates.setdefault("standing_step_distance_v2", "")
        updates.setdefault("standing_base_lift_degree_v2", False)
        updates.setdefault("standing_distal_degree_v2", False)
        updates.setdefault("standing_lift_degree_v2", False)
        updates.setdefault("crossed_legs_modifier", "")
        updates.setdefault("standing_trailing_leg_clause", "")
        updates.setdefault("standing_foot_stance_clause", "")
        updates.setdefault("skip_standing_foot_stance", False)
        updates.setdefault("_standing_module_next", "")
    return sorted(options, key=lambda opt: opt["id"] in generic)


def _standing_hip_hike_option(vis: Dict[str, Any]) -> Dict[str, Any]:
    """Name the pose without assuming leg geometry or a pelvis selection."""
    mode = ("legless" if vis["legs_visible"] == "none" else
            "same_mode_or_neutral" if vis["knees_visible"] else "thigh_up_uncrossed")
    return {
        "id": "standing_hip_hike",
        "label": "Standing in a hip-hike pose",
        "updates": {
            "pose_archetype": "standing_hip_hike", "standing_mode": mode,
            "standing_hip_cock": False, "standing_toe_in_combo": False,
            "crossed_legs_modifier": "", "standing_leg_clause": "",
            "standing_trailing_leg_clause": "", "standing_foot_stance_clause": "",
            "skip_standing_foot_stance": False, "_silenced_leg_config": True,
        },
    }


def _standing_split_option() -> Dict[str, Any]:
    return {"id": "standing_split", "label": "Standing split pose (choose the raised leg position and supporting leg bend)",
            "updates": {"pose_archetype": "standing_split", "standing_mode": "standing_split",
                        "standing_leg_clause": "", "skip_standing_foot_stance": True}}


def _standing_l_split_option() -> Dict[str, Any]:
    return {"id": "standing_l_split", "label": "Standing L-split pose (leg raised sideways; choose its angle and supporting leg bend)",
            "updates": {"pose_archetype": "standing_l_split", "standing_mode": "standing_l_split",
                        "standing_leg_clause": "", "skip_standing_foot_stance": True}}


def _standing_flush_wall_lean_option() -> Dict[str, Any]:
    return {"id": "standing_flush_wall_lean", "label": "Flush lean against the wall",
            "description": "The back and hips rest flush against the wall; choose visible leg details independently.",
            "updates": {"pose_archetype": "standing_flush_wall_lean", "standing_mode": "flush_wall_lean",
                        "standing_hip_cock": False, "standing_leg_clause": "", "standing_flush_knee_bend": ""}}


def _build_standing_archetype_node(state: Dict[str, Any]) -> Dict[str, Any]:
    vis = compute_visibility_flags(state)
    legs_vis = vis["legs_visible"]
    knees_vis = vis["knees_visible"]
    feet_vis = vis["feet_visible"]
    framing = state.get("primary_framing", "Full-body framing")

    # Case 1: 100% of legs unseen / occluded / Hip-up / Waist-up / Macro Hip-cropped
    if legs_vis == "none":
        options = [
            {
                "id": "standing_legless_base",
                "label": "Standing (Waist-up / Hip-up crop; explicit arm placement unlocked next)",
                "updates": {
                    "pose_archetype": "standing_base",
                    "standing_mode": "legless",
                },
            },
            {
                "id": "standing_glute_shelf",
                "label": "Standing in a glute-shelf pose (Steep overhead head-end view with legs 100% self-occluded behind pelvis)",
                "updates": {
                    "pose_archetype": "standing_glute_shelf",
                    "standing_mode": "glute_shelf",
                    "torso_base_pitch": "Upright",
                    "torso_arched": True,
                    "pelvis_sagittal": "Tilted forward",
                },
            },
            {
                "id": "standing_slab_pressed",
                "label": "Standing, with the inner thighs pressed together (Hip-cropped macro slab)",
                "updates": {
                    "pose_archetype": "standing_macro_slab",
                    "standing_mode": "macro_slab",
                    "macro_inner_thigh_state": ", with the inner thighs pressed together",
                },
            },
            {
                "id": "standing_slab_parted",
                "label": "Standing, with the inner thighs parted (Hip-cropped macro slab)",
                "updates": {
                    "pose_archetype": "standing_macro_slab",
                    "standing_mode": "macro_slab",
                    "macro_inner_thigh_state": ", with the inner thighs parted",
                },
            },
            {
                "id": "standing_slab_fully_parted",
                "label": "Standing, with the inner thighs fully parted (Hip-cropped macro slab)",
                "updates": {
                    "pose_archetype": "standing_macro_slab",
                    "standing_mode": "macro_slab",
                    "macro_inner_thigh_state": ", with the inner thighs fully parted",
                },
            },
        ]
        if vis["pelvis_visible"]:
            options.insert(0, _standing_flush_wall_lean_option())
            options.insert(0, _standing_hip_hike_option(vis))
            if framing == "Hip-up framing":
                # The label is an explicit classification of the visible pose,
                # not evidence of unseen knees, feet, or thigh mechanics.
                knee_pop = {"id": "standing_knee_pop", "label": "Standing in a knee-pop pose (Hip-up: select only when the pose is recognizable)",
                            "updates": {"pose_archetype": "standing_knee_pop", "standing_mode": "legless",
                                        "standing_hip_cock": False, "standing_leg_clause": "", "_silenced_leg_config": True}}
                options.insert(1, _order_standing_archetypes([knee_pop], set())[0])
        return {
            "id": "standing_archetype",
            "title": "Phase 2 (Standing) — Leg-Occluded / Cropped Archetype",
            "prompt": f"Framing is '{framing}' (legs_visible='none'). Select the standing archetype:",
            "options": options,
        }

    # Case 2: Thigh-up framing (knees and lower legs cropped out — Vertical Modularity Cascade active)
    if not knees_vis:
        options = [
            {
                "id": "standing_thigh_up_base",
                "label": "Standing (vertical, abducted, staggered, or forward-pitched thigh)",
                "updates": {
                    "pose_archetype": "standing_base",
                    "standing_mode": "thigh_up_uncrossed",
                    "standing_hip_cock": False,
                },
            },
            {
                "id": "standing_thigh_up_hip_cock",
                "label": "Standing in a hip-cock pose (Laterally tilted pelvis; vertical, staggered, or forward/upward-pitched thigh — generic fallback for semi-crouch/front-step or ambiguous forward-thigh poses)",
                "updates": {
                    "pose_archetype": "standing_hip_cock",
                    "standing_mode": "thigh_up_uncrossed",
                    "standing_hip_cock": True,
                },
            },
            {
                "id": "standing_thigh_up_side_sway_hip_cock",
                "label": "Standing in a side-sway hip-cock pose (Unlocked in Thigh-up framing: pelvis tilted laterally over one vertical leg while opposite leg angles outward)",
                "updates": {
                    "pose_archetype": "standing_side_sway_hip_cock",
                    "standing_mode": "side_sway",
                    "standing_hip_cock": True,
                },
            },
            {
                "id": "standing_thigh_up_thighs_crossed",
                "label": "Standing in a thigh-cross pose or thigh-squeeze (thighs crossed or pressed together)",
                "updates": {
                    "pose_archetype": "standing_thighs_crossed",
                    "standing_mode": "thigh_up_crossed",
                    "standing_hip_cock": False,
                },
            },
        ]
        options.extend([
            _standing_split_option(),
            _standing_l_split_option(),
            {
                "id": "standing_hip_dip_straddle",
                "label": "Standing in a hip-dip straddle pose (hips lowered, legs spread; knees cropped)",
                "updates": {"pose_archetype": "standing_hip_dip_straddle", "standing_mode": "hip_dip_straddle", "standing_leg_clause": ""},
            },
            {
                "id": "standing_leg_lift",
                "label": "Standing in a leg-lift pose (visible raised thigh; knees and shins cropped)",
                "updates": {"pose_archetype": "standing_leg_lift", "standing_mode": "leg_lift", "standing_leg_clause": ""},
            },
            {
                "id": "standing_thigh_up_side_step",
                "label": "Standing in a side-step pose (one thigh stepped outward; knees cropped)",
                "updates": {"pose_archetype": "standing_side_step", "standing_mode": "side_step", "standing_hip_cock": False},
            },
            {
                "id": "standing_thigh_up_side_step_hip_cock",
                "label": "Standing in a side-step hip-cock pose (one thigh stepped outward; knees cropped)",
                "updates": {"pose_archetype": "standing_side_step_hip_cock", "standing_mode": "side_step", "standing_hip_cock": True},
            },
            {
                "id": "standing_thigh_up_side_sway",
                "label": "Standing in a side-sway pose (one thigh vertical, the other angled outward)",
                "updates": {"pose_archetype": "standing_side_sway", "standing_mode": "side_sway", "standing_hip_cock": False},
            },
            {
                "id": "standing_thigh_up_thigh_squeeze",
                "label": "Standing in a thigh-squeeze pose (upper thighs pressed together; knees cropped)",
                "updates": {"pose_archetype": "standing_thigh_squeeze", "standing_mode": "thigh_squeeze_cropped", "standing_hip_cock": False},
            },
            {
                "id": "standing_thigh_up_thigh_squeeze_hip_cock",
                "label": "Standing in a thigh-squeeze hip-cock pose (upper thighs pressed together; knees cropped)",
                "updates": {"pose_archetype": "standing_thigh_squeeze_hip_cock", "standing_mode": "thigh_squeeze_cropped", "standing_hip_cock": True},
            },
        ])
        options.append(_standing_hip_hike_option(vis))
        options.append({"id": "standing_knee_pop", "label": "Standing in a knee-pop [hip-cock] pose (one thigh vertical, the other angled forward or outward; knees cropped)",
                        "updates": {"pose_archetype": "standing_knee_pop", "standing_mode": "knee_pop", "standing_hip_cock": False}})
        if vis["pelvis_visible"]: options.append(_standing_flush_wall_lean_option())
        # Named modules precede generic standing and ordinary leg choices.
        generic = {"standing_thigh_up_base", "standing_thigh_up_hip_cock"}
        options = _order_standing_archetypes(options, generic)
        return {
            "id": "standing_archetype",
            "title": "Phase 2 (Standing) — Thigh-Up Cascade Archetype",
            "prompt": "Knees and shins are cropped out. Select the valid Core/Root standing archetype:",
            "options": options,
        }

    # Case 3: Full-body, Ankle-up, or Knee-up framing (Knees visible — Full Leaf Resolution)
    options = [
        {
            "id": "standing_neutral",
            "label": "Standing (Standard upright or forward-hinged unarched standing pose)",
            "updates": {
                "pose_archetype": "standing_base",
                "standing_mode": "same_mode_or_neutral",
                "standing_hip_cock": False,
            },
        },
        {
            "id": "standing_hip_cock",
            "label": "Standing in a hip-cock pose (Same-mode vertical/staggered legs or partial thigh overlap with inward-rotated rear knee tuck)",
            "updates": {
                "pose_archetype": "standing_hip_cock",
                "standing_mode": "hip_cock_base",
                "standing_hip_cock": True,
            },
        },
        {
            "id": "standing_power_stance",
            "label": "Standing in a power-stance pose (Centered level pelvis over straight, bilaterally abducted wide A-frame legs)",
            "updates": {
                "pose_archetype": "standing_power_stance",
                "standing_mode": "power_stance",
                "standing_hip_cock": False,
            },
        },
        {
            "id": "standing_semi_crouch",
            "label": "Standing in a semi-crouch [hip-cock] pose (Both knees bent in same mode with thighs angled forward)",
            "updates": {
                "pose_archetype": "standing_semi_crouch",
                "standing_mode": "semi_crouch",
            },
        },
        {
            "id": "standing_hip_dip_straddle",
            "label": "Standing in a hip-dip straddle pose (hips lowered, both knees bent, legs spread)",
            "updates": {
                "pose_archetype": "standing_hip_dip_straddle",
                "standing_mode": "hip_dip_straddle",
                "standing_leg_clause": "",
            },
        },
        {
            "id": "standing_knee_pop",
            "label": "Standing in a knee-pop [hip-cock] pose (Stationary in-place knee-pop: one leg straight & vertical, other bent with thigh angled forward/outward)",
            "updates": {
                "pose_archetype": "standing_knee_pop",
                "standing_mode": "knee_pop",
            },
        },
        {
            "id": "standing_front_brace",
            "label": "Standing in a front-brace [hip-cock] pose (One leg straight & vertical in front, other bent at knee with thigh vertical and shin angled backward)",
            "updates": {
                "pose_archetype": "standing_front_brace",
                "standing_mode": "front_brace",
            },
        },
        {
            "id": "standing_side_sway_hip_cock",
            "label": "Standing in a side-sway hip-cock pose (Both legs straight: one vertical under cocked hip, other angled outward)",
            "updates": {
                "pose_archetype": "standing_side_sway_hip_cock",
                "standing_mode": "side_sway",
                "standing_hip_cock": True,
            },
        },
        {
            "id": "standing_thigh_squeeze_hip_cock",
            "label": "Standing in a thigh-squeeze hip-cock pose (3/4 view: upper thighs pressed together, near leg straight & vertical, far leg bent with thigh angled forward & knee angled inward)",
            "updates": {
                "pose_archetype": "standing_thigh_squeeze_hip_cock",
                "standing_mode": "thigh_squeeze",
                "standing_hip_cock": True,
                "standing_toe_in_combo": False,
                "crossed_legs_modifier": "",
                "standing_trailing_leg_clause": "",
                "standing_foot_stance_clause": "",
                "skip_standing_foot_stance": False,
            },
        },
        _standing_split_option(),
        _standing_l_split_option(),
        {
            "id": "standing_leg_lift",
            "label": ("Standing in a leg-lift pose (choose a raised or raised-high thigh next)"
                      if state.get("secondary_crop") == "lower_legs_cropped"
                      else "Standing in a foot-lift or leg-lift pose (choose foot, shin, or thigh lift next)"),
            "updates": {
                "pose_archetype": "standing_leg_lift",
                "standing_mode": "leg_lift",
                "standing_leg_clause": "",
            },
        },
        {
            "id": "standing_propped_surface",
            "label": "Standing with one [knee / foot] on a [raised surface / block] [in a bent-over glute-arch pose]",
            "updates": {
                "pose_archetype": "standing_propped_surface",
                "standing_mode": "propped_surface",
            },
        },
        {
            "id": "standing_glute_pop",
            "label": "Standing in a glute-pop pose (Rear/angled-rear forward-hinged arched torso + Stationary Knee-Pop split-leg stance)",
            "updates": {
                "pose_archetype": "standing_glute_pop",
                "standing_mode": "glute_pop",
                "torso_arched": True,
            },
        },
        {
            "id": "standing_bent_over_glute_arch",
            "label": "Standing in a bent-over glute-arch pose (Rear/angled-rear forward-hinged or 90° horizontal arched torso over same-mode or 90°-horizontal knee-pop legs)",
            "updates": {
                "pose_archetype": "standing_bent_over_glute_arch",
                "standing_mode": "bent_over_glute_arch",
                "torso_arched": True,
            },
        },
        {
            "id": "standing_crossed_or_knee_cross",
            "label": "Standing Crossed-Leg / Cross-Step / Knee-Cross Regimes (Regime 4)",
            "updates": {
                "pose_archetype": "standing_crossed_group",
                "standing_mode": "crossed_regime_4",
            },
        },
        {
            "id": "standing_single_leg_occluded",
            "label": "Standing with Single-Leg Occlusion ('The [near / left / right] leg is...')",
            "updates": {
                "pose_archetype": "standing_base",
                "standing_mode": "single_leg_occluded",
            },
        },
    ]

    if feet_vis or framing in ("Full-body framing", "Ankle-up framing"):
        options.insert(
            7,
            {
                "id": "standing_front_step",
                "label": "Standing in a front-step [hip-cock] pose (Distal foot visibly stepped forward ahead of supporting foot without scissoring)",
                "updates": {
                    "pose_archetype": "standing_front_step",
                    "standing_mode": "front_step",
                },
            },
        )
        options.insert(
            8,
            {
                "id": "standing_side_step_hip_cock",
                "label": "Standing in a side-step hip-cock pose (one leg stepped outward, straight or bent)",
                "updates": {
                    "pose_archetype": "standing_side_step_hip_cock",
                    "standing_mode": "side_step",
                    "standing_hip_cock": True,
                },
            },
        )

    if not (feet_vis or framing in ("Full-body framing", "Ankle-up framing")):
        # Knee-up crops retain visible knee bend even though the feet are cut off.
        options.append({
            "id": "standing_side_step_hip_cock",
            "label": "Standing in a side-step hip-cock pose (one leg stepped outward, straight or bent)",
            "updates": {"pose_archetype": "standing_side_step_hip_cock", "standing_mode": "side_step", "standing_hip_cock": True},
        })

    # Each of these geometries can also be selected without hip-cock. Keep
    # the existing hip-cock IDs so saved annotations continue to compile.
    options.extend([
        {
            "id": "standing_side_sway",
            "label": "Standing in a side-sway pose (one leg vertical, the other angled outward)",
            "updates": {"pose_archetype": "standing_side_sway", "standing_mode": "side_sway", "standing_hip_cock": False},
        },
        {
            "id": "standing_thigh_squeeze",
            "label": "Standing in a thigh-squeeze pose (upper thighs pressed together)",
            "updates": {"pose_archetype": "standing_thigh_squeeze", "standing_mode": "thigh_squeeze", "standing_hip_cock": False,
                        "standing_toe_in_combo": False, "crossed_legs_modifier": "", "standing_trailing_leg_clause": "",
                        "standing_foot_stance_clause": "", "skip_standing_foot_stance": False},
        },
    ])
    options.append({
        "id": "standing_side_step",
        "label": "Standing in a side-step pose (one leg stepped outward, straight or bent)",
        "updates": {"pose_archetype": "standing_side_step", "standing_mode": "side_step", "standing_hip_cock": False},
    })
    options.append(_standing_hip_hike_option(vis))
    if _standing_cross_uses_thigh_module(state):
        options.append({
            "id": "standing_thigh_up_thighs_crossed",
            "label": "Standing in a thigh-cross pose (lower legs cropped; choose the crossed thigh next)",
            "updates": {"pose_archetype": "standing_thighs_crossed", "standing_mode": "thigh_up_crossed",
                        "standing_hip_cock": False},
        })
    generic = {"standing_neutral", "standing_hip_cock", "standing_single_leg_occluded"}
    if vis["pelvis_visible"]: options.append(_standing_flush_wall_lean_option())
    options = _order_standing_archetypes(options, generic)
    return {
        "id": "standing_archetype",
        "title": "Phase 2 (Standing) — Modular Pose Archetype",
        "prompt": "Select the standing pose archetype and mechanical regime:",
        "options": options,
    }


def _build_standing_hip_cock_toggle_node(state: Dict[str, Any]) -> Dict[str, Any]:
    mode = state.get("standing_mode", "")
    feet_vis = compute_visibility_flags(state)["feet_visible"]
    options: List[Dict[str, Any]] = []

    if mode == "crossed_regime_4" and state.get("pose_archetype") == "standing_cross_step":
        # The cross-step geometry is selected once. Preserve the independent
        # hip-cock classification without duplicating every leg choice.
        name = "Soft thigh press" if _standing_soft_thigh_press(state) else "Cross-step"
        options = [
            {"id": "level_pelvis_no_hip_cock", "label": f"{name} without hip-cock",
             "updates": {"standing_hip_cock": False}},
            {"id": "with_hip_cock", "label": f"{name} with hip-cock",
             "updates": {"standing_hip_cock": True}},
        ]
    elif mode in ("toe_in_vertical", "semi_crouch", "knee_bend", "knee_pop", "front_brace", "front_step", "leg_lift", "knee_lift", "hip_dip_straddle"):
        options.append(
            {
                "id": "level_pelvis_no_hip_cock",
                "label": "Laterally level pelvis (No 'hip-cock' token)",
                "updates": {"standing_hip_cock": False, "standing_toe_in_combo": (mode == "toe_in_vertical")},
            }
        )
        options.append(
            {
                "id": "with_hip_cock",
                "label": "Paired with lateral pelvic tilt / contrapposto S-curve (Adds 'hip-cock' to Slot 3)",
                "updates": {"standing_hip_cock": True, "standing_toe_in_combo": (mode == "toe_in_vertical")},
            }
        )
        if feet_vis and mode in ("semi_crouch", "knee_bend", "knee_pop"):
            options.append(
                {
                    "id": "toe_in_combo_no_hip_cock",
                    "label": f"Combined with inward-rotated feet: Standing in a {('semi-crouch' if mode == 'knee_bend' else mode.replace('_', '-'))} toe-in pose",
                    "updates": {"standing_hip_cock": False, "standing_toe_in_combo": True},
                }
            )
            options.append(
                {
                    "id": "toe_in_combo_with_hip_cock",
                    "label": f"Combined with inward-rotated feet + hip-cock: Standing in a {('semi-crouch' if mode == 'knee_bend' else mode.replace('_', '-'))} toe-in hip-cock pose",
                    "updates": {"standing_hip_cock": True, "standing_toe_in_combo": True},
                }
            )
    elif mode in ("power_stance", "side_sway"):
        is_hc = mode == "side_sway"
        options.append(
            {
                "id": "standard_no_toe_in",
                "label": "Standard foot alignment (No 'toe-in' token)",
                "updates": {"standing_hip_cock": is_hc, "standing_toe_in_combo": False},
            }
        )
        if feet_vis:
            options.append(
                {
                    "id": "with_toe_in_combo",
                    "label": "Grounded feet rotated inward (Adds 'toe-in' module and inward foot clause)",
                    "updates": {"standing_hip_cock": is_hc, "standing_toe_in_combo": True},
                }
            )

    if state.get("root_posture", "standing") == "standing":
        options = [o for o in options if o["id"] not in ("toe_in_combo_no_hip_cock", "toe_in_combo_with_hip_cock", "with_toe_in_combo")]
        for option in options:
            option["updates"]["standing_toe_in_combo"] = False
            if option["id"] == "standard_no_toe_in":
                option["label"] = "Standard foot alignment"
    return {
        "id": "standing_hip_cock_toggle",
        "title": "Phase 2 (Standing) — Slot 2 / Slot 3 Module Combination (toe-in & hip-cock)",
        "prompt": "Select whether 'hip-cock' and/or additive 'toe-in' modules are active:",
        "options": options,
    }


def _assume_linear_standing_thighs_vertical(clause: str, trailing: str = "") -> str:
    """Omit the shared vertical axis only for canonical matching-leg stances.

    Keep asymmetrical placements, independent lateral angles, and custom
    descriptions intact; a trailing leg clause can make a bilateral pose mixed.
    """
    if trailing:
        return clause
    match = re.fullmatch(
        r"(The legs are (?:held together|loosely held together|at hip width|spread apart|spread wide apart)"
        r"(?: and straight| and slightly bent)?), with the thighs vertical"
        r"( and the knees angled inward| and angled outward)?(\.)?", clause)
    if not match:
        return clause
    detail = {" and the knees angled inward": ", with the knees angled inward",
              " and angled outward": ", with the thighs angled outward"}.get(match[2], "")
    return f"{match[1]}{detail}{match[3] or ''}"


def _assumptive_standing_leg_clause(state: Dict[str, Any], clause: str, trailing: str) -> Tuple[str, str]:
    """Shorten only canonical mechanics that the selected named pose encodes.

    Exact matching keeps custom clauses and other archetypes intact. It also
    renders saved records consistently without mutating their stored state.
    """
    if state.get("root_posture", "standing") != "standing":
        return clause, trailing
    # Normalize only exact older thigh-crop standing selections; preserve
    # custom clauses, sagittal staggers, steps and non-standing postures.
    side = r"(?:left|right|near|far|lower|upper)"
    legacy_shift = re.fullmatch(rf"The legs are at hip width, with the ({side}) leg shifted (to the side|forward)(\.)?", clause)
    if legacy_shift:
        wording = "shifted outward" if legacy_shift[2] == "to the side" else "angled forward"
        clause = f"The legs are at hip width, with the {legacy_shift[1]} leg {wording}{legacy_shift[3] or ''}"
    simplified = _assume_linear_standing_thighs_vertical(clause, trailing)
    if simplified != clause:
        return simplified, trailing
    arch = state.get("pose_archetype", "")
    opposite = {"left": "right", "right": "left", "near": "far", "far": "near", "lower": "upper", "upper": "lower"}
    text = clause.rstrip(".")
    match = None
    result = None
    if arch == "standing_power_stance":
        # Recognize both the original long form and the earlier assumed-short
        # form, without changing custom details or other standing archetypes.
        match = re.fullmatch(r"The legs are (spread apart|spread wide apart)(?: and straight(?:, with the thighs angled outward)?)?", text)
        if match and (not trailing or ", with the thighs angled outward" in text):
            straight = " and straight" if compute_visibility_flags(state)["knees_visible"] else ""
            result = f"The legs are {match[1]}{straight}"
    elif arch == "standing_knee_pop" and not compute_visibility_flags(state)["knees_visible"]:
        width = r"(?:held together|loosely held together|at hip width|spread apart|spread wide apart)"
        long = re.fullmatch(rf"The legs are ({width}), with (?:the ({side})|one) leg straight and vertical, and (?:the ({side})|the other) leg (?:slightly bent|bent) at the knee with the thigh angled (forward|outward)(?: and the knee angled inward)?", text)
        short = re.fullmatch(rf"The legs are ({width}), with (?:the ({side})|one) knee (?:slightly bent|bent) and the thigh angled (forward|outward)(?: and the knee angled inward)?", text)
        if long and ((long[2] and long[3] and opposite[long[2]] == long[3]) or (not long[2] and not long[3])):
            support = f"the {long[2]}" if long[2] else "one"
            active = f"the {long[3]}" if long[3] else "the other"
            result = f"The legs are {long[1]}, with {support} thigh vertical and {active} thigh angled {long[4]}"
        elif short:
            active = f"the {short[2]}" if short[2] else "one"
            result = f"The legs are {short[1]}, with {active} thigh angled {short[3]}"
    elif arch in ("standing_knee_pop",):
        match = re.fullmatch(rf"The legs are (.*?), with the ({side}) leg straight and vertical, and the ({side}) leg (slightly bent|bent) at the knee with the thigh angled (forward|outward)( and the knee angled inward)?", text)
        if match and opposite[match[2]] == match[3]:
            result = f"The legs are {match[1]}, with the {match[3]} knee {match[4]} and the thigh angled {match[5]}{match[6] or ''}"
    elif arch == "standing_front_step":
        # Older generated front-steps explicitly named the supporting leg.
        # It is implied by the pose: suppress only that exact redundant clause,
        # without changing custom descriptions or the stored workspace.
        width = r"(?:held together|loosely held together|at hip width|spread apart|spread wide apart)"
        match = re.fullmatch(rf"The legs are {width}, with (?:the ({side})|one) leg stepped (?:far )?forward and (?:slightly bent|bent) at the knee with the thigh angled forward", text)
        if match:
            support = opposite[match[1]] if match[1] else "other"
            if trailing in (f", and the {support} leg straight and vertical", f", and the {support} leg straight and vertical."):
                return clause, ""
    elif arch == "standing_front_brace":
        match = re.fullmatch(rf"The legs are (.*?), with the ({side}) leg straight and vertical, and the ({side}) leg (slightly bent|bent) at the knee with the thigh vertical and the shin angled backward", text)
        if match and opposite[match[2]] == match[3]:
            result = f"The legs are {match[1]}, with the {match[3]} leg {match[4]} behind the {match[2]} leg"
    elif arch in ("standing_side_step", "standing_side_step_hip_cock"):
        # Migrate exact older generated long- and short-form side-steps while
        # preserving custom suffixes and the original leg-width selection.
        width = r"(?:held together|loosely held together|at hip width|spread apart|spread wide apart)"
        match = re.fullmatch(rf"The legs are ({width}), with the ({side}) leg stepped outward and (slightly bent|bent) at the knee with the thigh angled (outward|wide outward)", text)
        if match and trailing in ("", f", and the {opposite[match[2]]} leg straight and vertical"):
            degree = match[4]
        else:
            match = re.fullmatch(rf"The legs are ({width}), with the ({side}) leg stepped outward and (slightly bent|bent)(?:, with the thigh angled (wide outward))?", text)
            degree = (match[4] or "outward") if match and not trailing else None
        if match and degree:
            if compute_visibility_flags(state)["knees_visible"]:
                result = f"The legs are {match[1]}, with the {match[2]} leg stepped {degree} and {match[3]} at the knee"
            else:
                result = f"The legs are {match[1]}, with the {match[2]} thigh stepped {degree}"
            trailing = ""
        elif not trailing and not compute_visibility_flags(state)["knees_visible"]:
            # A framing change can hide the knees after a knee-visible option
            # was saved. Keep only the visible stepped thigh, for any flexion.
            match = re.fullmatch(rf"The legs are ({width}), with the ({side}) leg stepped (outward|wide outward)(?: and (?:straight|(?:slightly bent|moderately bent|sharply bent|bent) at the knee))?", text)
            if match:
                result = f"The legs are {match[1]}, with the {match[2]} thigh stepped {match[3]}"
    elif arch in ("standing_side_sway", "standing_side_sway_hip_cock") or state.get("standing_mode") == "side_sway":
        # Migrate canonical long- and short-form saved side-sway descriptions
        # without rewriting custom clauses or any non-standing posture.
        width = r"(?:at hip width|spread apart|spread wide apart)"
        match = re.fullmatch(rf"The legs are ({width})(?: and straight)?, with the ({side}) leg vertical and the ({side}) leg angled (slightly outward|outward|wide outward)", text)
        if match and opposite[match[2]] == match[3]:
            result = f"The legs are {match[1]}, with the {match[3]} leg shifted {match[4]}"
        else:
            match = re.fullmatch(rf"The legs are ({width}), with the ({side}) leg angled (slightly outward|outward|wide outward)", text)
            if match:
                result = f"The legs are {match[1]}, with the {match[2]} leg shifted {match[3]}"
    elif (arch in ("standing_thigh_squeeze", "standing_thigh_squeeze_hip_cock")
          or (arch == "standing_hip_cock" and state.get("standing_mode") == "thigh_up_crossed"
              and not compute_visibility_flags(state)["knees_visible"])):
        # The first thigh in the legacy long form is the support; the second
        # is the forward thigh squeezed over it. Do not infer hidden knees.
        match = re.fullmatch(rf"The legs are pressed together at the upper thighs, with the ({side}) thigh vertical and the ({side}) thigh angled forward", text)
        if match and opposite[match[1]] == match[2]:
            result = f"The legs are pressed together at the upper thighs, with the {match[2]} thigh squeezed over the {match[1]} thigh"
        elif arch != "standing_hip_cock":
            match = re.fullmatch(rf"The legs are pressed together at the upper thighs, with the ({side}) leg straight and vertical, and the ({side}) leg (slightly bent|bent) at the knee with the thigh angled forward and the knee angled inward", text)
            if match and opposite[match[1]] == match[2]:
                result = (f"The legs are pressed together at the upper thighs, with the {match[2]} thigh squeezed over the {match[1]} thigh"
                          f" and the {match[2]} knee {match[3]}")
            else:
                # Previous short-form saved selections still encode which knee
                # is bent, and hence which thigh is in front.
                match = re.fullmatch(rf"The legs are pressed together at the upper thighs, with the ({side}) knee (slightly bent|bent)", text)
                if match:
                    result = (f"The legs are pressed together at the upper thighs, with the {match[1]} thigh squeezed over the {opposite[match[1]]} thigh"
                              f" and the {match[1]} knee {match[2]}")
    elif arch == "standing_thighs_crossed":
        match = re.fullmatch(rf"The legs are crossed at the thighs, with the thighs vertical and the ({side}) thigh crossed in front of the ({side}) thigh", text)
        if match and opposite[match[1]] == match[2]:
            result = (f"The legs are crossed at the thighs, with the {match[2]} thigh vertical and the {match[1]} thigh angled forward"
                      f" and crossed over the {match[2]} thigh")
    elif arch in ("standing_cross_step", "standing_cross_step_hip_cock"):
        match = re.fullmatch(rf"The legs are crossed, with the ({side}) leg stepped forward, slightly bent at the knee, and crossed in front of the straight, vertical ({side}) leg", text)
        if match and opposite[match[1]] == match[2]:
            result = f"The legs are crossed, with the {match[1]} leg stepped forward across the {match[2]} leg"
    elif arch in ("standing_knee_cross", "standing_knee_cross_hip_tilt"):
        # The former knee-cross choices built a forward step into every
        # caption. Normalize exact generated records only; custom text and
        # other poses remain untouched. Preserve any recorded bend tier.
        modern = re.fullmatch(rf"(?:The ({side}) leg|One leg) is stepped forward, slightly bent, and (partially overlapping|overlapping|crossed in front of) the other knee", text)
        old_step = re.fullmatch(rf"The legs are overlapped at the thighs, with the ({side}) leg stepped forward, slightly bent at the knee, and angled inward in front of the straight ({side}) leg", text)
        old_bent = re.fullmatch(rf"The legs are overlapped at the thighs, with the ({side}) leg bent at the knee and the thigh angled forward and inward across the straight, vertical ({side}) leg", text)
        old_short = re.fullmatch(rf"The legs are overlapped at the thighs, with the ({side}) knee crossed in front of the ({side})(?: and the ({side}) leg stepped forward and slightly bent)?", text)
        if modern:
            subject = f"The {modern[1]} leg" if modern[1] else "One leg"
            overlap = {"partially overlapping": "partially overlapping the other knee",
                       "overlapping": "overlapping the other knee",
                       "crossed in front of": "overlapping the other knee from the front"}[modern[2]]
            result = f"{subject} is slightly bent at the knee, with the thigh angled forward and inward across the midline and the knee {overlap}"
        elif old_step and opposite[old_step[1]] == old_step[2]:
            result = f"The {old_step[1]} leg is slightly bent at the knee, with the thigh angled forward and inward across the midline and the knee overlapping the other knee"
        elif old_bent and opposite[old_bent[1]] == old_bent[2]:
            result = f"The {old_bent[1]} leg is bent at the knee, with the thigh angled forward and inward across the midline and the knee overlapping the other knee"
        elif old_short and opposite[old_short[1]] == old_short[2] and (not old_short[3] or old_short[3] == old_short[1]):
            if old_short[3]:
                result = f"The {old_short[1]} leg is slightly bent at the knee, with the thigh angled forward and inward across the midline and the knee overlapping the other knee from the front"
            else:
                result = f"The {old_short[1]} knee is in front of the other knee"
    return (result, trailing) if result is not None else (clause, trailing)


def _assumptive_kneeling_leg_clause(state: Dict[str, Any], clause: str) -> str:
    """Keep spacing and non-default shin/foot placement for named floor folds."""
    if state.get("root_posture") != "kneeling":
        return clause
    base = state.get("kneeling_base_text", "")
    arch = state.get("pose_archetype", "")
    side = r"(?:left|right|near|far|lower|upper)"
    text = clause.rstrip(".")
    match = None
    if arch == "kneeling_w_sit" and "W-sit pose" in base:
        match = re.fullmatch(r"The legs are (.*?) in a W-sit, tightly folded along the ground with the shins splayed outward beside the hips", text)
        if match:
            return f"The legs are {match[1]}"
        match = re.fullmatch(r"The legs are (.*?) in a W-sit, bent along the ground with the shins angled (backward|inward) behind the hips, with the feet (wide apart|at hip width|close together)", text)
        if match:
            return f"The legs are {match[1]}, with the shins angled {match[2]} behind the hips and the feet {match[3]}"
        match = re.fullmatch(rf"The ({side}) leg is in a W-sit, tightly folded along the ground with the shin splayed outward beside the hip", text)
    elif arch in ("kneeling_heel_sit", "kneeling_birds_eye_heel_sit") and "heel-sit pose" in base:
        match = re.fullmatch(r"The legs are (.*?) in a heel-sit, tightly folded along the ground with the heels directly under the glutes", text)
        if match:
            return f"The legs are {match[1]}"
        match = re.fullmatch(rf"The ({side}) leg is in a heel-sit, tightly folded along the ground with the heel directly under the glutes", text)
    elif arch in ("kneeling_heel_hover", "kneeling_birds_eye_heel_hover") and "heel-hover pose" in base:
        match = re.fullmatch(r"The legs are (.*?) in a heel-hover, folded along the ground with the glutes hovering above the heels", text)
        if match:
            return f"The legs are {match[1]}"
        match = re.fullmatch(rf"The ({side}) leg is in a heel-hover, folded along the ground with the glutes hovering above the heel", text)
    if match:
        return f"Only the {match[1]} leg is visible"
    return clause


def _standing_cross_uses_thigh_module(state: Dict[str, Any]) -> bool:
    """A step cannot be observed once both lower legs are cropped at the knee."""
    vis = compute_visibility_flags(state)
    if state.get("root_posture", "standing") != "standing" or vis["legs_visible"] == "none":
        return False
    framing = state.get("primary_framing", "Full-body framing")
    return (framing in ("Knee-up framing", "Knee-cropped framing", "Foreshortened knee-cropped framing",
                        "Thigh-up framing", "Thigh-cropped framing", "Foreshortened thigh-cropped framing")
            or state.get("secondary_crop") == "lower_legs_cropped" or not vis["knees_visible"])


def _standing_cross_compile_state(state: Dict[str, Any]) -> Dict[str, Any]:
    """Project saved cross-step/high thigh-scissor choices to visible thigh geometry.

    Do not mutate saved choices or treat arbitrary crossed legs, knee-crosses,
    ankle scissors, and custom captions as evidence of a cross-step.
    """
    if not _standing_cross_uses_thigh_module(state):
        return state
    arch = state.get("pose_archetype", "")
    text = state.get("standing_leg_clause", "").rstrip(".")
    side = r"(?:left|right|near|far|upper|lower)"
    opposite = {"left": "right", "right": "left", "near": "far", "far": "near", "upper": "lower", "lower": "upper"}
    match = None
    if arch in ("standing_cross_step", "standing_cross_step_hip_cock"):
        match = re.fullmatch(rf"The legs are crossed, with the ({side}) leg stepped forward(?:, slightly bent at the knee, and crossed in front of the straight, vertical| across the) ({side}) leg", text)
        if match and opposite[match[1]] == match[2]:
            clause = f"The legs are crossed at the thighs, with the {match[1]} thigh crossed in front of the {match[2]} thigh"
        elif text == "The legs are crossed, with one leg stepped forward across the other leg":
            clause = "The legs are crossed at the thighs, with one thigh crossed in front of the other thigh"
        else:
            # Unknown custom clauses are not rewritten or reclassified.
            return state
    elif arch == "standing_base" and state.get("standing_mode") == "crossed_regime_4":
        match = re.fullmatch(rf"The legs are crossed, with the ({side}) leg straight and vertical and the ({side}) leg slightly bent at the knee, crossed in front of the ({side}) leg at the thigh", text)
        if match and match[1] == match[3] and opposite[match[1]] == match[2]:
            clause = f"The legs are crossed at the thighs, with the {match[1]} thigh vertical and the {match[2]} thigh crossed in front of the {match[1]} thigh"
        elif text == "The legs are crossed, with one leg straight and vertical and the other leg slightly bent at the knee, crossed in front of the first leg at the thigh":
            clause = "The legs are crossed at the thighs, with one thigh vertical and the other thigh crossed in front of it"
        else:
            return state
    else:
        return state
    result = dict(state)
    result.update(pose_archetype="standing_thighs_crossed", standing_leg_clause=clause,
                  crossed_legs_modifier="")
    if arch == "standing_cross_step_hip_cock":
        result["standing_hip_cock"] = True
    return result


def _build_standing_leg_details_node(state: Dict[str, Any]) -> Dict[str, Any]:
    mode = state.get("standing_mode", "same_mode_or_neutral")
    vis = compute_visibility_flags(state)
    knees_vis = vis["knees_visible"]
    flush_side = is_flush_side_view(state)
    leg1, leg2 = get_leg_pair_labels(state, "first")

    options: List[Dict[str, Any]] = []

    if mode == "thigh_up_uncrossed":
        if flush_side:
            options = [
                {
                    "id": "tu_flush_single",
                    "label": "Single near leg visible: 'The near leg is vertical.'",
                    "updates": {"standing_leg_clause": "The near leg is vertical"},
                },
                {
                    "id": "tu_flush_together",
                    "label": "Both legs visible in profile: 'The legs are held together, with the thighs vertical.'",
                    "updates": {"standing_leg_clause": "The legs are held together, with the thighs vertical"},
                },
                {
                    "id": "tu_flush_forward_pitch",
                    "label": f"One leg vertical, other angled forward: 'The legs are held together, with the {leg1} leg vertical and the {leg2} leg angled forward.'",
                    "updates": {"standing_leg_clause": f"The legs are held together, with the {leg1} leg vertical and the {leg2} leg angled forward"},
                },
            ]
        else:
            for width in ("held together", "loosely held together", "at hip width", "spread apart", "spread wide apart"):
                options.append(
                    {
                        "id": f"tu_vert_{width.replace(' ', '_')}",
                        "label": f"Both thighs vertical ({width}): 'The legs are {width}, with the thighs vertical.'",
                        "updates": {"standing_leg_clause": f"The legs are {width}, with the thighs vertical"},
                    }
                )
                options.append(
                    {
                        "id": f"tu_fwd1_{width.replace(' ', '_')}",
                        "label": f"Cropped forward pitch ({width}, {leg1} vertical, {leg2} angled forward)",
                        "updates": {"standing_leg_clause": f"The legs are {width}, with the {leg1} leg vertical and the {leg2} leg angled forward"},
                    }
                )
                options.append(
                    {
                        "id": f"tu_fwd2_{width.replace(' ', '_')}",
                        "label": f"Cropped forward pitch ({width}, {leg2} vertical, {leg1} angled forward)",
                        "updates": {"standing_leg_clause": f"The legs are {width}, with the {leg2} leg vertical and the {leg1} leg angled forward"},
                    }
                )
            options.extend(
                [
                    {
                        "id": "tu_both_angled_forward",
                        "label": "Cropped bilateral semi-crouch fallback: 'The legs are at hip width, with the thighs angled forward.'",
                        "updates": {"standing_leg_clause": "The legs are at hip width, with the thighs angled forward"},
                    },
                    {
                        "id": "tu_staggered_1",
                        "label": f"Sagittal stagger: 'The legs are staggered, with the thighs vertical, the {leg1} leg positioned forward.'",
                        "updates": {"standing_leg_clause": f"The legs are staggered, with the thighs vertical, the {leg1} leg positioned forward"},
                    },
                    {
                        "id": "tu_staggered_2",
                        "label": f"Sagittal stagger: 'The legs are staggered, with the thighs vertical, the {leg2} leg positioned forward.'",
                        "updates": {"standing_leg_clause": f"The legs are staggered, with the thighs vertical, the {leg2} leg positioned forward"},
                    },
                ]
            )
    elif mode == "power_stance":
        options = []
        for oid, tier, width in (("ps_spread_apart", "Tier 3 Regular V-Spread", "spread apart"),
                                 ("ps_spread_wide", "Tier 4 Wide V-Spread", "spread wide apart")):
            if state.get("root_posture", "standing") == "standing":
                clause = f"The legs are {width}" + (" and straight" if knees_vis else "")
            else:
                clause = f"The legs are {width} and straight, with the thighs angled outward"
            updates = {"standing_leg_clause": clause}
            if state.get("root_posture", "standing") == "standing":
                updates["standing_trailing_leg_clause"] = ""
            options.append({"id": oid, "label": f"{tier}: '{clause}'", "updates": updates})
    elif mode == "toe_in_vertical":
        for width in ("held together", "loosely held together", "at hip width", "spread apart", "spread wide apart"):
            options.append(
                {
                    "id": f"ti_vert_{width.replace(' ', '_')}",
                    "label": f"The legs are {width}, with the thighs vertical",
                    "updates": {"standing_leg_clause": f"The legs are {width}, with the thighs vertical"},
                }
            )
            options.append(
                {
                    "id": f"ti_vert_knees_in_{width.replace(' ', '_')}",
                    "label": f"The legs are {width}, with the thighs vertical and the knees angled inward",
                    "updates": {"standing_leg_clause": f"The legs are {width}, with the thighs vertical and the knees angled inward"},
                }
            )
    elif mode in ("semi_crouch", "knee_bend"):
        widths = ["held together", "loosely held together"] if flush_side else ["held together", "loosely held together", "at hip width", "spread apart", "spread wide apart"]
        for width in widths:
            for flex in ("slightly bent", "bent"):
                out_str = " and outward" if width == "spread wide apart" else ""
                options.append(
                    {
                        "id": f"kb_{width.replace(' ', '_')}_{flex.replace(' ', '_')}",
                        "label": f"The legs are {width} and {flex}, with the thighs angled forward{out_str}",
                        "updates": {"standing_leg_clause": f"The legs are {width} and {flex}, with the thighs angled forward{out_str}"},
                    }
                )
                options.append(
                    {
                        "id": f"kb_kin_{width.replace(' ', '_')}_{flex.replace(' ', '_')}",
                        "label": f"The legs are {width} and {flex}, with the thighs angled forward{out_str} and the knees angled inward",
                        "updates": {"standing_leg_clause": f"The legs are {width} and {flex}, with the thighs angled forward{out_str} and the knees angled inward"},
                    }
                )
    elif mode == "hip_dip_straddle":
        # Both knees bend and the hips lower as part of the named pose. The
        # visible width is still explicitly recorded at all supported crops.
        if vis["legs_visible"] != "none":
            for width in ("spread apart", "spread wide apart", "spread fully apart"):
                clause = f"The legs are {width}"
                options.append({
                    "id": f"hip_dip_straddle_{width.replace(' ', '_')}",
                    "label": clause,
                    "updates": {"standing_leg_clause": clause,
                                "standing_trailing_leg_clause": "",
                                "skip_standing_foot_stance": False},
                })
    elif mode == "knee_pop" and not knees_vis and state.get("root_posture", "standing") == "standing":
        # A cropped knee-pop is an explicit pose classification, not evidence
        # of a particular knee bend, foot position, or stationary stance.
        widths = ["held together", "loosely held together"] if flush_side else ["held together", "loosely held together", "at hip width", "spread apart", "spread wide apart"]
        for support, active in ((leg1, leg2), (leg2, leg1)):
            for width in widths:
                for direction in (("forward",) if flush_side else ("forward", "outward")):
                    clause = f"The legs are {width}, with the {support} thigh vertical and the {active} thigh angled {direction}"
                    options.append({"id": f"kp_crop_{support}_{active}_{width.replace(' ', '_')}_{direction}",
                                    "label": clause, "updates": {"standing_leg_clause": clause,
                                    "standing_trailing_leg_clause": "", "skip_standing_foot_stance": True}})
    elif mode in ("knee_pop", "glute_pop"):
        widths = ["held together", "loosely held together"] if flush_side else ["held together", "loosely held together", "at hip width", "spread apart", "spread wide apart"]
        pairs = [(leg1, leg2), (leg2, leg1)]
        for s_leg, b_leg in pairs:
            for width in widths:
                for flex in ("slightly bent", "bent"):
                    for t_dir in ("forward", "outward"):
                        if flush_side and t_dir == "outward":
                            continue
                        options.append(
                            {
                                "id": f"kp_{s_leg}_{b_leg}_{width.replace(' ', '_')}_{flex.replace(' ', '_')}_{t_dir}",
                                "label": f"The legs are {width}, with the {s_leg} leg straight and vertical, and the {b_leg} leg {flex} at the knee with the thigh angled {t_dir}",
                                "updates": {
                                    "standing_leg_clause": f"The legs are {width}, with the {s_leg} leg straight and vertical, and the {b_leg} leg {flex} at the knee with the thigh angled {t_dir}"
                                },
                            }
                        )
                        options.append(
                            {
                                "id": f"kp_kin_{s_leg}_{b_leg}_{width.replace(' ', '_')}_{flex.replace(' ', '_')}_{t_dir}",
                                "label": f"...with the {s_leg} leg straight and vertical, and the {b_leg} leg {flex} at the knee with the thigh angled {t_dir} and the knee angled inward ({width})",
                                "updates": {
                                    "standing_leg_clause": f"The legs are {width}, with the {s_leg} leg straight and vertical, and the {b_leg} leg {flex} at the knee with the thigh angled {t_dir} and the knee angled inward"
                                },
                            }
                        )
    elif mode == "front_brace":
        widths = ["held together", "loosely held together"] if flush_side else ["held together", "loosely held together", "at hip width"]
        for s_leg, b_leg in [(leg1, leg2), (leg2, leg1)]:
            for width in widths:
                for flex in ("slightly bent", "bent"):
                    options.append(
                        {
                            "id": f"fb_{s_leg}_{b_leg}_{width.replace(' ', '_')}_{flex.replace(' ', '_')}",
                            "label": f"The legs are {width}, with the {s_leg} leg straight and vertical, and the {b_leg} leg {flex} at the knee with the thigh vertical and the shin angled backward",
                            "updates": {
                                "standing_leg_clause": f"The legs are {width}, with the {s_leg} leg straight and vertical, and the {b_leg} leg {flex} at the knee with the thigh vertical and the shin angled backward",
                                "skip_standing_foot_stance": True,
                            },
                        }
                    )
    elif mode == "front_step":
        standing = state.get("root_posture", "standing") == "standing"
        widths = (["held together", "loosely held together"] if standing else []) + ["at hip width", "spread apart", "spread wide apart"]
        for f_leg, r_leg in [(leg1, leg2), (leg2, leg1)]:
            for width in widths:
                for step_dist in ("stepped forward", "stepped far forward"):
                    if standing:
                        clause = f"The legs are {width}, with the {f_leg} leg {step_dist} with the thigh angled forward"
                        options.append({"id": f"fs_{f_leg}_{width.replace(' ', '_')}_{step_dist.replace(' ', '_')}_step",
                                        "label": clause, "updates": {"standing_leg_clause": clause,
                                        "standing_trailing_leg_clause": "", "standing_step_knee_active": True,
                                        "standing_step_knee_bend": ""}})
                    for flex in ("slightly bent", "bent"):
                        options.append(
                            {
                                "id": f"fs_{f_leg}_{width.replace(' ', '_')}_{step_dist.replace(' ', '_')}_{flex.replace(' ', '_')}",
                                **({"legacy_step_bend": True} if standing else {}),
                                "label": (f"The legs are {width}, with the {f_leg} leg {step_dist} and {flex} at the knee with the thigh angled forward"
                                          + ("" if standing else f", and the {r_leg} leg straight and vertical")),
                                "updates": {
                                    "standing_leg_clause": f"The legs are {width}, with the {f_leg} leg {step_dist} and {flex} at the knee with the thigh angled forward",
                                    "standing_trailing_leg_clause": "" if standing else f", and the {r_leg} leg straight and vertical",
                                },
                            }
                        )
    elif mode == "side_step":
        standing = state.get("root_posture", "standing") == "standing"
        widths = (["held together", "loosely held together"] if standing else []) + ["at hip width", "spread apart", "spread wide apart"]
        for act_leg, sup_leg in [(leg1, leg2), (leg2, leg1)]:
            for width in widths:
                if standing and not knees_vis:
                    for out_deg in ("outward", "wide outward"):
                        clause = f"The legs are {width}, with the {act_leg} thigh stepped {out_deg}"
                        options.append({
                            "id": f"ss_crop_{act_leg}_{width.replace(' ', '_')}_{out_deg.replace(' ', '_')}",
                            "label": clause,
                            "updates": {"standing_leg_clause": clause, "standing_trailing_leg_clause": "",
                                        "skip_standing_foot_stance": True},
                        })
                    continue
                if standing:
                    for out_deg in ("outward", "wide outward"):
                        clause = f"The legs are {width}, with the {act_leg} leg stepped {out_deg}"
                        options.append({"id": f"ss_{act_leg}_{width.replace(' ', '_')}_{out_deg.replace(' ', '_')}_step",
                                        "label": clause, "updates": {"standing_leg_clause": clause,
                                        "standing_trailing_leg_clause": "", "skip_standing_foot_stance": False,
                                        "standing_step_knee_active": True, "standing_step_knee_bend": ""}})
                flexions = ("straight", "slightly bent", "bent") if standing else ("slightly bent", "bent")
                for flex in flexions:
                    for out_deg in ("outward", "wide outward"):
                        if standing:
                            flex_clause = "straight" if flex == "straight" else f"{flex} at the knee"
                            clause = f"The legs are {width}, with the {act_leg} leg stepped {out_deg} and {flex_clause}"
                            trailing = ""
                            label = clause
                        else:
                            clause = f"The legs are {width}, with the {act_leg} leg stepped outward and {flex} at the knee with the thigh angled {out_deg}"
                            trailing = f", and the {sup_leg} leg straight and vertical"
                            label = clause + trailing
                        updates = {"standing_leg_clause": clause, "standing_trailing_leg_clause": trailing}
                        if standing:
                            updates["skip_standing_foot_stance"] = False
                        options.append({
                            "id": f"ss_{act_leg}_{width.replace(' ', '_')}_{flex.replace(' ', '_')}_{out_deg.replace(' ', '_')}",
                            **({"legacy_step_bend": True} if standing else {}),
                            "label": label,
                            "updates": updates,
                        })
    elif mode == "side_sway":
        if state.get("root_posture", "standing") == "standing":
            for key, width, label in (("hip", "at hip width", "Hip width"),
                                      ("moderate", "spread apart", "Moderately apart"),
                                      ("wide", "spread wide apart", "Wide apart")):
                options.append({"id": "sway_width_" + key, "label": label,
                                "updates": {"standing_leg_clause": "The legs are " + width,
                                            "standing_trailing_leg_clause": "",
                                            "standing_side_sway_flow": True,
                                            "standing_side_sway_shift_tier": "",
                                            "standing_side_sway_shift_side": "",
                                            "skip_standing_foot_stance": False}})
        straight_token = " and straight" if knees_vis else ""
        widths = ["at hip width", "spread apart", "spread wide apart"]
        for v_leg, a_leg in [(leg1, leg2), (leg2, leg1)]:
            for width in widths:
                for out_deg in ("slightly outward", "outward", "wide outward"):
                    # IDs retain the original supporting leg for saved selections;
                    # the colored half must identify the shifted leg instead.
                    clause = (f"The legs are {width}, with the {a_leg} leg shifted {out_deg}"
                              if state.get("root_posture", "standing") == "standing"
                              else f"The legs are {width}{straight_token}, with the {v_leg} leg vertical and the {a_leg} leg angled {out_deg}")
                    options.append(
                        {
                            "id": f"sw_{v_leg}_{width.replace(' ', '_')}_{out_deg.replace(' ', '_')}",
                            **({"leg_anchor": a_leg} if state.get("root_posture", "standing") == "standing" else {}),
                            "label": clause,
                            "updates": {"standing_leg_clause": clause,
                                        **({"standing_trailing_leg_clause": "", "standing_side_sway_shift_tier": out_deg}
                                           if state.get("root_posture", "standing") == "standing" else {})},
                        }
                    )
    elif mode == "thigh_squeeze":
        for s_leg, b_leg in [(leg1, leg2), (leg2, leg1)]:
            for flex in ("slightly bent", "bent"):
                options.append(
                    {
                        "id": f"ts_{s_leg}_{flex.replace(' ', '_')}",
                        "leg_anchor": b_leg,
                        "label": f"The legs are pressed together at the upper thighs, with the {b_leg} thigh squeezed over the {s_leg} thigh and the {b_leg} knee {flex}",
                        "updates": {
                            "pose_archetype": ("standing_thigh_squeeze" if state.get("pose_archetype") == "standing_thigh_squeeze" else "standing_thigh_squeeze_hip_cock"),
                            "standing_hip_cock": state.get("pose_archetype") != "standing_thigh_squeeze",
                            "standing_toe_in_combo": False,
                            "crossed_legs_modifier": "",
                            "standing_trailing_leg_clause": "",
                            "skip_standing_foot_stance": False,
                            "standing_leg_clause": f"The legs are pressed together at the upper thighs, with the {s_leg} leg straight and vertical, and the {b_leg} leg {flex} at the knee with the thigh angled forward and the knee angled inward"
                        },
                    }
                )
    elif mode in ("standing_split", "standing_l_split"):
        part = "leg" if vis["knees_visible"] else "thigh"
        if mode == "standing_l_split":
            tiers = (("below_90", "Below 90°", "raised to the side below hip level"),
                     ("at_90", "90°", "raised to the side at hip level"),
                     ("above_90", "Above 90°", "raised to the side above hip level"))
            prefix = "l_split"
        else:
            tiers = (("vertical", "Vertical", "raised vertically"),
                     ("past_vertical", "Past vertical", "raised past vertical"),
                     ("towards_chest", "Drawn towards chest", "drawn towards the chest"))
            prefix = "split"
        for tier, label, text in tiers:
            common = {"standing_split_tier": tier, "standing_split_bend_active": True,
                      "standing_split_torso_active": True, "standing_split_torso_direction": "",
                      "standing_trailing_leg_clause": "", "standing_foot_stance_clause": "",
                      "standing_stagger_active": False, "standing_stagger_tier": "", "standing_stagger_side": "",
                      "skip_standing_foot_stance": True, "crossed_legs_modifier": ""}
            options.append({"id": f"{prefix}_{tier}", "label": f"{label}: one {part} is {text}",
                            "updates": {**common, "standing_leg_clause": f"One {part} is {text}"}})
            # Keep the old mirrored IDs addressable for already-pending side
            # selections and saved choice histories, but hide them from new UI.
            for active_leg in (leg1, leg2):
                options.append({"id": f"{prefix}_{tier}_{active_leg}", "legacy_split_side": True,
                    "label": f"{label}: the {active_leg} {part} is {text}",
                    "updates": {**common, "standing_leg_clause": f"The {active_leg} {part} is {text}"}})
    elif mode in ("leg_lift", "knee_lift"):
        # A thigh-up crop still exposes the thigh shafts, but no shin or knee
        # details. A shin tier is offered only when some shin is visible.
        if vis["legs_visible"] != "none":
            parts = ["thigh"]
            if vis["shins_visible"] and state.get("secondary_crop") != "lower_legs_cropped":
                parts.append("shin")
            if vis["feet_visible"]:
                for active_leg in (leg1, leg2):
                    clause = f"The {active_leg} foot is raised slightly off the ground"
                    options.append({
                        "id": f"leg_lift_foot_slight_{active_leg}",
                        "label": f"Low foot lift: {clause}.",
                        "updates": {"standing_leg_clause": clause, "standing_base_lift_tier": "low",
                                    "standing_trailing_leg_clause": "", "standing_foot_stance_clause": "",
                                    "skip_standing_foot_stance": True, "crossed_legs_modifier": ""},
                    })
            for part in parts:
                tiers = (("raised", "raised slightly off the ground"), ("raised_high", "raised sharply off the ground")) if part == "shin" else (("raised", "raised"), ("raised_high", "raised high"))
                for tier, text in tiers:
                    for active_leg in (leg1, leg2):
                        clause = f"The {active_leg} {part} is {text}"
                        options.append({
                            "id": f"leg_lift_{part}_{tier}_{active_leg}",
                            "label": f"{part.capitalize()} lift ({text}): {clause}.",
                            "updates": {
                                "standing_leg_clause": clause,
                                "standing_base_lift_tier": "",
                                "standing_trailing_leg_clause": "",
                                "standing_foot_stance_clause": "",
                                "skip_standing_foot_stance": True,
                                "crossed_legs_modifier": "",
                            },
                        })
    elif mode == "crossed_regime_4":
        for act_leg, sup_leg in [(leg1, leg2), (leg2, leg1)]:
            options.extend(
                [
                    {
                        "id": f"r4_low_cross_{act_leg}",
                        "label": f"Low ankle scissor cross: The {sup_leg} leg is straight and vertical, while the {act_leg} leg is slightly bent at the knee and crossed in front at the ankle.",
                        "updates": {
                            "pose_archetype": "standing_base",
                            "crossed_legs_modifier": ", with the legs crossed",
                            "standing_leg_clause": f"The legs are crossed, with the {sup_leg} leg straight and vertical and the {act_leg} leg slightly bent at the knee, crossed in front of the {sup_leg} leg at the ankle",
                            "skip_standing_foot_stance": True,
                        },
                    },
                    {
                        "id": f"r4_high_scissor_{act_leg}",
                        "label": f"High thigh scissor cross: The {sup_leg} leg is straight and vertical, while the {act_leg} leg is slightly bent at the knee and crossed in front at the thigh.",
                        "updates": {
                            "pose_archetype": "standing_base",
                            "crossed_legs_modifier": ", with the legs crossed",
                            "standing_leg_clause": f"The legs are crossed, with the {sup_leg} leg straight and vertical and the {act_leg} leg slightly bent at the knee, crossed in front of the {sup_leg} leg at the thigh",
                            "skip_standing_foot_stance": True,
                        },
                    },
                    {
                        "id": f"r4_cross_step_{act_leg}_no_hc",
                        "label": (f"Standing in a cross-step pose: the {act_leg} leg stepped forward across the {sup_leg} leg"
                                  if state.get("root_posture", "standing") == "standing" else
                                  f"Standing in a cross-step pose: {act_leg} leg stepped forward, slightly bent, and crossed in front of straight, vertical {sup_leg} leg"),
                        "updates": {
                            "pose_archetype": "standing_cross_step",
                            "standing_hip_cock": False,
                            "standing_cross_tier_active": state.get("root_posture", "standing") == "standing",
                            "standing_cross_tier": "",
                            "crossed_legs_modifier": "",
                            "standing_leg_clause": f"The legs are crossed, with the {act_leg} leg stepped forward, slightly bent at the knee, and crossed in front of the straight, vertical {sup_leg} leg",
                            "skip_standing_foot_stance": True,
                        },
                    },
                ]
            )
            if state.get("root_posture", "standing") == "standing" and knees_vis:
                # Preserve existing IDs for overlap and cross; the former
                # hip-tilt ID is just a geometry choice, not a pelvis setting.
                tiers = ((f"r4_knee_cross_partial_{act_leg}", "partially overlapping the other knee"),
                         (f"r4_knee_cross_moderate_{act_leg}", "moderately overlapping the other knee"),
                         (f"r4_knee_cross_full_{act_leg}", "fully overlapping the other knee"),
                         (f"r4_knee_cross_{act_leg}", "overlapping the other knee"),
                         (f"r4_knee_cross_hip_tilt_{act_leg}", "overlapping the other knee from the front"))
                for oid, overlap in tiers:
                    clause = (f"The {act_leg} leg is bent at the knee, with the thigh angled forward and inward "
                              f"across the midline and the knee {overlap}")
                    options.append({
                        "id": oid,
                        "label": f"Standing in a knee-cross pose: {clause}",
                        "legacy_knee_cross_overlap": oid in (f"r4_knee_cross_{act_leg}", f"r4_knee_cross_hip_tilt_{act_leg}"),
                        "updates": {"pose_archetype": "standing_knee_cross", "standing_hip_cock": False,
                                    "crossed_legs_modifier": "", "standing_leg_clause": clause,
                                    "standing_trailing_leg_clause": "", "standing_foot_stance_clause": "",
                                    "skip_standing_foot_stance": False},
                    })
            elif state.get("root_posture", "standing") != "standing":
                options.extend([
                    {
                        "id": f"r4_knee_cross_{act_leg}",
                        "label": f"Standing in a knee-cross pose: {act_leg} leg stepped forward, slightly bent at the knee, and angled inward in front of the straight {sup_leg} leg",
                        "updates": {
                            "pose_archetype": "standing_knee_cross",
                            "crossed_legs_modifier": "",
                            "standing_leg_clause": f"The legs are overlapped at the thighs, with the {act_leg} leg stepped forward, slightly bent at the knee, and angled inward in front of the straight {sup_leg} leg",
                            "skip_standing_foot_stance": True,
                        },
                    },
                    {
                        "id": f"r4_knee_cross_hip_tilt_{act_leg}",
                        "label": f"Knee-cross (forward and inward thigh): {act_leg} leg bent at the knee and the thigh angled forward and inward across the straight, vertical {sup_leg} leg",
                        "updates": {
                            "pose_archetype": "standing_knee_cross",
                            "standing_hip_cock": False,
                            "crossed_legs_modifier": "",
                            "standing_leg_clause": f"The legs are overlapped at the thighs, with the {act_leg} leg bent at the knee and the thigh angled forward and inward across the straight, vertical {sup_leg} leg",
                            "skip_standing_foot_stance": True,
                        },
                    },
                ])
    elif mode == "thigh_up_crossed":
        for act_leg, sup_leg in [(leg1, leg2), (leg2, leg1)]:
            options.append(
                {
                    "id": f"tu_cross_vert_{act_leg}",
                    "label": f"The legs are crossed at the thighs, with the {sup_leg} thigh vertical and the {act_leg} thigh angled forward and crossed over the {sup_leg} thigh.",
                    "updates": {
                        "pose_archetype": "standing_thighs_crossed",
                        "standing_hip_cock": False,
                        "standing_thigh_cross_knee_active": True,
                        "standing_thigh_cross_knee_bend": "",
                        "standing_cross_tier_active": True,
                        "standing_cross_tier": "",
                        "standing_toe_in_combo": False,
                        "crossed_legs_modifier": ", with the thighs crossed",
                        "standing_leg_clause": f"The legs are crossed at the thighs, with the {sup_leg} thigh vertical and the {act_leg} thigh angled forward and crossed over the {sup_leg} thigh",
                        "standing_trailing_leg_clause": "",
                        "skip_standing_foot_stance": True,
                    },
                }
            )
        if not knees_vis:
            # Keep the named thigh-squeeze module for a thigh crop, while
            # describing only visible thigh geometry, not hidden knees or feet.
            for s_leg, b_leg in [(leg1, leg2), (leg2, leg1)]:
                clause = (f"The legs are pressed together at the upper thighs, with the {b_leg} thigh squeezed over "
                          f"the {s_leg} thigh")
                options.append({
                    "id": f"tu_thigh_squeeze_{s_leg}",
                    "leg_anchor": b_leg,
                    "label": f"Thigh-squeeze hip-cock (uncrossed; knees cropped): {clause}.",
                    "updates": {
                        "pose_archetype": "standing_thigh_squeeze_hip_cock",
                        "standing_hip_cock": True,
                        "standing_toe_in_combo": False,
                        "crossed_legs_modifier": "",
                        "standing_leg_clause": clause,
                        "standing_trailing_leg_clause": "",
                        "skip_standing_foot_stance": True,
                    },
                })
                options.append({
                    "id": f"tu_thigh_squeeze_no_hc_{s_leg}",
                    "leg_anchor": b_leg,
                    "label": f"Thigh-squeeze (uncrossed; knees cropped): {clause}.",
                    "updates": {
                        "pose_archetype": "standing_thigh_squeeze",
                        "standing_hip_cock": False,
                        "standing_toe_in_combo": False,
                        "crossed_legs_modifier": "",
                        "standing_leg_clause": clause,
                        "standing_trailing_leg_clause": "",
                        "skip_standing_foot_stance": True,
                    },
                })
    elif mode == "thigh_squeeze_cropped":
        hip_cock = state.get("pose_archetype") == "standing_thigh_squeeze_hip_cock"
        for s_leg, b_leg in [(leg1, leg2), (leg2, leg1)]:
            clause = (f"The legs are pressed together at the upper thighs, with the {b_leg} thigh squeezed over "
                      f"the {s_leg} thigh")
            name = "Thigh-squeeze hip-cock" if hip_cock else "Thigh-squeeze"
            options.append({
                "id": f"tu_thigh_squeeze_cropped_{s_leg}",
                "leg_anchor": b_leg,
                "label": f"{name} (uncrossed; knees cropped): {clause}.",
                "updates": {
                    "pose_archetype": "standing_thigh_squeeze_hip_cock" if hip_cock else "standing_thigh_squeeze",
                    "standing_hip_cock": hip_cock, "standing_toe_in_combo": False,
                    "crossed_legs_modifier": "", "standing_leg_clause": clause,
                    "standing_trailing_leg_clause": "", "skip_standing_foot_stance": True,
                },
            })
    elif mode == "single_leg_occluded":
        options = [
            {
                "id": f"slo_straight_{leg1}",
                "label": f"The {leg1} leg is straight, with the thigh vertical.",
                "updates": {
                    "standing_leg_clause": f"The {leg1} leg is straight, with the thigh vertical",
                    "skip_standing_foot_stance": True,
                },
            },
            {
                "id": f"slo_slightly_bent_{leg1}",
                "label": f"The {leg1} leg is slightly bent at the knee, with the thigh vertical.",
                "updates": {
                    "standing_leg_clause": f"The {leg1} leg is slightly bent at the knee, with the thigh vertical",
                    "skip_standing_foot_stance": True,
                },
            },
            {
                "id": f"slo_angled_fwd_{leg1}",
                "label": f"The {leg1} leg is bent at the knee, with the thigh angled forward and the shin vertical.",
                "updates": {
                    "standing_leg_clause": f"The {leg1} leg is bent at the knee, with the thigh angled forward and the shin vertical",
                    "skip_standing_foot_stance": True,
                },
            },
        ]
    else:
        # same_mode_or_neutral, hip_cock_base, bent_over_glute_arch
        widths = ["held together", "loosely held together"] if flush_side else ["held together", "loosely held together", "at hip width", "spread apart", "spread wide apart"]
        for width in widths:
            out_str = " and angled outward" if width == "spread wide apart" else ""
            options.append(
                {
                    "id": f"sm_straight_{width.replace(' ', '_')}",
                    "label": f"The legs are {width} and straight, with the thighs vertical{out_str}",
                    "updates": {"standing_leg_clause": f"The legs are {width} and straight, with the thighs vertical{out_str}"},
                }
            )
            options.append(
                {
                    "id": f"sm_vert_{width.replace(' ', '_')}",
                    "label": f"The legs are {width}, with the thighs vertical{out_str}",
                    "updates": {"standing_leg_clause": f"The legs are {width}, with the thighs vertical{out_str}"},
                }
            )
            options.append(
                {
                    "id": f"sm_sl_bent_{width.replace(' ', '_')}",
                    "label": f"The legs are {width} and slightly bent, with the thighs vertical{out_str}",
                    "updates": {"standing_leg_clause": f"The legs are {width} and slightly bent, with the thighs vertical{out_str}"},
                }
            )
            if not flush_side:
                tiers = ("slightly outward", "outward", "wide outward") if state.get("root_posture", "standing") == "standing" else ("outward",)
                for tier in tiers:
                    for number, leg in ((1, leg1), (2, leg2)):
                        # Preserve the existing regular-tier IDs for workspace
                        # compatibility; only the new tiers need suffixes.
                        suffix = "" if tier == "outward" else "_" + tier.replace(" ", "_")
                        clause = f"The legs are {width}, with the thighs vertical, with the {leg} leg shifted {tier}"
                        options.append({
                            "id": f"sm_shift{number}_{width.replace(' ', '_')}{suffix}",
                            "label": clause,
                            "updates": {"standing_leg_clause": clause},
                        })
        for s_leg, t_leg in [(leg1, leg2), (leg2, leg1)]:
            options.append(
                {
                    "id": f"hc_partial_overlap_{s_leg}",
                    "label": f"Partial thigh overlap and inward rear knee tuck: The {s_leg} leg is straight and vertical, while the {t_leg} leg is slightly bent with the thigh angled inward and rotated inward at the knee behind the {s_leg} leg.",
                    "updates": {
                        "standing_leg_clause": f"The legs are partially overlapped at the thighs, with the {s_leg} leg straight and vertical and the {t_leg} leg slightly bent with the thigh angled inward and rotated inward at the knee behind the {s_leg} leg",
                        "skip_standing_foot_stance": True,
                    },
                }
            )
            options.append(
                {
                    "id": f"sm_staggered_{s_leg}",
                    "label": f"Sagittal Stagger: The legs are staggered, with the thighs vertical, the {s_leg} leg positioned forward",
                    "updates": {
                        "standing_leg_clause": f"The legs are staggered, with the thighs vertical, the {s_leg} leg positioned forward",
                    },
                }
            )

    if mode == "crossed_regime_4":
        if _standing_cross_uses_thigh_module(state):
            for opt in options:
                if opt["id"].startswith(("r4_cross_step_", "r4_high_scissor_", "r4_low_cross_")):
                    opt["legacy_cropped_cross"] = True
            options.insert(0, {"id": "choose_module_standing_thigh_up_thighs_crossed",
                "label": "Thigh-cross pose (lower legs cropped; choose crossed thigh next)",
                "updates": {"pose_archetype": "standing_thighs_crossed", "standing_mode": "thigh_up_crossed",
                            "standing_hip_cock": False, "crossed_legs_modifier": "", "standing_trailing_leg_clause": "",
                            "_standing_module_next": "standing_leg_details"}})
        options.sort(key=lambda opt: not opt["id"].startswith(("choose_module_standing_thigh_up_thighs_crossed", "r4_cross_step_", "r4_knee_cross_")))
    elif mode == "thigh_up_crossed":
        options.sort(key=lambda opt: not opt["id"].startswith("tu_thigh_squeeze_"))

    if state.get("root_posture", "standing") == "standing" and mode in ("same_mode_or_neutral", "thigh_up_uncrossed"):
        generic_ids = {"standing_neutral", "standing_hip_cock", "standing_single_leg_occluded",
                       "standing_thigh_up_base", "standing_thigh_up_hip_cock"}
        modules = []
        for opt in _build_standing_archetype_node(state)["options"]:
            if opt["id"] in generic_ids or (opt["id"] == "standing_hip_hike"
                                             and state.get("pose_archetype") == "standing_hip_hike"):
                continue
            updates = {"standing_hip_cock": False, "standing_toe_in_combo": False,
                       "crossed_legs_modifier": "", "standing_trailing_leg_clause": "",
                       "skip_standing_foot_stance": False, **opt.get("updates", {})}
            updates["_standing_module_next"] = ("standing_propped_surface" if updates.get("standing_mode") in ("propped", "propped_surface")
                                                else "standing_leg_details")
            modules.append({"id": "choose_module_" + opt["id"], "label": opt["label"], "updates": updates})
        options = modules + options

    if (state.get("root_posture", "standing") == "standing"
            and mode in ("same_mode_or_neutral", "hip_cock_base", "thigh_up_uncrossed", "flush_wall_lean")):
        choices = [("together", "The legs are held together"), ("loose_together", "The legs are loosely held together"), ("hip_width", "The legs are at hip width"),
                   ("spread", "The legs are spread apart")]
        if flush_side:
            choices = choices[:1]
        options.extend({"id": "generic_stance_" + key, "label": label,
                        "updates": {"standing_generic_flow": True, "standing_generic_width": key,
                                    "standing_generic_spread": "", "standing_generic_detail": "", "standing_generic_bend_degree": "", "standing_generic_shift_degree": "",
                                    "standing_generic_side": "", "standing_leg_clause": label,
                                    "standing_trailing_leg_clause": "", "standing_leg_degree_v2": False,
                                    "standing_thigh_contact_active": False, "standing_thigh_contact": "",
                                    "skip_standing_foot_stance": False}}
                       for key, label in choices)

    for opt in options:
        updates = opt.get("updates", {})
        if state.get("root_posture", "standing") == "standing":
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
            updates.setdefault("standing_side_sway_shift_tier", "none")
            updates.setdefault("standing_side_sway_flow", False)
            updates.setdefault("standing_side_sway_shift_side", "")
            is_step = ((mode == "front_step" and opt["id"].startswith("fs_")) or
                       (mode == "side_step" and opt["id"].startswith("ss_")))
            updates.setdefault("standing_step_knee_active", False)
            updates.setdefault("standing_step_knee_bend", "")
            updates.setdefault("standing_thigh_cross_knee_active", False)
            updates.setdefault("standing_thigh_cross_knee_bend", "")
            updates.setdefault("standing_cross_tier_active", False)
            updates.setdefault("standing_cross_tier", "")
            generic_contact = (mode in ("same_mode_or_neutral", "hip_cock_base", "thigh_up_uncrossed")
                               and (opt["id"].startswith(("sm_straight_", "sm_vert_", "tu_vert_"))
                                    or opt["id"] == "tu_flush_together"))
            updates.setdefault("standing_thigh_contact_active", generic_contact)
            updates.setdefault("standing_thigh_contact", "")
            updates.setdefault("standing_step_thigh_active", is_step)
            updates.setdefault("standing_step_thigh_orientation", "")
            is_knee_pop = mode in ("knee_pop", "glute_pop") and opt["id"].startswith("kp_")
            updates.setdefault("standing_knee_pop_thigh_active", is_knee_pop)
            updates.setdefault("standing_knee_pop_thigh_orientation", "")
            updates.setdefault("standing_stagger_active", "standing_leg_clause" in updates)
            updates.setdefault("standing_stagger_tier", "")
            updates.setdefault("standing_stagger_side", "")
        if "standing_leg_clause" in updates:
            updates.setdefault("standing_base_lift_tier", "")
            context = {**state, **updates}
            original_clause = updates["standing_leg_clause"]
            clause, trailing = _assumptive_standing_leg_clause(
                context, original_clause, updates.get("standing_trailing_leg_clause", ""))
            if (_assume_linear_standing_thighs_vertical(
                    original_clause, updates.get("standing_trailing_leg_clause", "")) != original_clause
                    and context.get("root_posture", "standing") == "standing"):
                # Keep option labels aligned with the caption, but retain the
                # framing-specific heading and distinct selectable IDs.
                if opt["id"].startswith("tu_vert_"):
                    width = original_clause.split(",", 1)[0].removeprefix("The legs are ")
                    opt["label"] = f"Same-mode thighs ({width}): '{clause}.'"
                else:
                    opt["label"] = opt["label"].replace(original_clause, clause)
            updates["standing_leg_clause"] = clause
            if clause != original_clause or "standing_trailing_leg_clause" in updates:
                updates["standing_trailing_leg_clause"] = trailing
    if state.get("root_posture", "standing") == "standing":
        # Inward direction is selected in standing_distal_orientation.
        options = [o for o in options if not o["id"].startswith(("ti_vert_knees_in_", "kb_kin_", "kp_kin_"))]
        options = _standing_degree_options(options, mode)
    options = organize_leg_pair_options(options)

    return {
        "id": "standing_leg_details",
        "title": ("Standing L-Split — Raised Leg" if mode == "standing_l_split" else
                  "Standing Split — Raised Leg" if mode == "standing_split" else
                  "Standing — Foot / Leg Lift" if mode in ("leg_lift", "knee_lift")
                  else "Phase 2 (Standing) — LEG CONFIGURATION Mechanics"),
        "prompt": ("Choose the sideways raise relative to the pelvis: 90° is at hip level. Torso tilt and both knee bends are chosen separately." if mode == "standing_l_split" else
                   "Choose the raised leg position. Torso tilt and both knee bends are chosen separately." if mode == "standing_split" else
                   ("Choose a foot, shin, or thigh lift and its height; select the lifted leg on the next page."
                    if vis["shins_visible"] and state.get("secondary_crop") != "lower_legs_cropped"
                    else "Choose the thigh lift height and select the lifted leg on the split button.")
                   if mode in ("leg_lift", "knee_lift")
                   else "Select the exact standing leg configuration clause:"),
        "options": options,
    }


def _standing_degree_options(options: List[Dict[str, Any]], mode: str) -> List[Dict[str, Any]]:
    """Decorate new choices only; legacy state and canonical mechanics stay intact."""
    result = []
    for original in options:
        opt = copy.deepcopy(original)
        oid = opt["id"]
        updates = opt.get("updates", {})
        if "standing_leg_clause" not in updates or oid.startswith("choose_module_"):
            result.append(opt)
            continue
        if oid.startswith("generic_stance_"):
            result.append(opt)
            continue
        if opt.get("legacy_step_bend"):
            # Hidden historical options remain addressable by saved workflows.
            updates.update({"standing_leg_degree_v2": False, "standing_bend_degree_v2": "",
                            "standing_step_distance_v2": "", "standing_base_lift_degree_v2": False})
            result.append(opt)
            continue
        updates["standing_leg_degree_v2"] = True
        updates["standing_bend_degree_v2"] = ""
        updates["standing_step_distance_v2"] = ""
        updates["standing_base_lift_degree_v2"] = oid.startswith("leg_lift_shin_raised_")
        label = opt.get("label", "")
        label = re.sub(r"\bspread apart\b", "spread moderately apart", label)
        if mode == "side_sway" or oid.startswith("sm_shift"):
            label = re.sub(r"\bshifted outward\b", "shifted moderately outward", label)
        if updates["standing_base_lift_degree_v2"]:
            label = label.replace("raised slightly off the ground", "raised moderately off the ground")
        opt["label"] = label
        # Old unqualified bend was the highest exposed choice. Keep its ID
        # for the new high tier, but record an explicit version so old saved
        # captions never acquire an invented degree.
        if ((oid.startswith(("kb_", "kp_", "fb_", "ts_")) and re.search(r"(?<!slightly)_bent(?=_|$)", oid))
                or oid.startswith("slo_angled_fwd_")):
            mid = copy.deepcopy(opt)
            mid["id"] = oid + "__moderate"
            mid["updates"]["standing_bend_degree_v2"] = "moderate"
            mid["label"] = re.sub(r"(?<!slightly )\bbent\b", "moderately bent", mid["label"])
            result.append(mid)
            updates["standing_bend_degree_v2"] = "sharp"
            opt["label"] = re.sub(r"(?<!slightly )\bbent\b", "sharply bent", opt["label"])
        # Preserve the original canonical clause for all three distances;
        # the structured tier affects only labels and final caption rendering.
        if mode == "front_step" and oid.startswith("fs_"):
            if "_stepped_forward_" in oid:
                slight = copy.deepcopy(opt)
                slight["id"] = oid.replace("_stepped_forward_", "_stepped_slightly_forward_", 1)
                slight["updates"]["standing_step_distance_v2"] = "slight"
                slight["label"] = slight["label"].replace("stepped forward", "stepped slightly forward")
                result.append(slight)
                updates["standing_step_distance_v2"] = "moderate"
                opt["label"] = opt["label"].replace("stepped forward", "stepped moderately forward")
            elif "_stepped_far_forward_" in oid:
                updates["standing_step_distance_v2"] = "far"
        if mode == "side_step" and oid.startswith("ss_"):
            if "_wide_outward" in oid:
                updates["standing_step_distance_v2"] = "wide"
            elif "_outward" in oid:
                slight = copy.deepcopy(opt)
                slight["id"] = oid.replace("_outward", "_slightly_outward", 1)
                slight["updates"]["standing_step_distance_v2"] = "slight"
                slight["label"] = slight["label"].replace("stepped outward", "stepped slightly outward")
                result.append(slight)
                updates["standing_step_distance_v2"] = "moderate"
                opt["label"] = opt["label"].replace("stepped outward", "stepped moderately outward")
        result.append(opt)
    return result


def _build_side_sway_shift_node(state: Dict[str, Any]) -> Dict[str, Any]:
    options = [{"id": "sway_no_shift", "label": "No leg shifted outward",
                "updates": {"standing_side_sway_shift_tier": "none", "standing_side_sway_shift_side": ""}}]
    for key, label, value in (("slight", "Slightly outward", "slightly outward"),
                              ("moderate", "Moderately outward", "outward"),
                              ("wide", "Wide outward", "wide outward")):
        options.append({"id": "sway_shift_" + key, "label": label,
                        "updates": {"standing_side_sway_shift_tier": value, "standing_side_sway_shift_side": ""}})
    return {"id": "standing_side_sway_shift", "title": "Side-sway — Outward leg shift",
            "prompt": "Choose how far the leg shifts outward, or no outward shift.", "options": options}


def _build_side_sway_side_node(state: Dict[str, Any]) -> Dict[str, Any]:
    options = [{"id": "sway_side_unspecified", "label": "Unspecified leg",
                "updates": {"standing_side_sway_shift_side": "one"}}]
    for side in get_leg_pair_labels(state):
        options.append({"id": "sway_side_" + side, "label": side.capitalize() + " leg",
                        "leg_side": LEG_SIDE_CLASSES[side], "updates": {"standing_side_sway_shift_side": side}})
    return {"id": "standing_side_sway_side", "title": "Side-sway — Shifted leg",
            "prompt": "Choose which leg shifts outward.", "options": options}


def _add_side_sway_shift(state: Dict[str, Any], clause: str) -> str:
    tier, side = state.get("standing_side_sway_shift_tier"), state.get("standing_side_sway_shift_side")
    if (state.get("root_posture", "standing") == "standing" and state.get("standing_mode") == "side_sway"
            and state.get("standing_side_sway_flow") and tier in ("slightly outward", "outward", "wide outward")
            and side in ("left", "right", "near", "far", "upper", "lower", "one")):
        subject = "one leg" if side == "one" else f"the {side} leg"
        return clause.rstrip(". ") + f", with {subject} shifted {tier}"
    return clause


def _bare_side_sway_if_no_shift(base: str, state: Dict[str, Any]) -> str:
    if (state.get("root_posture", "standing") == "standing" and state.get("standing_mode") == "side_sway"
            and state.get("standing_side_sway_flow") and state.get("standing_side_sway_shift_tier") == "none"):
        base = base.replace(" in a side-sway pose", "", 1)
        base = base.replace("side-sway ", "", 1)
        if "hip-cock" not in base.lower():
            base = _add_pelvic_pose_module(base, "hip-cock")
    return base


_GENERIC_STANDING_MODES = ("same_mode_or_neutral", "hip_cock_base", "thigh_up_uncrossed", "flush_wall_lean")


def _generic_standing_active(state: Dict[str, Any]) -> bool:
    return (state.get("root_posture", "standing") == "standing"
            and state.get("standing_mode") in _GENERIC_STANDING_MODES
            and bool(state.get("standing_generic_flow")) and not state.get("_silenced_leg_config")
            and not _is_leg_config_omitted(state) and compute_visibility_flags(state)["legs_visible"] != "none")


def _generic_visible_side(state: Dict[str, Any], side: str, part: str) -> bool:
    if not _generic_standing_active(state):
        return False
    if part == "knee" and not compute_visibility_flags(state)["knees_visible"]:
        return False
    for region, count, level, _ in _secondary_details(state):
        levels = ("hip", "thigh", "knee") if part == "knee" else ("hip",)
        if region == "legs" and level in levels and (count in ("both", "one", side) or side == "unspecified"):
            return False
    return True


def _build_generic_standing_width_node(state: Dict[str, Any]) -> Dict[str, Any]:
    choices = [("slight", "The legs are spread slightly apart"),
               ("moderate", "The legs are spread moderately apart"),
               ("wide", "The legs are spread wide apart")]
    return {"id": "standing_generic_width", "title": "Standing — Leg Spread",
            "prompt": "Choose how far apart the legs are spread; other leg details come next.",
            "options": [{"id": "__silent_default__", "label": "Spread apart — degree unspecified",
                         "updates": {"standing_generic_spread": "", "standing_leg_clause": "The legs are spread apart"}}]
                       + [{"id": "generic_width_" + key, "label": label,
                           "updates": {"standing_generic_spread": key, "standing_leg_clause": label}}
                          for key, label in choices]}


def _build_generic_standing_detail_node(state: Dict[str, Any]) -> Dict[str, Any]:
    anchors = get_leg_pair_labels(state)
    thigh_visible = any(_generic_visible_side(state, side, "thigh") for side in anchors)
    knee_visible = any(_generic_visible_side(state, side, "knee") for side in anchors)
    both_knees_visible = all(_generic_visible_side(state, side, "knee") for side in anchors)
    both_thighs_visible = all(_generic_visible_side(state, side, "thigh") for side in anchors)
    choices = [("__silent_default__", "No extra leg detail / unspecified", "")]
    if both_knees_visible:
        choices.extend([("generic_detail_straight", "Both legs straight", "straight"),
                        ("generic_detail_slight_bend", "Both legs slightly bent", "slight_bend")])
    if knee_visible:
        choices.append(("generic_detail_one_bent", "One leg bent at the knee (thigh direction unspecified)", "one_bent"))
        choices.append(("generic_detail_forward_bent", "One thigh angled forward and bent at the knee", "forward_bent"))
    if both_knees_visible and both_thighs_visible:
        choices.append(("generic_detail_overlap", "Partial thigh overlap with an inward rear knee tuck", "overlap"))
    if thigh_visible:
        choices.extend([("generic_detail_forward", "One thigh angled forward (knee bend unspecified)", "forward"),
                        ("generic_detail_shift", "One leg shifted outward", "shift")])
    if both_thighs_visible:
        choices.append(("generic_detail_both_forward", "Both thighs angled forward", "both_forward"))
    if not compute_visibility_flags(state)["knees_visible"]:
        if thigh_visible:
            choices.append(("generic_detail_backward", "One thigh shifted backward", "backward"))
    node = {"id": "standing_generic_detail", "title": "Standing — Additional Leg Detail",
            "prompt": "Choose an additional leg detail, or leave it unspecified. Select the side and any shift degree afterwards.",
            "options": [{"id": oid, "label": label,
                         "updates": {"standing_generic_detail": value, "standing_generic_side": "",
                                     "standing_generic_shift_degree": "", "standing_generic_bend_degree": "", "standing_flush_knee_bend": "",
                                     "standing_generic_both_forward_flow": value == "both_forward" and state.get("standing_mode") != "flush_wall_lean",
                                     "standing_generic_forward_degree": "", "standing_generic_both_knee_bend": "",
                                     "standing_thigh_contact_active": value in ("", "straight"),
                                     "standing_thigh_contact": "", "standing_lifted_foot": state.get("standing_lifted_foot", "none"),
                                     "standing_lift_height_active": state.get("standing_lift_height_active", False)}}
                        for oid, label, value in choices]}
    if _generic_standing_active(state):
        lift_choices = _standing_foot_lift_choices(state, leg_label=True)
        if lift_choices:
            node["foot_lift_choices"] = lift_choices
            node["prompt"] += " Optionally select a leg lift independently of the detail."
    return node


def _generic_both_forward_active(state: Dict[str, Any]) -> bool:
    return (_generic_standing_active(state) and state.get("standing_mode") != "flush_wall_lean"
            and (state.get("standing_generic_detail") == "both_forward" or
                 (state.get("standing_generic_detail") in ("forward", "forward_bent") and state.get("standing_generic_side") == "both"))
            and state.get("standing_generic_both_forward_flow") is True
            and all(_generic_visible_side(state, side, "thigh") for side in get_leg_pair_labels(state)))


def _build_generic_both_forward_degree_node(state: Dict[str, Any]) -> Dict[str, Any]:
    choices = [("__silent_default__", "Forward — angle unspecified", "")]
    if _generic_both_forward_active(state):
        choices.extend([("generic_forward_slight", "Slightly forward", "slightly"),
                        ("generic_forward_moderate", "Moderately forward", "moderately"),
                        ("generic_forward_sharp", "Sharply forward", "sharply")])
    return {"id": "standing_generic_forward_degree", "title": "Standing — Both Thighs Forward",
            "prompt": "Choose how far both visible thighs angle forward, or leave the angle unspecified.",
            "options": [{"id": oid, "label": label, "updates": {"standing_generic_forward_degree": value}}
                        for oid, label, value in choices]}


def _generic_both_knees_visible(state: Dict[str, Any]) -> bool:
    return (_generic_both_forward_active(state)
            and all(_generic_visible_side(state, side, "knee") for side in get_leg_pair_labels(state)))


def _build_generic_both_knees_node(state: Dict[str, Any]) -> Dict[str, Any]:
    choices = [("__silent_default__", "Knee bend unspecified", "")]
    if _generic_both_knees_visible(state):
        choices.extend([("generic_both_knees_straight", "Both knees straight", "straight"),
                        ("generic_both_knees_slight", "Both knees slightly bent", "slightly"),
                        ("generic_both_knees_moderate", "Both knees moderately bent", "moderately"),
                        ("generic_both_knees_sharp", "Both knees sharply bent", "sharply")])
    return {"id": "standing_generic_both_knee_bend", "title": "Standing — Both Knees",
            "prompt": "Choose the visible knee bend independently, or leave it unspecified.",
            "options": [{"id": oid, "label": label, "updates": {"standing_generic_both_knee_bend": value}}
                        for oid, label, value in choices]}


def _build_flush_wall_knee_node(state: Dict[str, Any]) -> Dict[str, Any]:
    both_visible = all(_generic_visible_side(state, side, "knee") for side in get_leg_pair_labels(state))
    options = [{"id": "flush_knee_unspecified", "label": "Knee bend unspecified", "updates": {"standing_flush_knee_bend": ""}}]
    if both_visible:
        for value, label in (("straight", "Both knees straight"), ("slightly", "Both knees slightly bent"),
                             ("moderately", "Both knees moderately bent"), ("sharply", "Both knees sharply bent")):
            options.append({"id": "flush_knee_" + value, "label": label, "updates": {"standing_flush_knee_bend": value}})
    return {"id": "standing_flush_knee_bend", "title": "Flush lean — Both knees", "prompt": "Choose the visible knee bend, or leave it unspecified.", "options": options}


def _build_generic_standing_shift_node(state: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": "standing_generic_shift", "title": "Standing — Outward Leg Shift",
            "prompt": "Choose how far the leg is shifted outward; choose its side next.",
            "options": [{"id": "__silent_default__", "label": "Outward — degree unspecified",
                         "updates": {"standing_generic_shift_degree": "", "standing_generic_side": ""}}]
                       + [{"id": "generic_shift_" + key, "label": label,
                           "updates": {"standing_generic_shift_degree": key, "standing_generic_side": ""}}
                          for key, label in (("slight", "Slightly outward"), ("moderate", "Moderately outward"),
                                             ("wide", "Wide outward"))]}


def _build_generic_standing_bend_node(state: Dict[str, Any]) -> Dict[str, Any]:
    choices = (("__silent_default__", "Bent — degree unspecified", ""),
               ("generic_bend_slight", "Slightly bent", "slightly"),
               ("generic_bend_moderate", "Moderately bent", "moderately"),
               ("generic_bend_sharp", "Sharply bent", "sharply"))
    return {"id": "standing_generic_bend", "title": "Standing — One-Leg Knee Bend",
            "prompt": "Choose the visible knee bend; choose the affected leg next. Thigh direction and foot angle are independent.",
            "options": [{"id": oid, "label": label,
                         "updates": {"standing_generic_bend_degree": degree, "standing_generic_side": ""}}
                        for oid, label, degree in choices]}


def _build_generic_standing_side_node(state: Dict[str, Any]) -> Dict[str, Any]:
    kind = state.get("standing_generic_detail", "")
    part = "knee" if kind in ("one_bent", "forward_bent", "overlap") else "thigh"
    anchors = get_leg_pair_labels(state)
    context = [kind, state.get("standing_generic_shift_degree", ""), state.get("standing_generic_bend_degree", "")]
    options = []
    if _generic_visible_side(state, "unspecified", part):
        options.append({"id": "__silent_default__", "label": "Unspecified — leave the affected leg unnamed",
                        "generic_side_context": context, "updates": {"standing_generic_side": "unspecified"}})
    for side in anchors:
        if _generic_visible_side(state, side, part):
            options.append({"id": "generic_side_" + side, "label": side.capitalize() + " leg",
                            "leg_side": LEG_SIDE_CLASSES[side], "generic_side_context": context,
                            "updates": {"standing_generic_side": side}})
    if kind in ("forward", "forward_bent") and all(_generic_visible_side(state, side, part) for side in anchors):
        options.append({"id": "generic_side_both", "label": "Both legs", "generic_side_context": context,
                        "updates": {"standing_generic_side": "both", "standing_generic_both_forward_flow": state.get("standing_mode") != "flush_wall_lean",
                                    "standing_generic_forward_degree": "", "standing_generic_both_knee_bend": "bent" if kind == "forward_bent" else "",
                                    "standing_flush_knee_bend": "bent" if kind == "forward_bent" else ""}})
    return {"id": "standing_generic_side", "title": "Standing — Affected Leg",
            "prompt": "Choose the leg for the additional detail, or leave its side unspecified.", "options": options}


def _add_generic_standing_detail(state: Dict[str, Any], clause: str) -> str:
    if not _generic_standing_active(state):
        return clause
    kind = state.get("standing_generic_detail", "")
    side = state.get("standing_generic_side", "")
    text = clause.rstrip(".")
    if kind in ("straight", "slight_bend"):
        if compute_visibility_flags(state)["knees_visible"] and all(_generic_visible_side(state, x, "knee") for x in get_leg_pair_labels(state)):
            text += " and " + ("straight" if kind == "straight" else "slightly bent")
        return text
    if kind == "both_forward" or (kind in ("forward", "forward_bent") and side == "both"):
        if all(_generic_visible_side(state, x, "thigh") for x in get_leg_pair_labels(state)):
            degree = state.get("standing_generic_forward_degree", "") if _generic_both_forward_active(state) else ""
            angle = (degree + " ") if degree in ("slightly", "moderately", "sharply") else ""
            lift = _standing_lift_target(state, "thigh") if _generic_both_forward_active(state) else "none"
            pair = get_leg_pair_labels(state)
            other = next((side for side in pair if side != lift), "") if lift in pair else ""
            lift_thigh = state.get("standing_lift_thigh", "")
            thigh_subject = (f"the {other} thigh" if other else "the other thigh") if lift != "none" and lift_thigh in ("level", "drawn_up") else "the thighs"
            text += ", with " + thigh_subject + " angled " + angle + "forward"
            bend = (state.get("standing_flush_knee_bend", "") if state.get("standing_mode") == "flush_wall_lean"
                    else state.get("standing_generic_both_knee_bend", "") if _generic_both_forward_active(state) else "")
            if bend in ("straight", "bent", "slightly", "moderately", "sharply") and all(_generic_visible_side(state, x, "knee") for x in pair):
                individual_bend = (state.get("standing_lift_knee_bend") in ("slightly", "moderately", "sharply")
                                   and _standing_lift_target(state, "knee") != "none" and _generic_both_forward_active(state))
                knee_subject = (f"the {other} knee" if other else "the other knee") if individual_bend else "the knees"
                text += " and " + knee_subject + " " + ("straight" if bend == "straight" else "bent" if bend == "bent" else bend + " bent")
            return text
        return text
    if side not in (*get_leg_pair_labels(state), "unspecified") or not _generic_visible_side(state, side, "thigh"):
        return text
    subject = "one" if side == "unspecified" else "the " + side
    same_lift = side != "unspecified" and side == _standing_lift_target(state, "thigh")
    if same_lift and state.get("standing_lift_thigh") in ("forward", "level", "drawn_up") and kind in ("forward", "forward_bent"):
        if kind == "forward_bent" and not state.get("standing_lift_knee_bend") and _generic_visible_side(state, side, "knee"):
            return text + f", with {subject} leg bent at the knee"
        return text
    if same_lift and state.get("standing_lift_knee_bend") and kind == "one_bent":
        return text
    if kind == "one_bent":
        if _generic_visible_side(state, side, "knee"):
            degree = state.get("standing_generic_bend_degree", "")
            adjective = degree + " " if degree in ("slightly", "moderately", "sharply") else ""
            return text + f", with {subject} leg {adjective}bent at the knee"
        return text
    if kind == "shift":
        degree = {"slight": "slightly ", "moderate": "moderately ", "wide": "wide "}.get(state.get("standing_generic_shift_degree"), "")
        return text + f", with {subject} leg shifted {degree}outward"
    if kind in ("forward", "forward_bent"):
        if kind == "forward_bent" and _generic_visible_side(state, side, "knee"):
            return text + f", with {subject} leg bent at the knee and the thigh angled forward"
        return text + f", with {subject} thigh angled forward"
    if kind == "backward":
        return text + f", with {subject} thigh shifted backward"
    if kind == "overlap" and _generic_visible_side(state, side, "knee") and _standing_thigh_contact_visible(state):
        return text + f", with {subject} leg slightly bent, the thigh angled inward and the knee tucked behind the other leg"
    return text


def _standing_degree_wording(state: Dict[str, Any], text: str) -> str:
    if state.get("root_posture", "standing") != "standing":
        return text
    if state.get("standing_leg_degree_v2"):
        text = re.sub(r"\bspread apart\b", "spread moderately apart", text)
        if state.get("standing_mode") in ("side_sway", "same_mode_or_neutral", "hip_cock_base"):
            text = re.sub(r"\bshifted outward\b", "shifted moderately outward", text)
        degree = state.get("standing_bend_degree_v2", "")
        if degree in ("moderate", "sharp"):
            text = re.sub(r"(?<!slightly )(?<!moderately )(?<!sharply )\bbent\b(?! thigh)", ("moderately" if degree == "moderate" else "sharply") + " bent", text)
        distance = state.get("standing_step_distance_v2", "")
        if distance in ("slight", "moderate"):
            direction = "forward" if state.get("standing_mode") == "front_step" else "outward"
            text = text.replace("stepped " + direction, "stepped " + ("slightly " if distance == "slight" else "moderately ") + direction)
        if state.get("standing_base_lift_degree_v2"):
            text = re.sub(r"(\bshin (?:is )?raised )slightly( off the ground)", r"\1moderately\2", text)
    return text


_STEP_THIGH_ARCHETYPES = {"standing_front_step", "standing_side_step", "standing_side_step_hip_cock"}


def _standing_step_thigh_target(state: Dict[str, Any]) -> str:
    """Recover the stepped leg only from an explicit generated step clause."""
    if (state.get("root_posture", "standing") != "standing"
            or state.get("pose_archetype") not in _STEP_THIGH_ARCHETYPES
            or state.get("standing_mode") not in ("front_step", "side_step")
            or compute_visibility_flags(state)["legs_visible"] == "none"
            or state.get("_silenced_leg_config")):
        return ""
    text = state.get("standing_leg_clause", "")
    match = re.search(r"\b(?:the (left|right|near|far|lower|upper)|one) (?:leg|thigh) (?:is )?stepped\b", text, re.IGNORECASE)
    if not match:
        return ""
    target = match[1].lower() if match[1] else "unspecified"
    hidden = set()
    for region, count, level, _ in _secondary_details(state):
        if region == "legs" and level == "hip":
            if count == "both":
                hidden.update(get_leg_pair_labels(state))
            elif count in ("left", "right", "near", "far", "lower", "upper"):
                hidden.add(count)
            elif count == "one":
                return ""  # The hidden leg's side is not known.
    if target in hidden or (target == "unspecified" and hidden):
        return ""
    return target


def _standing_step_knee_visible(state: Dict[str, Any]) -> bool:
    target = _standing_step_thigh_target(state)
    if not target or not compute_visibility_flags(state)["knees_visible"]:
        return False
    for region, count, level, _ in _secondary_details(state):
        if region == "legs" and level in ("hip", "thigh", "knee"):
            if count in ("both", "one", target) or target == "unspecified":
                return False
    return True


def _standing_split_torso_visible(state: Dict[str, Any]) -> bool:
    return (state.get("root_posture", "standing") == "standing"
            and state.get("standing_mode") in ("standing_split", "standing_l_split")
            and state.get("standing_split_torso_active") and not state.get("_silenced_leg_config")
            and not _is_torso_omitted(state))


def _build_standing_split_torso_node(state: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": "standing_split_torso_direction", "title": "Standing Split — Torso Tilt Direction",
            "prompt": "Choose the direction the torso tilts in the image, or leave it unspecified. This does not identify either leg.",
            "options": [{"id": "__silent_default__", "label": "Unspecified — no tilt direction described", "updates": {"standing_split_torso_direction": ""}},
                        {"id": "split_torso_left", "label": "Torso tilted towards the left of the image", "updates": {"standing_split_torso_direction": "left"}},
                        {"id": "split_torso_right", "label": "Torso tilted towards the right of the image", "updates": {"standing_split_torso_direction": "right"}}]}


def _standing_split_knee_visible(state: Dict[str, Any], role: str = "supporting") -> bool:
    if (state.get("root_posture", "standing") != "standing" or state.get("standing_mode") not in ("standing_split", "standing_l_split")
            or not state.get("standing_split_bend_active") or state.get("_silenced_leg_config")
            or not compute_visibility_flags(state)["knees_visible"]):
        return False
    match = re.match(r"(?:The (left|right|near|far|lower|upper)|One) (?:leg|thigh) is ", state.get("standing_leg_clause", ""), re.IGNORECASE)
    if not match:
        return False
    opposite = {"left": "right", "right": "left", "near": "far", "far": "near", "lower": "upper", "upper": "lower"}
    raised = match[1].lower() if match[1] else "unspecified"
    target = opposite[raised] if role == "supporting" and raised != "unspecified" else raised
    for region, count, level, _ in _secondary_details(state):
        if region == "legs" and level in ("hip", "thigh", "knee"):
            if count in ("both", "one", target) or target == "unspecified":
                return False
    return True


_SPLIT_BENDS = {"unspecified": "", "straight": "straight", "slight": "slightly bent",
                "moderate": "moderately bent", "sharp": "sharply bent"}


def _build_standing_split_bend_node(state: Dict[str, Any]) -> Dict[str, Any]:
    visibility = [_standing_split_knee_visible(state, "raised"), _standing_split_knee_visible(state, "supporting")]
    options = []
    for raised_id, raised in _SPLIT_BENDS.items():
        for support_id, support in _SPLIT_BENDS.items():
            if (raised_id != "unspecified" and not visibility[0]) or (support_id != "unspecified" and not visibility[1]):
                continue
            oid = "__silent_default__" if raised_id == support_id == "unspecified" else f"split_bends__{raised_id}__{support_id}"
            options.append({"id": oid, "label": f"Raised leg: {raised or 'unspecified'}; supporting leg: {support or 'unspecified'}",
                            "updates": {"standing_split_raised_bend": raised, "standing_split_bend": support}})
    # Previously saved single supporting-leg selections remain replayable.
    for oid, value in (("split_knee_straight", "straight"), ("split_knee_slight", "slightly bent"),
                       ("split_knee_moderate", "moderately bent"), ("split_knee_sharp", "sharply bent")):
        if visibility[1]:
            options.append({"id": oid, "label": "Supporting leg " + value,
                            "updates": {"standing_split_bend": value}})
    return {"id": "standing_split_bend", "title": "Standing Split — Leg Bends",
            "prompt": "Choose the knee bend of the raised and supporting legs independently.",
            "split_bend_controls": {"visible": visibility}, "options": options}


def _add_standing_split_bend(state: Dict[str, Any], clause: str) -> str:
    clauses = []
    for role, key in (("raised", "standing_split_raised_bend"), ("supporting", "standing_split_bend")):
        value = state.get(key, "")
        if _standing_split_knee_visible(state, role) and value in ("straight", "slightly bent", "moderately bent", "sharply bent"):
            clauses.append(f"the {role} leg {value} at the knee")
    if not clauses:
        return clause
    return clause.rstrip(".") + ", with " + " and ".join(clauses) + "."


def _add_standing_split_torso_direction(state: Dict[str, Any], text: str) -> str:
    if not _standing_split_torso_visible(state) or state.get("standing_split_torso_direction") not in ("left", "right"):
        return text
    direction = state["standing_split_torso_direction"] + " of the image"
    if "to the side" in text:
        return text.replace("to the side", "to the " + direction, 1)
    clause = "the torso tilted towards the " + direction
    if text == "Upright":
        return clause.capitalize()
    if text.startswith("Upright,"):
        return clause.capitalize() + text[len("Upright"):]
    return text.rstrip(".") + (", with " if text else "With ") + clause


def _standing_soft_thigh_press(state: Dict[str, Any]) -> bool:
    """An explicitly selected soft press replaces the original crossing module."""
    return (state.get("root_posture", "standing") == "standing"
            and state.get("standing_cross_tier_active") and state.get("standing_cross_tier") == "soft_press"
            and state.get("pose_archetype") in ("standing_cross_step", "standing_cross_step_hip_cock", "standing_thighs_crossed"))


def _standing_cross_tier_context(state: Dict[str, Any]) -> Tuple[str, str]:
    """Allow a tier only for explicit cross-step/thigh-cross with both thighs visible."""
    if (state.get("root_posture", "standing") != "standing" or not state.get("standing_cross_tier_active") or state.get("_standing_cross_tier_suppressed")
            or state.get("_silenced_leg_config") or _is_leg_config_omitted(state)
            or compute_visibility_flags(state)["legs_visible"] == "none"):
        return ("", "")
    for region, count, level, _ in _secondary_details(state):
        if region == "legs" and level == "hip" and count in ("left", "right", "near", "far", "lower", "upper", "one", "both"):
            return ("", "")
    effective = _standing_cross_compile_state(state)
    arch = effective.get("pose_archetype", "")
    clause = effective.get("standing_leg_clause", "")
    side = r"left|right|near|far|upper|lower"
    if arch in ("standing_cross_step", "standing_cross_step_hip_cock"):
        match = re.search(rf"\bthe ({side}) leg stepped forward across the (?:{side}) leg\b", clause, re.IGNORECASE)
        if match: return ("cross-step", match[1].lower())
        if "one leg stepped forward across the other leg" in clause: return ("cross-step", "unspecified")
    elif arch == "standing_thighs_crossed":
        match = re.search(rf"\bthe ({side}) thigh (?:angled forward and crossed over|crossed in front of)", clause, re.IGNORECASE)
        if match: return ("thigh-cross", match[1].lower())
        if re.search(r"\b(?:one|other) thigh (?:angled forward and crossed over|crossed in front of)", clause, re.IGNORECASE):
            return ("thigh-cross", "unspecified")
    return ("", "")


def _build_standing_cross_tier_node(state: Dict[str, Any]) -> Dict[str, Any]:
    options = [("__silent_default__", "Unspecified — do not grade the crossing", ""),
               ("cross_tier_soft_press", "Soft thigh press — thighs pressed gently together, not crossed", "soft_press"),
               ("cross_tier_partial", "Partial cross — overlaps the supporting thigh without reaching its centre", "partial"),
               ("cross_tier_moderate", "Moderate cross — reaches or passes the centre but not the outer edge of the supporting thigh", "moderate"),
               ("cross_tier_deep", "Deep cross — passes beyond the supporting thigh's outer edge", "deep")]
    context = _standing_cross_tier_context(state)
    if not context[0]:
        options = options[:1]
    return {"id": "standing_cross_tier", "title": "Standing Cross — Extent of Crossing",
            "prompt": ("Choose a soft thigh press or compare the crossed thigh with the supporting thigh. If the overlap cannot be judged, choose unspecified."
                       if context[0] else "Both thighs must be visible to grade the crossing; leave it unspecified."),
            "options": [{"id": oid, "label": label, "cross_tier_context": list(context),
                         "updates": {"standing_cross_tier": value}} for oid, label, value in options]}


def _add_standing_cross_tier(state: Dict[str, Any], clause: str) -> str:
    """Keep the crossing degree in the pose name, not in the leg geometry."""
    kind, active = _standing_cross_tier_context(state)
    if kind and _standing_soft_thigh_press(state):
        return "The legs are positioned with the thighs pressed gently together"
    if kind != "thigh-cross" or state.get("standing_cross_tier") not in ("partial", "moderate", "deep"):
        return clause
    opposite = {"left": "right", "right": "left", "near": "far", "far": "near",
                "lower": "upper", "upper": "lower"}
    if active in opposite:
        return f"The legs are crossed at the thighs, with the {active} thigh crossed in front of the {opposite[active]} thigh"
    return "The legs are crossed at the thighs, with one thigh crossed in front of the other"


def _add_standing_cross_pose_tier(state: Dict[str, Any], base: str) -> str:
    """Name explicitly graded crossings without embedding measurements in captions."""
    tier = state.get("standing_cross_tier")
    if tier not in ("partial", "moderate", "deep"):
        return base
    kind, _ = _standing_cross_tier_context(state)
    if kind == "thigh-cross":
        return re.sub(r"\bthigh-cross\b", f"{tier} thigh cross", base, count=1, flags=re.IGNORECASE)
    if kind == "cross-step":
        return re.sub(r"\bcross-step\b", f"{tier} cross-step", base, count=1, flags=re.IGNORECASE)
    return base


def _standing_thigh_cross_knee_target(state: Dict[str, Any]) -> str:
    """Identify only the explicitly crossed thigh; never guess an occluded side."""
    if (state.get("root_posture", "standing") != "standing"
            or state.get("pose_archetype") != "standing_thighs_crossed"
            or not state.get("standing_thigh_cross_knee_active")
            or state.get("_silenced_leg_config") or not compute_visibility_flags(state)["knees_visible"]):
        return ""
    text = state.get("standing_leg_clause", "")
    match = re.search(r"\bthe (left|right|near|far|lower|upper) thigh (?:angled forward and crossed over|crossed in front)", text, re.IGNORECASE)
    if match:
        target = match[1].lower()
    elif re.search(r"\b(?:one|other) thigh (?:angled forward and crossed over|crossed in front)", text, re.IGNORECASE):
        target = "unspecified"
    else:
        return ""
    for region, count, level, _ in _secondary_details(state):
        if region == "legs" and level in ("hip", "thigh", "knee"):
            if count in ("both", "one", target) or target == "unspecified":
                return ""
    return target


def _build_standing_thigh_cross_knee_node(state: Dict[str, Any]) -> Dict[str, Any]:
    soft = _standing_soft_thigh_press(state)
    target = _standing_thigh_cross_knee_target(state)
    subject = ((target.capitalize() + " knee") if target != "unspecified" else "One knee") if soft else "Crossed knee"
    options = [("__silent_default__", "Unspecified — do not describe knee bend", ""),
               ("thigh_cross_knee_straight", f"{subject} straight", "straight"),
               ("thigh_cross_knee_slight", f"{subject} slightly bent", "slightly bent"),
               ("thigh_cross_knee_moderate", f"{subject} moderately bent", "moderately bent"),
               ("thigh_cross_knee_sharp", f"{subject} sharply bent", "sharply bent")]
    return {"id": "standing_thigh_cross_knee_bend", "title": "Soft Thigh Press — Selected Knee Bend" if soft else "Thigh-Cross — Crossed Knee Bend",
            "prompt": f"Is {'one knee' if target == 'unspecified' else 'the ' + target + ' knee'} straight or bent? Choose a degree, or leave it unspecified." if soft else "Is the crossed knee straight or bent? Choose a degree, or leave it unspecified.",
            "options": [{"id": oid, "label": label, "thigh_cross_knee_context": [_standing_thigh_cross_knee_target(state), "soft"] if soft else _standing_thigh_cross_knee_target(state),
                         "updates": {"standing_thigh_cross_knee_bend": value}}
                        for oid, label, value in options]}


def _add_standing_thigh_cross_knee_bend(state: Dict[str, Any], clause: str) -> str:
    target = _standing_thigh_cross_knee_target(state)
    value = state.get("standing_thigh_cross_knee_bend", "")
    if not target or value not in ("straight", "slightly bent", "moderately bent", "sharply bent"):
        return clause
    knee = ("one knee" if _standing_soft_thigh_press(state) else "the crossed knee") if target == "unspecified" else f"the {target} knee"
    text = clause.rstrip(".")
    return text + (", and " if ", with " in text else ", with ") + knee + " " + value


def _needs_standing_step_knee(state: Dict[str, Any]) -> bool:
    return bool(state.get("standing_step_knee_active")) and _standing_step_knee_visible(state)


def _build_standing_step_knee_node(state: Dict[str, Any]) -> Dict[str, Any]:
    context = [state.get("standing_mode", ""), _standing_step_thigh_target(state)]
    options = [("__silent_default__", "Unspecified — do not describe knee bend", ""),
               ("step_knee_straight", "Active leg straight", "straight"),
               ("step_knee_slight", "Active leg slightly bent at the knee", "slightly bent"),
               ("step_knee_moderate", "Active leg moderately bent at the knee", "moderately bent"),
               ("step_knee_bent", "Active leg sharply bent at the knee", "sharply bent")]
    return {"id": "standing_step_knee_bend", "title": "Standing Step — Active Leg Bend",
            "prompt": "Choose the bend of the stepped leg, independently of step width and direction.",
            "options": [{"id": oid, "label": label, "step_knee_context": context,
                         "updates": {"standing_step_knee_bend": value}} for oid, label, value in options]}


def _add_standing_step_knee_bend(state: Dict[str, Any], clause: str) -> str:
    value = state.get("standing_step_knee_bend", "")
    if not state.get("standing_step_knee_active") or value not in ("straight", "slightly bent", "moderately bent", "sharply bent", "bent") or not _standing_step_knee_visible(state):
        return clause
    ending = " and straight" if value == "straight" else f" and {value} at the knee"
    return re.sub(r"(\b(?:the (?:left|right|near|far|lower|upper)|one) leg stepped (?:far forward|forward|wide outward|outward))(?= with the thigh angled forward|[.]?$)",
                  lambda match: match.group(1) + ending, clause, count=1, flags=re.IGNORECASE)


def _needs_standing_step_thigh(state: Dict[str, Any]) -> bool:
    return bool(state.get("standing_step_thigh_active")) and bool(_standing_step_thigh_target(state))


def _build_standing_step_thigh_node(state: Dict[str, Any]) -> Dict[str, Any]:
    context = [state.get("standing_mode", ""), _standing_step_thigh_target(state)]
    options = [
        ("__silent_default__", "Unspecified — do not describe the thigh orientation", ""),
        ("thigh_closed", "Closed thigh — inside thigh closed, front of the thigh displayed", "closed"),
        ("thigh_open", "Open thigh — rotated outward, broadside thigh displayed", "open"),
    ]
    return {"id": "standing_step_thigh_orientation", "title": "Standing Step — Stepped Thigh Orientation",
            "prompt": "Choose the rotation of the stepped thigh, independently of step width and direction.",
            "options": [{"id": oid, "label": label, "step_thigh_context": context,
                         "updates": {"standing_step_thigh_orientation": value}} for oid, label, value in options]}


def _add_standing_step_thigh_orientation(state: Dict[str, Any], clause: str) -> str:
    orientation = state.get("standing_step_thigh_orientation", "")
    target = _standing_step_thigh_target(state)
    if not state.get("standing_step_thigh_active") or orientation not in ("open", "closed") or not target:
        return clause
    text = clause.rstrip(".")
    subject = "the stepped thigh" if target == "unspecified" else f"the {target} thigh"
    # Cropped choices already name the stepped thigh, so avoid repeating it.
    if re.search(r"\b(?:the (?:left|right|near|far|lower|upper)|one) thigh (?:is )?stepped (?:wide outward|outward|(?:far )?forward)$", text, re.IGNORECASE):
        return text + " and " + orientation + "."
    joiner = ", and " if ", with " in text else ", with "
    return text + joiner + subject + " " + orientation + "."


def _standing_knee_pop_thigh_target(state: Dict[str, Any]) -> str:
    """Identify the bent leg in generated knee-pop mechanics, not its support."""
    if (state.get("root_posture", "standing") != "standing"
            or state.get("standing_mode") not in ("knee_pop", "glute_pop")
            or state.get("pose_archetype") not in ("standing_knee_pop", "standing_glute_pop")
            or compute_visibility_flags(state)["legs_visible"] == "none"
            or state.get("_silenced_leg_config")):
        return ""
    side = r"(?:left|right|near|far|lower|upper)"
    width = r"(?:held together|loosely held together|at hip width|spread apart|spread wide apart)"
    text = state.get("standing_leg_clause", "").rstrip(".")
    if not compute_visibility_flags(state)["knees_visible"]:
        text, _ = _assumptive_standing_leg_clause(state, text, "")
    short = re.fullmatch(rf"The legs are {width}, with (?:the ({side})|one) knee (?:slightly bent|bent) and the thigh angled (?:forward|outward)(?: and the knee angled inward)?", text)
    long = re.fullmatch(rf"The legs are {width}, with (?:the ({side})|one) leg straight and vertical, and (?:the ({side})|the other) leg (?:slightly bent|bent) at the knee with the thigh angled (?:forward|outward)(?: and the knee angled inward)?", text)
    cropped = re.fullmatch(rf"The legs are {width}, with (?:the ({side})|one) thigh vertical and (?:the ({side})|the other) thigh angled (?:forward|outward)", text)
    cropped_short = re.fullmatch(rf"The legs are {width}, with (?:the ({side})|one) thigh angled (?:forward|outward)", text)
    if short:
        target = short[1] or "unspecified"
    elif cropped_short and state.get("pose_archetype") == "standing_knee_pop":
        target = cropped_short[1] or "unspecified"
    elif cropped and state.get("pose_archetype") == "standing_knee_pop":
        opposite = {"left": "right", "right": "left", "near": "far", "far": "near", "lower": "upper", "upper": "lower"}
        if cropped[1] and (not cropped[2] or opposite[cropped[1]] != cropped[2]):
            return ""
        target = cropped[2] or "unspecified"
    elif long:
        opposite = {"left": "right", "right": "left", "near": "far", "far": "near", "lower": "upper", "upper": "lower"}
        if long[1] and (not long[2] or opposite[long[1]] != long[2]):
            return ""
        target = long[2] or "unspecified"
    else:
        return ""
    for region, count, level, _ in _secondary_details(state):
        if region == "legs" and level == "hip":
            if count in ("both", "one", target) or target == "unspecified":
                return ""
    return target


def _needs_standing_knee_pop_thigh(state: Dict[str, Any]) -> bool:
    return bool(state.get("standing_knee_pop_thigh_active")) and bool(_standing_knee_pop_thigh_target(state))


def _build_standing_knee_pop_thigh_node(state: Dict[str, Any]) -> Dict[str, Any]:
    context = [state.get("standing_mode", ""), _standing_knee_pop_thigh_target(state)]
    options = [("__silent_default__", "Unspecified — do not describe the thigh orientation", ""),
               ("thigh_closed", "Closed thigh — inside thigh closed, front of the thigh displayed", "closed"),
               ("thigh_open", "Open thigh — rotated outward, broadside thigh displayed", "open")]
    cropped = not compute_visibility_flags(state)["knees_visible"]
    return {"id": "standing_knee_pop_thigh_orientation", "title": "Knee-Pop — " + ("Angled" if cropped else "Bent") + " Thigh Orientation",
            "prompt": "Choose the rotation of the " + ("angled" if cropped else "bent") + " thigh, independently of its direction and leg width.",
            "options": [{"id": oid, "label": label, "knee_pop_thigh_context": context,
                         "updates": {"standing_knee_pop_thigh_orientation": value}} for oid, label, value in options]}


def _add_standing_knee_pop_thigh_orientation(state: Dict[str, Any], clause: str) -> str:
    value = state.get("standing_knee_pop_thigh_orientation", "")
    target = _standing_knee_pop_thigh_target(state)
    if not state.get("standing_knee_pop_thigh_active") or value not in ("open", "closed") or not target:
        return clause
    subject = ("the angled thigh" if not compute_visibility_flags(state)["knees_visible"] else "the bent thigh") if target == "unspecified" else f"the {target} thigh"
    text = clause.rstrip(".")
    return text + (", and " if ", with " in text else ", with ") + subject + " " + value + "."


_STANDING_STAGGER_LABELS = {"slight": "slight stagger", "moderate": "moderate stagger",
                            "long": "long stagger", "very_long": "very long stagger"}


def _standing_stagger_visible(state: Dict[str, Any]) -> bool:
    """Only describe a two-leg depth relationship when both thighs are visible."""
    if (state.get("root_posture", "standing") != "standing"
            or state.get("standing_mode") in ("single_leg_occluded", "standing_split", "standing_l_split")
            or state.get("_silenced_leg_config") or _is_leg_config_omitted(state)
            or compute_visibility_flags(state)["legs_visible"] == "none"):
        return False
    for region, count, level, _ in _secondary_details(state):
        if region == "legs" and level == "hip" and count in ("left", "right", "near", "far", "lower", "upper", "one", "both"):
            return False
    return True


def _standing_thigh_contact_visible(state: Dict[str, Any]) -> bool:
    """Offer contact only for a generic bilateral stance with both thighs visible."""
    return (state.get("standing_mode") in ("same_mode_or_neutral", "hip_cock_base", "thigh_up_uncrossed")
            and _standing_stagger_visible(state))


def _needs_standing_thigh_contact(state: Dict[str, Any]) -> bool:
    return (bool(state.get("standing_thigh_contact_active"))
            and not state.get("_standing_thigh_contact_suppressed")
            and _standing_thigh_contact_visible(state))


def _build_standing_thigh_contact_node(state: Dict[str, Any]) -> Dict[str, Any]:
    options = [("__silent_default__", "Unspecified — do not describe thigh contact", ""),
               ("thigh_contact_touching", "Thighs touching", "touching"),
               ("thigh_contact_small_gap", "Small thigh gap", "small_gap"),
               ("thigh_contact_prominent_gap", "Prominent thigh gap", "prominent_gap")]
    if not _needs_standing_thigh_contact(state):
        options = options[:1]
    return {"id": "standing_thigh_contact", "title": "Standing — Thigh Contact",
            "prompt": "Are the thighs touching, or is there a visible gap? Leave unspecified if it cannot be judged.",
            "options": [{"id": oid, "label": label, "updates": {"standing_thigh_contact": value}}
                        for oid, label, value in options]}


def _add_standing_thigh_contact(state: Dict[str, Any], clause: str) -> str:
    value = state.get("standing_thigh_contact", "")
    if not _needs_standing_thigh_contact(state) or value not in ("touching", "small_gap", "prominent_gap"):
        return clause
    text = clause.rstrip(".")
    if value != "touching":
        # A gap is incompatible with saying the legs are held together.
        # Only rewrite the exact generated generic clause, never custom text.
        text = re.sub(r"^The legs are held together and straight(?=,|$)", "The legs are straight", text)
        text = re.sub(r"^The legs are held together(?=,|$)", "The thighs are vertical", text)
    detail = {"touching": "The thighs are touching", "small_gap": "There is a small thigh gap",
              "prominent_gap": "There is a prominent thigh gap"}[value]
    return text + ". " + detail + "."


def _needs_standing_stagger(state: Dict[str, Any]) -> bool:
    return bool(state.get("standing_stagger_active")) and _standing_stagger_visible(state)


def _standing_stagger_forced_side(state: Dict[str, Any]) -> str:
    """An explicitly forward-stepped leg cannot be behind the other leg."""
    arch = state.get("pose_archetype")
    if _standing_soft_thigh_press(state):
        return ""
    if arch == "standing_front_step":
        target = _standing_step_thigh_target(state)
        return target if target not in ("", "unspecified") else ""
    if arch in ("standing_cross_step", "standing_cross_step_hip_cock"):
        clause, _ = _assumptive_standing_leg_clause(state, state.get("standing_leg_clause", ""), state.get("standing_trailing_leg_clause", ""))
        m = re.fullmatch(r"The legs are crossed, with the (left|right|near|far|lower|upper) leg stepped forward across the (?:left|right|near|far|lower|upper) leg", clause.rstrip("."))
        return m[1] if m else ""
    return ""


def _build_standing_stagger_node(state: Dict[str, Any]) -> Dict[str, Any]:
    choices = [{"id": "__silent_default__", "label": "Aligned — silent default (no stagger described)",
                "updates": {"standing_stagger_tier": "", "standing_stagger_side": ""}}]
    for tier, label in _STANDING_STAGGER_LABELS.items():
        choices.append({"id": "stagger_" + tier, "label": label.capitalize(),
                        "updates": {"standing_stagger_tier": tier, "standing_stagger_side": ""}})
    return {"id": "standing_stagger", "title": "Standing — Front-to-Back Stagger",
            "prompt": "Choose the front-to-back separation independently of lateral width; select the forward leg next.",
            "options": choices}


def _build_standing_stagger_side_node(state: Dict[str, Any]) -> Dict[str, Any]:
    forced = _standing_stagger_forced_side(state)
    anchors = get_leg_pair_labels(state)
    options = [{"id": "__silent_default__", "label": "Unspecified — leave the forward leg unnamed",
                "stagger_side_context": [state.get("standing_stagger_tier"), forced],
                "updates": {"standing_stagger_side": "unspecified"}}]
    for side in anchors:
        if forced and side != forced:
            continue
        options.append({"id": "stagger_side_" + side, "label": side.capitalize() + " leg forward",
                        "leg_side": LEG_SIDE_CLASSES[side],
                        "stagger_side_context": [state.get("standing_stagger_tier"), forced],
                        "updates": {"standing_stagger_side": side}})
    return {"id": "standing_stagger_side", "title": "Standing — Forward Leg",
            "prompt": ("Choose the forward leg. The selected forward step identifies its side." if forced
                       else "Choose which leg is forward, or leave its side unspecified."), "options": options}


def _add_standing_stagger(state: Dict[str, Any], clause: str) -> str:
    tier = state.get("standing_stagger_tier", "")
    side = state.get("standing_stagger_side", "")
    if not _needs_standing_stagger(state) or tier not in _STANDING_STAGGER_LABELS or side not in (*get_leg_pair_labels(state), "unspecified"):
        return clause
    forced = _standing_stagger_forced_side(state)
    if forced and side not in (forced, "unspecified"):
        return clause
    # Older generated same-mode stagger choices already state an ungraded
    # offset; replace that exact clause when a new tier is explicitly chosen.
    text = re.sub(r"^The legs are staggered, with the thighs vertical, the (?:left|right|near|far|lower|upper|one) leg positioned forward(?=,|\.|$)",
                  "The thighs are vertical", clause.rstrip("."), count=1)
    subject = "one leg" if side == "unspecified" else f"the {side} leg"
    return text.rstrip(".") + f". The legs are in a {_STANDING_STAGGER_LABELS[tier]}, with {subject} positioned forward."


def _build_standing_propped_surface_node(state: Dict[str, Any]) -> Dict[str, Any]:
    leg1, leg2 = get_leg_pair_labels(state, "first")
    options: List[Dict[str, Any]] = []

    for contact in ("knee", "foot"):
        for surf in ("raised surface", "block"):
            for arch_mode, arch_label, arch_clause in [
                ("upright", "Standard / Upright-Chest", ""),
                ("bent_over_glute_arch", "Combined with bent-over glute-arch", " in a bent-over glute-arch pose"),
            ]:
                for s_leg, p_leg in [(leg1, leg2), (leg2, leg1)]:
                    if contact == "knee":
                        leg_cfg = (
                            f"The {s_leg} leg is straight and vertical, while the {p_leg} leg is raised onto the {surf} "
                            f"and bent at the knee with the thigh angled forward and outward, and the shin resting level on the {surf}"
                        )
                    else:
                        leg_cfg = (
                            f"The {s_leg} leg is straight and vertical, while the {p_leg} leg is raised onto the {surf} "
                            f"and bent at the knee with the thigh angled upward and outward and the shin vertical"
                        )
                    options.append(
                        {
                            "id": f"prop_{contact}_{surf.replace(' ', '_')}_{arch_mode}_{s_leg}",
                            "label": f"Standing with one {contact} on a {surf}{arch_clause} ({s_leg} straight, {p_leg} raised onto {surf})",
                            "updates": {
                                "propped_pose_prefix": f"Standing with one {contact} on a {surf}{arch_clause}",
                                "standing_leg_clause": leg_cfg,
                                "skip_standing_foot_stance": True,
                            },
                        }
                    )

    options = organize_leg_pair_options(options)

    return {
        "id": "standing_propped_surface",
        "title": "Phase 2 (Standing) — Propped Knee/Foot on Surface Configuration",
        "prompt": "Select the propped limb (knee vs. foot), surface type (raised surface vs. block), and bent-over glute-arch combination:",
        "options": options,
    }


def _standing_foot_lift_choices(state: Dict[str, Any], leg_label: bool = False) -> List[Dict[str, str]]:
    """Shared visible-side choices for optional lift, independent of leg detail."""
    if (state.get("root_posture", "standing") != "standing" or not compute_visibility_flags(state)["feet_visible"]
            or state.get("pose_archetype") in ("standing_leg_lift", "standing_knee_lift")):
        return []
    anchors = get_leg_pair_labels(state)
    if state.get("standing_mode") == "single_leg_occluded":
        anchors = anchors[:1]
    hidden = _secondary_hidden_leg_parts(state, "foot").intersection(anchors)
    part = "leg" if leg_label else "foot"
    choices = [{"id": "none", "label": f"No lifted {part} (silent default)"}]
    choices.extend({"id": side, "label": f"{side.capitalize()} {part} lifted"} for side in anchors if side not in hidden)
    if len(anchors) == 2 and not hidden:
        choices.append({"id": "unspecified", "label": f"One {part} lifted (side unspecified)"})
    return choices


def _build_standing_distal_orientation_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """Select visible distal direction and independent toe support together."""
    vis = compute_visibility_flags(state)
    first, second = get_leg_pair_labels(state, "first")
    single = state.get("standing_mode") == "single_leg_occluded"
    anchors = [first] if single else [first, second]
    part = "foot" if vis["feet_visible"] else "knee" if vis["knees_visible"] else "thigh"
    plural = {"foot": "feet", "knee": "knees", "thigh": "thighs"}[part]
    directions = [("none", "none", "Parallel / straight (silent default)")]
    for direction in ("inward", "outward"):
        for leg in anchors:
            directions.append((leg if direction == "inward" else "none",
                               leg if direction == "outward" else "none",
                               f"{leg.capitalize()} {part} angled {direction}"))
        if not single:
            directions.append(("both" if direction == "inward" else "none",
                               "both" if direction == "outward" else "none",
                               f"Both {plural} angled {direction}"))
    if not single:
        for inward, outward in ((first, second), (second, first)):
            directions.append((inward, outward,
                               f"{inward.capitalize()} {part} angled inward, {outward} {part} angled outward"))
    props = [("none", "no feet propped on the toes")]
    if vis["feet_visible"]:
        props += [(leg, f"{leg} foot propped on the toes") for leg in anchors]
        if not single:
            props.append(("both", "both feet propped on the toes"))
    options = []
    for inward, outward, direction_label in directions:
        for prop, prop_label in props:
            # Preserve existing inward option IDs for saved UI and integrations.
            direction_id = (inward if outward == "none" else
                            f"outward_{outward}" if inward == "none" else
                            f"inward_{inward}_outward_{outward}")
            options.append({"id": f"distal_{direction_id}_toes_{prop}",
                            "label": f"{direction_label}; {prop_label}" if vis["feet_visible"] else direction_label,
                            "updates": {"standing_distal_inward": inward, "standing_distal_outward": outward,
                                        "standing_distal_splayed": False, "standing_distal_angle_tier": "normal", "standing_toes_propped": prop,
                                        "standing_toe_in_combo": inward == "both" and vis["feet_visible"],
                                        "propped_on_toes": False}})
    # Splay is a bilateral foot-only direction, not a degree of outward angle.
    if state.get("root_posture", "standing") == "standing" and vis["feet_visible"] and not single:
        for prop, prop_label in props:
            options.append({"id": f"distal_splayed_outward_toes_{prop}",
                            "label": f"Both feet splayed outward; {prop_label}",
                            "updates": {"standing_distal_inward": "none", "standing_distal_outward": "none",
                                        "standing_distal_splayed": True, "standing_distal_angle_tier": "normal",
                                        "standing_toes_propped": prop, "standing_toe_in_combo": False,
                                        "propped_on_toes": False}})
    # Record this independent choice alongside whichever direction/toe bucket
    # is selected, so edit/review/undo can replay it with the original choice.
    lifted = state.get("standing_lifted_foot", "none")
    for option in options:
        option["updates"]["standing_lifted_foot"] = lifted
        option["updates"]["standing_lift_height_active"] = state.get("standing_lift_height_active", False)
    node = {"id": "standing_distal_orientation", "title": "Standing — Direction & Toe Support",
            "prompt": "Choose the visible foot, knee, or thigh direction and, when feet are visible, which feet are propped on the toes. Parallel/straight is silent.",
            "options": options}
    lift_choices = _standing_foot_lift_choices(state)
    if lift_choices:
        node["foot_lift_choices"] = lift_choices
        node["prompt"] += " Optionally choose a lifted foot before sorting direction and toe support."
    return node


def _build_standing_lift_height_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """Height is separate from direction and applies to the selected foot."""
    target = state.get("standing_lifted_foot", "none")
    choices = [
        ("__silent_default__", "Unknown — keep the existing unspecific lift wording", ""),
        ("lift_low", "Low — foot raised slightly off the ground (foot-lift)", "low"),
        ("lift_middle", "Moderate — shin raised moderately off the ground (shin-lift unless thigh is raised)", "middle"),
        ("lift_high", "High — shin raised sharply off the ground (shin-lift unless thigh is raised)", "high"),
    ]
    return {"id": "standing_lift_height", "title": "Standing — Lift Height",
            "prompt": "How high is the selected foot or shin raised?",
            "modifiers": [{"id": "standing_wall_braced", "label": "Raised foot against a vertical surface",
                           "description": "Names the pose wall-braced leg-lift; choose lift height separately."}],
            "options": [{"id": oid, "label": label, "lift_context": target,
                         "updates": {"standing_lift_height": tier, "standing_lift_degree_v2": bool(tier)}} for oid, label, tier in choices]}


def _needs_standing_lift_height(state: Dict[str, Any]) -> bool:
    return bool(state.get("standing_lift_height_active")) and _standing_visible_lifted_foot(state) != "none"


def _build_standing_distal_angle_tier_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """Choose one degree for the selected non-parallel visible parts."""
    return {"id": "standing_distal_angle_tier", "title": "Standing — Angle Degree",
            "prompt": "Choose the angle degree. If both sides are angled, the selected degree applies to both.",
            "options": [{"id": f"distal_angle_{tier}", "label": label,
                         "updates": {"standing_distal_angle_tier": tier, "standing_distal_degree_v2": True}}
                        for tier, label in (("mild", "Angled slightly"),
                                            ("normal", "Angled moderately"),
                                            ("sharp", "Angled sharply"))]}


def _standing_has_distal_angle(state: Dict[str, Any]) -> bool:
    return (state.get("standing_distal_inward", "none") != "none" or
            state.get("standing_distal_outward", "none") != "none")


def _standing_toe_in_active(state: Dict[str, Any]) -> bool:
    if state.get("root_posture", "standing") != "standing" or not compute_visibility_flags(state)["feet_visible"]:
        return False
    if _secondary_hidden_leg_parts(state, "foot").intersection(get_leg_pair_labels(state)):
        return False
    if "standing_distal_inward" in state:
        return state["standing_distal_inward"] == "both" and state.get("standing_mode") != "single_leg_occluded"
    # Older records: only explicit bilateral foot wording proves both feet.
    return bool(re.search(r"with the feet [^,]* and angled inward(?:\.|$)", state.get("standing_foot_stance_clause", "")))


def _standing_side_sway_wide_shift(state: Dict[str, Any]) -> bool:
    """Side-sway's wide shift adds side-step; ordinary shifts and foot angles do not."""
    if (state.get("root_posture", "standing") != "standing"
            or state.get("pose_archetype") not in ("standing_side_sway", "standing_side_sway_hip_cock")
            or state.get("standing_mode", "side_sway") != "side_sway"
            or state.get("_silenced_leg_config") or state.get("_silenced_standing_leg_details")
            or compute_visibility_flags(state)["legs_visible"] == "none"):
        return False
    if "standing_side_sway_shift_tier" in state:
        return state["standing_side_sway_shift_tier"] == "wide outward"
    # Workspaces predating the structured tier stored only a caption clause.
    # Normalize only the known old generated forms, then match the entire
    # clause so custom descriptions and unrelated wide stances are not guessed.
    clause, trailing = _assumptive_standing_leg_clause(
        state, state.get("standing_leg_clause", ""), state.get("standing_trailing_leg_clause", ""))
    return not trailing and bool(re.fullmatch(
        r"The legs are (?:at hip width|spread apart|spread wide apart), with the "
        r"(?:left|right|near|far|lower|upper) leg shifted wide outward\.?", clause))


def _standing_add_sway_side_step(base: str, state: Dict[str, Any]) -> str:
    if _standing_side_sway_wide_shift(state) and "side-sway side-step" not in base:
        return base.replace("side-sway", "side-sway side-step", 1)
    return base


def _standing_visible_lifted_foot(state: Dict[str, Any]) -> str:
    """Only claim a lift for a foot that can actually be seen."""
    target = state.get("standing_lifted_foot", "none")
    if target == "none" or state.get("root_posture", "standing") != "standing" or not compute_visibility_flags(state)["feet_visible"]:
        return "none"
    pair = get_leg_pair_labels(state)
    hidden = _secondary_hidden_leg_parts(state, "foot").intersection(pair)
    if target == "unspecified":
        return target if not hidden else "none"
    return target if target in pair and target not in hidden else "none"


def _standing_base_foot_visible(state: Dict[str, Any]) -> bool:
    if not compute_visibility_flags(state)["feet_visible"]:
        return False
    text = state.get("standing_leg_clause", "")
    match = re.fullmatch(r"(?:The (left|right|near|far|lower|upper)|One) foot is raised slightly off the ground\.?", text, re.IGNORECASE)
    if not match:
        return False
    hidden = _secondary_hidden_leg_parts(state, "foot").intersection(get_leg_pair_labels(state))
    return match[1].lower() not in hidden if match[1] else not hidden


def _standing_base_lifted_foot(state: Dict[str, Any]) -> str:
    if (state.get("root_posture", "standing") != "standing"
            or state.get("pose_archetype") not in ("standing_leg_lift", "standing_knee_lift")
            or state.get("standing_base_lift_tier") != "low"
            or state.get("_silenced_leg_config") or not _standing_base_foot_visible(state)):
        return "none"
    match = re.match(r"(?:The (left|right|near|far|lower|upper)|One) foot is raised", state.get("standing_leg_clause", ""), re.IGNORECASE)
    return (match[1].lower() if match and match[1] else "unspecified")


def _standing_effective_lifted_foot(state: Dict[str, Any]) -> str:
    optional = _standing_visible_lifted_foot(state)
    return optional if optional != "none" else _standing_base_lifted_foot(state)


def _hidden_standing_base_foot(state: Dict[str, Any]) -> bool:
    return (state.get("root_posture", "standing") == "standing"
            and state.get("pose_archetype") in ("standing_leg_lift", "standing_knee_lift")
            and state.get("standing_base_lift_tier") == "low"
            and not _standing_base_foot_visible(state))


def _add_standing_foot_lift_module_basic(base: str, state: dict) -> str:
    fundamental_low = (state.get("pose_archetype") in ("standing_leg_lift", "standing_knee_lift")
                       and state.get("standing_base_lift_tier") == "low"
                       and not state.get("_silenced_leg_config"))
    if fundamental_low:
        if _standing_base_foot_visible(state):
            base = re.sub(r"\bleg-lift\b", "foot-lift", base, count=1, flags=re.IGNORECASE)
        else:
            base = re.sub(r"\bleg-lift\s*", "", base, count=1, flags=re.IGNORECASE)
            base = re.sub(r"Standing in a pose\b", "Standing", base, count=1)
    if state.get("pose_archetype") in ("standing_leg_lift", "standing_knee_lift"):
        raw = state.get("standing_leg_clause", "")
        if (_standing_lift_target(state, "knee") != "none"
                and compute_visibility_flags(state)["shins_visible"]
                and re.match(r"(?:The (?:left|right|near|far|lower|upper)|One) shin is raised", raw, re.I)):
            base = re.sub(r"\bleg-lift\b", "shin-lift", base, count=1, flags=re.I)
    if _standing_visible_lifted_foot(state) == "none":
        return base
    height = state.get("standing_lift_height", "") if state.get("standing_lift_height_active") else ""
    module = "foot-lift" if height == "low" else "shin-lift" if height in ("middle", "high") else "leg-lift"
    # The fundamental standing lift already names the lift; don't duplicate it.
    if re.search(r"\b(?:leg|shin|foot)[- ]lift\b", base, re.IGNORECASE):
        return base
    head, sep, tail = base.partition(",")
    modifier = re.search(r"\b(?:toe-in|hip-cock|hip-tilt)\b", head, re.IGNORECASE)
    if modifier and re.search(r"\bpose\b", head, re.IGNORECASE):
        head = head[:modifier.start()] + module + " " + head[modifier.start():]
        return head + sep + tail
    return _add_pelvic_pose_module(base, module)


def _standing_lift_target(state: Dict[str, Any], part: str = "thigh") -> str:
    """The selected lift side, if that particular part is visible."""
    if (state.get("root_posture", "standing") != "standing" or state.get("_silenced_leg_config")
            or _is_leg_config_omitted(state)):
        return "none"
    vis = compute_visibility_flags(state)
    if vis["legs_visible"] == "none" or (part == "knee" and not vis["knees_visible"]):
        return "none"
    target = _standing_visible_lifted_foot(state)
    if target == "none" and state.get("pose_archetype") in ("standing_leg_lift", "standing_knee_lift"):
        match = re.match(r"(?:The (left|right|near|far|lower|upper)|One) (?:foot|shin|thigh) is raised", state.get("standing_leg_clause", ""), re.I)
        target = (match.group(1).lower() if match and match.group(1) else "unspecified" if match else "none")
    pair = get_leg_pair_labels(state)
    if target not in (*pair, "unspecified"):
        return "none"
    if part == "knee":
        hidden = _secondary_hidden_leg_parts(state, "knee").intersection(pair)
    else:
        hidden = {count for region, count, level, _ in _secondary_details(state)
                  if region == "legs" and level == "hip" and count in (*pair, "both")}
        if "both" in hidden:
            hidden.update(pair)
    return "none" if target in hidden or (target == "unspecified" and hidden) else target


def _standing_lift_thigh_position(state: Dict[str, Any]) -> str:
    target = _standing_lift_target(state, "thigh")
    if target == "none":
        return ""
    position = state.get("standing_lift_thigh", "")
    if position in ("forward", "level", "drawn_up"):
        return position
    # A previously chosen generic standing thigh detail already describes the
    # same leg. Never infer an unidentified side from a different leg.
    if _generic_both_forward_active(state) or (_generic_standing_active(state) and state.get("standing_generic_detail") == "both_forward"):
        return "forward"
    if (target != "unspecified" and _generic_standing_active(state) and state.get("standing_generic_detail") in ("forward", "forward_bent")
            and state.get("standing_generic_side") == target):
        return "forward"
    if target == "unspecified":
        return ""
    text = state.get("standing_leg_clause", "")
    subject = r"the " + re.escape(target)
    boundary = r"\b(?:the|one) (?:left|right|near|far|lower|upper|other) (?:leg|knee|thigh)\b"
    # Do not cross into another leg's clause while matching its thigh.
    if re.search(rf"\b{subject} (?:leg|knee|thigh)\b(?:(?!{boundary})[^.])*?\b(?:the thigh|thigh) angled forward\b", text, re.I):
        return "forward"
    return ""


def _add_standing_lift_mechanics(state: Dict[str, Any], clause: str) -> str:
    target = _standing_lift_target(state, "thigh")
    if target == "none":
        return clause
    thigh = {"forward": "angled forward", "level": "raised level", "drawn_up": "drawn up"}.get(state.get("standing_lift_thigh", ""), "")
    bend = state.get("standing_lift_knee_bend", "") if _standing_lift_target(state, "knee") != "none" else ""
    if thigh == "angled forward" and _generic_both_forward_active(state):
        # The bilateral forward angle already describes the raised thigh.
        thigh = ""
    if bend not in ("slightly", "moderately", "sharply"):
        bend = ""
    if not thigh and not bend:
        return clause
    subject = "one" if target == "unspecified" else "the " + target
    # A fundamental lift starts with a single generated subject. Reword that
    # sentence as a unit instead of contradicting or repeating the chosen part.
    simple = re.match(r"^(The (?:left|right|near|far|lower|upper)|One) (foot|shin|thigh) is (raised[^,.]*)(.*)$", clause.rstrip("."), re.I)
    if simple and simple.group(1).lower() == subject.lower():
        lead, part, raised, suffix = simple.groups()
        details = []
        if thigh:
            details.append("the thigh " + thigh)
        elif part == "thigh":
            details.append("the thigh " + raised)
        if part != "thigh":
            details.append("the " + part + " " + raised)
        body = lead + " leg is " + (bend + " bent at the knee" if bend else "raised")
        if details:
            body += ", with " + " and ".join(details)
        return body + suffix + "."
    text = clause.rstrip(".")
    if target in get_leg_pair_labels(state):
        opposite = next((x for x in get_leg_pair_labels(state) if x != target), None)
        if thigh and opposite:
            text = re.sub(r"\bthe thighs vertical\b", f"the {opposite} thigh vertical", text, flags=re.I)
        # Preserve a straight knee if only the thigh moved, but never leave a
        # raised leg described as vertical. An explicit bend replaces straight.
        if thigh or bend:
            pattern = rf"(\b{re.escape(subject)} leg (?:is )?)straight(?: and vertical)?\b"
            text = re.sub(pattern, lambda m: m.group(1) + (bend + " bent at the knee" if bend else "straight"), text, flags=re.I)
    # Generic bilateral straightness cannot include the newly bent leg.
    if bend and target in get_leg_pair_labels(state):
        opposite = next((x for x in get_leg_pair_labels(state) if x != target), None)
        if opposite:
            text = re.sub(r"(The legs are [^,.]+?) and straight(?=,|$)", rf"\1, with the {opposite} leg straight", text, count=1)
    added_details = []
    if thigh:
        # Update a clearly linked existing thigh rather than stating two
        # different positions for it. Preserve other directional modifiers.
        boundary = r"\b(?:the|one) (?:left|right|near|far|lower|upper|other) (?:leg|knee|thigh)\b"
        pattern = rf"(\b{re.escape(subject)} (?:leg|knee)\b(?:(?!{boundary})[^.])*?\b(?:the thigh|thigh) )(?:angled forward|raised level|drawn up)"
        text, replaced = re.subn(pattern, lambda m: m.group(1) + thigh, text, count=1, flags=re.I)
        if not replaced and not re.search(rf"\b{re.escape(subject)} thigh {re.escape(thigh)}\b", text, re.I):
            added_details.append(f"{subject} thigh {thigh}")
    if bend:
        pattern = rf"(\b{re.escape(subject)} leg (?:is )?)(?:(?:slightly|moderately|sharply) )?bent(?: at the knee)?"
        text, replaced = re.subn(pattern, lambda m: m.group(1) + bend + " bent at the knee", text, count=1, flags=re.I)
        if not replaced:
            added_details.append(f"{subject} leg {bend} bent at the knee")
    if added_details:
        # Combine only this exact generated simple standing-lift structure;
        # don't flatten arbitrary saved clauses or nested relationships.
        sides = "left|right|near|far|lower|upper"
        match = re.fullmatch(
            rf"(The legs are (?:held together|loosely held together|at hip width|spread apart|spread wide apart)(?: and straight)?)"
            rf"(?:, with (the (?:{sides}) leg straight))?, with "
            rf"((?:the (?:{sides})|one) (?:foot|shin) raised (?:(?:slightly|moderately|sharply) )?off the ground)", text, re.I)
        if match:
            existing = [detail for detail in (match[2], match[3]) if detail]
            text = match[1] + ", with " + _join_parallel_details([*existing, *added_details])
        else:
            text += ", with " + _join_parallel_details(added_details)
    return text + "."


def _standing_wall_braced_target(state: Dict[str, Any]) -> str:
    if (not state.get("standing_wall_braced") or state.get("root_posture", "standing") != "standing"
            or state.get("_silenced_leg_config") or _is_leg_config_omitted(state)
            or not compute_visibility_flags(state)["feet_visible"]):
        return "none"
    target = _standing_visible_lifted_foot(state)
    if target != "none":
        return target
    if state.get("pose_archetype") not in ("standing_leg_lift", "standing_knee_lift"):
        return "none"
    clause = state.get("standing_leg_clause", "")
    match = re.match(r"(?:The (left|right|near|far|lower|upper)|One) (?:foot|shin|thigh) is raised", clause, re.I)
    if not match:
        return "none"
    target = match.group(1).lower() if match.group(1) else "unspecified"
    hidden = _secondary_hidden_leg_parts(state, "foot").intersection(get_leg_pair_labels(state))
    return "none" if (target in hidden or (target == "unspecified" and hidden)) else target


def _add_standing_foot_lift_module(base: str, state: dict) -> str:
    base = _add_standing_foot_lift_module_basic(base, state)
    thigh = _standing_lift_thigh_position(state)
    if thigh:
        # A forward-angled thigh becomes a leg-lift once the shin is lifted;
        # level/drawn-up thighs themselves constitute a leg lift.
        module_pattern = r"\b(?:foot|shin)[- ]lift\b" if thigh in ("level", "drawn_up") else r"\bshin[- ]lift\b"
        base = re.sub(module_pattern, "leg-lift", base, count=1, flags=re.I)
    if _standing_wall_braced_target(state) != "none":
        base = re.sub(r"\b(?:foot|shin|leg)[- ]lift\b", "wall-braced leg-lift", base, count=1, flags=re.I)
    return base


def _add_standing_wall_brace_clause(state: Dict[str, Any], clause: str) -> str:
    target = _standing_wall_braced_target(state)
    if target == "none":
        return clause
    foot = "the raised foot" if target == "unspecified" else f"the {target} foot"
    return _coordinate_leg_with_clause(clause, f"{foot} braced against a vertical surface")


def _standing_distal_standalone_base(state: Dict[str, Any]) -> str:
    """Preserve the selected standing module when using the new foot phase."""
    arch = state.get("pose_archetype", "")
    nouns = {"standing_power_stance": "power-stance", "standing_semi_crouch": "semi-crouch",
             "standing_knee_bend": "semi-crouch", "standing_hip_dip_straddle": "hip-dip straddle",
             "standing_hip_hike": "hip-hike", "standing_knee_pop": "knee-pop",
             "standing_front_brace": "front-brace", "standing_front_step": "front-step",
             "standing_side_step": "side-step", "standing_side_step_hip_cock": "side-step",
             "standing_side_sway": "side-sway", "standing_side_sway_hip_cock": "side-sway",
             "standing_thigh_squeeze": "thigh-squeeze", "standing_thigh_squeeze_hip_cock": "thigh-squeeze",
             "standing_leg_lift": "leg-lift", "standing_knee_lift": "leg-lift",
             "standing_split": "standing split", "standing_l_split": "standing L-split",
             "standing_glute_pop": "glute-pop", "standing_bent_over_glute_arch": "bent-over glute-arch",
             "standing_knee_cross": "knee-cross", "standing_knee_cross_hip_tilt": "knee-cross",
             "standing_cross_step": "cross-step", "standing_cross_step_hip_cock": "cross-step",
             "standing_glute_shelf": "glute-shelf"}
    if _standing_soft_thigh_press(state):
        base = "Standing in a soft thigh press pose"
    elif arch == "standing_propped_surface":
        base = state.get("propped_pose_prefix", "Standing with one knee or foot on a raised surface")
    elif arch == "standing_macro_thigh_slab":
        base = f"Standing, with the inner thighs {state.get('macro_inner_thigh_state', 'pressed together')}"
    elif arch == "standing_thighs_crossed":
        base = "Standing in a thigh-cross pose"
    elif arch in nouns:
        base = f"Standing in a {nouns[arch]} pose"
    elif arch == "standing_hip_cock":
        base = "Standing in a hip-cock pose"
    else:
        base = state.get("standing_base_text", "Standing")
    hc = bool(state.get("standing_hip_cock") or arch in ("standing_side_step_hip_cock", "standing_side_sway_hip_cock",
                                                           "standing_thigh_squeeze_hip_cock", "standing_cross_step_hip_cock"))
    special = ("standing_knee_cross", "standing_knee_cross_hip_tilt", "standing_glute_pop",
               "standing_bent_over_glute_arch", "standing_propped_surface", "standing_glute_shelf")
    if hc and arch not in special and "hip-cock" not in base:
        if base == "Standing":
            base = "Standing in a hip-cock pose"
        elif base.endswith(" pose"):
            base = base[:-5] + " hip-cock pose"
    base = _standing_add_sway_side_step(base, state)
    base = _standing_add_toe_in(base, state)
    if state.get("in_high_heels") and is_footwear_eligible(state) and "in high heels" not in base:
        head, sep, tail = base.partition(",")
        base = head + " in high heels" + (sep + tail if sep else "")
    return base


def _standing_add_toe_in(base: str, state: Dict[str, Any]) -> str:
    if not _standing_toe_in_active(state) or "toe-in" in base.lower():
        return base
    if base.startswith("Standing in a ") and " pose" in base:
        return base.replace(" hip-cock pose", " toe-in hip-cock pose", 1) if " hip-cock pose" in base else base.replace(" pose", " toe-in pose", 1)
    if base.startswith("Standing in high heels"):
        return base.replace("Standing in high heels", "Standing in a toe-in pose in high heels", 1)
    if base == "Standing":
        return "Standing in a toe-in pose"
    if base.startswith("Standing,"):
        return base.replace("Standing,", "Standing in a toe-in pose,", 1)
    if base.startswith("Standing with "):
        return base.replace(" pose", " toe-in pose", 1) if " pose" in base else base + " in a toe-in pose"
    return base + ", in a toe-in pose"


def _standing_distal_clause(state: Dict[str, Any], clause: str) -> str:
    if state.get("root_posture", "standing") != "standing" or "standing_distal_inward" not in state:
        return clause
    vis = compute_visibility_flags(state)
    # Old bundled inward angles are superseded by the independent selection.
    clause = re.sub(r" and the knees? angled inward", "", clause)
    clause = re.sub(r", with the (?:(?:left|right|near|far|lower|upper) knee|knees) angled inward", "", clause)
    clause = clause.replace(", propped on the toes", "")
    # Restrict foot-angle replacement to the foot-stance suffix; a thigh's
    # independent inward angle earlier in the sentence must not be stripped.
    head, sep, foot = clause.rpartition(", with the feet")
    if sep:
        foot = re.sub(r" and (?:the (?:left|right|near|far|lower|upper) foot )?angled inward(?=,|\.|$)", "", foot)
        clause = head + sep + foot
    part = "feet" if vis["feet_visible"] else "knees" if vis["knees_visible"] else "thighs" if vis["legs_visible"] != "none" else ""
    singular = {"feet": "foot", "knees": "knee", "thighs": "thigh"}.get(part, "")
    tier = ({"mild": "slightly ", "normal": "moderately ", "sharp": "sharply "}
            if state.get("standing_distal_degree_v2") else {"mild": "mildly ", "sharp": "sharply "}).get(state.get("standing_distal_angle_tier"), "")
    anchors = ("left", "right", "near", "far", "lower", "upper")

    if not vis["feet_visible"]:
        # Cropped views retain the established knee/thigh descriptions.
        details = []
        for direction in ("inward", "outward"):
            target = state.get(f"standing_distal_{direction}", "none")
            if part and target == "both":
                details.append(f"the {part} angled {tier}{direction}")
            elif part and target in (*anchors, "one", "other"):
                subject = (f"one {singular}" if target == "one" else
                           f"the other {singular}" if target == "other" else f"the {target} {singular}")
                details.append(f"{subject} angled {tier}{direction}")
        if not details:
            return clause.rstrip(".") + "."
        return _coordinate_leg_with_clause(clause, _join_parallel_details(details))

    # Group foot spacing, direction and support by subject instead of adding
    # a separate "with" for every detail. Only merge a known generated stance;
    # leave arbitrary/custom leg and foot clauses intact.
    groups = []
    stance_span = None
    stance = state.get("standing_foot_stance_clause", "")
    stance_match = re.fullmatch(
        r", with the feet (together|close together|in a line|at hip width|wide apart|very wide apart)"
        r"(?: and (?:the (?:left|right|near|far|lower|upper) foot )?angled inward)?(?:__TOE_PROP__)?\.?", stance)
    if stance_match and (not state.get("skip_standing_foot_stance", False) or _standing_soft_thigh_press(state)):
        phrase = f", with the feet {stance_match[1]}"
        pos = clause.rfind(phrase)
        end = pos + len(phrase)
        if pos >= 0 and (end == len(clause) or clause[end] in ",."):
            groups.append(["both", "the feet", [stance_match[1]]])
            stance_span = (pos, end)

    # If the toe-support side was intentionally left unspecified, it is still
    # necessarily the grounded foot, not the lifted foot. Preserve the
    # relationship across angle and toe-support selections without guessing a
    # side when the lifted foot is also unspecified.
    prop = state.get("standing_toes_propped", "none")
    optional_lifted = _standing_visible_lifted_foot(state)
    lifted = _standing_effective_lifted_foot(state)
    generic_map = {}
    if optional_lifted == "none" and lifted == "unspecified" and prop in ("one", "other", "independent_unspecified"):
        # The base caption already names the lifted foot first. A separately
        # unspecified toe-support choice must refer to the opposite foot.
        generic_map[prop] = "other"
    elif lifted in anchors and prop == "independent_unspecified":
        opposite = {"left": "right", "right": "left", "near": "far", "far": "near",
                    "lower": "upper", "upper": "lower"}[lifted]
        generic_map[prop] = opposite
    elif lifted == "unspecified" and prop == "independent_unspecified":
        # The support and lift must be on opposite feet, even though neither
        # side nor its relationship to direction was chosen.
        lifted = "other_lift"
    elif lifted in anchors and prop in ("one", "other"):
        opposite = {"left": "right", "right": "left", "near": "far", "far": "near",
                    "lower": "upper", "upper": "lower"}[lifted]
        generic_map[prop] = opposite
        generic_map["other" if prop == "one" else "one"] = lifted
    elif lifted == "unspecified" and prop in ("one", "other"):
        lifted = "other" if prop == "one" else "one"
    elif lifted == "unspecified" and prop in anchors:
        lifted = "other_lift"

    def add_foot_detail(target: str, predicate: str, bilateral_subject: str = "the feet", part: str = "foot") -> None:
        group_key = target if part == "foot" else part + ":" + target
        for group in groups:
            if group[0] == group_key:
                group[2].append(predicate)
                return
        subject = (bilateral_subject if target == "both" else
                   f"one {part}" if target in ("one", "unspecified") else
                   f"a {part}" if target == "independent_unspecified" else
                   f"the other {part}" if target in ("other", "other_lift") else f"the {target} {part}")
        groups.append([group_key, subject, [predicate]])

    for direction in ("inward", "outward"):
        target = state.get(f"standing_distal_{direction}", "none")
        if target == "both" or target in (*anchors, "one", "other"):
            add_foot_detail(generic_map.get(target, target), f"angled {tier}{direction}")
    if state.get("standing_mode") != "single_leg_occluded" and state.get("standing_distal_splayed", False):
        add_foot_detail("both", "splayed outward")
    if prop == "both" or prop in (*anchors, "one", "other", "independent_unspecified"):
        add_foot_detail(generic_map.get(prop, prop), "propped on the toes", "both feet")
    if optional_lifted != "none":
        height = state.get("standing_lift_height", "") if state.get("standing_lift_height_active") else ""
        predicate = {"low": "raised slightly off the ground", "middle": ("raised moderately off the ground" if state.get("standing_lift_degree_v2") else "raised slightly off the ground"),
                     "high": "raised sharply off the ground"}.get(height, "raised off the ground")
        add_foot_detail(lifted, predicate, part="shin" if height in ("middle", "high") else "foot")

    if not groups:
        return clause.rstrip(".") + "."
    def join_items(items: List[str]) -> str:
        if len(items) == 1:
            return items[0]
        if len(items) == 2:
            return " and ".join(items)
        return ", ".join(items[:-1]) + ", and " + items[-1]

    phrases = [subject + " " + join_items(predicates) for _, subject, predicates in groups]
    # Separate the next subject from an already-coordinated predicate group.
    if len(phrases) == 2 and len(groups[0][2]) > 1:
        joined = phrases[0] + ", and " + phrases[1]
    else:
        joined = join_items(phrases)
    foot_details = ", with " + joined
    # A simple lateral step/shift and the feet are parallel parts of the
    # same "with" phrase, whether or not foot spacing was selected.
    start, end = stance_span if stance_span else (len(clause.rstrip(".")), len(clause.rstrip(".")))
    leg = re.fullmatch(
        r"(The legs are (?:at hip width|spread apart|spread wide apart)), with "
        r"(the (?:left|right|near|far|lower|upper) leg "
        r"(?:shifted (?:slightly outward|outward|wide outward)|"
        r"stepped (?:outward|wide outward) and (?:straight|(?:slightly bent|bent) at the knee)))",
        clause[:start])
    if leg and clause[end:] in ("", "."):
        return leg[1] + ", with " + join_items([leg[2], *phrases]) + "."
    if stance_span:
        clause = clause[:start] + foot_details + clause[end:]
        return clause.rstrip(".") + "."
    return clause.rstrip(".") + foot_details + "."



def _build_standing_foot_stance_node(state: Dict[str, Any]) -> Dict[str, Any]:
    leg1, leg2 = get_leg_pair_labels(state, "first")
    toe_in_active = state.get("standing_toe_in_combo", False)

    base_stances = [
        ("together", "with the feet together"),
        ("close_together", "with the feet close together"),
        ("at_hip_width", "with the feet at hip width"),
        ("wide_apart", "with the feet wide apart"),
        ("very_wide_apart", "with the feet very wide apart"),
        ("in_a_line", "with the feet in a line"),
    ]

    options: List[Dict[str, Any]] = [
        {
            "id": "omit_foot_stance",
            "label": "Omit foot stance clause (One foot occluded, resting on other foot, or cropped)",
            "updates": {"standing_foot_stance_clause": ""},
        },
        {
            "id": f"foot_resting_on_{leg1}",
            "label": f"and the foot resting on the {leg1} foot (Stationary knee-pop foot stacked on supporting foot)",
            "updates": {"standing_foot_stance_clause": f" and the foot resting on the {leg1} foot"},
        },
        {
            "id": f"foot_resting_on_{leg2}",
            "label": f"and the foot resting on the {leg2} foot (Stationary knee-pop foot stacked on supporting foot)",
            "updates": {"standing_foot_stance_clause": f" and the foot resting on the {leg2} foot"},
        },
    ]

    for st_id, st_text in base_stances:
        if state.get("root_posture", "standing") == "standing" or not toe_in_active:
            options.append(
                {
                    "id": f"stance_{st_id}",
                    "label": f", {st_text}",
                    "updates": {"standing_foot_stance_clause": f", {st_text}"},
                }
            )
        if state.get("root_posture", "standing") == "standing":
            continue  # Inward direction has its own phase.
        options.append(
            {
                "id": f"stance_{st_id}_both_inward",
                "label": f", {st_text} and angled inward",
                "updates": {
                    "standing_foot_stance_clause": f", {st_text} and angled inward",
                    "standing_toe_in_combo": True,
                },
            }
        )
        options.append(
            {
                "id": f"stance_{st_id}_{leg1}_inward",
                "label": f", {st_text} and the {leg1} foot angled inward",
                "updates": {
                    "standing_foot_stance_clause": f", {st_text} and the {leg1} foot angled inward",
                    "standing_toe_in_combo": True,
                },
            }
        )
        options.append(
            {
                "id": f"stance_{st_id}_{leg2}_inward",
                "label": f", {st_text} and the {leg2} foot angled inward",
                "updates": {
                    "standing_foot_stance_clause": f", {st_text} and the {leg2} foot angled inward",
                    "standing_toe_in_combo": True,
                },
            }
        )

    options = organize_leg_pair_options(options)

    return {
        "id": "standing_foot_stance",
        "title": "Phase 2 (Standing) — 5-Tier Grounded Foot Stance & Inward Rotation",
        "prompt": "Select the grounded foot stance and any inward foot rotation:",
        "options": options,
    }


# ----------------------------------------------------------------------------
# 7B. BENDING OVER & NADIR PELVIC UNDERSHOT NODES
# ----------------------------------------------------------------------------

def _build_bending_over_archetype_node(state: Dict[str, Any]) -> Dict[str, Any]:
    vis = compute_visibility_flags(state)
    legs_vis = vis["legs_visible"]
    leg1, leg2 = get_leg_pair_labels(state, "first")

    options = [
        {
            "id": "bo_glute_arch",
            "label": "Bending over in a glute-arch pose (Standard cropped rear/angled-rear glute-arch)",
            "updates": {
                "pose_archetype": "bending_over_glute_arch",
                "torso_arched": True,
            },
        },
        {
            "id": "bo_glute_arch_undershot",
            "label": "Bending over in a glute-arch undershot pose (Sub-plane undershot angle with arched back still visible above glute crest)",
            "updates": {
                "pose_archetype": "bending_over_glute_arch_undershot",
                "camera_elevation": "from an undershot angle",
                "torso_arched": True,
            },
        },
        {
            "id": "bo_glute_crest_pressed",
            "label": "Bending over in a glute-crest pose, with the inner thighs pressed together (Torso & pelvis 100% omitted)",
            "updates": {
                "pose_archetype": "bending_over_glute_crest",
                "macro_inner_thigh_state": ", with the inner thighs pressed together",
                "prop_occlusion": "glute_crest_torso_and_legs_occluded",
                "primary_framing": "Hip-cropped framing",
            },
        },
        {
            "id": "bo_glute_crest_parted",
            "label": "Bending over in a glute-crest pose, with the inner thighs parted (Torso & pelvis 100% omitted)",
            "updates": {
                "pose_archetype": "bending_over_glute_crest",
                "macro_inner_thigh_state": ", with the inner thighs parted",
                "prop_occlusion": "glute_crest_torso_and_legs_occluded",
                "primary_framing": "Hip-cropped framing",
            },
        },
        {
            "id": "bo_glute_crest_fully_parted",
            "label": "Bending over in a glute-crest pose, with the inner thighs fully parted (Torso & pelvis 100% omitted)",
            "updates": {
                "pose_archetype": "bending_over_glute_crest",
                "macro_inner_thigh_state": ", with the inner thighs fully parted",
                "prop_occlusion": "glute_crest_torso_and_legs_occluded",
                "primary_framing": "Hip-cropped framing",
            },
        },
    ]

    if legs_vis != "none":
        for o in options[:2]:
            o["updates"]["bending_over_needs_legs"] = True

    return {
        "id": "bending_over_archetype",
        "title": "Phase 2 (Bending Over) — Glute-Arch vs. Macro Glute-Crest Cascade",
        "prompt": "Select the Bending over archetype:",
        "options": options,
    }


def _build_nadir_undershot_archetype_node(state: Dict[str, Any]) -> Dict[str, Any]:
    vis = compute_visibility_flags(state)
    knees_vis = vis["knees_visible"]
    legs_vis = vis["legs_visible"]
    leg1, leg2 = get_leg_pair_labels(state, "first")

    if legs_vis == "none":
        options = [
            {
                "id": "pu_glute_crest_pressed",
                "label": "Pelvic undershot in a glute-crest pose, with the inner thighs pressed together",
                "updates": {
                    "pose_archetype": "pelvic_undershot_glute_crest",
                    "macro_inner_thigh_state": ", with the inner thighs pressed together",
                    "prop_occlusion": "glute_crest_torso_and_legs_occluded",
                },
            },
            {
                "id": "pu_glute_crest_parted",
                "label": "Pelvic undershot in a glute-crest pose, with the inner thighs parted",
                "updates": {
                    "pose_archetype": "pelvic_undershot_glute_crest",
                    "macro_inner_thigh_state": ", with the inner thighs parted",
                    "prop_occlusion": "glute_crest_torso_and_legs_occluded",
                },
            },
            {
                "id": "pu_glute_crest_fully_parted",
                "label": "Pelvic undershot in a glute-crest pose, with the inner thighs fully parted",
                "updates": {
                    "pose_archetype": "pelvic_undershot_glute_crest",
                    "macro_inner_thigh_state": ", with the inner thighs fully parted",
                    "prop_occlusion": "glute_crest_torso_and_legs_occluded",
                },
            },
        ]
    elif knees_vis:
        options = [
            {
                "id": "pu_standing_visible_knees",
                "label": "Standing (Knees/shins/feet visible in steep undershot — routes to Standing leg mechanics)",
                "updates": {
                    "pose_archetype": "standing_base",
                    "standing_mode": "same_mode_or_neutral",
                },
            }
        ]
    else:
        options = [
            {
                "id": "pu_held_together",
                "label": "Pelvic undershot pose ('The legs are held together, with the thighs vertical.')",
                "updates": {
                    "pose_archetype": "pelvic_undershot_base",
                    "standing_leg_clause": "The legs are held together, with the thighs vertical",
                    "skip_standing_foot_stance": True,
                },
            },
            {
                "id": "pu_hip_width",
                "label": "Pelvic undershot pose ('The legs are at hip width, with the thighs vertical.')",
                "updates": {
                    "pose_archetype": "pelvic_undershot_base",
                    "standing_leg_clause": "The legs are at hip width, with the thighs vertical",
                    "skip_standing_foot_stance": True,
                },
            },
            {
                "id": "pu_spread_apart",
                "label": "Pelvic undershot pose ('The legs are spread apart, with the thighs vertical.')",
                "updates": {
                    "pose_archetype": "pelvic_undershot_base",
                    "standing_leg_clause": "The legs are spread apart, with the thighs vertical",
                    "skip_standing_foot_stance": True,
                },
            },
            {
                "id": f"pu_shifted_{leg1}",
                "label": f"Pelvic undershot pose ('The legs are at hip width, with the thighs vertical, with the {leg1} leg shifted outward.')",
                "updates": {
                    "pose_archetype": "pelvic_undershot_base",
                    "standing_leg_clause": f"The legs are at hip width, with the thighs vertical, with the {leg1} leg shifted outward",
                    "skip_standing_foot_stance": True,
                },
            },
            {
                "id": f"pu_staggered_{leg1}",
                "label": f"Pelvic undershot pose ('The legs are staggered, with the thighs vertical, the {leg1} leg positioned forward.')",
                "updates": {
                    "pose_archetype": "pelvic_undershot_base",
                    "standing_leg_clause": f"The legs are staggered, with the thighs vertical, the {leg1} leg positioned forward",
                    "skip_standing_foot_stance": True,
                },
            },
            {
                "id": "pu_straddle_wide",
                "label": "Straddle pelvic undershot pose ('The legs are spread wide apart, with the thighs angled outward.')",
                "updates": {
                    "pose_archetype": "straddle_pelvic_undershot",
                    "standing_leg_clause": "The legs are spread wide apart, with the thighs angled outward",
                    "skip_standing_foot_stance": True,
                },
            },
            {
                "id": "pu_straddle_full",
                "label": "Straddle pelvic undershot pose ('The legs are spread fully apart in a straddle split, with the thighs angled sharply outward.')",
                "updates": {
                    "pose_archetype": "straddle_pelvic_undershot",
                    "standing_leg_clause": "The legs are spread fully apart in a straddle split, with the thighs angled sharply outward",
                    "skip_standing_foot_stance": True,
                },
            },
        ]

    options = organize_leg_pair_options(options)

    return {
        "id": "nadir_undershot_archetype",
        "title": "Phase 2 (Pelvic Undershot) — Nadir Undershot Cascade",
        "prompt": "Select the Pelvic undershot archetype and upper-thigh configuration:",
        "options": options,
    }


# ----------------------------------------------------------------------------
# 7C. CROUCHING NODES
# ----------------------------------------------------------------------------

def _build_crouching_archetype_node(state: Dict[str, Any]) -> Dict[str, Any]:
    node = {
        "id": "crouching_archetype",
        "title": "Phase 2 (Crouching) — Squat Archetype & Rear-Braced State",
        "prompt": "Select the crouching archetype and any rear-braced / pelvic-thrust modifier:",
        "options": [
            {
                "id": "crouching_base",
                "label": "Crouching (Standard half squat, parallel squat, or deep squat without inward frog shin convergence)",
                "updates": {
                    "pose_archetype": "crouching_base",
                    "crouch_mode": "same_mode",
                    "crouch_rear_brace_clause": "",
                },
            },
            {
                "id": "crouching_glute_shelf",
                "label": "Crouching in a glute-shelf pose (rear / angled-rear squat; choose visible leg details next)",
                "updates": {
                    "pose_archetype": "crouching_glute_shelf",
                    "crouch_mode": "glute_shelf",
                    "crouch_rear_brace_clause": "",
                },
            },
            {
                "id": "crouching_over_lower_figure",
                "label": "Crouching over a lower figure (no contact implied; choose the squat geometry next)",
                "updates": {"pose_archetype": "crouching_base", "crouch_mode": "all_squat_geometries",
                            "crouch_rear_brace_clause": "", "crouch_figure_relation": "over"},
            },
            {
                "id": "crouching_straddling_lower_figure",
                "label": "Crouching while straddling a lower figure (figure between the legs; choose the squat geometry next)",
                "updates": {"pose_archetype": "crouching_base", "crouch_mode": "all_squat_geometries",
                            "crouch_rear_brace_clause": "", "crouch_figure_relation": "straddling"},
            },
            {
                "id": "crouching_glute_shelf_over_lower_figure",
                "label": "Crouching over a lower figure in a glute-shelf pose (rear / angled rear)",
                "updates": {"pose_archetype": "crouching_glute_shelf", "crouch_mode": "all_squat_geometries",
                            "crouch_rear_brace_clause": "", "crouch_figure_relation": "over"},
            },
            {
                "id": "crouching_glute_shelf_straddling_lower_figure",
                "label": "Crouching in a glute-shelf pose while straddling a lower figure (rear / angled rear)",
                "updates": {"pose_archetype": "crouching_glute_shelf", "crouch_mode": "all_squat_geometries",
                            "crouch_rear_brace_clause": "", "crouch_figure_relation": "straddling"},
            },
            {
                "id": "crouching_heel_squat",
                "label": "Crouching in a heel squat pose (Tier 4 squat on the heels with vertical/un-converged shins, including rear-view wide/tiptoe heel squats)",
                "updates": {
                    "pose_archetype": "crouching_heel_squat",
                    "crouch_mode": "heel_squat",
                    "crouch_rear_brace_clause": "",
                },
            },
            {
                "id": "crouching_frog_squat",
                "label": "Crouching in a frog squat pose (Knees spread apart/wide apart in parallel, deep, or heel squat with shins angled inward to close/together feet)",
                "updates": {
                    "pose_archetype": "crouching_frog_squat",
                    "crouch_mode": "frog_squat",
                    "crouch_rear_brace_clause": "",
                },
            },
            {
                "id": "crouching_rear_braced_hands",
                "label": "Crouching, leaning backward with the hands braced on the ground",
                "updates": {
                    "pose_archetype": "crouching_base",
                    "crouch_mode": "same_mode",
                    "crouch_rear_brace_clause": ", leaning backward with the hands braced on the ground",
                },
            },
            {
                "id": "crouching_rear_braced_arms_behind",
                "label": "Crouching, leaning backward with the arms braced behind the body (Load-bearing hands/elbows occluded)",
                "updates": {
                    "pose_archetype": "crouching_base",
                    "crouch_mode": "same_mode",
                    "crouch_rear_brace_clause": ", leaning backward with the arms braced behind the body",
                },
            },
            {
                "id": "crouching_frog_rear_braced_hands",
                "label": "Crouching in a frog squat pose, leaning backward with the hands braced on the ground",
                "updates": {
                    "pose_archetype": "crouching_frog_squat",
                    "crouch_mode": "frog_squat",
                    "crouch_rear_brace_clause": ", leaning backward with the hands braced on the ground",
                },
            },
            {
                "id": "crouching_heel_rear_braced_hands",
                "label": "Crouching in a heel squat pose, leaning backward with the hands braced on the ground",
                "updates": {
                    "pose_archetype": "crouching_heel_squat",
                    "crouch_mode": "heel_squat",
                    "crouch_rear_brace_clause": ", leaning backward with the hands braced on the ground",
                },
            },
            {
                "id": "crouching_hip_thrust_hands",
                "label": "Crouching, leaning backward with the hands braced on the ground and the hips thrust upward",
                "updates": {
                    "pose_archetype": "crouching_base",
                    "crouch_mode": "same_mode",
                    "crouch_rear_brace_clause": ", leaning backward with the hands braced on the ground and the hips thrust upward",
                },
            },
            {
                "id": "crouching_hip_thrust_arms_behind",
                "label": "Crouching, leaning backward with the arms braced behind the body and the hips thrust upward",
                "updates": {
                    "pose_archetype": "crouching_base",
                    "crouch_mode": "same_mode",
                    "crouch_rear_brace_clause": ", leaning backward with the arms braced behind the body and the hips thrust upward",
                },
            },
            {
                "id": "crouching_asymmetrical",
                "label": "Crouching (Asymmetrical step-out crouch or side-lunge / Cossack squat)",
                "updates": {
                    "pose_archetype": "crouching_base",
                    "crouch_mode": "asymmetrical",
                    "crouch_rear_brace_clause": "",
                },
            },
            {
                "id": "crouching_single_leg",
                "label": "Crouching (Single-leg occlusion in side/angled view)",
                "updates": {
                    "pose_archetype": "crouching_base",
                    "crouch_mode": "single_leg",
                    "crouch_rear_brace_clause": "",
                },
            },
        ],
    }
    for option in node["options"]:
        # Changing the squat choice must not carry over a former figure.
        option["updates"].setdefault("crouch_figure_relation", "")
        option["updates"]["secondary_figure_embedded_in_root"] = False
    return node


def _build_crouching_leg_details_node(state: Dict[str, Any]) -> Dict[str, Any]:
    mode = state.get("crouch_mode", "same_mode")
    if mode in ("glute_shelf", "all_squat_geometries"):
        # A shelf describes the rear presentation, not a particular squat.
        # Keep every existing squat geometry available without guessing one.
        options = []
        for squat_mode in ("same_mode", "heel_squat", "frog_squat", "asymmetrical", "single_leg"):
            options.extend(_build_crouching_leg_details_node({**state, "crouch_mode": squat_mode})["options"])
        return {"id": "crouching_leg_details", "title": "Crouching — Squat Leg Configuration",
                "prompt": "Select the visible squat geometry:", "options": organize_leg_pair_options(options)}
    flush_side = is_flush_side_view(state)
    leg1, leg2 = get_leg_pair_labels(state, "first")
    options: List[Dict[str, Any]] = []

    if mode == "single_leg":
        for tier, axis in [
            ("half squat", "angled forward"),
            ("parallel squat", "level"),
            ("deep squat", "angled upward"),
            ("squat on the heels", "resting against the shin"),
        ]:
            options.append(
                {
                    "id": f"cr_single_{tier.replace(' ', '_')}",
                    "label": f"The {leg1} leg is in a {tier}, with the thigh {axis}",
                    "updates": {
                        "crouch_leg_clause": f"The {leg1} leg is in a {tier}, with the thigh {axis}",
                        "crouch_skip_feet": True,
                    },
                }
            )
            if flush_side:
                options.append(
                    {
                        "id": f"cr_single_lat_{tier.replace(' ', '_')}",
                        "label": f"The {leg1} leg is opened laterally in a {tier}, with the thigh {axis} and outward",
                        "updates": {
                            "crouch_leg_clause": f"The {leg1} leg is opened laterally in a {tier}, with the thigh {axis} and outward",
                            "crouch_skip_feet": True,
                        },
                    }
                )
    elif mode == "asymmetrical":
        for a_leg, b_leg in [(leg1, leg2), (leg2, leg1)]:
            options.extend(
                [
                    {
                        "id": f"cr_asym_step_{a_leg}",
                        "label": f"Step-Out Crouch: {a_leg} leg stepped outward and bent with thigh angled upward and outward and shin vertical, while {b_leg} leg is in a squat on the heels with thigh resting against the shin",
                        "updates": {
                            "crouch_leg_clause": f"Asymmetrical; the {a_leg} leg is stepped outward and bent at the knee with the thigh angled upward and outward and the shin vertical, while the {b_leg} leg is in a squat on the heels with the thigh resting against the shin",
                            "crouch_skip_feet": True,
                        },
                    },
                    {
                        "id": f"cr_asym_cossack_{a_leg}",
                        "label": f"Cossack Squat: {a_leg} leg in a deep squat with thigh angled upward, while {b_leg} leg is extended outward along the ground",
                        "updates": {
                            "crouch_leg_clause": f"Asymmetrical; the {a_leg} leg is in a deep squat with the thigh angled upward, while the {b_leg} leg is extended outward along the ground",
                            "crouch_skip_feet": True,
                        },
                    },
                ]
            )
    elif mode == "heel_squat":
        widths = ["held together", "loosely held together", "opened laterally"] if flush_side else ["held together", "loosely held together", "at hip width", "spread apart", "spread wide apart"]
        for width in widths:
            out_str = " and angled outward" if width in ("spread wide apart", "opened laterally") else ""
            options.append(
                {
                    "id": f"cr_hs_{width.replace(' ', '_')}",
                    "label": f"The legs are {width} in a squat on the heels, with the thighs resting against the shins{out_str}",
                    "updates": {
                        "crouch_leg_clause": f"The legs are {width} in a squat on the heels, with the thighs resting against the shins{out_str}",
                        "crouch_skip_feet": False,
                    },
                }
            )
    elif mode == "frog_squat":
        widths = ["opened laterally", "opened deeply laterally"] if flush_side else ["spread apart", "spread wide apart"]
        for width in widths:
            out_str = " and angled outward" if width in ("spread wide apart", "opened laterally", "opened deeply laterally") else ""
            out_pitch_str = " and outward" if width in ("spread wide apart", "opened laterally", "opened deeply laterally") else ""
            options.extend(
                [
                    {
                        "id": f"cr_frog_parallel_{width.replace(' ', '_')}",
                        "label": f"Tier 2 Parallel Frog Squat ({width}): thighs level{out_str} and the shins angled inward",
                        "updates": {
                            "crouch_leg_clause": f"The legs are {width} in a parallel squat, with the thighs level{out_str} and the shins angled inward",
                            "crouch_skip_feet": False,
                        },
                    },
                    {
                        "id": f"cr_frog_deep_{width.replace(' ', '_')}",
                        "label": f"Tier 3 Deep Frog Squat ({width}): thighs angled upward{out_pitch_str} and the shins angled inward",
                        "updates": {
                            "crouch_leg_clause": f"The legs are {width} in a deep squat, with the thighs angled upward{out_pitch_str} and the shins angled inward",
                            "crouch_skip_feet": False,
                        },
                    },
                    {
                        "id": f"cr_frog_heels_{width.replace(' ', '_')}",
                        "label": f"Tier 4 Squat on the Heels Frog Squat ({width}): thighs angled upward{out_pitch_str} and the shins angled inward",
                        "updates": {
                            "crouch_leg_clause": f"The legs are {width} in a squat on the heels, with the thighs angled upward{out_pitch_str} and the shins angled inward",
                            "crouch_skip_feet": False,
                        },
                    },
                ]
            )
    else:
        # Standard half squat, parallel squat, deep squat
        widths = ["held together", "loosely held together", "opened laterally"] if flush_side else ["held together", "loosely held together", "at hip width", "spread apart", "spread wide apart"]
        for width in widths:
            out_level = " and angled outward" if width in ("spread wide apart", "opened laterally") else ""
            out_pitched = " and outward" if width in ("spread wide apart", "opened laterally") else ""
            options.extend(
                [
                    {
                        "id": f"cr_half_{width.replace(' ', '_')}",
                        "label": f"Tier 1 Half Squat ({width}): The legs are {width} in a half squat, with the thighs angled forward{out_pitched}",
                        "updates": {
                            "crouch_leg_clause": f"The legs are {width} in a half squat, with the thighs angled forward{out_pitched}",
                            "crouch_skip_feet": False,
                        },
                    },
                    {
                        "id": f"cr_parallel_{width.replace(' ', '_')}",
                        "label": f"Tier 2 Parallel Squat ({width}): The legs are {width} in a parallel squat, with the thighs level{out_level}",
                        "updates": {
                            "crouch_leg_clause": f"The legs are {width} in a parallel squat, with the thighs level{out_level}",
                            "crouch_skip_feet": False,
                        },
                    },
                    {
                        "id": f"cr_deep_{width.replace(' ', '_')}",
                        "label": f"Tier 3 Deep Squat ({width}): The legs are {width} in a deep squat, with the thighs angled upward{out_pitched}",
                        "updates": {
                            "crouch_leg_clause": f"The legs are {width} in a deep squat, with the thighs angled upward{out_pitched}",
                            "crouch_skip_feet": False,
                        },
                    },
                ]
            )

    options = organize_leg_pair_options(options)

    return {
        "id": "crouching_leg_details",
        "title": "Phase 2 (Crouching) — 4-Tier Squat Scale Mechanics",
        "prompt": "Select the exact squat tier and thigh/shin configuration:",
        "options": options,
    }


def _build_crouching_foot_stance_node(state: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": "crouching_foot_stance",
        "title": "Phase 2 (Crouching) — Grounded Foot Stance",
        "prompt": "Select the grounded foot stance for the crouch:",
        "options": [
            {
                "id": "feet_together",
                "label": ", with the feet together",
                "updates": {"crouch_foot_clause": ", with the feet together"},
            },
            {
                "id": "feet_close_together",
                "label": ", with the feet close together (Standard for converged frog squat)",
                "updates": {"crouch_foot_clause": ", with the feet close together"},
            },
            {
                "id": "feet_hip_width",
                "label": ", with the feet at hip width",
                "updates": {"crouch_foot_clause": ", with the feet at hip width"},
            },
            {
                "id": "feet_wide_apart",
                "label": ", with the feet wide apart",
                "updates": {"crouch_foot_clause": ", with the feet wide apart"},
            },
            {
                "id": "feet_inward_hip_width",
                "label": ", with the feet at hip width and angled inward",
                "updates": {"crouch_foot_clause": ", with the feet at hip width and angled inward"},
            },
            {
                "id": "omit_crouch_feet",
                "label": "Omit foot stance (Feet cropped out or occluded)",
                "updates": {"crouch_foot_clause": ""},
            },
        ],
    }


# ----------------------------------------------------------------------------
# 7D. KNEELING & COLLAPSED FLOOR-FOLD NODES
# ----------------------------------------------------------------------------

def _build_kneeling_archetype_node(state: Dict[str, Any]) -> Dict[str, Any]:
    vis = compute_visibility_flags(state)
    legs_vis = vis["legs_visible"]
    elev = state.get("camera_elevation", "")
    is_steep_elev = elev == "from a steeply elevated angle"

    if legs_vis == "none":
        return {
            "id": "kneeling_archetype",
            "title": "Phase 2 (Kneeling) — Leg-Occluded / Cropped Kneeling Fallback",
            "prompt": "Kneeling thighs/knees are 100% occluded or cropped out. Select the fallback kneeling archetype:",
            "options": [
                {
                    "id": "kn_hand_braced",
                    "label": "Kneeling in a hand-braced pose (Cropped/leg-occluded fallback for all-fours pose)",
                    "updates": {
                        "pose_archetype": "kneeling_hand_braced",
                        "kneeling_base_text": "Kneeling in a hand-braced pose",
                        "kneeling_category": "occluded_legs",
                    },
                },
                {
                    "id": "kn_hand_braced_surface",
                    "label": "Kneeling in a hand-braced pose on a raised surface",
                    "updates": {
                        "pose_archetype": "kneeling_hand_braced",
                        "kneeling_base_text": "Kneeling in a hand-braced pose on a raised surface",
                        "kneeling_category": "occluded_legs",
                    },
                },
                {
                    "id": "kn_low_elbow_propped",
                    "label": "Kneeling in a low elbow-propped pose (Cropped/leg-occluded fallback for all-fours elbow pose)",
                    "updates": {
                        "pose_archetype": "kneeling_low_elbow_propped",
                        "kneeling_base_text": "Kneeling in a low elbow-propped pose",
                        "kneeling_category": "occluded_legs",
                    },
                },
                {
                    "id": "kn_low_elbow_propped_surface",
                    "label": "Kneeling in a low elbow-propped pose on a raised surface (Includes foreground couch-armrest drape)",
                    "updates": {
                        "pose_archetype": "kneeling_low_elbow_propped",
                        "kneeling_base_text": "Kneeling in a low elbow-propped pose on a raised surface",
                        "kneeling_category": "occluded_legs",
                    },
                },
                {
                    "id": "kn_chest_down_fallback",
                    "label": "Kneeling in a chest-down pose (Elevated pelvis itself cropped out/occluded)",
                    "updates": {
                        "pose_archetype": "kneeling_chest_down",
                        "kneeling_base_text": "Kneeling in a chest-down pose",
                        "kneeling_category": "occluded_legs",
                    },
                },
            ],
        }

    heel_sit_label = "Kneeling in a bird's-eye heel-sit pose" if is_steep_elev else "Kneeling in a heel-sit pose"
    heel_hover_label = "Kneeling in a bird's-eye heel-hover pose" if is_steep_elev else "Kneeling in a heel-hover pose"

    return {
        "id": "kneeling_archetype",
        "title": "Phase 2 (Kneeling) — Kneeling & Floor-Fold Archetype",
        "prompt": "Select the kneeling or collapsed floor-fold archetype:",
        "options": [
            {
                "id": "kn_high_kneel",
                "label": "Kneeling in a high kneel pose (Pelvis held high over vertical or angled-forward thighs)",
                "updates": {
                    "pose_archetype": "kneeling_high_kneel",
                    "kneeling_base_text": "Kneeling in a high kneel pose",
                    "kneeling_category": "high_kneel",
                },
            },
            {
                "id": "kn_low_kneel",
                "label": "Kneeling in a low kneel pose (Hips shifted backward with sloping ~25°–60° thighs above floor)",
                "updates": {
                    "pose_archetype": "kneeling_low_kneel",
                    "kneeling_base_text": "Kneeling in a low kneel pose",
                    "kneeling_category": "low_kneel",
                },
            },
            {
                "id": "kn_straddle_kneel",
                "label": "Kneeling in a straddle kneel pose (Wide-splayed thighs with pelvis suspended above floor)",
                "updates": {
                    "pose_archetype": "kneeling_straddle_kneel",
                    "kneeling_base_text": "Kneeling in a straddle kneel pose",
                    "kneeling_category": "straddle_kneel",
                },
            },
            {
                "id": "kn_w_sit",
                "label": "Kneeling in a W-sit pose (Collapsed floor-fold: pelvis on floor between outward-splayed or behind-hip shins)",
                "updates": {
                    "pose_archetype": "kneeling_w_sit",
                    "kneeling_base_text": "Kneeling in a W-sit pose",
                    "kneeling_category": "floor_fold_w_sit",
                },
            },
            {
                "id": "kn_heel_sit",
                "label": f"{heel_sit_label} (Thighs collapsed flat onto straight-back shins with heels directly under glutes in contact)",
                "updates": {
                    "pose_archetype": "kneeling_birds_eye_heel_sit" if is_steep_elev else "kneeling_heel_sit",
                    "kneeling_base_text": heel_sit_label,
                    "kneeling_category": "floor_fold_heel_sit",
                },
            },
            {
                "id": "kn_sole_sit",
                "label": "Kneeling in a sole-sit pose (Feet turned horizontally inward under glutes cradling glutes on upturned soles)",
                "updates": {
                    "pose_archetype": "kneeling_sole_sit",
                    "kneeling_base_text": "Kneeling in a sole-sit pose",
                    "kneeling_category": "floor_fold_sole_sit",
                },
            },
            {
                "id": "kn_heel_hover",
                "label": f"{heel_hover_label} (Visible heels behind/under hips with glutes visibly hovering above heels without contact)",
                "updates": {
                    "pose_archetype": "kneeling_birds_eye_heel_hover" if is_steep_elev else "kneeling_heel_hover",
                    "kneeling_base_text": heel_hover_label,
                    "kneeling_category": "floor_fold_heel_hover",
                },
            },
            {
                "id": "kn_glute_arch",
                "label": "Kneeling in a glute-arch pose (Rear/angled-rear with elevated pelvis over A-frame thigh gap, arched spine, elbows off floor)",
                "updates": {
                    "pose_archetype": "kneeling_glute_arch",
                    "kneeling_base_text": "Kneeling in a glute-arch pose",
                    "kneeling_category": "low_kneel",
                    "torso_arched": True,
                },
            },
            {
                "id": "kn_frog_glute_arch",
                "label": "Kneeling in a frog glute-arch pose, leaning forward on the elbows (Torso on elbows on floor + wide frog diamond knees & converged feet)",
                "updates": {
                    "pose_archetype": "kneeling_frog_glute_arch",
                    "kneeling_base_text": "Kneeling in a frog glute-arch pose, leaning forward on the elbows",
                    "kneeling_category": "frog_glute_arch",
                    "torso_arched": True,
                },
            },
            {
                "id": "kn_low_glute_arch_elbows",
                "label": "Kneeling in a low glute-arch pose, leaning forward on the elbows (Torso on elbows on floor + narrow/moderate knees or un-converged/cropped shins)",
                "updates": {
                    "pose_archetype": "kneeling_low_glute_arch",
                    "kneeling_base_text": "Kneeling in a low glute-arch pose, leaning forward on the elbows",
                    "kneeling_category": "low_kneel",
                    "torso_arched": True,
                },
            },
            {
                "id": "kn_low_glute_arch_no_elbows",
                "label": "Kneeling in a low glute-arch pose (Non-bird's-eye rear arch sunk onto heels with zero groin gap and elbows off floor)",
                "updates": {
                    "pose_archetype": "kneeling_low_glute_arch",
                    "kneeling_base_text": "Kneeling in a low glute-arch pose",
                    "kneeling_category": "low_kneel",
                    "torso_arched": True,
                },
            },
            {
                "id": "kn_glute_crest_undershot_group",
                "label": "Kneeling in a [frog / straddle] glute-crest undershot pose (Sub-surface undershot where glute crest 100% occludes torso)",
                "updates": {
                    "pose_archetype": "kneeling_frog_glute_crest_undershot",
                    "kneeling_category": "glute_crest_undershot",
                    "prop_occlusion": "glute_crest_undershot_torso_occluded",
                    "camera_elevation": "from an undershot angle",
                },
            },
            {
                "id": "kn_all_fours",
                "label": "Kneeling in an all-fours pose (4-point extended-arm tabletop stance with visible rear thighs/knees)",
                "updates": {
                    "pose_archetype": "kneeling_all_fours",
                    "kneeling_base_text": "Kneeling in an all-fours pose",
                    "kneeling_category": "tabletop_or_chest_down",
                },
            },
            {
                "id": "kn_all_fours_elbow",
                "label": "Kneeling in an all-fours elbow pose (4-point elbow/forearm tabletop stance with visible rear thighs/knees)",
                "updates": {
                    "pose_archetype": "kneeling_all_fours_elbow",
                    "kneeling_base_text": "Kneeling in an all-fours elbow pose",
                    "kneeling_category": "tabletop_or_chest_down",
                },
            },
            {
                "id": "kn_chest_down_hip_lift",
                "label": "Kneeling in a chest-down hip-lift pose (Jackknife pelvic elevation behind lowered chest/head)",
                "updates": {
                    "pose_archetype": "kneeling_chest_down_hip_lift",
                    "kneeling_base_text": "Kneeling in a chest-down hip-lift pose",
                    "kneeling_category": "tabletop_or_chest_down",
                    "torso_base_pitch": "Pitched downward",
                    "torso_arched": True,
                },
            },
            {
                "id": "kn_one_knee_ground",
                "label": "Kneeling on one knee (Half-kneel / lunge / half-split on the ground — unlocks high heels if planted)",
                "updates": {
                    "pose_archetype": "kneeling_one_knee",
                    "kneeling_base_text": "Kneeling on one knee",
                    "kneeling_category": "one_knee",
                },
            },
            {
                "id": "kn_one_knee_raised_surface",
                "label": "Kneeling on one knee on a raised surface",
                "updates": {
                    "pose_archetype": "kneeling_one_knee",
                    "kneeling_base_text": "Kneeling on one knee on a raised surface",
                    "kneeling_category": "one_knee",
                },
            },
            {
                "id": "kn_one_knee_block",
                "label": "Kneeling on one knee on a block",
                "updates": {
                    "pose_archetype": "kneeling_one_knee",
                    "kneeling_base_text": "Kneeling on one knee on a block",
                    "kneeling_category": "one_knee",
                },
            },
            {
                "id": "kn_bare_base",
                "label": "Kneeling (Bare root posture)",
                "updates": {
                    "pose_archetype": "kneeling_base",
                    "kneeling_base_text": "Kneeling",
                    "kneeling_category": "high_kneel",
                },
            },
        ],
    }


def _build_kneeling_leg_details_node(state: Dict[str, Any]) -> Dict[str, Any]:
    cat = state.get("kneeling_category", "high_kneel")
    vis = compute_visibility_flags(state)
    knees_vis = vis["knees_visible"]
    flush_side = is_flush_side_view(state)
    leg1, leg2 = get_leg_pair_labels(state, "first")

    options: List[Dict[str, Any]] = []

    if cat == "floor_fold_w_sit":
        if flush_side:
            options.extend(
                [
                    {
                        "id": "wsit_single_tight",
                        "label": f"Single leg (90° side): The {leg1} leg is in a W-sit, tightly folded along the ground with the shin splayed outward beside the hip.",
                        "updates": {"kneeling_leg_clause": f"The {leg1} leg is in a W-sit, tightly folded along the ground with the shin splayed outward beside the hip", "kneeling_skip_shins": True},
                    },
                    {
                        "id": "wsit_both_tight_together",
                        "label": "Both legs (90° side): The legs are held together in a W-sit, tightly folded along the ground with the shins splayed outward beside the hips.",
                        "updates": {"kneeling_leg_clause": "The legs are held together in a W-sit, tightly folded along the ground with the shins splayed outward beside the hips", "kneeling_skip_shins": True},
                    },
                ]
            )
        else:
            for width in ("held together", "loosely held together", "at hip width", "spread apart", "spread wide apart", "spread fully apart"):
                options.append(
                    {
                        "id": f"wsit_a_{width.replace(' ', '_')}",
                        "label": f"Branch A Tightly Folded ({width}): The legs are {width} in a W-sit, tightly folded along the ground with the shins splayed outward beside the hips.",
                        "updates": {
                            "kneeling_leg_clause": f"The legs are {width} in a W-sit, tightly folded along the ground with the shins splayed outward beside the hips",
                            "kneeling_skip_shins": True,
                        },
                    }
                )
            for width in ("spread wide apart", "spread fully apart"):
                for shin_dir in ("backward", "inward"):
                    for f_space in ("wide apart", "at hip width", "close together"):
                        options.append(
                            {
                                "id": f"wsit_b_{width.replace(' ', '_')}_{shin_dir}_{f_space.replace(' ', '_')}",
                                "label": f"Branch B Open W-Sit ({width}, shins {shin_dir}, feet {f_space})",
                                "updates": {
                                    "kneeling_leg_clause": f"The legs are {width} in a W-sit, bent along the ground with the shins angled {shin_dir} behind the hips, with the feet {f_space}",
                                    "kneeling_skip_shins": True,
                                },
                            }
                        )
            options.append(
                {
                    "id": f"wsit_single_non90_{leg1}",
                    "label": f"Single Leg Visible: The {leg1} leg is in a W-sit, tightly folded along the ground with the shin splayed outward beside the hip.",
                    "updates": {
                        "kneeling_leg_clause": f"The {leg1} leg is in a W-sit, tightly folded along the ground with the shin splayed outward beside the hip",
                        "kneeling_skip_shins": True,
                    },
                }
            )
    elif cat == "floor_fold_sole_sit":
        widths = ["held together", "loosely held together"] if flush_side else ["held together", "loosely held together", "at hip width", "spread apart", "spread wide apart"]
        for width in widths:
            options.append(
                {
                    "id": f"solesit_{width.replace(' ', '_')}",
                    "label": f"The legs are {width} in a sole-sit, tightly folded along the ground with the feet angled inward under the glutes.",
                    "updates": {
                        "kneeling_leg_clause": f"The legs are {width} in a sole-sit, tightly folded along the ground with the feet angled inward under the glutes",
                        "kneeling_skip_shins": True,
                    },
                }
            )
        options.append(
            {
                "id": f"solesit_single_{leg1}",
                "label": f"Single leg visible: The {leg1} leg is in a sole-sit, tightly folded along the ground with the foot angled inward under the glutes.",
                "updates": {
                    "kneeling_leg_clause": f"The {leg1} leg is in a sole-sit, tightly folded along the ground with the foot angled inward under the glutes",
                    "kneeling_skip_shins": True,
                },
            }
        )
    elif cat == "floor_fold_heel_sit":
        widths = ["held together", "loosely held together"] if flush_side else ["held together", "loosely held together", "at hip width", "spread apart", "spread wide apart", "spread fully apart"]
        for width in widths:
            options.append(
                {
                    "id": f"heelsit_{width.replace(' ', '_')}",
                    "label": f"The legs are {width} in a heel-sit, tightly folded along the ground with the heels directly under the glutes.",
                    "updates": {
                        "kneeling_leg_clause": f"The legs are {width} in a heel-sit, tightly folded along the ground with the heels directly under the glutes",
                        "kneeling_skip_shins": True,
                    },
                }
            )
        options.append(
            {
                "id": f"heelsit_single_{leg1}",
                "label": f"Single leg visible: The {leg1} leg is in a heel-sit, tightly folded along the ground with the heel directly under the glutes.",
                "updates": {
                    "kneeling_leg_clause": f"The {leg1} leg is in a heel-sit, tightly folded along the ground with the heel directly under the glutes",
                    "kneeling_skip_shins": True,
                },
            }
        )
    elif cat == "floor_fold_heel_hover":
        widths = ["held together", "loosely held together"] if flush_side else ["held together", "loosely held together", "at hip width", "spread apart", "spread wide apart"]
        for width in widths:
            options.append(
                {
                    "id": f"heelhover_{width.replace(' ', '_')}",
                    "label": f"The legs are {width} in a heel-hover, folded along the ground with the glutes hovering above the heels.",
                    "updates": {
                        "kneeling_leg_clause": f"The legs are {width} in a heel-hover, folded along the ground with the glutes hovering above the heels",
                        "kneeling_skip_shins": True,
                    },
                }
            )
        options.append(
            {
                "id": f"heelhover_single_{leg1}",
                "label": f"Single leg visible: The {leg1} leg is in a heel-hover, folded along the ground with the glutes hovering above the heel.",
                "updates": {
                    "kneeling_leg_clause": f"The {leg1} leg is in a heel-hover, folded along the ground with the glutes hovering above the heel",
                    "kneeling_skip_shins": True,
                },
            }
        )
    elif cat == "straddle_kneel":
        options = [
            {
                "id": "sk_tier4_shins_vis",
                "label": "Tier 4 Wide V-Spread (Shins visible): The legs are spread wide apart and sharply bent, with the thighs angled backward and outward",
                "updates": {
                    "kneeling_leg_clause": "The legs are spread wide apart and sharply bent, with the thighs angled backward and outward",
                    "kneeling_skip_shins": False,
                },
            },
            {
                "id": "sk_tier4_shins_occluded",
                "label": "Tier 4 Wide V-Spread (Shins self-occluded/cropped): The legs are spread wide apart, with the thighs angled backward and outward.",
                "updates": {
                    "kneeling_leg_clause": "The legs are spread wide apart, with the thighs angled backward and outward",
                    "kneeling_skip_shins": True,
                },
            },
            {
                "id": "sk_tier5_frog_split_shins_vis",
                "label": "Tier 5 Frog Split (Shins visible): The legs are spread fully apart in a frog split, with the thighs angled backward and sharply outward",
                "updates": {
                    "kneeling_leg_clause": "The legs are spread fully apart in a frog split, with the thighs angled backward and sharply outward",
                    "kneeling_skip_shins": False,
                },
            },
            {
                "id": "sk_tier5_frog_split_shins_occluded",
                "label": "Tier 5 Frog Split (Shins occluded/cropped): The legs are spread fully apart in a frog split, with the thighs angled sharply outward.",
                "updates": {
                    "kneeling_leg_clause": "The legs are spread fully apart in a frog split, with the thighs angled sharply outward",
                    "kneeling_skip_shins": True,
                },
            },
        ]
    elif cat == "frog_glute_arch":
        options = [
            {
                "id": "fga_tier4_close",
                "label": "Tier 4 Wide + Feet Close Together: The legs are spread wide apart and sharply bent, with the thighs angled backward and outward and the shins level along the ground, with the feet close together.",
                "updates": {
                    "kneeling_leg_clause": "The legs are spread wide apart and sharply bent, with the thighs angled backward and outward and the shins level along the ground, with the feet close together",
                    "kneeling_skip_shins": True,
                },
            },
            {
                "id": "fga_tier4_touching",
                "label": "Tier 4 Wide + Feet Touching: The legs are spread wide apart and sharply bent, with the thighs angled backward and outward and the shins level along the ground, with the feet touching.",
                "updates": {
                    "kneeling_leg_clause": "The legs are spread wide apart and sharply bent, with the thighs angled backward and outward and the shins level along the ground, with the feet touching",
                    "kneeling_skip_shins": True,
                },
            },
            {
                "id": "fga_tier5_close",
                "label": "Tier 5 Frog Split + Feet Close Together: The legs are spread fully apart in a frog split, with the thighs angled backward and sharply outward and the shins level along the ground, with the feet close together.",
                "updates": {
                    "kneeling_leg_clause": "The legs are spread fully apart in a frog split, with the thighs angled backward and sharply outward and the shins level along the ground, with the feet close together",
                    "kneeling_skip_shins": True,
                },
            },
        ]
    elif cat == "glute_crest_undershot":
        options = [
            {
                "id": "gcu_frog_leaf",
                "label": "Leaf — Kneeling in a frog glute-crest undershot pose (Wide bent knees & grounded shins visible)",
                "updates": {
                    "pose_archetype": "kneeling_frog_glute_crest_undershot",
                    "kneeling_base_text": "Kneeling in a frog glute-crest undershot pose",
                    "kneeling_leg_clause": "The legs are spread wide apart and sharply bent, with the thighs angled backward and outward and the shins level along the ground",
                    "kneeling_skip_shins": True,
                },
            },
            {
                "id": "gcu_straddle_core",
                "label": "Core — Kneeling in a straddle glute-crest undershot pose (Distal knees/shins cropped or occluded, wide thigh straddle visible)",
                "updates": {
                    "pose_archetype": "kneeling_straddle_glute_crest_undershot",
                    "kneeling_base_text": "Kneeling in a straddle glute-crest undershot pose",
                    "kneeling_leg_clause": "The legs are spread wide apart, with the thighs angled backward and outward",
                    "kneeling_skip_shins": True,
                },
            },
            {
                "id": "gcu_base_narrow",
                "label": "Base — Kneeling in a glute-crest undershot pose (Narrow / hip-width thighs)",
                "updates": {
                    "pose_archetype": "kneeling_glute_crest_undershot",
                    "kneeling_base_text": "Kneeling in a glute-crest undershot pose",
                    "kneeling_leg_clause": "The legs are at hip width and sharply bent, with the thighs angled backward and the shins level along the ground",
                    "kneeling_skip_shins": True,
                },
            },
        ]
    elif cat == "one_knee":
        for a_leg, k_leg in [(leg1, leg2), (leg2, leg1)]:
            options.extend(
                [
                    {
                        "id": f"ok_standard_90_{a_leg}",
                        "label": f"Standard 90/90 Step-Forward: {a_leg} leg stepped forward and bent with thigh level and shin vertical, while {k_leg} leg is bent on the ground with thigh vertical and shin level along the ground",
                        "updates": {
                            "kneeling_leg_clause": f"Asymmetrical; the {a_leg} leg is stepped forward and bent at the knee with the thigh level and the shin vertical, while the {k_leg} leg is bent at the knee with the thigh vertical and the shin level along the ground",
                            "kneeling_skip_shins": True,
                        },
                    },
                    {
                        "id": f"ok_compact_{a_leg}",
                        "label": f"Compact In-Place Half-Kneel: {a_leg} leg sharply bent with thigh angled upward and shin vertical, while {k_leg} leg is sharply bent with thigh angled backward and shin level along the ground",
                        "updates": {
                            "kneeling_leg_clause": f"Asymmetrical; the {a_leg} leg is sharply bent at the knee with the thigh angled upward and the shin vertical, while the {k_leg} leg is sharply bent at the knee with the thigh angled backward and the shin level along the ground",
                            "kneeling_skip_shins": True,
                        },
                    },
                    {
                        "id": f"ok_wide_lunge_{a_leg}",
                        "label": f"Exaggerated Step-Forward Lunge: {a_leg} leg stepped far forward and bent with thigh level and shin angled forward, while {k_leg} leg is bent with thigh angled forward and shin level along the ground",
                        "updates": {
                            "kneeling_leg_clause": f"Asymmetrical; the {a_leg} leg is stepped far forward and bent at the knee with the thigh level and the shin angled forward, while the {k_leg} leg is bent at the knee with the thigh angled forward and the shin level along the ground",
                            "kneeling_skip_shins": True,
                        },
                    },
                    {
                        "id": f"ok_lateral_step_{a_leg}",
                        "label": f"Lateral Step-Out Half-Kneel: {a_leg} leg stepped outward and bent with thigh level and outward and shin vertical, while {k_leg} leg is bent with thigh vertical and shin level along the ground",
                        "updates": {
                            "kneeling_leg_clause": f"Asymmetrical; the {a_leg} leg is stepped outward and bent at the knee with the thigh level and outward and the shin vertical, while the {k_leg} leg is bent at the knee with the thigh vertical and the shin level along the ground",
                            "kneeling_skip_shins": True,
                        },
                    },
                    {
                        "id": f"ok_half_split_{a_leg}",
                        "label": f"Extended Half-Split: {a_leg} leg extended outward along the ground, while {k_leg} leg is bent with thigh vertical and shin level along the ground",
                        "updates": {
                            "kneeling_leg_clause": f"Asymmetrical; the {a_leg} leg is extended outward along the ground, while the {k_leg} leg is bent at the knee with the thigh vertical and the shin level along the ground",
                            "kneeling_skip_shins": True,
                        },
                    },
                ]
            )
    else:
        # high_kneel, low_kneel, tabletop_or_chest_down
        if flush_side:
            options.extend(
                [
                    {
                        "id": f"kn_single_vert_{leg1}",
                        "label": f"Single leg (90° Side): The {leg1} leg is bent at the knee, with the thigh vertical",
                        "updates": {"kneeling_leg_clause": f"The {leg1} leg is bent at the knee, with the thigh vertical", "kneeling_skip_shins": False, "kneeling_single_leg": True},
                    },
                    {
                        "id": f"kn_single_back_{leg1}",
                        "label": f"Single leg (90° Side): The {leg1} leg is sharply bent at the knee, with the thigh angled backward",
                        "updates": {"kneeling_leg_clause": f"The {leg1} leg is sharply bent at the knee, with the thigh angled backward", "kneeling_skip_shins": False, "kneeling_single_leg": True},
                    },
                    {
                        "id": "kn_both_vert_together",
                        "label": "Both legs (90° Side): The legs are held together and bent, with the thighs vertical",
                        "updates": {"kneeling_leg_clause": "The legs are held together and bent, with the thighs vertical", "kneeling_skip_shins": False, "kneeling_single_leg": False},
                    },
                    {
                        "id": "kn_both_back_together",
                        "label": "Both legs (90° Side): The legs are held together and sharply bent, with the thighs angled backward",
                        "updates": {"kneeling_leg_clause": "The legs are held together and sharply bent, with the thighs angled backward", "kneeling_skip_shins": False, "kneeling_single_leg": False},
                    },
                ]
            )
        else:
            widths = ["held together", "loosely held together", "at hip width", "spread apart", "spread wide apart"]
            for width in widths:
                out_vert = " and angled outward" if width == "spread wide apart" else ""
                out_diag = " and outward" if width == "spread wide apart" else ""
                if cat in ("high_kneel", "tabletop_or_chest_down"):
                    options.append(
                        {
                            "id": f"kn_vert_bent_{width.replace(' ', '_')}",
                            "label": f"The legs are {width} and bent, with the thighs vertical{out_vert}",
                            "updates": {"kneeling_leg_clause": f"The legs are {width} and bent, with the thighs vertical{out_vert}", "kneeling_skip_shins": False, "kneeling_single_leg": False},
                        }
                    )
                    options.append(
                        {
                            "id": f"kn_vert_sharp_{width.replace(' ', '_')}",
                            "label": f"The legs are {width} and sharply bent, with the thighs vertical{out_vert} (Requires lifted shins)",
                            "updates": {"kneeling_leg_clause": f"The legs are {width} and sharply bent, with the thighs vertical{out_vert}", "kneeling_skip_shins": False, "kneeling_single_leg": False},
                        }
                    )
                    options.append(
                        {
                            "id": f"kn_fwd_sl_{width.replace(' ', '_')}",
                            "label": f"The legs are {width} and slightly bent, with the thighs angled forward{out_diag}",
                            "updates": {"kneeling_leg_clause": f"The legs are {width} and slightly bent, with the thighs angled forward{out_diag}", "kneeling_skip_shins": False, "kneeling_single_leg": False},
                        }
                    )
                options.append(
                    {
                        "id": f"kn_back_sharp_{width.replace(' ', '_')}",
                        "label": f"The legs are {width} and sharply bent, with the thighs angled backward{out_diag}",
                        "updates": {"kneeling_leg_clause": f"The legs are {width} and sharply bent, with the thighs angled backward{out_diag}", "kneeling_skip_shins": False, "kneeling_single_leg": False},
                    }
                )
            options.extend(
                [
                    {
                        "id": "kn_tier5_frog_split_tabletop",
                        "label": "Tier 5 Frog Split: The legs are spread fully apart in a frog split, with the thighs angled backward and sharply outward",
                        "updates": {"kneeling_leg_clause": "The legs are spread fully apart in a frog split, with the thighs angled backward and sharply outward", "kneeling_skip_shins": False, "kneeling_single_leg": False},
                    },
                    {
                        "id": f"kn_single_non90_vert_{leg1}",
                        "label": f"Single leg visible: The {leg1} leg is bent at the knee, with the thigh vertical",
                        "updates": {"kneeling_leg_clause": f"The {leg1} leg is bent at the knee, with the thigh vertical", "kneeling_skip_shins": False, "kneeling_single_leg": True},
                    },
                    {
                        "id": f"kn_single_non90_back_{leg1}",
                        "label": f"Single leg visible: The {leg1} leg is sharply bent at the knee, with the thigh angled backward",
                        "updates": {"kneeling_leg_clause": f"The {leg1} leg is sharply bent at the knee, with the thigh angled backward", "kneeling_skip_shins": False, "kneeling_single_leg": True},
                    },
                ]
            )

    for opt in options:
        updates = opt.get("updates", {})
        if "kneeling_leg_clause" in updates:
            updates["kneeling_leg_clause"] = _assumptive_kneeling_leg_clause(
                {**state, **updates}, updates["kneeling_leg_clause"])
    options = organize_leg_pair_options(options)

    return {
        "id": "kneeling_leg_details",
        "title": "Phase 2 (Kneeling) — Thigh & Knee Configuration",
        "prompt": "Select the kneeling thigh and knee mechanics:",
        "options": options,
    }


def _build_kneeling_shin_details_node(state: Dict[str, Any]) -> Dict[str, Any]:
    single = state.get("kneeling_single_leg", False)
    leg1, leg2 = get_leg_pair_labels(state, "first")

    if single:
        options = [
            {
                "id": "sh_single_grounded",
                "label": "and the shin level along the ground",
                "updates": {"kneeling_shin_clause": " and the shin level along the ground"},
            },
            {
                "id": "sh_single_slightly_up",
                "label": "and the shin angled slightly upward in the air (Tier 2: ~10°–25° lift)",
                "updates": {"kneeling_shin_clause": " and the shin angled slightly upward in the air"},
            },
            {
                "id": "sh_single_up",
                "label": "and the shin angled upward in the air (Tier 3: ~30°–65° lift)",
                "updates": {"kneeling_shin_clause": " and the shin angled upward in the air"},
            },
            {
                "id": "sh_single_vert",
                "label": "and the shin vertical in the air (Tier 4: ~70°–90° lift)",
                "updates": {"kneeling_shin_clause": " and the shin vertical in the air"},
            },
            {
                "id": "sh_single_occluded",
                "label": "Omit shin clause (Shin self-occluded behind thigh or cropped out)",
                "updates": {"kneeling_shin_clause": ""},
            },
        ]
    else:
        options = [
            {
                "id": "sh_both_grounded",
                "label": "Tier 1 Grounded: and the shins level along the ground",
                "updates": {"kneeling_shin_clause": " and the shins level along the ground"},
            },
            {
                "id": "sh_both_grounded_propped_toes",
                "label": "Tier 1 Grounded + Toes Flexed: and the shins level along the ground, propped on the toes",
                "updates": {"kneeling_shin_clause": " and the shins level along the ground, propped on the toes"},
            },
            {
                "id": "sh_both_grounded_feet_close",
                "label": "Tier 1 Grounded + Converged: and the shins level along the ground, with the feet close together",
                "updates": {"kneeling_shin_clause": " and the shins level along the ground, with the feet close together"},
            },
            {
                "id": "sh_both_grounded_feet_touching",
                "label": "Tier 1 Grounded + Touching: and the shins level along the ground, with the feet touching",
                "updates": {"kneeling_shin_clause": " and the shins level along the ground, with the feet touching"},
            },
            {
                "id": "sh_both_grounded_splayed",
                "label": "Tier 1 Grounded + Splayed Wider Than Knees: and the shins level along the ground and splayed outward",
                "updates": {"kneeling_shin_clause": " and the shins level along the ground and splayed outward"},
            },
            {
                "id": "sh_both_grounded_crossed_ankles",
                "label": "Tier 1 Grounded + Crossed Ankles: and the shins level along the ground, crossed at the ankles",
                "updates": {"kneeling_shin_clause": " and the shins level along the ground, crossed at the ankles"},
            },
            {
                "id": "sh_both_slightly_up",
                "label": "Tier 2 Subtle Lift (~10°–25°): and the shins angled slightly upward in the air",
                "updates": {"kneeling_shin_clause": " and the shins angled slightly upward in the air"},
            },
            {
                "id": "sh_both_up",
                "label": "Tier 3 Diagonal Lift (~30°–65°): and the shins angled upward in the air",
                "updates": {"kneeling_shin_clause": " and the shins angled upward in the air"},
            },
            {
                "id": "sh_both_up_crossed_ankles",
                "label": "Tier 3 Diagonal Lift + Crossed Ankles: and the shins angled upward in the air, crossed at the ankles",
                "updates": {"kneeling_shin_clause": " and the shins angled upward in the air, crossed at the ankles"},
            },
            {
                "id": f"sh_both_up_{leg1}_higher",
                "label": f"Tier 3 Diagonal Lift ({leg1} higher): and the shins angled upward in the air, with the {leg1} shin raised higher",
                "updates": {"kneeling_shin_clause": f" and the shins angled upward in the air, with the {leg1} shin raised higher"},
            },
            {
                "id": f"sh_both_up_{leg2}_higher",
                "label": f"Tier 3 Diagonal Lift ({leg2} higher): and the shins angled upward in the air, with the {leg2} shin raised higher",
                "updates": {"kneeling_shin_clause": f" and the shins angled upward in the air, with the {leg2} shin raised higher"},
            },
            {
                "id": "sh_both_vert",
                "label": "Tier 4 Vertical (~70°–90°): and the shins vertical in the air",
                "updates": {"kneeling_shin_clause": " and the shins vertical in the air"},
            },
            {
                "id": f"sh_split_{leg1}_ground_{leg2}_up",
                "label": f"Divergent Shins: the {leg1} shin level along the ground, and the {leg2} shin angled upward in the air",
                "updates": {
                    "kneeling_shin_clause": f", the {leg1} shin level along the ground, and the {leg2} shin angled upward in the air"
                },
            },
            {
                "id": f"sh_split_{leg2}_ground_{leg1}_up",
                "label": f"Divergent Shins: the {leg2} shin level along the ground, and the {leg1} shin angled upward in the air",
                "updates": {
                    "kneeling_shin_clause": f", the {leg2} shin level along the ground, and the {leg1} shin angled upward in the air"
                },
            },
            {
                "id": "sh_occluded",
                "label": "Omit shin clause (Shins self-occluded behind thighs in front/angled view or cropped out)",
                "updates": {"kneeling_shin_clause": ""},
            },
        ]

    options = organize_leg_pair_options(options)

    return {
        "id": "kneeling_shin_details",
        "title": "Phase 2 (Kneeling) — 4-Tier Shin Elevation & Independent Shin Scrutiny",
        "prompt": "Select the kneeling shin elevation and lateral alignment:",
        "options": options,
    }


def _ledge_sit_archetype_option() -> dict:
    """Ledge-sit fixes the support, but leaves the leg geometry independent."""
    return {
        "id": "sit_ledge_sit",
        "label": "Sitting on a raised surface in a ledge-sit pose",
        "updates": {
            "pose_archetype": "sitting_ledge_sit",
            "sitting_base_text": "Sitting in a ledge-sit pose",
            "sitting_surface_clause": " on a raised surface",
            "sitting_surface_type": "raised_surface",
            "sitting_side_hip_stack": False,
            "sitting_semi_reclined": False,
            "crossed_legs_modifier": "",
            "_silenced_leg_config": True,
        },
    }


def _build_sitting_archetype_node(state: dict) -> dict:
    vis = compute_visibility_flags(state)
    legs_vis = vis["legs_visible"]
    az = state.get("camera_azimuth", "Front view")
    is_rear_or_angled_rear = az in (
        "Rear view",
        "Angled rear view (left)",
        "Angled rear view (right)",
    )

    options = [
        _ledge_sit_archetype_option(),
        {"id": "sit_straddling", "label": "Straddling a prop or figure (choose the support next)",
         "updates": {"pose_archetype": "sitting_straddling", "secondary_figure_embedded_in_root": False}},
    ]

    if legs_vis == "none":
        options.append({
            "id": "sit_cropped_standard",
            "label": "Sitting [on a surface/prop] — standard seated crop (legs cropped out)",
            "updates": {
                "pose_archetype": "sitting_standard",
                "sitting_base_text": "Sitting",
                "sitting_side_hip_stack": False,
                "crossed_legs_modifier": "",
                "in_high_heels": False,
                "propped_on_toes": False,
            },
        })
        if is_rear_or_angled_rear:
            options.append({
                "id": "sit_glute_shelf",
                "label": "Sitting [on a surface/prop] in a glute-shelf pose (rear/angled-rear view, 100% of both thighs/legs occluded in front of pelvis/prop)",
                "updates": {
                    "pose_archetype": "sitting_glute_shelf",
                    "sitting_base_text": "Sitting in a glute-shelf pose",
                    "sitting_side_hip_stack": False,
                    "crossed_legs_modifier": "",
                    "in_high_heels": False,
                    "propped_on_toes": False,
                },
            })
        return {
            "id": "sitting_archetype",
            "title": "Sitting — Pose Archetype (Legs Not Visible)",
            "prompt": "Select the seated pose archetype when 100% of the legs and thighs are cropped or self-occluded:",
            "options": options,
        }

    # Standard Sit (Floor or Surface/Prop)
    options.append({
        "id": "sit_standard",
        "label": "Sitting [on a surface / prop / figure] — standard, V-spread, or partial thigh-wedge sit",
        "updates": {
            "pose_archetype": "sitting_standard",
            "sitting_base_text": "Sitting",
            "sitting_side_hip_stack": False,
            "sitting_recline_flow": False,
            "sitting_rear_braced_flow": False,
            "sitting_leg_lift_v2": False,
            "crossed_legs_modifier": "",
        },
    })

    # Perch-Sit (Half-Sitting / Half-Standing on a Seat or Edge with Steep Downward Thigh Slope)
    options.append({
        "id": "sit_perch_sit",
        "label": "Sitting [on a surface / prop] in a perch-sit pose (half-sitting, half-standing on a seat/edge with a steep downward thigh slope)",
        "updates": {
            "pose_archetype": "sitting_perch_sit",
            "sitting_base_text": "Sitting in a perch-sit pose",
            "sitting_side_hip_stack": False,
            "sitting_recline_flow": False,
            "sitting_rear_braced_flow": False,
            "sitting_recline_level": "",
            "sitting_semi_reclined": False,
            "sitting_leg_lift_v2": False,
            "sitting_surface_clause": "",
            "crossed_legs_modifier": "",
            "sitting_perch_sit_choice": "",
        },
    })

    # Seated Legs Crossed (Primary Base Module)
    options.append({
        "id": "sit_crossed",
        "label": "Sitting [on a surface / prop], with the legs crossed",
        "updates": {
            "pose_archetype": "sitting_crossed",
            "sitting_base_text": "Sitting",
            "sitting_side_hip_stack": False,
            "sitting_semi_reclined": False,
            "sitting_recline_flow": False,
            "sitting_rear_braced_flow": False,
            "sitting_leg_lift_v2": False,
            "crossed_legs_modifier": ", with the legs crossed",
        },
    })

    # Collapsed Rear-Braced Sitting (hand / arm / elbow bracing + optional knee-pop downstream)
    options.append({
        "id": "sit_rear_braced",
        "label": "Sitting, leaning backward — rear-braced sit (choose hand, arm, or elbow brace and optional knee-pop next)",
        "updates": {
            "pose_archetype": "sitting_rear_braced",
            "sitting_base_text": "Sitting, leaning backward",
            "sitting_rear_braced_flow": True,
            "sitting_rear_brace_clause": "",
            "sitting_rear_braced_module": "",
            "sitting_recline_flow": False,
            "sitting_semi_reclined": False,
            "sitting_leg_lift_v2": False,
            "sitting_side_hip_stack": False,
            "sitting_surface_clause": "",
            "crossed_legs_modifier": "",
        },
    })

    # Legacy rear-braced archetype IDs preserved for saved workspaces
    for brace_id, brace_clause in [
        ("hands_ground", "with the hands braced on the ground"),
        ("one_hand_ground", "with one hand braced on the ground"),
        ("arms_behind", "with the arms braced behind the body"),
        ("one_arm_behind", "with one arm braced behind the body"),
    ]:
        options.append({
            "id": f"sit_rear_braced_{brace_id}",
            "label": f"Sitting, leaning backward {brace_clause} (floor sit with rear arm brace)",
            "legacy_sitting_archetype": True,
            "updates": {
                "pose_archetype": "sitting_rear_braced",
                "sitting_base_text": f"Sitting, leaning backward {brace_clause}",
                "sitting_rear_braced_flow": False,
                "sitting_recline_flow": False,
                "sitting_leg_lift_v2": False,
                "sitting_side_hip_stack": False,
                "sitting_surface_clause": "",
                "crossed_legs_modifier": "",
            },
        })

    # Named Floor / Surface Seated Archetypes (all route through sitting_recline)
    options.extend([
        {
            "id": "sit_thigh_lift",
            "label": "Sitting in a thigh-lift pose (one or both thighs raised above surface with knees bent; choose recline next)",
            "updates": {
                "pose_archetype": "sitting_thigh_lift",
                "sitting_base_text": "Sitting in a thigh-lift pose",
                "sitting_recline_flow": True,
                "sitting_rear_braced_flow": False,
                "sitting_recline_level": "",
                "sitting_semi_reclined": False,
                "sitting_leg_lift_v2": True,
                "sitting_side_hip_stack": False,
                "sitting_surface_clause": "",
                "crossed_legs_modifier": "",
            },
        },
        {
            "id": "sit_leg_lift",
            "label": "Sitting in a shin-lift pose (one or both shins raised from level thighs; choose recline next)",
            "updates": {
                "pose_archetype": "sitting_leg_lift",
                "sitting_base_text": "Sitting in a shin-lift pose",
                "sitting_recline_flow": True,
                "sitting_rear_braced_flow": False,
                "sitting_recline_level": "",
                "sitting_semi_reclined": False,
                "sitting_leg_lift_v2": True,
                "sitting_side_hip_stack": False,
                "sitting_surface_clause": "",
                "crossed_legs_modifier": "",
            },
        },
        {
            "id": "sit_spread",
            "label": "Sitting in a spread pose (legs spread wide or fully apart — ~110°–180° to pelvis, with or without thigh cropping; choose recline next)",
            "updates": {
                "pose_archetype": "sitting_spread",
                "sitting_base_text": "Sitting in a spread pose",
                "sitting_recline_flow": True,
                "sitting_rear_braced_flow": False,
                "sitting_recline_level": "",
                "sitting_semi_reclined": False,
                "sitting_leg_lift_v2": False,
                "sitting_side_hip_stack": False,
                "sitting_surface_clause": "",
                "crossed_legs_modifier": "",
                "sitting_spread_choice": "",
            },
        },
        {
            "id": "sit_splay_sit",
            "label": "Sitting in a splay-sit pose (sitting normally with lower legs diverging — symmetrical or asymmetrical splay-sit; choose recline next)",
            "updates": {
                "pose_archetype": "sitting_splay_sit",
                "sitting_base_text": "Sitting in a splay-sit pose",
                "sitting_recline_flow": True,
                "sitting_rear_braced_flow": False,
                "sitting_recline_level": "",
                "sitting_semi_reclined": False,
                "sitting_leg_lift_v2": False,
                "sitting_side_hip_stack": False,
                "sitting_surface_clause": "",
                "crossed_legs_modifier": "",
                "sitting_splay_mode": "symmetrical",
                "sitting_splay_side": "",
                "sitting_splay_choice": "",
            },
        },
        *([
            {
                "id": "sit_m_spread",
                "label": "Sitting in an M-spread pose [in high heels] (both thighs angled upward and spread apart/wide/fully apart with bent knees and planted/vertical shins; choose recline next)",
                "updates": {
                    "pose_archetype": "sitting_m_spread",
                    "sitting_base_text": "Sitting in an M-spread pose",
                    "sitting_recline_flow": True,
                    "sitting_rear_braced_flow": False,
                    "sitting_recline_level": "",
                    "sitting_semi_reclined": False,
                    "sitting_leg_lift_v2": False,
                    "sitting_side_hip_stack": False,
                    "sitting_surface_clause": "",
                    "crossed_legs_modifier": "",
                    "sitting_m_spread_width": "wide",
                    "sitting_m_spread_choice": "",
                },
            }
        ] if (vis["knees_visible"] and vis["shins_visible"]) else []),
        {
            "id": "sit_hip_sit",
            "label": "Sitting in a hip-sit pose (sitting upright on the side of one thigh/hip with little or no tucking; choose recline next)",
            "updates": {
                "pose_archetype": "sitting_hip_sit",
                "sitting_base_text": "Sitting in a hip-sit pose",
                "sitting_recline_flow": True,
                "sitting_rear_braced_flow": False,
                "sitting_recline_level": "",
                "sitting_semi_reclined": False,
                "sitting_leg_lift_v2": False,
                "sitting_side_hip_stack": True,
                "sitting_surface_clause": "",
                "crossed_legs_modifier": "",
                "sitting_hip_sit_choice": "",
                "sitting_hip_sit_edge": False,
    "sitting_hip_sit_edge": False,
            },
        },
        {
            "id": "sit_l_tuck",
            "label": "Sitting in an L-tuck pose (hips on side, thighs perpendicular or drawn up; choose recline next)",
            "updates": {
                "pose_archetype": "sitting_l_tuck",
                "sitting_base_text": "Sitting in an L-tuck pose",
                "sitting_recline_flow": True,
                "sitting_rear_braced_flow": False,
                "sitting_recline_level": "",
                "sitting_semi_reclined": False,
                "sitting_leg_lift_v2": False,
                "sitting_side_hip_stack": True,
                "sitting_surface_clause": "",
                "crossed_legs_modifier": "",
                "in_high_heels": False,
                "propped_on_toes": False,
            },
        },
        {
            "id": "sit_half_tuck",
            "label": "Sitting in a half-tuck pose (upper leg extended, lower leg bent/folded; choose recline next)",
            "updates": {
                "pose_archetype": "sitting_half_tuck",
                "sitting_base_text": "Sitting in a half-tuck pose",
                "sitting_recline_flow": True,
                "sitting_rear_braced_flow": False,
                "sitting_recline_level": "",
                "sitting_semi_reclined": False,
                "sitting_leg_lift_v2": False,
                "sitting_side_hip_stack": True,
                "sitting_surface_clause": "",
                "crossed_legs_modifier": "",
                "in_high_heels": False,
                "propped_on_toes": False,
            },
        },
        {
            "id": "sit_butterfly",
            "label": "Sitting in a butterfly pose (bilateral abduct + knee bend + soles facing each other; choose recline next)",
            "updates": {
                "pose_archetype": "sitting_butterfly",
                "sitting_base_text": "Sitting in a butterfly pose",
                "sitting_recline_flow": True,
                "sitting_rear_braced_flow": False,
                "sitting_recline_level": "",
                "sitting_semi_reclined": False,
                "sitting_leg_lift_v2": False,
                "sitting_side_hip_stack": False,
                "sitting_surface_clause": "",
                "crossed_legs_modifier": "",
                "in_high_heels": False,
                "propped_on_toes": False,
            },
        },
        {
            "id": "sit_tilted_v",
            "label": "Sitting in a tilted V pose (one leg/thigh angled upward, other leg/thigh level and angled outward — with or without cropping; choose recline next)",
            "updates": {
                "pose_archetype": "sitting_tilted_v",
                "sitting_base_text": "Sitting in a tilted V pose",
                "sitting_recline_flow": True,
                "sitting_rear_braced_flow": False,
                "sitting_recline_level": "",
                "sitting_semi_reclined": False,
                "sitting_leg_lift_v2": False,
                "sitting_side_hip_stack": False,
                "sitting_surface_clause": "",
                "crossed_legs_modifier": "",
                "sitting_tilted_v_side": "",
                "sitting_tilted_v_width": "wide",
                "sitting_tilted_v_thigh_direction": "outward",
                "sitting_tilted_v_thigh_pitch": "upward",
                "sitting_tilted_v_shin_angle": "vertical",
                "sitting_tilted_v_lower_fold": "level",
                "sitting_tilted_v_lower_direction": "outward",
                "sitting_tilted_v_feet": "none",
            },
        },
        {
            "id": "sit_straddle_sit",
            "label": "Sitting in a straddle-sit pose (legs spread in a straddle-sit, tightly folded along the ground; choose recline next)",
            "updates": {
                "pose_archetype": "sitting_straddle_sit",
                "sitting_base_text": "Sitting in a straddle-sit pose",
                "sitting_recline_flow": True,
                "sitting_rear_braced_flow": False,
                "sitting_recline_level": "",
                "sitting_semi_reclined": False,
                "sitting_leg_lift_v2": False,
                "sitting_side_hip_stack": False,
                "sitting_surface_clause": "",
                "crossed_legs_modifier": "",
                "in_high_heels": False,
                "propped_on_toes": False,
            },
        },
        {
            "id": "sit_side_tuck",
            "label": "Sitting in a side-tuck pose (both legs tucked to the side on one hip; choose recline next)",
            "updates": {
                "pose_archetype": "sitting_side_tuck",
                "sitting_base_text": "Sitting in a side-tuck pose",
                "sitting_recline_flow": True,
                "sitting_rear_braced_flow": False,
                "sitting_recline_level": "",
                "sitting_semi_reclined": False,
                "sitting_leg_lift_v2": False,
                "sitting_side_hip_stack": True,
                "sitting_surface_clause": "",
                "crossed_legs_modifier": "",
                "in_high_heels": False,
                "propped_on_toes": False,
            },
        },
        # Legacy upright / semi-reclined split IDs preserved for saved workspaces
        {
            "id": "sit_l_tuck_upright",
            "label": "Sitting [on a raised surface] in an L-tuck pose (upright torso, hips fully on side, thighs perpendicular/drawn up)",
            "legacy_sitting_archetype": True,
            "updates": {
                "pose_archetype": "sitting_l_tuck",
                "sitting_base_text": "Sitting in an L-tuck pose",
                "sitting_recline_flow": False,
                "sitting_rear_braced_flow": False,
                "sitting_semi_reclined": False,
                "sitting_leg_lift_v2": False,
                "sitting_side_hip_stack": True,
                "crossed_legs_modifier": "",
                "in_high_heels": False,
                "propped_on_toes": False,
            },
        },
        {
            "id": "sit_l_tuck_semi_reclined",
            "label": "Sitting [on a raised surface] in a semi-reclined L-tuck pose (leaning backward on side hip, thighs perpendicular/drawn up)",
            "legacy_sitting_archetype": True,
            "updates": {
                "pose_archetype": "sitting_l_tuck",
                "sitting_base_text": "Sitting in a semi-reclined L-tuck pose",
                "sitting_recline_flow": False,
                "sitting_rear_braced_flow": False,
                "sitting_semi_reclined": True,
                "sitting_leg_lift_v2": False,
                "sitting_side_hip_stack": True,
                "crossed_legs_modifier": "",
                "in_high_heels": False,
                "propped_on_toes": False,
            },
        },
        {
            "id": "sit_half_tuck_upright",
            "label": "Sitting [on a raised surface] in a half-tuck pose (upright torso, upper leg extended along ground, lower leg bent/folded)",
            "legacy_sitting_archetype": True,
            "updates": {
                "pose_archetype": "sitting_half_tuck",
                "sitting_base_text": "Sitting in a half-tuck pose",
                "sitting_recline_flow": False,
                "sitting_rear_braced_flow": False,
                "sitting_semi_reclined": False,
                "sitting_leg_lift_v2": False,
                "sitting_side_hip_stack": True,
                "crossed_legs_modifier": "",
                "in_high_heels": False,
                "propped_on_toes": False,
            },
        },
        {
            "id": "sit_half_tuck_semi_reclined",
            "label": "Sitting [on a raised surface] in a semi-reclined half-tuck pose (leaning backward, upper leg extended, lower leg bent/folded)",
            "legacy_sitting_archetype": True,
            "updates": {
                "pose_archetype": "sitting_half_tuck",
                "sitting_base_text": "Sitting in a semi-reclined half-tuck pose",
                "sitting_recline_flow": False,
                "sitting_rear_braced_flow": False,
                "sitting_semi_reclined": True,
                "sitting_leg_lift_v2": False,
                "sitting_side_hip_stack": True,
                "crossed_legs_modifier": "",
                "in_high_heels": False,
                "propped_on_toes": False,
            },
        },
        {
            "id": "sit_leg_lift_upright",
            "label": "Sitting [on a raised surface] in a leg-lift pose (upright torso on side hip, upper leg raised in air)",
            "legacy_sitting_archetype": True,
            "updates": {
                "pose_archetype": "sitting_leg_lift",
                "sitting_base_text": "Sitting in a leg-lift pose",
                "sitting_recline_flow": False,
                "sitting_rear_braced_flow": False,
                "sitting_semi_reclined": False,
                "sitting_leg_lift_v2": False,
                "sitting_side_hip_stack": True,
                "crossed_legs_modifier": "",
                "in_high_heels": False,
                "propped_on_toes": False,
            },
        },
        {
            "id": "sit_leg_lift_semi_reclined",
            "label": "Sitting [on a raised surface] in a semi-reclined leg-lift pose (leaning backward on side hip, upper leg raised in air)",
            "legacy_sitting_archetype": True,
            "updates": {
                "pose_archetype": "sitting_leg_lift",
                "sitting_base_text": "Sitting in a semi-reclined leg-lift pose",
                "sitting_recline_flow": False,
                "sitting_rear_braced_flow": False,
                "sitting_semi_reclined": True,
                "sitting_leg_lift_v2": False,
                "sitting_side_hip_stack": True,
                "crossed_legs_modifier": "",
                "in_high_heels": False,
                "propped_on_toes": False,
            },
        },
        {
            "id": "sit_high_cross_upright",
            "label": "Sitting [on a raised surface] in a high-cross pose [in high heels], with the legs crossed (upward-pitched knee-over-knee cross)",
            "legacy_sitting_archetype": True,
            "updates": {
                "pose_archetype": "sitting_high_cross",
                "sitting_base_text": "Sitting in a high-cross pose",
                "sitting_semi_reclined": False,
                "sitting_side_hip_stack": False,
                "crossed_legs_modifier": ", with the legs crossed",
            },
        },
        {
            "id": "sit_high_cross_semi_reclined",
            "label": "Sitting [on a raised surface] in a semi-reclined high-cross pose [in high heels], with the legs crossed",
            "legacy_sitting_archetype": True,
            "updates": {
                "pose_archetype": "sitting_high_cross",
                "sitting_base_text": "Sitting in a semi-reclined high-cross pose",
                "sitting_semi_reclined": True,
                "sitting_side_hip_stack": False,
                "crossed_legs_modifier": ", with the legs crossed",
            },
        },
        {
            "id": "sit_half_butterfly",
            "label": "Sitting in a tilted V pose (legacy half-butterfly ID)",
            "legacy_sitting_archetype": True,
            "updates": {
                "pose_archetype": "sitting_tilted_v",
                "sitting_base_text": "Sitting in a tilted V pose",
                "sitting_recline_flow": True,
                "sitting_rear_braced_flow": False,
                "sitting_semi_reclined": False,
                "sitting_leg_lift_v2": False,
                "sitting_side_hip_stack": False,
                "sitting_surface_clause": "",
                "crossed_legs_modifier": "",
                "sitting_tilted_v_side": "",
                "sitting_tilted_v_width": "wide",
                "sitting_tilted_v_thigh_direction": "outward",
                "sitting_tilted_v_thigh_pitch": "upward",
                "sitting_tilted_v_shin_angle": "vertical",
                "sitting_tilted_v_lower_fold": "level",
                "sitting_tilted_v_lower_direction": "outward",
                "sitting_tilted_v_feet": "none",
            },
        },
    ])

    for opt in options:
        upd = opt.setdefault("updates", {})
        upd.setdefault("sitting_recline_level", "semi-reclined" if upd.get("sitting_semi_reclined") else "")
        for k, v in _SITTING_CROSSED_RESET.items():
            upd.setdefault(k, v)
        for k, v in _SITTING_STRUCTURED_LEG_RESET.items():
            upd.setdefault(k, v)

    return {
        "id": "sitting_archetype",
        "title": "Sitting — Pose Archetype",
        "prompt": "Select the seated pose archetype:",
        "options": options,
    }


_SITTING_CROSSED_NODES = (
    "sitting_crossed_over_leg",
    "sitting_crossed_module",
    "sitting_crossed_recline",
    "sitting_crossed_knee_gap",
    "sitting_crossed_thigh_pitch",
    "sitting_crossed_under_leg",
    "sitting_crossed_under_shin",
    "sitting_crossed_over_shin",
    "sitting_crossed_over_foot",
)

_SITTING_CROSSED_RESET = {
    "sitting_crossed_flow": False,
    "sitting_crossed_recline_flow": False,
    "sitting_crossed_module": "",
    "sitting_crossed_under_thigh": False,
    "sitting_crossed_over_leg": "",
    "sitting_crossed_knee_gap": "",
    "sitting_crossed_thigh_pitch": "",
    "sitting_crossed_under_state": "",
    "sitting_crossed_under_shin": "",
    "sitting_crossed_over_shin": "",
    "sitting_crossed_over_foot": "",
}


def _build_sitting_surface_node(state: dict) -> dict:
    archetype = state.get("pose_archetype", "sitting_standard")

    # A ledge-sit has a raised surface built into the pose itself.
    if archetype == "sitting_ledge_sit":
        options = [{"id": "surf_raised", "label": "On a raised surface (required for ledge-sit)",
                    "updates": {"sitting_surface_clause": " on a raised surface", "sitting_surface_type": "raised_surface"}}]
        return {
            "id": "sitting_surface",
            "title": "Sitting — Surface / Prop Selection",
            "prompt": "Select the seated support surface or prop:",
            "options": options,
        }

    obj_key = _surface_object_key("sitting_surface")
    grp_key = _surface_group_key("sitting_surface")
    det_key = _surface_detail_key("sitting_surface")
    ctx_key = _surface_context_key("sitting_surface")

    def _base_reset(**extra):
        return {
            "_direct_sitting_surface": True,
            "_seat_height_active": False,
            "sitting_seat_height": "",
            "secondary_figure_embedded_in_root": False,
            ctx_key: "",
            obj_key: "",
            grp_key: "",
            det_key: "",
            **extra,
        }

    options = [
        {
            "id": "surf_floor",
            "label": "On the ground / floor (\"Sitting\")",
            "updates": _base_reset(sitting_surface_clause="", sitting_surface_type="floor"),
        },
        {
            "id": "custom_surface",
            "label": "Unspecified — enter the object",
            "updates": _base_reset(
                sitting_surface_clause=" on a raised surface",
                sitting_surface_type="raised_surface",
                _seat_height_active=True,
                **{ctx_key: "raised"},
            ),
        },
        {
            "id": "surf_surface",
            "label": "Unspecified surface (\"Sitting on a surface\")",
            "updates": _base_reset(
                sitting_surface_clause=" on a surface",
                sitting_surface_type="raised_surface",
                _seat_height_active=True,
                **{ctx_key: "raised", obj_key: "surface"},
            ),
        },
    ]

    for name, (label, _) in _SUPPORT_SURFACES.items():
        if name == "other":
            continue
        surf_type = name if name in ("chair", "stool", "block") else "raised_surface"
        options.append({
            "id": name,
            "label": label,
            "updates": _base_reset(
                sitting_surface_clause=" on a raised surface",
                sitting_surface_type=surf_type,
                _seat_height_active=True,
                **{
                    ctx_key: "raised",
                    obj_key: name,
                    grp_key: name if name in _SUPPORT_SURFACE_SUBTYPES else "",
                },
            ),
        })

    if archetype in ("sitting_standard", "sitting_crossed"):
        options.extend([
            {
                "id": "surf_lower_fig",
                "label": "On a lower figure (\"Sitting on a lower figure\" — Rule A Secondary Figure)",
                "updates": _base_reset(
                    sitting_surface_clause=" on a lower figure",
                    sitting_surface_type="figure",
                    secondary_figure_embedded_in_root=True,
                ),
            },
            {
                "id": "surf_bg_fig",
                "label": "On a background figure (\"Sitting on a background figure\" — Rule A Secondary Figure)",
                "updates": _base_reset(
                    sitting_surface_clause=" on a background figure",
                    sitting_surface_type="figure",
                    secondary_figure_embedded_in_root=True,
                ),
            },
            {
                "id": "surf_fg_fig",
                "label": "On a foreground figure (\"Sitting on a foreground figure\" — Rule A Secondary Figure)",
                "updates": _base_reset(
                    sitting_surface_clause=" on a foreground figure",
                    sitting_surface_type="figure",
                    secondary_figure_embedded_in_root=True,
                ),
            },
        ])

    # Keep historical surface IDs addressable for saved workspaces and tests,
    # while hiding them from the active UI buckets.
    legacy_opts = [
        {"id": "surf_raised", "label": "On a raised surface", "legacy_sitting_surface": True,
         "updates": {"sitting_surface_clause": " on a raised surface", "sitting_surface_type": "raised_surface",
                     "_direct_sitting_surface": False, "_seat_height_active": False, "sitting_seat_height": ""}},
        {"id": "surf_low", "label": "On a low surface", "legacy_sitting_surface": True,
         "updates": {"sitting_surface_clause": " on a low surface", "sitting_surface_type": "low_surface",
                     "_direct_sitting_surface": False, "_seat_height_active": False, "sitting_seat_height": ""}},
    ]
    if archetype not in ("sitting_l_tuck", "sitting_half_tuck", "sitting_leg_lift", "sitting_high_cross"):
        legacy_opts.extend([
            {"id": "surf_block", "label": "On a block", "legacy_sitting_surface": True,
             "updates": {"sitting_surface_clause": " on a block", "sitting_surface_type": "block",
                         "_direct_sitting_surface": False, "_seat_height_active": False, "sitting_seat_height": ""}},
            {"id": "surf_stool", "label": "On a stool", "legacy_sitting_surface": True,
             "updates": {"sitting_surface_clause": " on a stool", "sitting_surface_type": "stool",
                         "_direct_sitting_surface": False, "_seat_height_active": False, "sitting_seat_height": ""}},
            {"id": "surf_chair", "label": "On a chair", "legacy_sitting_surface": True,
             "updates": {"sitting_surface_clause": " on a chair", "sitting_surface_type": "chair",
                         "_direct_sitting_surface": False, "_seat_height_active": False, "sitting_seat_height": ""}},
        ])
    options.extend(legacy_opts)

    return {
        "id": "sitting_surface",
        "title": "Sitting — Support Object",
        "prompt": "Select the object or surface the figure is sitting on:",
        "options": options,
    }


def _build_sitting_seat_height_node(state: dict) -> dict:
    return {
        "id": "sitting_seat_height",
        "title": "Sitting — Seat Height",
        "prompt": "Choose the height of the seated support object when the legs are in a floor-directed attitude, or choose Silent when legs are not directed toward the floor (leg-hooks, tucked/folded on seat, raised legs, etc.):",
        "options": [
            {
                "id": "__silent_default__",
                "label": "🔇 Silent / N/A — legs not in floor-directed attitude (leg-hooks, tucked/folded, raised legs, etc. — keep bare object noun)",
                "updates": {"sitting_seat_height": ""},
            },
            {
                "id": "seat_low",
                "label": "Low height ('a low …' — floor-directed legs)",
                "updates": {"sitting_seat_height": "low"},
            },
            {
                "id": "seat_standard",
                "label": "Standard / medium height ('a standard-height …' — floor-directed legs)",
                "updates": {"sitting_seat_height": "standard-height"},
            },
            {
                "id": "seat_high",
                "label": "High / tall height ('a high …' — floor-directed legs)",
                "updates": {"sitting_seat_height": "high"},
            },
        ],
    }


def _sitting_crossed_lower_legs_cropped(state: dict) -> bool:
    vis = compute_visibility_flags(state)
    framing = state.get("primary_framing", "Full-body framing")
    return (
        framing in (
            "Knee-up framing", "Knee-cropped framing", "Foreshortened knee-cropped framing",
            "Thigh-up framing", "Thigh-cropped framing", "Foreshortened thigh-cropped framing",
        )
        or state.get("secondary_crop") == "lower_legs_cropped"
        or not vis["knees_visible"]
    )


def _sitting_crossed_pair(state: dict) -> Tuple[str, str]:
    pair_labels = get_leg_pair_labels(state)
    valid_pairs = _crossed_leg_pairs(pair_labels)
    chosen = state.get("sitting_crossed_over_leg", "")
    for over_leg, under_leg in valid_pairs:
        if over_leg == chosen:
            return over_leg, under_leg
    return "unspecified", "other"


def _build_sitting_crossed_over_leg_node(state: dict) -> dict:
    vis = compute_visibility_flags(state)
    unit = "leg" if vis["knees_visible"] else "thigh"
    pair_labels = get_leg_pair_labels(state)
    options = [
        {
            "id": "__silent_default__",
            "label": f"Unspecified — one {unit} over the other {unit}",
            "updates": {"sitting_crossed_over_leg": "unspecified"},
        },
    ]
    for over_leg, under_leg in _crossed_leg_pairs(pair_labels):
        options.append({
            "id": f"cross_over_{over_leg}",
            "label": f"{over_leg.capitalize()} {unit} crossed over {under_leg} {unit}",
            "leg_side": LEG_SIDE_CLASSES[over_leg],
            "updates": {"sitting_crossed_over_leg": over_leg},
        })
    return {
        "id": "sitting_crossed_over_leg",
        "title": "Seated Crossed Legs — Over-Leg",
        "prompt": f"Which {unit} is crossed over?",
        "options": options,
    }


_SITTING_CROSSED_COMBINABLE_MODULES = (
    "standard cross",
    "low-sit cross",
    "tilted hip cross",
    "edge sit cross",
    "leg-hook cross",
)

_SITTING_CROSSED_BASE_MODULES = (
    *_SITTING_CROSSED_COMBINABLE_MODULES,
    "under-thigh cross",
)

_SITTING_CROSSED_COMBINED_MODULES = tuple(
    f"{m[:-len(' cross')]} under-thigh cross" for m in _SITTING_CROSSED_COMBINABLE_MODULES
)

_SITTING_CROSSED_LEGACY_ALIASES = {
    "raised thigh cross": "under-thigh cross",
}

_SITTING_CROSSED_ALL_CORE_MODULES = (
    *_SITTING_CROSSED_BASE_MODULES,
    *_SITTING_CROSSED_COMBINED_MODULES,
)

_SITTING_CROSSED_MODULES = (
    *_SITTING_CROSSED_ALL_CORE_MODULES,
    "raised thigh cross",
    *(f"semi-reclined {m}" for m in (*_SITTING_CROSSED_ALL_CORE_MODULES, "raised thigh cross")),
    *(f"fully reclined {m}" for m in (*_SITTING_CROSSED_ALL_CORE_MODULES, "raised thigh cross")),
)


def _split_sitting_crossed_module(cross_mod: str) -> Tuple[str, str]:
    if not isinstance(cross_mod, str) or not cross_mod:
        return "", ""
    for prefix in ("semi-reclined ", "fully reclined "):
        if cross_mod.startswith(prefix):
            rest = _SITTING_CROSSED_LEGACY_ALIASES.get(cross_mod[len(prefix):], cross_mod[len(prefix):])
            if rest in _SITTING_CROSSED_ALL_CORE_MODULES:
                return rest, prefix.strip()
    norm = _SITTING_CROSSED_LEGACY_ALIASES.get(cross_mod, cross_mod)
    return (norm if norm in _SITTING_CROSSED_ALL_CORE_MODULES else ""), ""


def _compose_sitting_crossed_core(state: dict) -> str:
    base_mod, _ = _split_sitting_crossed_module(state.get("sitting_crossed_module", ""))
    under_thigh = bool(state.get("sitting_crossed_under_thigh", False))
    if base_mod in _SITTING_CROSSED_COMBINED_MODULES:
        return base_mod
    if base_mod == "under-thigh cross":
        return "under-thigh cross"
    if base_mod in _SITTING_CROSSED_COMBINABLE_MODULES:
        if under_thigh:
            return f"{base_mod[:-len(' cross')]} under-thigh cross"
        return base_mod
    if under_thigh:
        return "under-thigh cross"
    return ""


def _sitting_recline_prefix(state: dict) -> str:
    level = state.get("sitting_recline_level")
    if level in ("semi-reclined", "fully reclined"):
        return level
    if level == "":
        return ""
    if state.get("sitting_semi_reclined", False):
        return "semi-reclined"
    return ""


def _sitting_crossed_surface_noun(state: dict) -> str:
    surf_type = state.get("sitting_surface_type", "floor")
    if surf_type in ("", "floor"):
        return "ground"
    if surf_type == "figure":
        surf_clause = (state.get("sitting_surface_clause") or "").strip()
        if surf_clause.startswith("on a "):
            return surf_clause[len("on a "):]
        return "figure"
    name = state.get(_surface_object_key("sitting_surface"), "")
    core = _resolve_sitting_object_core(state)
    if core == "surface" and name in ("", "other", "raised"):
        return "low surface" if surf_type == "low_surface" else "raised surface"
    return core


def _sitting_crossed_hook_target(state: dict) -> str:
    surf_id = (
        state.get("support_surface_sitting_surface")
        or state.get("support_surface_sitting_archetype")
        or ""
    )
    sub_id = (
        state.get("support_surface_detail_sitting_surface")
        or state.get("support_surface_detail_sitting_archetype")
        or ""
    )
    if surf_id == "armrest":
        return "armrest"
    if sub_id in ("daybed", "ottoman"):
        return "raised edge"
    if surf_id in ("chair", "sofa") or state.get("sitting_surface_type") == "chair":
        return "armrest"
    if surf_id == "custom":
        custom = (
            state.get("custom_support_surface_sitting_surface")
            or state.get("custom_support_surface_sitting_archetype")
            or ""
        ).lower()
        if any(w in custom for w in ("chair", "sofa", "couch", "loveseat", "settee", "armrest")):
            return "armrest"
    return "raised edge"


def _build_sitting_crossed_module_node(state: dict) -> dict:
    return {
        "id": "sitting_crossed_module",
        "title": "Seated Crossed Legs — Pose Module",
        "prompt": "Choose the seated crossed-leg pose module (recline is chosen in the next step):",
        "options": [
            {
                "id": "__silent_default__",
                "label": "Unspecified / generic crossed legs (', with the legs crossed')",
                "updates": {
                    "sitting_crossed_module": "",
                    "sitting_crossed_under_thigh": False,
                    "sitting_crossed_recline_flow": False,
                    "sitting_recline_level": "",
                    "sitting_semi_reclined": False,
                },
            },
            {
                "id": "standard_cross",
                "label": "Standard cross ('Sitting … in a standard cross pose' — choose recline next)",
                "updates": {
                    "sitting_crossed_module": "standard cross",
                    "sitting_crossed_recline_flow": True,
                },
            },
            {
                "id": "low_sit_cross",
                "label": "Low-sit cross ('Sitting … in a low-sit cross pose' — shallow hip-to-foot drop / ultra-low seat cross; choose recline next)",
                "updates": {
                    "sitting_crossed_module": "low-sit cross",
                    "sitting_crossed_recline_flow": True,
                },
            },
            {
                "id": "tilted_hip_cross",
                "label": "Tilted hip cross ('Sitting … in a tilted hip cross pose' — choose recline next)",
                "updates": {
                    "sitting_crossed_module": "tilted hip cross",
                    "sitting_crossed_recline_flow": True,
                },
            },
            {
                "id": "edge_sit_cross",
                "label": "Edge sit cross ('Sitting … in an edge sit cross pose' — choose recline next)",
                "updates": {
                    "sitting_crossed_module": "edge sit cross",
                    "sitting_crossed_recline_flow": True,
                },
            },
            {
                "id": "leg_hook_cross",
                "label": "Leg-hook cross ('Sitting … in a leg-hook cross pose' — crossed leg hooked over armrest / edge; choose recline next)",
                "updates": {
                    "sitting_crossed_module": "leg-hook cross",
                    "sitting_crossed_recline_flow": True,
                },
            },
            {
                "id": "under_thigh_cross",
                "label": "Under-thigh cross ('Sitting … in an under-thigh cross pose' — underside of thigh exposed to camera; choose recline next)",
                "updates": {
                    "sitting_crossed_module": "under-thigh cross",
                    "sitting_crossed_under_thigh": False,
                    "sitting_crossed_recline_flow": True,
                },
            },
            # Legacy IDs preserved for saved workspaces
            {
                "id": "raised_thigh_cross",
                "label": "Under-thigh cross ('Sitting … in an under-thigh cross pose' — underside of thigh exposed to camera; choose recline next)",
                "legacy_sitting_crossed": True,
                "updates": {
                    "sitting_crossed_module": "under-thigh cross",
                    "sitting_crossed_under_thigh": False,
                    "sitting_crossed_recline_flow": True,
                },
            },
            {
                "id": "semi_reclined_low_sit_cross",
                "label": "Semi-reclined low-sit cross ('Sitting … in a semi-reclined low-sit cross pose')",
                "legacy_sitting_crossed": True,
                "updates": {
                    "sitting_crossed_module": "low-sit cross",
                    "sitting_crossed_recline_flow": False,
                    "sitting_recline_level": "semi-reclined",
                    "sitting_semi_reclined": True,
                },
            },
            {
                "id": "semi_reclined_leg_hook_cross",
                "label": "Semi-reclined leg-hook cross ('Sitting … in a semi-reclined leg-hook cross pose')",
                "legacy_sitting_crossed": True,
                "updates": {
                    "sitting_crossed_module": "leg-hook cross",
                    "sitting_crossed_recline_flow": False,
                    "sitting_recline_level": "semi-reclined",
                    "sitting_semi_reclined": True,
                },
            },
            {
                "id": "semi_reclined_raised_thigh_cross",
                "label": "Semi-reclined under-thigh cross ('Sitting … in a semi-reclined under-thigh cross pose')",
                "legacy_sitting_crossed": True,
                "updates": {
                    "sitting_crossed_module": "under-thigh cross",
                    "sitting_crossed_under_thigh": False,
                    "sitting_crossed_recline_flow": False,
                    "sitting_recline_level": "semi-reclined",
                    "sitting_semi_reclined": True,
                },
            },
        ],
    }


def _build_sitting_crossed_recline_node(state: dict) -> dict:
    return {
        "id": "sitting_crossed_recline",
        "title": "Seated Crossed Legs — Recline Variation",
        "prompt": "Is this pose reclined?",
        "options": [
            {
                "id": "__silent_default__",
                "label": "No — upright / non-reclined (keep base crossed-leg module)",
                "updates": {"sitting_recline_level": "", "sitting_semi_reclined": False},
            },
            {
                "id": "recline_yes",
                "label": "Semi-reclined ('Sitting … in a semi-reclined … pose')",
                "updates": {"sitting_recline_level": "semi-reclined", "sitting_semi_reclined": True},
            },
            {
                "id": "recline_full",
                "label": "Fully reclined ('Sitting … in a fully reclined … pose')",
                "updates": {"sitting_recline_level": "fully reclined", "sitting_semi_reclined": False},
            },
        ],
    }


def _build_sitting_crossed_knee_gap_node(state: dict) -> dict:
    return {
        "id": "sitting_crossed_knee_gap",
        "title": "Seated Crossed Legs — Cross Locus & Gap",
        "prompt": "Are the legs crossed at the knees or crossed at the thigh?",
        "options": [
            {
                "id": "__silent_default__",
                "label": "Crossed at the knees — knees stacked flush (default)",
                "updates": {"sitting_crossed_knee_gap": ""},
            },
            {
                "id": "high_thigh_cross",
                "label": "Crossed at the thigh — crossed flush over the thigh (no gap)",
                "updates": {"sitting_crossed_knee_gap": "high_thigh"},
            },
            {
                "id": "high_thigh_open_knee_gap",
                "label": "Crossed at the thigh + open knee gap",
                "updates": {"sitting_crossed_knee_gap": "high_thigh_gap"},
            },
            {
                "id": "open_knee_gap",
                "label": "Crossed at the knees + open knee gap — visible slot beneath the knee",
                "updates": {"sitting_crossed_knee_gap": "open_knee_gap"},
            },
            {
                "id": "upper_thigh_hovering",
                "label": "Upper thigh hovering — crossed thigh held above the lower leg",
                "updates": {"sitting_crossed_knee_gap": "hovering"},
            },
        ],
    }


def _build_sitting_crossed_thigh_pitch_node(state: dict) -> dict:
    return {
        "id": "sitting_crossed_thigh_pitch",
        "title": "Seated Crossed Legs — Crossed Thigh Pitch",
        "prompt": "Choose the crossed thigh angle (lower legs cropped):",
        "options": [
            {
                "id": "__silent_default__",
                "label": "Level — standard seated pitch (silent default)",
                "updates": {"sitting_crossed_thigh_pitch": ""},
            },
            {
                "id": "thigh_up_slight",
                "label": "Angled slightly upward",
                "updates": {"sitting_crossed_thigh_pitch": "slightly"},
            },
            {
                "id": "thigh_up_moderate",
                "label": "Angled moderately upward",
                "updates": {"sitting_crossed_thigh_pitch": "moderately"},
            },
            {
                "id": "thigh_up_sharp",
                "label": "Angled sharply upward",
                "updates": {"sitting_crossed_thigh_pitch": "sharply"},
            },
        ],
    }


def _build_sitting_crossed_under_leg_node(state: dict) -> dict:
    on_prop = state.get("sitting_surface_type", "floor") not in ("", "floor")
    surf_noun = _sitting_crossed_surface_noun(state)
    options = [
        {
            "id": "__silent_default__",
            "label": "🔇 Silent — planted flat or not visible (omit lower foot state)",
            "updates": {"sitting_crossed_under_state": "planted"},
        },
        {
            "id": "under_unseen",
            "label": "Lower shin & foot not visible / occluded (skip lower shin step)",
            "updates": {"sitting_crossed_under_state": "unseen", "sitting_crossed_under_shin": ""},
        },
        {
            "id": "under_planted",
            "label": "Planted flat (lower foot grounded)",
            "updates": {"sitting_crossed_under_state": "planted"},
        },
    ]
    if on_prop:
        options.append({
            "id": "under_resting_surface",
            "label": f"Resting on the {surf_noun} (caught on a shelf / face / surface of the {surf_noun})",
            "updates": {"sitting_crossed_under_state": "resting_surface"},
        })
    options.extend([
        {
            "id": "under_toes",
            "label": "Propped on the toes (lower heel raised)",
            "updates": {"sitting_crossed_under_state": "toes"},
        },
        {
            "id": "under_dangling",
            "label": "Dangling (lower foot off the ground)",
            "updates": {"sitting_crossed_under_state": "dangling"},
        },
    ])
    return {
        "id": "sitting_crossed_under_leg",
        "title": "Seated Crossed Legs — Lower Leg Grounding",
        "prompt": "Is the lower leg planted, resting on the prop, propped on the toes, dangling, or not visible?",
        "options": options,
    }


def _build_sitting_crossed_under_shin_node(state: dict) -> dict:
    return {
        "id": "sitting_crossed_under_shin",
        "title": "Seated Crossed Legs — Lower Shin Angle",
        "prompt": "Choose the lower shin angle (or omit if plumb / not visible):",
        "options": [
            {"id": "__silent_default__", "label": "🔇 Silent — lower shin not visible or unclear (omit shin angle)",
             "updates": {"sitting_crossed_under_shin": ""}},
            {"id": "under_vertical", "label": "Vertical (lower shin plumb — no angle added)",
             "updates": {"sitting_crossed_under_shin": "vertical"}},
            {"id": "under_horizontal_ground", "label": "Horizontal along the surface",
             "updates": {"sitting_crossed_under_shin": "horizontal_ground"}},
            {"id": "under_fwd_slight", "label": "Angled slightly forward",
             "updates": {"sitting_crossed_under_shin": "slightly_forward"}},
            {"id": "under_fwd_moderate", "label": "Angled moderately forward",
             "updates": {"sitting_crossed_under_shin": "moderately_forward"}},
            {"id": "under_fwd_sharp", "label": "Nearly horizontal, angled forward",
             "updates": {"sitting_crossed_under_shin": "sharply_forward"}},
            {"id": "under_fwd_side_slight", "label": "Angled slightly forward and to the side",
             "updates": {"sitting_crossed_under_shin": "slightly_forward_side"}},
            {"id": "under_fwd_side_moderate", "label": "Angled moderately forward and to the side",
             "updates": {"sitting_crossed_under_shin": "moderately_forward_side"}},
            {"id": "under_fwd_side_sharp", "label": "Nearly horizontal, angled forward and to the side",
             "updates": {"sitting_crossed_under_shin": "sharply_forward_side"}},
            {"id": "under_side_slight", "label": "Angled slightly to the side",
             "updates": {"sitting_crossed_under_shin": "slightly_side"}},
            {"id": "under_side_moderate", "label": "Angled moderately to the side",
             "updates": {"sitting_crossed_under_shin": "moderately_side"}},
            {"id": "under_side_sharp", "label": "Angled sharply to the side",
             "updates": {"sitting_crossed_under_shin": "sharply_side"}},
            {"id": "under_bwd_slight", "label": "Angled slightly backward (tucked)",
             "updates": {"sitting_crossed_under_shin": "slightly_backward"}},
            {"id": "under_bwd_moderate", "label": "Angled moderately backward (tucked)",
             "updates": {"sitting_crossed_under_shin": "moderately_backward"}},
            {"id": "under_bwd_sharp", "label": "Angled sharply backward (tucked under seat)",
             "updates": {"sitting_crossed_under_shin": "sharply_backward"}},
        ],
    }


def _build_sitting_crossed_over_shin_node(state: dict) -> dict:
    return {
        "id": "sitting_crossed_over_shin",
        "title": "Seated Crossed Legs — Upper Shin Attitude",
        "prompt": "Choose the upper shin angle or wrap (or omit if hanging naturally / not visible):",
        "options": [
            {"id": "__silent_default__", "label": "🔇 Silent — upper shin not visible or unclear (omit shin angle)",
             "updates": {"sitting_crossed_over_shin": ""}},
            {"id": "over_vertical", "label": "Vertical (upper shin hanging naturally — no angle added)",
             "updates": {"sitting_crossed_over_shin": "vertical"}},
            {"id": "hooked_ankle", "label": "Wrapped / hooked behind the lower ankle",
             "updates": {"sitting_crossed_over_shin": "hooked_ankle", "sitting_crossed_over_foot": ""}},
            {"id": "over_fwd_slight", "label": "Angled slightly forward",
             "updates": {"sitting_crossed_over_shin": "slightly_forward"}},
            {"id": "over_fwd_moderate", "label": "Angled moderately forward",
             "updates": {"sitting_crossed_over_shin": "moderately_forward"}},
            {"id": "over_fwd_sharp", "label": "Nearly horizontal, angled forward",
             "updates": {"sitting_crossed_over_shin": "sharply_forward"}},
            {"id": "over_bwd_slight", "label": "Angled slightly backward",
             "updates": {"sitting_crossed_over_shin": "slightly_backward"}},
            {"id": "over_bwd_moderate", "label": "Angled moderately backward",
             "updates": {"sitting_crossed_over_shin": "moderately_backward"}},
            {"id": "over_bwd_sharp", "label": "Angled sharply backward",
             "updates": {"sitting_crossed_over_shin": "sharply_backward"}},
        ],
    }


def _build_sitting_crossed_over_foot_node(state: dict) -> dict:
    on_prop = state.get("sitting_surface_type", "floor") not in ("", "floor")
    surf_noun = _sitting_crossed_surface_noun(state)
    options = [
        {"id": "__silent_default__", "label": "🔇 Silent — relaxed / natural or not visible (omit)",
         "updates": {"sitting_crossed_over_foot": ""}},
        {"id": "over_foot_pointed", "label": "Foot pointed",
         "updates": {"sitting_crossed_over_foot": "pointed"}},
    ]
    if on_prop:
        options.extend([
            {
                "id": "over_foot_resting_surface",
                "label": f"Foot resting on the {surf_noun}",
                "updates": {"sitting_crossed_over_foot": "resting_surface"},
            },
            {
                "id": "over_foot_resting_higher",
                "label": f"Foot resting higher up atop the {surf_noun}",
                "updates": {"sitting_crossed_over_foot": "resting_higher"},
            },
        ])
    return {
        "id": "sitting_crossed_over_foot",
        "title": "Seated Crossed Legs — Upper Foot",
        "prompt": "Choose the upper foot state:",
        "options": options,
    }


_SHIN_ANGLE_TEXT = {
    "horizontal_ground": "horizontal along the ground",
    "slightly_forward": "angled slightly forward",
    "moderately_forward": "angled moderately forward",
    "sharply_forward": "nearly horizontal, angled forward",
    "slightly_backward": "angled slightly backward",
    "moderately_backward": "angled moderately backward",
    "sharply_backward": "angled sharply backward",
    "slightly_side": "angled slightly to the side",
    "moderately_side": "angled moderately to the side",
    "sharply_side": "angled sharply to the side",
    "slightly_forward_side": "angled slightly forward and to the side",
    "moderately_forward_side": "angled moderately forward and to the side",
    "sharply_forward_side": "nearly horizontal, angled forward and to the side",
}


def _compile_sitting_crossed_legs(state: dict) -> str:
    vis = compute_visibility_flags(state)
    cropped = _sitting_crossed_lower_legs_cropped(state)
    over_leg, under_leg = _sitting_crossed_pair(state)
    knees_vis = vis["knees_visible"]
    feet_vis = vis["feet_visible"]
    cross_mod = state.get("sitting_crossed_module", "")
    base_mod, _ = _split_sitting_crossed_module(cross_mod)
    is_leg_hook = base_mod in ("leg-hook cross", "leg-hook under-thigh cross")
    gap = state.get("sitting_crossed_knee_gap", "")
    is_high_cross = gap in ("high_thigh", "high_thigh_gap")

    if not knees_vis:
        thigh_prep = "crossed high over" if is_high_cross else "crossed over"
        base_sentence = (
            f"One thigh is {thigh_prep} the other thigh"
            if over_leg == "unspecified"
            else f"The {over_leg} thigh is {thigh_prep} the {under_leg} thigh"
        )
    else:
        cross_locus = (
            " at the thigh"
            if is_high_cross
            else ("" if gap == "hovering" else " at the knees")
        )
        base_sentence = (
            f"One leg is crossed over the other leg{cross_locus}"
            if over_leg == "unspecified"
            else f"The {over_leg} leg is crossed over the {under_leg} leg{cross_locus}"
        )
        if is_leg_hook:
            base_sentence += f" and hooked over the {_sitting_crossed_hook_target(state)}"

    thigh_adj = "crossed" if over_leg == "unspecified" else over_leg

    deltas = []
    pitch = state.get("sitting_crossed_thigh_pitch", "") if cropped else ""

    if is_high_cross:
        if gap == "high_thigh_gap":
            deltas.append("an open knee gap")
        if pitch in ("slightly", "moderately", "sharply"):
            deltas.append(f"the {thigh_adj} thigh angled {pitch} upward")
    elif gap == "open_knee_gap":
        deltas.append("an open knee gap")
        if pitch in ("slightly", "moderately", "sharply"):
            deltas.append(f"the {thigh_adj} thigh angled {pitch} upward")
    elif gap == "hovering":
        if pitch in ("slightly", "moderately", "sharply"):
            deltas.append(f"the {thigh_adj} thigh hovering and angled {pitch} upward")
        else:
            deltas.append(f"the {thigh_adj} thigh hovering")
    elif pitch in ("slightly", "moderately", "sharply"):
        deltas.append(f"the {thigh_adj} thigh angled {pitch} upward")

    if not cropped:
        on_prop = state.get("sitting_surface_type", "floor") not in ("", "floor")
        surf_noun = _sitting_crossed_surface_noun(state)
        under_shin = state.get("sitting_crossed_under_shin", "vertical")
        under_angle = _SHIN_ANGLE_TEXT.get(under_shin, "")
        if is_leg_hook:
            deltas.append("the legs dangling")
            if under_angle:
                deltas.append(f"the lower shin {under_angle}")
        else:
            under_state = state.get("sitting_crossed_under_state", "planted") if feet_vis else "planted"
            if under_state == "dangling":
                deltas.append("the lower leg dangling")
                if under_angle:
                    deltas.append(f"the lower shin {under_angle}")
            elif under_state == "toes":
                if under_angle:
                    deltas.append(f"the lower shin {under_angle}")
                deltas.append("the lower foot propped on the toes")
            elif under_state == "resting_surface" and on_prop:
                if under_angle:
                    deltas.append(f"the lower shin {under_angle}")
                deltas.append(f"the lower foot resting on the {surf_noun}")
            elif under_angle:
                deltas.append(f"the lower shin {under_angle}")

        over_shin = state.get("sitting_crossed_over_shin", "vertical")
        over_foot = state.get("sitting_crossed_over_foot", "") if feet_vis else ""
        if over_shin == "hooked_ankle":
            hook_unit = "foot" if feet_vis else "shin"
            deltas.append(f"the upper {hook_unit} hooked behind the lower ankle")
        else:
            over_angle = _SHIN_ANGLE_TEXT.get(over_shin, "")
            over_foot_phrase = ""
            if over_foot == "pointed":
                over_foot_phrase = "pointed"
            elif over_foot == "resting_surface" and on_prop:
                over_foot_phrase = f"resting on the {surf_noun}"
            elif over_foot == "resting_higher" and on_prop:
                over_foot_phrase = f"resting higher up on the {surf_noun}"
            if over_angle:
                deltas.append(f"the upper shin {over_angle}")
            if over_foot_phrase:
                deltas.append(f"the upper foot {over_foot_phrase}")

    if not deltas:
        return f"{base_sentence}."
    if len(deltas) == 1:
        return f"{base_sentence}, with {deltas[0]}."
    if len(deltas) == 2:
        sep = ", and " if " and " in deltas[0] else " and "
        return f"{base_sentence}, with {deltas[0]}{sep}{deltas[1]}."
    return f"{base_sentence}, with " + ", ".join(deltas[:-1]) + f", and {deltas[-1]}."


_SITTING_NAMED_RECLINE_MODULES = {
    "sitting_thigh_lift": ("a", "thigh-lift"),
    "sitting_leg_lift": ("a", "shin-lift"),
    "sitting_spread": ("a", "spread"),
    "sitting_splay_sit": ("a", "splay-sit"),
    "sitting_m_spread": ("an", "M-spread"),
    "sitting_hip_sit": ("a", "hip-sit"),
    "sitting_l_tuck": ("an", "L-tuck"),
    "sitting_half_tuck": ("a", "half-tuck"),
    "sitting_butterfly": ("a", "butterfly"),
    "sitting_tilted_v": ("a", "tilted V"),
    "sitting_half_butterfly": ("a", "tilted V"),
    "sitting_straddle_sit": ("a", "straddle-sit"),
    "sitting_side_tuck": ("a", "side-tuck"),
}

_SITTING_STRUCTURED_LEG_RESET = {
    "sitting_lift_count": "both",
    "sitting_lift_side": "",
    "sitting_thigh_lift_choice": "",
    "sitting_thigh_lift_spacing": "together",
    "sitting_thigh_lift_cross_over": "none",
    "sitting_thigh_lift_cross_depth": "",
    "sitting_thigh_lift_angle": "moderate_up",
    "sitting_thigh_lift_direction": "neutral",
    "sitting_thigh_lift_bend": "sharply_bent",
    "sitting_thigh_lift_shin": "vertical",
    "sitting_thigh_lift_other_leg": "seated",
    "sitting_thigh_lift_other_shin_direction": "vertical",
    "sitting_thigh_lift_other_shin_degree": "",
    "sitting_thigh_lift_other_thigh": "level",
    "sitting_thigh_lift_other_thigh_direction": "neutral",
    "sitting_thigh_lift_other_thigh_degree": "",
    "sitting_leg_lift_choice": "",
    "sitting_leg_lift_shin_height": "",
    "sitting_leg_lift_thigh_cross_over": "none",
    "sitting_leg_lift_thigh_cross_depth": "",
    "sitting_half_tuck_thigh_angle": "moderately_folded",
    "sitting_half_tuck_thigh_relation": "uncrossed",
    "sitting_half_tuck_cross_depth": "moderately_crossed",
    "sitting_half_tuck_thigh_occlusion": "none",
    "sitting_half_tuck_knee_bend": "moderately_folded",
    "sitting_half_tuck_shin_angle": "level",
    "sitting_half_tuck_shin_degree": "moderately",
    "sitting_half_tuck_shin_visibility": "occluded",
    "sitting_knee_pop_side": "",
    "sitting_knee_pop_bend_tier": "moderate",
    "sitting_knee_pop_choice": "",
    "sitting_spread_choice": "",
    "sitting_spread_width": "fully_apart",
    "sitting_spread_thigh_pitch": "level",
    "sitting_spread_thigh_pitch_degree": "moderately",
    "sitting_spread_thigh_abduction": "sharply_outward",
    "sitting_spread_bend": "moderately_bent",
    "sitting_spread_shin": "vertical",
    "sitting_spread_shin_degree": "moderately",
    "sitting_m_spread_thigh_pitch": "upward",
    "sitting_m_spread_thigh_abduction": "outward",
    "sitting_m_spread_bend": "moderately_bent",
    "sitting_m_spread_shin": "vertical",
    "sitting_m_spread_shin_degree": "moderately",
    "sitting_splay_mode": "symmetrical",
    "sitting_splay_side": "",
    "sitting_splay_choice": "",
    "sitting_splay_thigh_attitude": "",
    "sitting_splay_thigh_spacing": "",
    "sitting_splay_thigh_angle": "",
    "sitting_splay_direction": "",
    "sitting_splay_pattern": "",
    "sitting_splay_degree": "",
    "sitting_splay_knee_rotation": "neutral",
    "sitting_m_spread_width": "wide",
    "sitting_m_spread_thigh_pitch": "upward",
    "sitting_m_spread_thigh_abduction": "outward",
    "sitting_m_spread_bend": "moderately_bent",
    "sitting_m_spread_shin": "vertical",
    "sitting_m_spread_shin_degree": "moderately",
    "sitting_m_spread_choice": "",
    "sitting_hip_sit_choice": "",
    "sitting_perch_sit_choice": "",
    "sitting_tilted_v_side": "",
    "sitting_tilted_v_width": "wide",
    "sitting_tilted_v_thigh_direction": "outward",
    "sitting_tilted_v_thigh_pitch": "upward",
    "sitting_tilted_v_shin_angle": "vertical",
    "sitting_tilted_v_lower_fold": "level",
    "sitting_tilted_v_lower_direction": "outward",
    "sitting_tilted_v_feet": "none",
    "sitting_stagger_tier": "",
    "sitting_stagger_side": "",
    "sitting_foot_stance": "none",
    "sitting_lower_cross_tier": "",
    "sitting_foot_side": "",
}


def _compile_sitting_pose_head_base(state: dict, heels_str: str) -> str:
    arch = state.get("pose_archetype", "sitting_standard")
    surf = state.get("sitting_surface_clause", "")
    cross_mod = state.get("sitting_crossed_module", "") if _is_sitting_crossed_active(state) else ""
    _, embedded_rec = _split_sitting_crossed_module(cross_mod)
    core_cross_mod = _compose_sitting_crossed_core(state) if _is_sitting_crossed_active(state) else ""
    if core_cross_mod in _SITTING_CROSSED_ALL_CORE_MODULES:
        rec_level = _sitting_recline_prefix(state) or embedded_rec
        full_mod = f"{rec_level} {core_cross_mod}" if rec_level in ("semi-reclined", "fully reclined") else core_cross_mod
        art = "an" if full_mod[:1].lower() in "aeiou" else "a"
        if arch == "sitting_rear_braced":
            if state.get("sitting_rear_braced_flow"):
                brace = state.get("sitting_rear_brace_clause", "")
                tail = (
                    f", leaning backward{brace}"
                    if brace.startswith(",")
                    else (f", leaning backward {brace}" if brace else ", leaning backward")
                )
                return f"Sitting{surf} in {art} {full_mod} pose{heels_str}{tail}"
            raw = state.get("sitting_base_text", "Sitting, leaning backward with the hands braced on the ground")
            head, sep, tail = raw.partition(",")
            return f"{head}{surf} in {art} {full_mod} pose{heels_str}{sep}{tail}"
        return f"Sitting{surf} in {art} {full_mod} pose{heels_str}"
    if arch == "sitting_ledge_sit":
        return f"Sitting{surf or ' on a raised surface'} in a ledge-sit pose{heels_str}"
    if arch == "sitting_perch_sit":
        return f"Sitting{surf} in a perch-sit pose{heels_str}"
    if arch == "sitting_glute_shelf":
        return f"Sitting{surf} in a glute-shelf pose"
    if arch == "sitting_rear_braced":
        if state.get("sitting_rear_braced_flow"):
            brace = state.get("sitting_rear_brace_clause", "")
            tail = (
                f", leaning backward{brace}"
                if brace.startswith(",")
                else (f", leaning backward {brace}" if brace else ", leaning backward")
            )
            if state.get("sitting_rear_braced_module") == "knee-pop":
                torso_pitch = state.get("torso_base_pitch", "")
                sharply_backward = bool(re.search(r"\bsharply\b.*\bbackward\b|\bbackward\b.*\bsharply\b", torso_pitch, re.I))
                sharp_backward_lean = (state.get("torso_lean_direction") == "backward"
                                       and state.get("torso_lean_degree") == "sharply")
                module = "semi-reclined knee-pop" if (
                    _sitting_recline_prefix(state) == "semi-reclined"
                    or sharply_backward or sharp_backward_lean
                ) else "knee-pop"
                return f"Sitting{surf} in a {module} pose{heels_str}{tail}"
            return f"Sitting{surf}{heels_str}{tail}"
        raw = state.get("sitting_base_text", "Sitting, leaning backward with the hands braced on the ground")
        if surf and raw.startswith("Sitting,"):
            raw = raw.replace("Sitting,", f"Sitting{surf},", 1)
        if heels_str:
            return raw.replace(",", f"{heels_str},", 1) if "," in raw else f"{raw}{heels_str}"
        return raw
    if arch in ("sitting_spread", "sitting_splay_sit", "sitting_m_spread", "sitting_hip_sit", "sitting_tilted_v", "sitting_half_butterfly") or (arch in _SITTING_NAMED_RECLINE_MODULES and state.get("sitting_recline_flow")):
        art, mod_name = _SITTING_NAMED_RECLINE_MODULES[arch]
        if arch == "sitting_hip_sit" and state.get("sitting_hip_sit_edge"):
            rec_level = _sitting_recline_prefix(state)
            rec = f"{rec_level} " if rec_level in ("semi-reclined", "fully reclined") else ""
            return f"Sitting on the edge of a raised seat in an edge-sit hip-sit pose, with the legs hanging off toward the ground{heels_str}"
        if arch == "sitting_splay_sit" and state.get("sitting_splay_mode") == "asymmetrical":
            art, mod_name = "an", "asymmetrical splay-sit"
        rec_level = _sitting_recline_prefix(state)
        if rec_level in ("semi-reclined", "fully reclined"):
            return f"Sitting{surf} in a {rec_level} {mod_name} pose{heels_str}"
        return f"Sitting{surf} in {art} {mod_name} pose{heels_str}"
    if arch in ("sitting_thigh_lift", "sitting_l_tuck", "sitting_half_tuck", "sitting_leg_lift", "sitting_high_cross"):
        raw = state.get("sitting_base_text", "Sitting in an L-tuck pose")
        if surf and "Sitting in " in raw:
            raw = raw.replace("Sitting in ", f"Sitting{surf} in ", 1)
        return f"{raw}{heels_str}"
    if arch in ("sitting_butterfly", "sitting_straddle_sit", "sitting_side_tuck"):
        raw = state.get("sitting_base_text", "Sitting")
        if surf and "Sitting in " in raw:
            raw = raw.replace("Sitting in ", f"Sitting{surf} in ", 1)
        return f"{raw}{heels_str}"
    return f"Sitting{surf}{heels_str}"


def _sitting_has_sharp_backward_pitch(state: dict) -> bool:
    torso_pitch = state.get("torso_base_pitch", "")
    return bool(
        re.search(r"\bsharply\b.*\bbackward\b|\bbackward\b.*\bsharply\b", torso_pitch, re.I)
        or (state.get("torso_lean_direction") == "backward"
            and state.get("torso_lean_degree") == "sharply")
    )


def _compile_sitting_pose_head(state: dict, heels_str: str) -> str:
    """Add the semi-reclined module universally for sharply backward torsos."""
    base = _compile_sitting_pose_head_base(state, heels_str)
    if not _sitting_has_sharp_backward_pitch(state):
        return base
    # When a named sitting module exists, qualify that module rather than
    # adding support wording to it. Already-qualified modules stay unchanged.
    module = re.search(r"\bin (?:a|an) (?:semi-reclined )?[^,]*?\bpose\b", base, re.I)
    if module:
        text = module.group(0)
        if "semi-reclined" in text.lower():
            return base
        return base[:module.start()] + re.sub(r"\bin (a|an) ", r"in a semi-reclined ", text, count=1, flags=re.I) + base[module.end():]
    # Ordinary sitting has no named module; supply a generic one before the
    # posture/support clause so the same rule applies to all seated poses.
    match = re.match(r"^(Sitting(?:\s+on\s+[^,]+)?)(?=,|$)", base, re.I)
    if match:
        return base[:match.end()] + " in a semi-reclined pose" + base[match.end():]
    return base


def _build_torso_recline_side_lean_node(state: dict) -> dict:
    options = [{
        "id": "__silent_default__",
        "label": "No additional torso orientation — omit the torso statement",
        "updates": {
            "torso_base_pitch": "",
            "torso_lean_direction": "side",
            "torso_lean_degree": "",
            "torso_lean_pending": False,
            "torso_lateral_mode": "none",
            "_silenced_torso_pitch": True,
        },
    }]
    for key, label in (("slightly", "Lean slightly to the side"),
                       ("moderately", "Lean moderately to the side"),
                       ("sharply", "Lean sharply to the side")):
        options.append({
            "id": f"reclined_side_lean_{key}",
            "label": label,
            "updates": {
                "torso_base_pitch": f"Leaning {key} to the side",
                "torso_lean_direction": "side",
                "torso_lean_degree": key,
                "torso_lean_pending": False,
                "torso_lateral_mode": "none",
                "_silenced_torso_pitch": False,
            },
        })
    return {
        "id": "torso_recline_side_lean",
        "title": "Torso — Optional Side Lean",
        "prompt": "Is the torso leaning to the side? If so, how much?",
        "options": options,
    }


def _build_sitting_recline_node(state: dict) -> dict:
    arch = state.get("pose_archetype", "")
    art, mod_name = _SITTING_NAMED_RECLINE_MODULES.get(arch, ("a", "seated"))
    if arch == "sitting_splay_sit" and state.get("sitting_splay_mode") == "asymmetrical":
        art, mod_name = "an", "asymmetrical splay-sit"
    return {
        "id": "sitting_recline",
        "title": "Sitting — Recline Variation",
        "prompt": "Is this pose reclined?",
        "options": [
            {
                "id": "__silent_default__",
                "label": f"No — upright / non-reclined ('Sitting … in {art} {mod_name} pose')",
                "updates": {"sitting_recline_level": "", "sitting_semi_reclined": False},
            },
            {
                "id": "recline_yes",
                "label": f"Semi-reclined ('Sitting … in a semi-reclined {mod_name} pose')",
                "updates": {"sitting_recline_level": "semi-reclined", "sitting_semi_reclined": True},
            },
            {
                "id": "recline_full",
                "label": f"Fully reclined ('Sitting … in a fully reclined {mod_name} pose')",
                "updates": {"sitting_recline_level": "fully reclined", "sitting_semi_reclined": False},
            },
        ],
    }


def _build_sitting_rear_brace_node(state: dict) -> dict:
    return {
        "id": "sitting_rear_brace",
        "title": "Rear-Braced Sitting — Hand / Arm / Elbow Support",
        "prompt": "Choose how the backward-leaning sit is braced:",
        "options": [
            {
                "id": "rear_hands_braced_ground",
                "label": "with the hands braced on the ground",
                "updates": {"sitting_rear_brace_clause": "with the hands braced on the ground"},
            },
            {
                "id": "rear_one_hand_braced_ground",
                "label": "with one hand braced on the ground",
                "updates": {"sitting_rear_brace_clause": "with one hand braced on the ground"},
            },
            {
                "id": "rear_arms_braced_behind_body",
                "label": "with the arms braced behind the body",
                "updates": {"sitting_rear_brace_clause": "with the arms braced behind the body"},
            },
            {
                "id": "rear_one_arm_braced_behind_body",
                "label": "with one arm braced behind the body",
                "updates": {"sitting_rear_brace_clause": "with one arm braced behind the body"},
            },
            {
                "id": "propped_rear_elbows",
                "label": ", propped up on the elbows",
                "updates": {"sitting_rear_brace_clause": ", propped up on the elbows"},
            },
            {
                "id": "propped_rear_one_elbow",
                "label": ", propped up on one elbow",
                "updates": {"sitting_rear_brace_clause": ", propped up on one elbow"},
            },
        ],
    }


def _build_sitting_rear_braced_module_node(state: dict) -> dict:
    return {
        "id": "sitting_rear_braced_module",
        "title": "Rear-Braced Sitting — Pose Module",
        "prompt": "Choose whether this rear-braced sit uses the knee-pop module or standard rear-braced sitting:",
        "options": [
            {
                "id": "__silent_default__",
                "label": "Standard rear-braced sit ('Sitting, leaning backward …')",
                "updates": {"sitting_rear_braced_module": ""},
            },
            {
                "id": "rear_braced_knee_pop",
                "label": "Knee-pop ('Sitting … in a knee-pop pose, leaning backward …' — one leg bent upward, other leg extended)",
                "updates": {"sitting_rear_braced_module": "knee-pop"},
            },
        ],
    }


def _build_sitting_lift_count_node(state: dict) -> dict:
    arch = state.get("pose_archetype", "sitting_thigh_lift")
    is_thigh = arch == "sitting_thigh_lift"
    noun_pl = "thighs" if is_thigh else "shins"
    noun_sg = "thigh" if is_thigh else "shin"
    options = [
        {
            "id": "__silent_default__",
            "label": f"Both {noun_pl} raised (bilateral {noun_sg}-lift)",
            "updates": {"sitting_lift_count": "both", "sitting_lift_side": "", "sitting_side_hip_stack": False,
                        "sitting_stagger_tier": "", "sitting_stagger_side": ""},
        },
        {
            "id": "lift_single",
            "label": f"One {noun_sg} raised — choose side next",
            "updates": {"sitting_lift_count": "single", "sitting_side_hip_stack": False,
                        "sitting_stagger_tier": "", "sitting_stagger_side": ""},
        },
    ]
    return {
        "id": "sitting_lift_count",
        "title": f"Seated {'Thigh-Lift' if is_thigh else 'Shin-Lift'} — Single or Double",
        "prompt": f"Are both {noun_pl} raised, or only one {noun_sg}?",
        "options": options,
    }


def _sitting_single_side_phrases(state: dict, key: str) -> tuple[str, str, str, str, str, str, str, str]:
    pair = get_leg_pair_labels(state)
    raw = state.get(key, "")
    if raw in pair:
        other = pair[1] if raw == pair[0] else pair[0]
        return (
            f"the {raw} leg",
            f"the {raw} thigh",
            f"the {raw} shin",
            f"the {other} leg",
            f"the {other} thigh",
            f"the {other} shin",
            f"the {raw} thigh",
            f"the {other} thigh",
        )
    return (
        "one leg",
        "its thigh",
        "its shin",
        "the other leg",
        "the other thigh",
        "the other shin",
        "one thigh",
        "the other thigh",
    )


def _build_sitting_lift_side_node(state: dict) -> dict:
    arch = state.get("pose_archetype", "sitting_thigh_lift")
    vis = compute_visibility_flags(state)
    unit = "thigh" if arch == "sitting_thigh_lift" else ("shin" if vis["knees_visible"] else "lower leg")
    action = "lifted" if arch == "sitting_thigh_lift" else "raised"
    leg1, leg2 = get_leg_pair_labels(state)
    return {
        "id": "sitting_lift_side",
        "title": ("Seated Thigh-Lift — Lifted Side" if arch == "sitting_thigh_lift"
                  else "Seated Shin-Lift — Raised Shin"),
        "prompt": f"Which {unit} is {action}?",
        "options": [
            {
                "id": "__silent_default__",
                "label": f"Unspecified — one {unit} {action}",
                "updates": {"sitting_lift_side": "unspecified"},
            },
            {
                "id": f"lift_side_{leg1}",
                "label": f"{leg1.capitalize()} {unit} {action}",
                "leg_side": LEG_SIDE_CLASSES[leg1],
                "updates": {"sitting_lift_side": leg1},
            },
            {
                "id": f"lift_side_{leg2}",
                "label": f"{leg2.capitalize()} {unit} {action}",
                "leg_side": LEG_SIDE_CLASSES[leg2],
                "updates": {"sitting_lift_side": leg2},
            },
        ],
    }


def _sitting_thigh_lift_templates(state: dict) -> list[tuple[str, str, str]]:
    vis = compute_visibility_flags(state)
    cnt = state.get("sitting_lift_count", "both")
    surf_noun = "ground" if state.get("sitting_surface_type", "floor") == "floor" else "raised surface"
    (
        lifted_leg,
        lifted_thigh,
        lifted_shin,
        other_leg,
        other_thigh,
        other_shin,
        crop_lifted_thigh,
        crop_other_thigh,
    ) = _sitting_single_side_phrases(state, "sitting_lift_side")
    if not vis["knees_visible"]:
        if cnt == "single":
            return [
                (
                    "thlift_crop_single_level",
                    f"{crop_lifted_thigh.capitalize()} angled upward, {crop_other_thigh} level (default)",
                    f"Asymmetrical; {crop_lifted_thigh} is angled upward, while {crop_other_thigh} is level.",
                ),
                (
                    "thlift_crop_single_outward",
                    f"{crop_lifted_thigh.capitalize()} angled upward, {crop_other_thigh} level and angled outward",
                    f"Asymmetrical; {crop_lifted_thigh} is angled upward, while {crop_other_thigh} is level and angled outward.",
                ),
                (
                    "thlift_crop_single_downward",
                    f"{crop_lifted_thigh.capitalize()} angled upward, {crop_other_thigh} angled downward",
                    f"Asymmetrical; {crop_lifted_thigh} is angled upward, while {crop_other_thigh} is angled downward.",
                ),
            ]
        return [
            (
                "thlift_crop_both_together",
                "Thighs held together and angled upward (default)",
                "The thighs are held together and angled upward.",
            ),
            (
                "thlift_crop_both_hip",
                "Thighs at hip width and angled upward",
                "The thighs are at hip width and angled upward.",
            ),
            (
                "thlift_crop_both_spread",
                "Thighs spread apart and angled upward",
                "The thighs are spread apart and angled upward.",
            ),
        ]
    if cnt == "single":
        return [
            (
                "thlift_single_bent_other_bent",
                f"{lifted_leg.capitalize()} sharply bent (thigh angled upward, shin vertical); {other_leg} seated standard (default)",
                f"Asymmetrical; {lifted_leg} is sharply bent with {lifted_thigh} angled upward and {lifted_shin} vertical, while {other_leg} is bent with {other_thigh} level and {other_shin} vertical__TOE_PROP__.",
            ),
            (
                "thlift_single_drawn_other_bent",
                f"{lifted_leg.capitalize()} drawn up toward torso; {other_leg} seated standard",
                f"Asymmetrical; {lifted_leg} is sharply bent with {lifted_thigh} drawn up towards the torso, while {other_leg} is bent with {other_thigh} level and {other_shin} vertical__TOE_PROP__.",
            ),
            (
                "thlift_single_fwd_other_bent",
                f"{lifted_leg.capitalize()} bent (thigh angled upward, shin angled forward); {other_leg} seated standard",
                f"Asymmetrical; {lifted_leg} is bent with {lifted_thigh} angled upward and {lifted_shin} angled forward, while {other_leg} is bent with {other_thigh} level and {other_shin} vertical__TOE_PROP__.",
            ),
            (
                "thlift_single_bent_other_ext",
                f"{lifted_leg.capitalize()} sharply bent (thigh angled upward, shin vertical); {other_leg} extended forward on the {surf_noun}",
                f"Asymmetrical; {lifted_leg} is sharply bent with {lifted_thigh} angled upward and {lifted_shin} vertical, while {other_leg} is extended forward on the {surf_noun}__TOE_PROP__.",
            ),
            (
                "thlift_single_drawn_other_ext",
                f"{lifted_leg.capitalize()} drawn up toward torso; {other_leg} extended forward on the {surf_noun}",
                f"Asymmetrical; {lifted_leg} is sharply bent with {lifted_thigh} drawn up towards the torso, while {other_leg} is extended forward on the {surf_noun}__TOE_PROP__.",
            ),
        ]
    return [
        (
            "thlift_both_together_vert",
            "Held together and sharply bent — thighs angled upward, shins vertical (default)",
            "The legs are held together and sharply bent, with the thighs angled upward and the shins vertical__TOE_PROP__.",
        ),
        (
            "thlift_both_together_drawn",
            "Held together and sharply bent — thighs drawn up toward torso, shins angled downward",
            "The legs are held together and sharply bent, with the thighs drawn up towards the torso and the shins angled downward__TOE_PROP__.",
        ),
        (
            "thlift_both_together_fwd",
            "Held together and bent — thighs angled upward, shins angled forward",
            "The legs are held together and bent, with the thighs angled upward and the shins angled forward__TOE_PROP__.",
        ),
        (
            "thlift_both_hip_vert",
            "At hip width and sharply bent — thighs angled upward, shins vertical",
            "The legs are at hip width and sharply bent, with the thighs angled upward and the shins vertical__TOE_PROP__.",
        ),
        (
            "thlift_both_hip_drawn",
            "At hip width and sharply bent — thighs drawn up toward torso, shins angled downward",
            "The legs are at hip width and sharply bent, with the thighs drawn up towards the torso and the shins angled downward__TOE_PROP__.",
        ),
        (
            "thlift_both_spread_vert",
            "Spread apart and bent — thighs angled upward and outward, shins vertical",
            "The legs are spread apart and bent, with the thighs angled upward and outward and the shins vertical__TOE_PROP__.",
        ),
        (
            "thlift_both_spread_drawn",
            "Spread apart and sharply bent — thighs drawn up and angled outward, shins angled downward",
            "The legs are spread apart and sharply bent, with the thighs drawn up and angled outward and the shins angled downward__TOE_PROP__.",
        ),
    ]


_THIGH_LIFT_DIMENSIONS = {
    "sitting_thigh_lift_spacing": ("sitting_thigh_lift_spacing", "How are the thighs spaced?", [
        ("together", "Held together"), ("hip_width", "At hip width"), ("spread", "Spread apart")]),
    "sitting_thigh_lift_angle": ("sitting_thigh_lift_angle", "What is the lifted-thigh angle?", [
        ("slight_up", "Slightly upward"), ("moderate_up", "Moderately upward"),
        ("steep_up", "Steeply upward"), ("drawn_toward_torso", "Drawn toward torso")]),
    "sitting_thigh_lift_direction": ("sitting_thigh_lift_direction", "Does the lifted thigh angle outward?", [
        ("neutral", "Not outward"), ("outward", "Angled outward")]),
    "sitting_thigh_lift_bend": ("sitting_thigh_lift_bend", "How bent are the knees?", [
        ("slightly_bent", "Slightly bent"), ("moderately_bent", "Moderately bent"), ("sharply_bent", "Sharply bent")]),
    "sitting_thigh_lift_shin": ("sitting_thigh_lift_shin", "Which way do the shins point?", [
        ("vertical", "Vertical"), ("forward", "Forward"), ("downward", "Downward")]),
    "sitting_thigh_lift_other_leg": ("sitting_thigh_lift_other_leg", "Is the other leg seated, or extended forward along the surface?", [
        ("seated", "Seated; choose thigh pitch separately"), ("extended", "Extended forward along the surface")]),
    "sitting_thigh_lift_other_shin_direction": ("sitting_thigh_lift_other_shin_direction", "Which way does the planted shin point?", [
        ("vertical", "Vertical"), ("forward", "Angled forward"), ("backward", "Angled backward")]),
    "sitting_thigh_lift_other_thigh": ("sitting_thigh_lift_other_thigh", "What is the other thigh's pitch?", [
        ("level", "Level"), ("downward", "Angled downward")]),
}

def _build_sitting_thigh_lift_cross_over_node(state: dict) -> dict:
    """Select which thigh crosses over which, independently of the lifted-thigh side."""
    options = [{"id": "no_cross", "label": "Thighs not crossed",
                "updates": {"sitting_thigh_lift_cross_over": "none"}}]
    for over_thigh, under_thigh in _crossed_leg_pairs(get_leg_pair_labels(state)):
        options.append({
            "id": f"cross_{over_thigh}_over_{under_thigh}",
            "label": f"{over_thigh.capitalize()} thigh crossed over {under_thigh} thigh",
            "updates": {"sitting_thigh_lift_cross_over": over_thigh},
        })
    return {"id": "sitting_thigh_lift_cross_over", "title": "Seated Thigh-Lift — Thigh Crossing",
            "prompt": "Are the thighs crossed?", "options": options}


def _build_sitting_thigh_lift_cross_depth_node(state: dict) -> dict:
    tiers = [("partial", "Partially crossed"), ("moderate", "Moderately crossed"),
             ("deep", "Deeply crossed"), ("unspecified", "Crossed; depth unclear")]
    return {"id": "sitting_thigh_lift_cross_depth", "title": "Seated Thigh-Lift — Crossing Depth",
            "prompt": "How deeply do the thighs cross?", "options": [
                {"id": f"cross_depth_{value}", "label": label,
                 "updates": {"sitting_thigh_lift_cross_depth": value}}
                for value, label in tiers]}


def _compile_sitting_thigh_lift_cross(state: dict) -> str:
    over = state.get("sitting_thigh_lift_cross_over", "none")
    if over in ("", "none"):
        return ""
    pair = get_leg_pair_labels(state)
    under = pair[1] if over == pair[0] else pair[0] if over == pair[1] else "other"
    depth = {"partial": "partially", "moderate": "moderately", "deep": "deeply"}.get(
        state.get("sitting_thigh_lift_cross_depth", ""))
    crossing = f"the {over} thigh crossed over the {under} thigh"
    if depth:
        return f", with the thighs {depth} crossed and {crossing}"
    return f", with {crossing}"


def _build_sitting_thigh_lift_other_thigh_direction_node(state: dict) -> dict:
    return {"id": "sitting_thigh_lift_other_thigh_direction",
            "title": "Seated Thigh-Lift — Other Thigh Direction",
            "prompt": "Is the other thigh angled outward?",
            "options": [
                {"id": "outward", "label": "Angled outward",
                 "updates": {"sitting_thigh_lift_other_thigh_direction": "outward"}},
            ]}

def _build_sitting_thigh_lift_other_thigh_degree_node(state: dict) -> dict:
    values = [("slightly_outward", "Slightly outward"),
              ("moderately_outward", "Moderately outward"),
              ("sharply_outward", "Sharply outward")]
    return {"id": "sitting_thigh_lift_other_thigh_degree",
            "title": "Seated Thigh-Lift — Other Thigh Outward Degree",
            "prompt": "How far outward is the other thigh angled?",
            "options": [{"id": value, "label": label,
                         "updates": {"sitting_thigh_lift_other_thigh_degree": value}}
                        for value, label in values]}


def _build_sitting_thigh_lift_dimension_node(node_id: str, state: dict) -> dict:
    key, prompt, values = _THIGH_LIFT_DIMENSIONS[node_id]
    cropped = not compute_visibility_flags(state)["knees_visible"]
    if cropped and node_id in ("sitting_thigh_lift_bend", "sitting_thigh_lift_shin"):
        values = []
    if node_id == "sitting_thigh_lift_bend":
        prompt = ("How bent is the raised leg's knee?" if state.get("sitting_lift_count") == "single"
                  else "How bent are both raised knees?")
    if state.get("sitting_lift_count", "both") == "single":
        if node_id == "sitting_thigh_lift_spacing":
            values = []
        if cropped and node_id == "sitting_thigh_lift_other_shin_direction":
            values = []
        if node_id in ("sitting_thigh_lift_other_leg", "sitting_thigh_lift_bend", "sitting_thigh_lift_shin") and cropped:
            values = []
        if node_id == "sitting_thigh_lift_other_thigh" and cropped:
            values = _THIGH_LIFT_DIMENSIONS[node_id][2]
    return {
        "id": node_id,
        "title": "Seated Thigh-Lift — Independent Leg Detail",
        "prompt": prompt,
        "options": [{"id": value, "label": label, "updates": {key: value}}
                    for value, label in values],
    }


def _build_sitting_thigh_lift_other_shin_degree_node(state: dict) -> dict:
    direction = state.get("sitting_thigh_lift_other_shin_direction", "vertical")
    if direction == "forward":
        values = [("slightly_forward", "Slightly forward"),
                  ("moderately_forward", "Moderately forward"),
                  ("sharply_forward", "Sharply forward")]
        prompt = "How strongly is the planted shin angled forward?"
    elif direction == "backward":
        values = [("slightly_backward", "Slightly backward"),
                  ("moderately_backward", "Moderately backward"),
                  ("sharply_folded_backward", "Sharply folded backward")]
        prompt = "How strongly is the planted shin angled backward?"
    else:
        values = []
        prompt = "The planted shin is vertical; no angle tier is needed."
    return {
        "id": "sitting_thigh_lift_other_shin_degree",
        "title": "Seated Thigh-Lift — Planted Shin Angle",
        "prompt": prompt,
        "options": [{"id": value, "label": label,
                     "updates": {"sitting_thigh_lift_other_shin_degree": value}}
                    for value, label in values],
    }


def _compile_sitting_thigh_lift_dimensions(state: dict, toe_str: str = "") -> str:
    cnt = state.get("sitting_lift_count", "both")
    surf = "ground" if state.get("sitting_surface_type", "floor") == "floor" else "raised surface"
    side = state.get("sitting_lift_side", "")
    pair = get_leg_pair_labels(state)
    lifted = f"the {side} thigh" if side in pair else "one thigh"
    lifted_leg = f"the {side} leg" if side in pair else "one leg"
    knees_visible = compute_visibility_flags(state)["knees_visible"]
    angle = {"slight_up": "slightly upward", "moderate_up": "moderately upward",
             "steep_up": "steeply upward", "drawn_toward_torso": "drawn towards the torso"}.get(
                 state.get("sitting_thigh_lift_angle", "moderate_up"), "moderately upward")
    bend = {"slightly_bent": "slightly bent", "moderately_bent": "moderately bent", "sharply_bent": "sharply bent"}.get(
        state.get("sitting_thigh_lift_bend", "sharply_bent"), "sharply bent")
    shin = {"vertical": "vertical", "forward": "angled forward", "downward": "angled downward"}.get(
        state.get("sitting_thigh_lift_shin", "vertical"), "vertical")
    if cnt == "single":
        other = pair[1] if side == pair[0] else pair[0] if side == pair[1] else "other"
        angle_phrase = "drawn up towards the torso" if angle == "drawn towards the torso" else f"angled {angle}"
        direction = " and angled outward" if state.get("sitting_thigh_lift_direction") == "outward" else ""
        if knees_visible:
            phrase = f"Asymmetrical; {lifted_leg} is {bend}, with {lifted} {angle_phrase}{direction} and its shin {shin}"
        else:
            phrase = f"Asymmetrical; {lifted} is {angle_phrase}{direction}"
        other_mode = state.get("sitting_thigh_lift_other_leg", "seated")
        if other_mode == "extended":
            phrase += f", while the {other} leg is extended forward along the {surf}"
        else:
            other_angle = state.get("sitting_thigh_lift_other_thigh", "level")
            legacy_outward = other_angle == "outward" and "sitting_thigh_lift_other_thigh_direction" not in state
            other_desc = {"level": "level", "outward": "level", "downward": "angled downward"}.get(other_angle, "level")
            other_direction = state.get("sitting_thigh_lift_other_thigh_direction", "outward" if legacy_outward else "neutral")
            outward_tier = {"slightly_outward": "slightly", "moderately_outward": "moderately",
                            "sharply_outward": "sharply"}.get(state.get("sitting_thigh_lift_other_thigh_degree", ""), "")
            outward_desc = ""
            if other_direction == "outward":
                outward_desc = (f"angled {outward_tier} outward" if outward_tier and other_desc == "level"
                                else f"{outward_tier} outward" if outward_tier
                                else "angled outward")
            if outward_desc:
                other_desc += f" and {outward_desc}"
            if not knees_visible:
                phrase += f", while the {other} thigh is {other_desc}"
            else:
                shin_direction = state.get("sitting_thigh_lift_other_shin_direction", "vertical")
                shin_degree = state.get("sitting_thigh_lift_other_shin_degree", "")
                if shin_direction == "vertical":
                    shin_phrase = "vertical"
                elif shin_direction == "forward":
                    tier = {"slightly_forward": "slightly", "moderately_forward": "moderately", "sharply_forward": "sharply"}.get(shin_degree, "moderately")
                    shin_phrase = f"angled {tier} forward"
                else:
                    tier = {"slightly_backward": "slightly", "moderately_backward": "moderately", "sharply_folded_backward": "sharply folded"}.get(shin_degree, "moderately")
                    shin_phrase = f"{tier} backward" if tier == "sharply folded" else f"angled {tier} backward"
                phrase += f", while the {other} thigh is {other_desc} and the {other} shin is {shin_phrase}"
        return phrase + toe_str + "."
    spacing = {"together": "held together", "hip_width": "at hip width", "spread": "spread apart"}.get(
        state.get("sitting_thigh_lift_spacing", "together"), "held together")
    thigh_phrase = (
        "the thighs drawn up towards the torso"
        if angle == "drawn towards the torso" else f"the thighs angled {angle}"
    )
    if state.get("sitting_thigh_lift_direction") == "outward":
        thigh_phrase += " and outward"
    if knees_visible:
        return f"The legs are {spacing} and {bend}, with {thigh_phrase} and the shins {shin}{toe_str}."
    direction = " and angled outward" if state.get("sitting_thigh_lift_direction") == "outward" else ""
    return f"The thighs are {spacing}, angled {angle}{direction}{toe_str}."


def _build_sitting_thigh_lift_detail_node(state: dict) -> dict:
    templates = _sitting_thigh_lift_templates(state)
    options = []
    for idx, (cid, label, _) in enumerate(templates):
        options.append({
            "id": "__silent_default__" if idx == 0 else cid,
            "label": label,
            "updates": {"sitting_thigh_lift_choice": cid},
        })
    return {
        "id": "sitting_thigh_lift_detail",
        "title": "Seated Thigh-Lift — Leg Configuration",
        "prompt": "Select the thigh-lift leg geometry:",
        "options": options,
    }


def _build_sitting_leg_lift_detail_node(state: dict) -> dict:
    """Choose only the magnitude of lower-leg (shin) elevation from a seated thigh."""
    tiers = [("slightly_raised", "Slightly raised"),
             ("moderately_raised", "Moderately raised"),
             ("near_horizontal", "Raised to approximately horizontal (parallel to the ground; maximum)"),
             ("unspecified", "Shin raised — no height tier")]
    return {"id": "sitting_leg_lift_detail", "title": "Seated Shin-Lift — Shin Height",
            "prompt": "How high is the shin raised from its lowered position?",
            "options": [{"id": "__silent_default__" if value == "unspecified" else f"shin_height_{value}", "label": label,
                         "updates": {"sitting_leg_lift_shin_height": value}}
                        for value, label in tiers]}


def _build_sitting_leg_lift_thigh_cross_node(state: dict) -> dict:
    options = [{"id": "no_thigh_cross", "label": "Thighs not crossed",
                "updates": {"sitting_leg_lift_thigh_cross_over": "none",
                            "sitting_leg_lift_thigh_cross_depth": ""}}]
    for over, under in _crossed_leg_pairs(get_leg_pair_labels(state)):
        options.append({"id": f"{over}_thigh_over_{under}",
                        "label": f"{over.capitalize()} thigh crossed over {under} thigh",
                        "updates": {"sitting_leg_lift_thigh_cross_over": over}})
    return {"id": "sitting_leg_lift_thigh_cross", "title": "Shin-Lift — Thigh Crossing",
            "prompt": "Are the thighs crossed? If so, which thigh crosses over which?",
            "options": options}


def _build_sitting_leg_lift_thigh_cross_depth_node(state: dict) -> dict:
    tiers = [("partial", "Partially crossed"), ("moderate", "Moderately crossed"),
             ("deep", "Deeply crossed"), ("unspecified", "Crossed; depth unclear")]
    return {"id": "sitting_leg_lift_thigh_cross_depth", "title": "Shin-Lift — Thigh Cross Depth",
            "prompt": "How deeply do the thighs cross?", "options": [
                {"id": f"shinlift_cross_depth_{value}", "label": label,
                 "updates": {"sitting_leg_lift_thigh_cross_depth": value}}
                for value, label in tiers]}


def _compile_sitting_leg_lift_thigh_cross(state: dict) -> str:
    over = state.get("sitting_leg_lift_thigh_cross_over", "none")
    if over in (None, "", "none"):
        return ""
    pair = get_leg_pair_labels(state)
    under = pair[1] if over == pair[0] else pair[0] if over == pair[1] else "other"
    depth = {"partial": "partially", "moderate": "moderately", "deep": "deeply"}.get(
        state.get("sitting_leg_lift_thigh_cross_depth", ""))
    over_clause = f"the {over} thigh crossed over the {under} thigh" if under != "other" else "one thigh crossed over the other"
    return f", with the thighs {depth + ' ' if depth else ''}crossed and {over_clause}"


def _legacy_sitting_leg_lift_shin_height(state: dict) -> str:
    """Approximate old bundled choices without retaining their whole-leg caption generator."""
    choice = state.get("sitting_leg_lift_choice", "")
    if not choice:
        return ""
    if "level" in choice or "horizontal" in choice or "high" in choice or "ext_up" in choice:
        return "near_horizontal"
    return "moderately_raised"


def _compile_sitting_leg_lift_dimensions(state: dict) -> str:
    height = state.get("sitting_leg_lift_shin_height", "")
    if height in (None, ""):
        height = _legacy_sitting_leg_lift_shin_height(state)
    phrase = {"slightly_raised": "slightly raised from vertical", "moderately_raised": "moderately raised from vertical",
              "near_horizontal": "raised to approximately horizontal (parallel to the ground)"}.get(height, "")
    count = state.get("sitting_lift_count", "both")
    pair = get_leg_pair_labels(state)
    side = state.get("sitting_lift_side", "")
    if count == "single":
        lifted = f"the {side} shin" if side in pair else "one shin"
        other = pair[1] if side == pair[0] else pair[0] if side == pair[1] else "other"
        if height == "unspecified":
            elevation = f"{lifted} raised"
        elif phrase:
            elevation = f"{lifted} {phrase}"
        else:
            return "The thighs are level."
        cross = _compile_sitting_leg_lift_thigh_cross(state)
        return f"A single-leg shin lift; the thighs are level, with {elevation}, while the {other} shin remains vertical{cross}."

    tier = state.get("sitting_stagger_tier", "")
    stagger_words = {"slight": "slight", "moderate": "moderate", "long": "long", "very_long": "very long"}
    if tier in stagger_words:
        forward_side = state.get("sitting_stagger_side", "")
        forward = f"the {forward_side} shin" if forward_side in pair else "one shin"
        pose = f"A staggered shin lift, with a {stagger_words[tier]} front-to-back stagger and {forward} forward"
    else:
        pose = "A double shin lift"
    if height == "unspecified":
        elevation = "both shins raised"
    elif phrase:
        elevation = f"both shins {phrase}"
    else:
        return "The thighs are level."
    cross = _compile_sitting_leg_lift_thigh_cross(state)
    return f"{pose}; the thighs are level, with {elevation}{cross}."


def _build_sitting_knee_pop_side_node(state: dict) -> dict:
    vis = compute_visibility_flags(state)
    unit = "leg" if vis["knees_visible"] else "thigh"
    leg1, leg2 = get_leg_pair_labels(state)
    return {
        "id": "sitting_knee_pop_side",
        "title": "Seated Knee-Pop — Bent-Upward Leg",
        "prompt": f"Which {unit} is bent upward in the knee-pop?",
        "options": [
            {
                "id": "__silent_default__",
                "label": f"Unspecified — one {unit} bent upward, other {unit} extended",
                "updates": {"sitting_knee_pop_side": "unspecified", "sitting_knee_pop_bend_tier": "moderate", "sitting_knee_pop_choice": ""},
            },
            {
                "id": f"knee_pop_side_{leg1}",
                "label": f"{leg1.capitalize()} {unit} bent upward ({leg2} {unit} extended)",
                "leg_side": LEG_SIDE_CLASSES[leg1],
                "updates": {"sitting_knee_pop_side": leg1, "sitting_knee_pop_bend_tier": "moderate", "sitting_knee_pop_choice": ""},
            },
            {
                "id": f"knee_pop_side_{leg2}",
                "label": f"{leg2.capitalize()} {unit} bent upward ({leg1} {unit} extended)",
                "leg_side": LEG_SIDE_CLASSES[leg2],
                "updates": {"sitting_knee_pop_side": leg2, "sitting_knee_pop_bend_tier": "moderate", "sitting_knee_pop_choice": ""},
            },
        ],
    }



def _build_sitting_knee_pop_bend_node(state: dict) -> dict:
    return {
        "id": "sitting_knee_pop_bend",
        "title": "Seated Knee-Pop — Raised Knee Bend",
        "prompt": "How sharply is the raised knee bent?",
        "options": [
            {"id": "kneepop_bend_slight", "label": "Slightly bent", "updates": {"sitting_knee_pop_bend_tier": "slight", "sitting_knee_pop_choice": ""}},
            {"id": "kneepop_bend_moderate", "label": "Moderately bent", "updates": {"sitting_knee_pop_bend_tier": "moderate", "sitting_knee_pop_choice": ""}},
            {"id": "kneepop_bend_sharp", "label": "Sharply bent", "updates": {"sitting_knee_pop_bend_tier": "sharp", "sitting_knee_pop_choice": ""}},
        ],
    }

def _sitting_knee_pop_templates(state: dict) -> list[tuple[str, str, str]]:
    vis = compute_visibility_flags(state)
    surf_type = state.get("sitting_surface_type", "floor")
    surf_noun = "ground" if surf_type == "floor" else "raised surface"
    (
        popped_leg,
        popped_thigh,
        popped_shin,
        ext_leg,
        ext_thigh,
        ext_shin,
        crop_popped_thigh,
        crop_ext_thigh,
    ) = _sitting_single_side_phrases(state, "sitting_knee_pop_side")
    if not vis["knees_visible"]:
        return [
            (
                "kneepop_crop_level",
                f"{crop_popped_thigh.capitalize()} angled upward, {crop_ext_thigh} level (default)",
                f"Asymmetrical; {crop_popped_thigh} is angled upward, while {crop_ext_thigh} is level.",
            ),
            (
                "kneepop_crop_outward",
                f"{crop_popped_thigh.capitalize()} angled upward, {crop_ext_thigh} level and angled outward",
                f"Asymmetrical; {crop_popped_thigh} is angled upward, while {crop_ext_thigh} is level and angled outward.",
            ),
            (
                "kneepop_crop_downward",
                f"{crop_popped_thigh.capitalize()} angled upward, {crop_ext_thigh} angled downward",
                f"Asymmetrical; {crop_popped_thigh} is angled upward, while {crop_ext_thigh} is angled downward.",
            ),
        ]
    bend = state.get("sitting_knee_pop_bend_tier", "moderate")
    bend_word = {"slight": "slightly bent", "moderate": "moderately bent", "sharp": "sharply bent"}.get(bend, "moderately bent")
    templates = [
        (
            "kneepop_planted_ext_straight",
            f"{popped_leg.capitalize()} {bend_word} (thigh angled upward, shin vertical); {ext_leg} extended straight along the {surf_noun} (default)",
            f"Asymmetrical; {popped_leg} is {bend_word} with {popped_thigh} angled upward and {popped_shin} vertical, while {ext_leg} is extended straight along the {surf_noun}__TOE_PROP__.",
        ),
        (
            "kneepop_planted_ext_soft",
            f"{popped_leg.capitalize()} {bend_word} (thigh angled upward, shin vertical); {ext_leg} loosely extended",
            f"Asymmetrical; {popped_leg} is {bend_word} with {popped_thigh} angled upward and {popped_shin} vertical, while {ext_leg} is loosely extended__TOE_PROP__.",
        ),
    ]
    if surf_type != "floor":
        templates.append((
            "kneepop_planted_ext_dangling",
            f"{popped_leg.capitalize()} {bend_word} (thigh angled upward, shin vertical); {ext_leg} extended downward off the edge",
            f"Asymmetrical; {popped_leg} is {bend_word} with {popped_thigh} angled upward and {popped_shin} vertical, while {ext_leg} is extended downward off the edge__TOE_PROP__.",
        ))
    return templates


def _build_sitting_knee_pop_detail_node(state: dict) -> dict:
    templates = _sitting_knee_pop_templates(state)
    options = []
    for idx, (cid, label, _) in enumerate(templates):
        options.append({
            "id": "__silent_default__" if idx == 0 else cid,
            "label": label,
            "updates": {"sitting_knee_pop_choice": cid},
        })
    return {
        "id": "sitting_knee_pop_detail",
        "title": "Seated Knee-Pop — Leg Configuration",
        "prompt": "Select the knee-pop leg geometry:",
        "options": options,
    }


def _sitting_spread_templates(state: dict) -> list[tuple[str, str, str]]:
    vis = compute_visibility_flags(state)
    if not vis["knees_visible"]:
        return [
            (
                "spread_crop_full_level",
                "Spread fully apart (~180° to pelvis) — thighs level and angled sharply outward (default)",
                "The legs are spread fully apart, with the thighs level and angled sharply outward.",
            ),
            (
                "spread_crop_wide_level",
                "Spread wide apart — thighs level and angled outward",
                "The legs are spread wide apart, with the thighs level and angled outward.",
            ),
            (
                "spread_crop_full_up",
                "Spread fully apart (~180° to pelvis) — thighs angled upward and sharply outward",
                "The legs are spread fully apart, with the thighs angled upward and sharply outward.",
            ),
            (
                "spread_crop_wide_up",
                "Spread wide apart — thighs angled upward and outward",
                "The legs are spread wide apart, with the thighs angled upward and outward.",
            ),
        ]
    return [
        (
            "spread_full_bent_vert",
            "Spread fully apart (~180° to pelvis), bent — thighs level and angled sharply outward, shins vertical (default)",
            "The legs are spread fully apart and bent, with the thighs level and angled sharply outward and the shins vertical__TOE_PROP__.",
        ),
        (
            "spread_wide_bent_vert",
            "Spread wide apart, bent — thighs level and angled outward, shins vertical",
            "The legs are spread wide apart and bent, with the thighs level and angled outward and the shins vertical__TOE_PROP__.",
        ),
        (
            "spread_full_bent_fwd",
            "Spread fully apart (~180° to pelvis), bent — thighs level and angled sharply outward, shins angled forward",
            "The legs are spread fully apart and bent, with the thighs level and angled sharply outward and the shins angled forward__TOE_PROP__.",
        ),
        (
            "spread_wide_bent_fwd",
            "Spread wide apart, bent — thighs level and angled outward, shins angled forward",
            "The legs are spread wide apart and bent, with the thighs level and angled outward and the shins angled forward__TOE_PROP__.",
        ),
        (
            "spread_full_bent_out",
            "Spread fully apart (~180° to pelvis), bent — thighs level and angled sharply outward, shins angled outward",
            "The legs are spread fully apart and bent, with the thighs level and angled sharply outward and the shins angled outward__TOE_PROP__.",
        ),
        (
            "spread_wide_bent_out",
            "Spread wide apart, bent — thighs level and angled outward, shins angled outward",
            "The legs are spread wide apart and bent, with the thighs level and angled outward and the shins angled outward__TOE_PROP__.",
        ),
        (
            "spread_full_straight",
            "Spread fully apart (~180° to pelvis), straight — thighs level and angled sharply outward, shins extended outward",
            "The legs are spread fully apart, with the thighs level and angled sharply outward and the shins extended outward.",
        ),
        (
            "spread_wide_straight",
            "Spread wide apart, straight — thighs level and angled outward, shins extended outward",
            "The legs are spread wide apart, with the thighs level and angled outward and the shins extended outward.",
        ),
    ]


_SITTING_SPREAD_DIMENSIONS = {
    "sitting_spread_width": ("sitting_spread_width", "How far apart are the legs?", [
        ("moderately_apart", "Moderately apart"), ("wide_apart", "Wide apart"),
        ("fully_apart", "Fully apart")]),
    "sitting_spread_thigh_pitch": ("sitting_spread_thigh_pitch", "Choose thigh-pitch direction:", [
        ("level", "Level"), ("upward", "Upward")]),
    "sitting_spread_thigh_pitch_degree": ("sitting_spread_thigh_pitch_degree", "Choose upward thigh-pitch degree:", [
        ("slightly", "Slightly upward pitch"), ("moderately", "Moderately upward pitch"),
        ("steeply", "Steeply upward pitch")]),
    "sitting_spread_thigh_abduction": ("sitting_spread_thigh_abduction", "How far outward are the thighs angled?", [
        ("slightly_outward", "Slightly outward"), ("moderately_outward", "Moderately outward"),
        ("wide_outward", "Wide outward"), ("sharply_outward", "Sharply outward")]),
    "sitting_spread_bend": ("sitting_spread_bend", "How bent are the knees?", [
        ("straight", "Straight"), ("slightly_bent", "Slightly bent"),
        ("moderately_bent", "Moderately bent"), ("sharply_bent", "Sharply bent")]),
    "sitting_spread_shin": ("sitting_spread_shin", "Choose shin direction:", [
        ("vertical", "Vertical"), ("forward", "Forward"),
        ("outward", "Outward")]),
    "sitting_spread_shin_degree": ("sitting_spread_shin_degree", "Choose shin-angle degree:", [
        ("slightly", "Slightly angled"), ("moderately", "Moderately angled"),
        ("sharply", "Sharply angled")]),
}


def _build_sitting_spread_dimension_node(node_id: str, state: dict) -> dict:
    key, prompt, values = _SITTING_SPREAD_DIMENSIONS[node_id]
    if node_id == "sitting_spread_shin_degree":
        direction = state.get("sitting_spread_shin", "vertical")
        prompt = f"Choose the degree of the {direction} shin angle:"
    vis = compute_visibility_flags(state)
    if node_id == "sitting_spread_bend" and not vis["knees_visible"]:
        values = []
    if node_id == "sitting_spread_thigh_pitch_degree" and state.get("sitting_spread_thigh_pitch", "level") != "upward":
        values = []
    if node_id == "sitting_spread_shin" and (
        not vis["shins_visible"]
        or state.get("sitting_spread_bend", "moderately_bent") == "straight"
    ):
        values = []
    if node_id == "sitting_spread_shin_degree" and (
        not vis["shins_visible"] or state.get("sitting_spread_bend", "moderately_bent") == "straight"
        or state.get("sitting_spread_shin", "vertical") == "vertical"
    ):
        values = []
    return {
        "id": node_id,
        "title": "Seated Spread — Independent Leg Detail",
        "prompt": prompt,
        "options": [{"id": value, "label": label, "updates": {key: value}}
                    for value, label in values],
    }


def _compile_sitting_spread_dimensions(state: dict, toe_str: str = "") -> str:
    width = {"moderately_apart": "spread moderately apart", "wide_apart": "spread wide apart",
             "fully_apart": "spread fully apart"}.get(state.get("sitting_spread_width", "fully_apart"), "spread fully apart")
    pitch_direction = state.get("sitting_spread_thigh_pitch", "level")
    pitch = ("level" if pitch_direction == "level" else {
        "slightly": "slightly angled upward", "moderately": "moderately angled upward",
        "steeply": "steeply angled upward",
    }.get(state.get("sitting_spread_thigh_pitch_degree", "moderately"), "moderately angled upward"))
    abduct = {"slightly_outward": "slightly outward", "moderately_outward": "moderately outward",
              "wide_outward": "wide outward", "sharply_outward": "sharply outward"}.get(
                  state.get("sitting_spread_thigh_abduction", "sharply_outward"), "sharply outward")
    knees_visible = compute_visibility_flags(state)["knees_visible"]
    shins_visible = compute_visibility_flags(state)["shins_visible"]
    thigh_clause = (f"the thighs level and angled {abduct}" if pitch == "level"
                    else f"the thighs {pitch} and {abduct}")
    def shin_description():
        direction = state.get("sitting_spread_shin", "vertical")
        if direction == "vertical":
            return "vertical"
        degree = state.get("sitting_spread_shin_degree", "moderately")
        phrase = {"forward": "forward", "outward": "outward"}.get(direction, "forward")
        return f"angled {degree} {phrase}"
    if not knees_visible:
        shin_clause = ""
        if shins_visible:
            shin_clause = f", and the shins {shin_description()}"
        return f"The legs are {width}, with {thigh_clause}{shin_clause}{toe_str}."
    bend_value = state.get("sitting_spread_bend", "moderately_bent")
    bend = {"straight": "straight", "slightly_bent": "slightly bent",
            "moderately_bent": "moderately bent", "sharply_bent": "sharply bent"}.get(bend_value, "moderately bent")
    if bend_value == "straight":
        knee_clause = "the legs straight"
        shin_clause = " and the shins extended outward" if shins_visible else ""
    else:
        knee_clause = f"the knees {bend}"
        shin_clause = ""
        if shins_visible:
            shin_clause = f" and the shins {shin_description()}"
    return f"The legs are {width}, with {thigh_clause} and {knee_clause}{shin_clause}{toe_str}."


def _build_sitting_spread_detail_node(state: dict) -> dict:
    templates = _sitting_spread_templates(state)
    options = []
    for idx, (cid, label, _) in enumerate(templates):
        options.append({
            "id": "__silent_default__" if idx == 0 else cid,
            "label": label,
            "updates": {"sitting_spread_choice": cid},
        })
    return {
        "id": "sitting_spread_detail",
        "title": "Seated Spread — Leg Configuration",
        "prompt": "Select the seated spread leg geometry (spread wide apart or spread fully apart):",
        "options": options,
    }


def _build_sitting_splay_mode_node(state: dict) -> dict:
    return {
        "id": "sitting_splay_mode",
        "title": "Seated Splay-Sit — Symmetrical vs. Asymmetrical",
        "prompt": "Is this a symmetrical splay-sit or an asymmetrical splay-sit (one leg turned inward lower with its knee positioned just below the other knee)?",
        "options": [
            {
                "id": "__silent_default__",
                "label": "Symmetrical splay-sit ('Sitting … in a splay-sit pose' — sitting normally with lower legs diverging)",
                "updates": {
                    "sitting_splay_mode": "symmetrical",
                    "sitting_splay_side": "",
                    "sitting_splay_choice": "",
                    "sitting_splay_thigh_attitude": "",
                    "sitting_splay_thigh_spacing": "",
                    "sitting_splay_thigh_angle": "",
                    "sitting_splay_direction": "",
                    "sitting_splay_pattern": "",
                    "sitting_splay_degree": "",
                    "sitting_splay_knee_rotation": "neutral",
                },
            },
            {
                "id": "splay_asymmetrical",
                "label": "Asymmetrical splay-sit ('Sitting … in an asymmetrical splay-sit pose' — one leg turned inward lower with its knee just below the other knee)",
                "updates": {
                    "sitting_splay_mode": "asymmetrical",
                    "sitting_splay_choice": "",
                    "sitting_splay_thigh_attitude": "",
                    "sitting_splay_thigh_spacing": "",
                    "sitting_splay_thigh_angle": "",
                    "sitting_splay_direction": "",
                    "sitting_splay_pattern": "",
                    "sitting_splay_degree": "",
                    "sitting_splay_knee_rotation": "neutral",
                },
            },
        ],
    }


def _build_sitting_splay_side_node(state: dict) -> dict:
    leg1, leg2 = get_leg_pair_labels(state)
    return {
        "id": "sitting_splay_side",
        "title": "Asymmetrical Splay-Sit — Turned-In Lower Leg",
        "prompt": "Which leg is turned inward lower with its knee positioned just below the other knee?",
        "options": [
            {
                "id": "__silent_default__",
                "label": "Unspecified — one leg turned inward lower with its knee positioned just below the other knee",
                "updates": {"sitting_splay_side": "unspecified"},
            },
            {
                "id": f"splay_side_{leg1}",
                "label": f"{leg1.capitalize()} leg turned inward lower ({leg1} knee positioned just below {leg2} knee)",
                "leg_side": LEG_SIDE_CLASSES[leg1],
                "updates": {"sitting_splay_side": leg1},
            },
            {
                "id": f"splay_side_{leg2}",
                "label": f"{leg2.capitalize()} leg turned inward lower ({leg2} knee positioned just below {leg1} knee)",
                "leg_side": LEG_SIDE_CLASSES[leg2],
                "updates": {"sitting_splay_side": leg2},
            },
        ],
    }


def _build_sitting_splay_thigh_spacing_node(state: dict) -> dict:
    options = [
        {"id": "__silent_default__", "label": "Thighs held together", "updates": {"sitting_splay_thigh_spacing": "together"}},
        {"id": "splay_thigh_spacing_loose_together", "label": "Thighs loosely held together", "updates": {"sitting_splay_thigh_spacing": "loosely_together"}},
        {"id": "splay_thigh_spacing_hip_width", "label": "Thighs at hip width", "updates": {"sitting_splay_thigh_spacing": "hip_width"}},
        {"id": "splay_thigh_spacing_apart", "label": "Thighs spread apart", "updates": {"sitting_splay_thigh_spacing": "apart"}},
        {"id": "splay_thigh_spacing_unspecified", "label": "Thigh spacing unclear / unspecified", "updates": {"sitting_splay_thigh_spacing": "unspecified"}},
    ]
    return {"id": "sitting_splay_thigh_spacing", "title": "Seated Splay-Sit — Thigh Spacing",
            "prompt": "Choose the spacing between the thighs, without specifying their angle:", "options": options}


def _build_sitting_splay_thigh_angle_node(state: dict) -> dict:
    options = [
        {"id": "__silent_default__", "label": "Thighs level", "updates": {"sitting_splay_thigh_angle": "level"}},
        {"id": "splay_thigh_angle_up", "label": "Thighs angled upward", "updates": {"sitting_splay_thigh_angle": "upward"}},
        {"id": "splay_thigh_angle_down", "label": "Thighs angled downward", "updates": {"sitting_splay_thigh_angle": "downward"}},
        {"id": "splay_thigh_angle_unspecified", "label": "Thigh angle unclear / unspecified", "updates": {"sitting_splay_thigh_angle": "unspecified"}},
    ]
    return {"id": "sitting_splay_thigh_angle", "title": "Seated Splay-Sit — Thigh Angle",
            "prompt": "Choose the thigh angle independently of thigh spacing and shin splay:", "options": options}


def _build_sitting_splay_pattern_node(state: dict) -> dict:
    pair = get_leg_pair_labels(state)
    low = state.get("sitting_splay_side", "")
    other = pair[1] if low == pair[0] else pair[0] if low == pair[1] else "the other"
    low_label = f"{low.capitalize()} shin" if low in pair else "One shin"
    other_label = f"{other.capitalize()} shin" if other in pair else "the other shin"
    if not compute_visibility_flags(state)["knees_visible"]:
        options = [{"id": "__silent_default__", "label": "Shin pattern not visible", "updates": {"sitting_splay_pattern": "unseen"}}]
    else:
        options = [
            {"id": "__silent_default__", "label": "Both shins splayed outward (default)", "updates": {"sitting_splay_pattern": "both_splayed"}},
            {"id": "splay_pattern_lower_only", "label": f"{low_label} splayed outward; {other_label.lower()} vertical", "updates": {"sitting_splay_pattern": "lower_splayed"}},
            {"id": "splay_pattern_other_only", "label": f"{other_label} splayed outward; {low_label.lower()} vertical", "updates": {"sitting_splay_pattern": "other_splayed"}},
        ]
    return {"id": "sitting_splay_pattern", "title": "Asymmetrical Splay-Sit — Shin Pattern",
            "prompt": "Is one shin vertical, or are both shins splayed outward?", "options": options}


def _build_sitting_splay_detail_node(state: dict) -> dict:
    is_asym = state.get("sitting_splay_mode") == "asymmetrical"
    if is_asym:
        return _build_sitting_splay_pattern_node(state)
    return _build_sitting_splay_degree_node(state)


def _build_sitting_splay_degree_node(state: dict) -> dict:
    options = [{"id": "__silent_default__", "label": "Outward splay amount unspecified", "updates": {"sitting_splay_degree": ""}}]
    for key, label in (("slight", "Slight outward splay"), ("moderate", "Moderate outward splay"), ("sharp", "Sharp outward splay")):
        options.append({"id": f"splay_degree_{key}", "label": label, "updates": {"sitting_splay_degree": key}})
    return {"id": "sitting_splay_degree", "title": "Seated Splay-Sit — Outward Splay Amount",
            "prompt": "How far outward are the shins splayed?", "options": options}


def _build_sitting_splay_knee_rotation_node(state: dict) -> dict:
    pattern = state.get("sitting_splay_pattern", "both_splayed")
    plural = pattern == "both_splayed"
    target = "the splayed shins" if plural else "the splayed shin"
    options = [
        {"id": "__silent_default__", "label": "Knee rotation unspecified / neutral", "updates": {"sitting_splay_knee_rotation": "neutral"}},
        {"id": "splay_knee_rotate_inward", "label": "Knee turned inward", "updates": {"sitting_splay_knee_rotation": "inward"}},
        {"id": "splay_knee_rotate_outward", "label": "Knee turned outward", "updates": {"sitting_splay_knee_rotation": "outward"}},
    ]
    return {"id": "sitting_splay_knee_rotation", "title": "Asymmetrical Splay-Sit — Knee Rotation",
            "prompt": f"How is the knee associated with {target} rotated?", "options": options}


def _build_sitting_m_spread_width_node(state: dict) -> dict:
    return {
        "id": "sitting_m_spread_width",
        "title": "Seated M-Spread — Thigh Spread Width",
        "prompt": "Select the M-spread thigh width:",
        "options": [
            {
                "id": "__silent_default__",
                "label": "Wide apart (default)",
                "updates": {"sitting_m_spread_width": "wide"},
            },
            {
                "id": "m_width_moderate",
                "label": "Moderately apart",
                "updates": {"sitting_m_spread_width": "moderately_apart"},
            },
            {
                "id": "m_width_full",
                "label": "Fully apart",
                "updates": {"sitting_m_spread_width": "full"},
            },
        ],
    }


def _build_sitting_m_spread_dimension_node(node_id: str, state: dict) -> dict:
    definitions = {
        "sitting_m_spread_thigh_pitch": ("Choose the shared thigh-pitch tier:", [
            ("upward", "Angled upward"), ("steep_upward", "Angled steeply upward"),
            ("drawn_up", "Drawn up toward the chest")]),
        "sitting_m_spread_thigh_abduction": ("Choose the shared thigh outward angle:", [
            ("outward", "Outward"), ("sharply_outward", "Sharply outward")]),
        "sitting_m_spread_bend": ("Choose the shared knee-bend tier:", [
            ("moderately_bent", "Moderately bent"), ("sharply_bent", "Sharply bent")]),
        "sitting_m_spread_shin": ("Choose shin direction:", [
            ("vertical", "Vertical"), ("forward", "Forward"), ("backward", "Backward"),
            ("outward", "Outward"), ("downward", "Downward")]),
        "sitting_m_spread_shin_degree": ("Choose shin-angle degree:", [
            ("slightly", "Slightly angled"), ("moderately", "Moderately angled"),
            ("sharply", "Sharply angled")]),
    }
    prompt, values = definitions[node_id]
    if node_id == "sitting_m_spread_shin_degree":
        prompt = f"Choose the degree of the {state.get('sitting_m_spread_shin', 'vertical')} shin angle:"
    visibility = compute_visibility_flags(state)
    if node_id == "sitting_m_spread_bend" and not visibility["knees_visible"]:
        values = []
    if node_id == "sitting_m_spread_shin" and (
        not visibility["shins_visible"] or state.get("sitting_m_spread_bend") == "straight"):
        values = []
    if node_id == "sitting_m_spread_shin_degree" and (
        not visibility["shins_visible"] or state.get("sitting_m_spread_shin", "vertical") == "vertical"
        or state.get("sitting_m_spread_bend") == "straight"):
        values = []
    return {"id": node_id, "title": "Seated M-Spread — Independent Leg Detail", "prompt": prompt,
            "options": [{"id": value, "label": label, "updates": {node_id: value}}
                        for value, label in values]}


def _compile_sitting_m_spread_dimensions(state: dict, toe_str: str = "") -> str:
    width = {"moderately_apart": "spread moderately apart", "apart": "spread moderately apart",
             "wide": "spread wide apart", "full": "spread fully apart"}.get(
        state.get("sitting_m_spread_width", "wide"), "spread wide apart")
    pitch = {"upward": "angled upward", "steep_upward": "angled steeply upward",
             "drawn_up": "drawn up toward the chest"}.get(state.get("sitting_m_spread_thigh_pitch", "upward"), "angled upward")
    abduction = {"outward": "outward", "sharply_outward": "sharply outward"}.get(
        state.get("sitting_m_spread_thigh_abduction", "outward"), "outward")
    thighs = f"the thighs {pitch} and {abduction}"
    visibility = compute_visibility_flags(state)
    knee_visible = visibility["knees_visible"]
    shin_visible = visibility["shins_visible"]
    bend = state.get("sitting_m_spread_bend", "moderately_bent")
    if not knee_visible:
        knee_clause = ""
    else:
        knee_word = {"moderately_bent": "moderately bent", "sharply_bent": "sharply bent"}.get(bend, "moderately bent")
        knee_clause = f", with the knees {knee_word}"
    shin_clause = ""
    if shin_visible and bend != "straight":
        direction = state.get("sitting_m_spread_shin", "vertical")
        if direction == "vertical":
            shin_clause = " and the shins vertical"
        else:
            degree = state.get("sitting_m_spread_shin_degree", "moderately")
            modifier = {"slightly": "slightly", "moderately": "moderately", "sharply": "sharply"}.get(degree, "moderately")
            shin_phrase = {"forward": f"angled {modifier} forward", "backward": f"angled {modifier} backward",
                           "outward": f"splayed {modifier} outward", "downward": f"angled {modifier} downward"}.get(
                               direction, f"angled {modifier} forward")
            shin_clause = f" and the shins {shin_phrase}"
    if bend == "straight" and knee_visible:
        knee_clause = ", with the legs straight"
    return f"The legs are {width}, with {thighs}{knee_clause}{shin_clause}{toe_str}."


def _sitting_m_spread_templates(state: dict) -> list[tuple[str, str, str]]:
    vis = compute_visibility_flags(state)
    width = state.get("sitting_m_spread_width", "wide")
    sp_txt, out_txt = {
        "moderately_apart": ("spread moderately apart", " and outward"),
        "apart": ("spread moderately apart", " and outward"),
        "wide": ("spread wide apart", " and outward"),
        "full": ("spread fully apart", " and sharply outward"),
    }.get(width, ("spread wide apart", " and outward"))
    if not vis["knees_visible"]:
        return [
            (
                "mspread_crop_up",
                f"{sp_txt.capitalize()} — thighs angled upward{out_txt} (default)",
                f"The legs are {sp_txt}, with the thighs angled upward{out_txt}.",
            ),
            (
                "mspread_crop_steep",
                f"{sp_txt.capitalize()} — thighs angled steeply upward{out_txt}",
                f"The legs are {sp_txt}, with the thighs angled steeply upward{out_txt}.",
            ),
        ]
    return [
        (
            "mspread_bent_up_vert",
            f"{sp_txt.capitalize()} and bent — thighs angled upward{out_txt}, shins vertical (default)",
            f"The legs are {sp_txt} and bent, with the thighs angled upward{out_txt} and the shins vertical__TOE_PROP__.",
        ),
        (
            "mspread_sharp_up_vert",
            f"{sp_txt.capitalize()} and sharply bent — thighs angled upward{out_txt}, shins vertical",
            f"The legs are {sp_txt} and sharply bent, with the thighs angled upward{out_txt} and the shins vertical__TOE_PROP__.",
        ),
        (
            "mspread_bent_up_fwd",
            f"{sp_txt.capitalize()} and bent — thighs angled upward{out_txt}, shins angled forward",
            f"The legs are {sp_txt} and bent, with the thighs angled upward{out_txt} and the shins angled forward__TOE_PROP__.",
        ),
        (
            "mspread_bent_up_bwd",
            f"{sp_txt.capitalize()} and bent — thighs angled upward{out_txt}, shins angled backward",
            f"The legs are {sp_txt} and bent, with the thighs angled upward{out_txt} and the shins angled backward__TOE_PROP__.",
        ),
        (
            "mspread_bent_up_splayed",
            f"{sp_txt.capitalize()} and bent — thighs angled upward{out_txt}, shins splayed outward",
            f"The legs are {sp_txt} and bent, with the thighs angled upward{out_txt} and the shins splayed outward__TOE_PROP__.",
        ),
        (
            "mspread_sharp_steep_vert",
            f"{sp_txt.capitalize()} and sharply bent — thighs angled steeply upward{out_txt}, shins vertical",
            f"The legs are {sp_txt} and sharply bent, with the thighs angled steeply upward{out_txt} and the shins vertical__TOE_PROP__.",
        ),
        (
            "mspread_sharp_drawn_down",
            f"{sp_txt.capitalize()} and sharply bent — thighs drawn up toward the chest{out_txt}, shins angled downward",
            f"The legs are {sp_txt} and sharply bent, with the thighs drawn up toward the chest{out_txt} and the shins angled downward__TOE_PROP__.",
        ),
    ]


def _build_sitting_m_spread_detail_node(state: dict) -> dict:
    templates = _sitting_m_spread_templates(state)
    options = []
    for idx, (cid, label, _) in enumerate(templates):
        options.append({
            "id": "__silent_default__" if idx == 0 else cid,
            "label": label,
            "updates": {"sitting_m_spread_choice": cid},
        })
    return {
        "id": "sitting_m_spread_detail",
        "title": "Seated M-Spread — Leg Configuration",
        "prompt": "Select the M-spread leg geometry:",
        "options": options,
    }


def _sitting_hip_sit_templates(state: dict) -> list[tuple[str, str, str]]:
    vis = compute_visibility_flags(state)
    shins_visible = vis["shins_visible"] and not _sitting_crossed_lower_legs_cropped(state)
    surf_type = state.get("sitting_surface_type", "floor")
    surf_noun = "ground" if surf_type == "floor" else "raised surface"
    on_raised = surf_type != "floor"

    if not vis["knees_visible"]:
        templates = [
            (
                "hip_sit_crop_shallow_together",
                f"Legs held together — thighs at a shallow angle along the {surf_noun} (default)",
                f"The legs are held together, with the thighs at a shallow angle to the torso along the {surf_noun}.",
            ),
            (
                "hip_sit_crop_inline_together",
                f"Legs held together — thighs inline with the torso along the {surf_noun}",
                f"The legs are held together, with the thighs inline with the torso along the {surf_noun}.",
            ),
            (
                "hip_sit_crop_stagger_shallow",
                "Legs staggered — upper thigh shifted slightly forward at a shallow angle",
                "The legs are staggered, with the upper thigh at a shallow angle to the torso and shifted slightly forward of the lower thigh.",
            ),
        ]
        if on_raised:
            templates.append((
                "hip_sit_crop_downward",
                "Legs held together — thighs angled mildly downward off the surface",
                "The legs are held together, with the thighs at a shallow angle to the torso and angled mildly downwards.",
            ))
        return templates

    if not shins_visible:
        templates = [
            (
                "hip_sit_knee_slight_shallow",
                f"Legs held together & slightly bent — thighs at a shallow angle along the {surf_noun} (default)",
                f"The legs are held together and slightly bent at the knees, with the thighs at a shallow angle to the torso along the {surf_noun}.",
            ),
            (
                "hip_sit_knee_bent_shallow",
                f"Legs held together & moderately bent — thighs at a shallow angle along the {surf_noun}",
                f"The legs are held together and moderately bent at the knees, with the thighs at a shallow angle to the torso along the {surf_noun}.",
            ),
            (
                "hip_sit_knee_ext_inline",
                f"Legs held together & extended — thighs inline with the torso along the {surf_noun}",
                f"The legs are held together and extended, with the thighs inline with the torso along the {surf_noun}.",
            ),
            (
                "hip_sit_knee_stagger_slight",
                "Legs staggered & slightly bent — upper leg shifted slightly forward",
                "The legs are staggered and slightly bent at the knees, with the upper thigh at a shallow angle to the torso and shifted slightly forward of the lower thigh.",
            ),
        ]
        if on_raised:
            templates.append((
                "hip_sit_knee_downward",
                "Legs held together & bent — thighs angled mildly downward off the surface",
                "The legs are held together and moderately bent at the knees, with the thighs at a shallow angle to the torso and angled mildly downwards.",
            ))
        return templates

    templates = [
        (
            "hip_sit_slight_shallow_stacked",
            f"Stacked & slightly bent — thighs at a shallow angle along the {surf_noun}, shins angled backward (default)",
            f"The legs are held together and slightly bent at the knees, with the thighs at a shallow angle to the torso along the {surf_noun} and the shins angled backward__TOE_PROP__.",
        ),
        (
            "hip_sit_bent_shallow_stacked",
            f"Stacked & moderately bent — thighs at a shallow angle along the {surf_noun}, shins angled backward",
            f"The legs are held together and moderately bent at the knees, with the thighs at a shallow angle to the torso along the {surf_noun} and the shins angled backward__TOE_PROP__.",
        ),
        (
            "hip_sit_ext_shallow_stacked",
            f"Stacked & extended — legs straight at a shallow angle along the {surf_noun}",
            f"The legs are held together and extended along the {surf_noun}, with the thighs at a shallow angle to the torso.",
        ),
        (
            "hip_sit_ext_inline_stacked",
            f"Stacked & extended inline — legs straight inline with the torso along the {surf_noun}",
            f"The legs are held together and extended, with the thighs inline with the torso along the {surf_noun}.",
        ),
        (
            "hip_sit_overlapped_slight",
            f"Partially overlapped & slightly bent — thighs at a shallow angle along the {surf_noun}",
            f"The legs are partially overlapped and slightly bent at the knees, with the thighs at a shallow angle to the torso along the {surf_noun} and the shins angled backward__TOE_PROP__.",
        ),
        (
            "hip_sit_stagger_fwd_slight",
            f"Staggered & slightly bent — upper leg shifted forward of the lower leg along the {surf_noun}",
            f"The legs are staggered and slightly bent at the knees, with the upper thigh at a shallow angle to the torso and shifted forward of the lower thigh along the {surf_noun}, with the shins angled backward__TOE_PROP__.",
        ),
        (
            "hip_sit_stagger_fwd_bent",
            f"Staggered & moderately bent — upper leg shifted forward of the lower leg along the {surf_noun}",
            f"The legs are staggered and moderately bent at the knees, with the upper thigh at a shallow angle to the torso and shifted forward of the lower thigh along the {surf_noun}, with the shins angled backward__TOE_PROP__.",
        ),
        (
            "hip_sit_asym_upper_bent_lower_ext",
            f"Asymmetrical — upper leg moderately bent, lower leg extended along the {surf_noun}",
            f"Asymmetrical; the upper leg is moderately bent at the knee with the thigh at a shallow angle to the torso, while the lower leg is extended along the {surf_noun}__TOE_PROP__.",
        ),
        (
            "hip_sit_asym_upper_ext_lower_slight",
            f"Asymmetrical — upper leg extended along the {surf_noun}, lower leg slightly bent",
            f"Asymmetrical; the upper leg is extended along the {surf_noun}, while the lower leg is slightly bent at the knee with the thigh at a shallow angle to the torso__TOE_PROP__.",
        ),
    ]
    if on_raised:
        templates.extend([
            (
                "hip_sit_raised_draped_down",
                "Draped off surface edge — outer thigh on the raised surface, knees bent with shins angled downward",
                "The legs are held together and moderately bent at the knees, with the thighs at a shallow angle to the torso along the raised surface and the shins angled downward__TOE_PROP__.",
            ),
            (
                "hip_sit_raised_draped_vert",
                "Perched on surface edge — outer thigh on the raised surface, knees bent with shins vertical",
                "The legs are held together and moderately bent at the knees, with the thighs at a shallow angle to the torso along the raised surface and the shins vertical__TOE_PROP__.",
            ),
            (
                "hip_sit_raised_stagger_draped",
                "Staggered off surface edge — thighs angled mildly downward, upper leg shifted slightly forward",
                "The legs are staggered and slightly bent at the knees, with the thighs angled mildly downwards and the upper leg shifted slightly forward of the lower leg, with the shins angled downward__TOE_PROP__.",
            ),
        ])
    return templates


def _build_sitting_hip_sit_detail_node(state: dict) -> dict:
    templates = _sitting_hip_sit_templates(state)
    options = []
    for idx, (cid, label, _) in enumerate(templates):
        options.append({
            "id": "__silent_default__" if idx == 0 else cid,
            "label": label,
            "updates": {"sitting_hip_sit_choice": cid},
        })
    return {
        "id": "sitting_hip_sit_detail",
        "title": "Seated Hip-Sit — Leg Configuration",
        "prompt": "Select the hip-sit leg geometry (outer thigh resting on the surface with minimal tucking):",
        "options": options,
        "modifiers": [{"id": "sitting_hip_sit_edge", "label": "Edge sit?",
                       "description": "Perched on the edge of a raised seat, with the legs hanging off the side toward the ground."}],
    }


_SITTING_TILTED_V_FEET_CLAUSES = {
    "none": "",
    "close": ", with the feet close together",
    "touching": ", with the feet touching",
    "wide": ", with the feet wide apart",
}


def _sitting_tilted_v_feet_visible(state: dict) -> bool:
    vis = compute_visibility_flags(state)
    if not vis["feet_visible"] or _sitting_crossed_lower_legs_cropped(state):
        return False
    return not any(
        ((region == "legs" and level in ("hip", "thigh", "knee", "ankle")) or
         (region == "feet" and level == "entire")) and count in
        ("one", "both", "left", "right", "near", "far", "lower", "upper")
        for region, count, level, _ in _secondary_details(state)
    )


def _build_sitting_tilted_v_side_node(state: dict) -> dict:
    vis = compute_visibility_flags(state)
    unit = "leg" if vis["knees_visible"] else "thigh"
    leg1, leg2 = get_leg_pair_labels(state)
    return {
        "id": "sitting_tilted_v_side",
        "title": "Seated Tilted V — Raised Leg",
        "prompt": f"Which {unit} is raised?",
        "options": [
            {
                "id": "__silent_default__",
                "label": "Unspecified",
                "updates": {"sitting_tilted_v_side": "unspecified"},
            },
            {
                "id": f"tilted_v_side_{leg1}",
                "label": f"{leg1.capitalize()} raised",
                "leg_side": LEG_SIDE_CLASSES[leg1],
                "updates": {"sitting_tilted_v_side": leg1},
            },
            {
                "id": f"tilted_v_side_{leg2}",
                "label": f"{leg2.capitalize()} raised",
                "leg_side": LEG_SIDE_CLASSES[leg2],
                "updates": {"sitting_tilted_v_side": leg2},
            },
        ],
    }


def _build_sitting_tilted_v_width_node(state: dict) -> dict:
    return {
        "id": "sitting_tilted_v_width",
        "title": "Seated Tilted V — Leg Spread Width",
        "prompt": "Select how wide apart the legs are spread in the tilted V:",
        "options": [
            {
                "id": "__silent_default__",
                "label": "Wide apart (default)",
                "updates": {"sitting_tilted_v_width": "wide"},
            },
            {
                "id": "tilted_v_width_apart",
                "label": "Moderately apart",
                "updates": {"sitting_tilted_v_width": "apart"},
            },
            {
                "id": "tilted_v_width_full",
                "label": "Fully apart",
                "updates": {"sitting_tilted_v_width": "full"},
            },
        ],
    }


def _sitting_tilted_v_templates(state: dict) -> list[tuple[str, str, str]]:
    vis = compute_visibility_flags(state)
    shins_visible = vis["shins_visible"] and not _sitting_crossed_lower_legs_cropped(state)
    surf_type = state.get("sitting_surface_type", "floor")
    surf_noun = "ground" if surf_type == "floor" else "raised surface"
    width = state.get("sitting_tilted_v_width", "wide")
    sp_txt = {"apart": "spread apart", "wide": "spread wide apart", "full": "spread fully apart"}.get(width, "spread wide apart")
    # Width is an independent decision. Limb direction comes from its own state,
    # never implicitly from the width choice.
    direction = state.get("sitting_tilted_v_thigh_direction", "outward")
    out_txt = " and sharply outward" if direction == "sharply_outward" else (" and outward" if direction == "outward" else "")
    low_direction = state.get("sitting_tilted_v_lower_direction", "outward")
    low_out_txt = " sharply outward" if low_direction == "sharply_outward" else (" outward" if low_direction == "outward" else "")
    (
        up_leg,
        _,
        _,
        low_leg,
        _,
        _,
        crop_up_thigh,
        crop_low_thigh,
    ) = _sitting_single_side_phrases(state, "sitting_tilted_v_side")

    if not vis["knees_visible"]:
        templates = [
            (
                "tilted_v_crop_outward",
                f"{sp_txt.capitalize()} — {crop_up_thigh} angled upward{out_txt}; {crop_low_thigh} level and angled{low_out_txt} (default)",
                f"The legs are {sp_txt}, with {crop_up_thigh} angled upward{out_txt} and {crop_low_thigh} level and angled{low_out_txt}.",
            ),
            (
                "tilted_v_crop_inline_up",
                f"{sp_txt.capitalize()} — {crop_up_thigh} angled upward; {crop_low_thigh} level and angled{low_out_txt}",
                f"The legs are {sp_txt}, with {crop_up_thigh} angled upward and {crop_low_thigh} level and angled{low_out_txt}.",
            ),
            (
                "tilted_v_crop_steep_outward",
                f"{sp_txt.capitalize()} — {crop_up_thigh} angled steeply upward{out_txt}; {crop_low_thigh} level and angled{low_out_txt}",
                f"The legs are {sp_txt}, with {crop_up_thigh} angled steeply upward{out_txt} and {crop_low_thigh} level and angled{low_out_txt}.",
            ),
        ]
        if surf_type != "floor":
            templates.append((
                "tilted_v_crop_low_down",
                f"{sp_txt.capitalize()} — {crop_up_thigh} angled upward{out_txt}; {crop_low_thigh} angled mildly downwards and{low_out_txt}",
                f"The legs are {sp_txt}, with {crop_up_thigh} angled upward{out_txt} and {crop_low_thigh} angled mildly downwards and{low_out_txt}.",
            ))
        return templates

    if not shins_visible:
        return [
            (
                "tilted_v_knee_bent_outward",
                f"{sp_txt.capitalize()} — {up_leg} bent (thigh angled upward{out_txt}); {low_leg} bent (thigh level and angled{low_out_txt}) (default)",
                f"The legs are {sp_txt}, with {up_leg} bent at the knee with the thigh angled upward{out_txt}, and {low_leg} bent at the knee with the thigh level and angled{low_out_txt}.",
            ),
            (
                "tilted_v_knee_bent_inline_up",
                f"{sp_txt.capitalize()} — {up_leg} bent (thigh angled upward); {low_leg} bent (thigh level and angled{low_out_txt})",
                f"The legs are {sp_txt}, with {up_leg} bent at the knee with the thigh angled upward, and {low_leg} bent at the knee with the thigh level and angled{low_out_txt}.",
            ),
            (
                "tilted_v_knee_sharp_outward",
                f"{sp_txt.capitalize()} — {up_leg} bent (thigh angled upward{out_txt}); {low_leg} sharply bent (thigh level and angled sharply outward)",
                f"The legs are {sp_txt}, with {up_leg} bent at the knee with the thigh angled upward{out_txt}, and {low_leg} sharply bent at the knee with the thigh level and angled sharply outward.",
            ),
        ]

    return [
        (
            "tilted_v_vert_level",
            f"{up_leg.capitalize()} bent (thigh upward{out_txt}, shin vertical); {low_leg} bent with shin level along the {surf_noun} (default)",
            f"The legs are {sp_txt}, with {up_leg} bent at the knee with the thigh angled upward{out_txt} and the shin vertical__TOE_PROP__, and {low_leg} bent at the knee with the thigh level and angled{low_out_txt} and the shin level along the {surf_noun}.",
        ),
        (
            "tilted_v_vert_inline_level",
            f"{up_leg.capitalize()} bent forward (thigh angled upward, shin vertical); {low_leg} bent with shin level along the {surf_noun}",
            f"The legs are {sp_txt}, with {up_leg} bent at the knee with the thigh angled upward and the shin vertical__TOE_PROP__, and {low_leg} bent at the knee with the thigh level and angled{low_out_txt} and the shin level along the {surf_noun}.",
        ),
        (
            "tilted_v_vert_sharp_level",
            f"{up_leg.capitalize()} bent (thigh upward{out_txt}, shin vertical); {low_leg} sharply bent with shin level along the {surf_noun}",
            f"The legs are {sp_txt}, with {up_leg} bent at the knee with the thigh angled upward{out_txt} and the shin vertical__TOE_PROP__, and {low_leg} sharply bent at the knee with the thigh level and angled sharply outward and the shin level along the {surf_noun}.",
        ),
        (
            "tilted_v_vert_folded",
            f"{up_leg.capitalize()} bent (thigh upward{out_txt}, shin vertical); {low_leg} tightly folded with shin tucked under thigh",
            f"The legs are {sp_txt}, with {up_leg} bent at the knee with the thigh angled upward{out_txt} and the shin vertical__TOE_PROP__, and {low_leg} tightly folded along the {surf_noun} and angled{low_out_txt}, with the shin tucked under the thigh.",
        ),
        (
            "tilted_v_fwd_level",
            f"{up_leg.capitalize()} bent (thigh upward{out_txt}, shin angled forward); {low_leg} bent with shin level along the {surf_noun}",
            f"The legs are {sp_txt}, with {up_leg} bent at the knee with the thigh angled upward{out_txt} and the shin angled forward__TOE_PROP__, and {low_leg} bent at the knee with the thigh level and angled{low_out_txt} and the shin level along the {surf_noun}.",
        ),
        (
            "tilted_v_fwd_folded",
            f"{up_leg.capitalize()} bent (thigh upward{out_txt}, shin angled forward); {low_leg} tightly folded with shin tucked under thigh",
            f"The legs are {sp_txt}, with {up_leg} bent at the knee with the thigh angled upward{out_txt} and the shin angled forward__TOE_PROP__, and {low_leg} tightly folded along the {surf_noun} and angled{low_out_txt}, with the shin tucked under the thigh.",
        ),
        (
            "tilted_v_bwd_level",
            f"{up_leg.capitalize()} bent (thigh upward{out_txt}, shin angled backward); {low_leg} bent with shin level along the {surf_noun}",
            f"The legs are {sp_txt}, with {up_leg} bent at the knee with the thigh angled upward{out_txt} and the shin angled backward__TOE_PROP__, and {low_leg} bent at the knee with the thigh level and angled{low_out_txt} and the shin level along the {surf_noun}.",
        ),
        (
            "tilted_v_bwd_folded",
            f"{up_leg.capitalize()} bent (thigh upward{out_txt}, shin angled backward); {low_leg} tightly folded with shin tucked under thigh",
            f"The legs are {sp_txt}, with {up_leg} bent at the knee with the thigh angled upward{out_txt} and the shin angled backward__TOE_PROP__, and {low_leg} tightly folded along the {surf_noun} and angled{low_out_txt}, with the shin tucked under the thigh.",
        ),
    ]


def _build_sitting_tilted_v_detail_node(state: dict) -> dict:
    """Choose only the raised leg's shin attitude; other geometry is state-owned elsewhere."""
    templates = _sitting_tilted_v_templates(state)
    has_shins = compute_visibility_flags(state)["shins_visible"] and not _sitting_crossed_lower_legs_cropped(state)
    if has_shins:
        candidates = [("vertical", "Vertical", "vert"), ("forward", "Forward", "fwd"), ("backward", "Backward", "bwd")]
        allowed = {"vert" if "_vert_" in cid else "fwd" if "_fwd_" in cid else "bwd" for cid, _, _ in templates if cid.startswith("tilted_v_")}
        candidates = [x for x in candidates if x[2] in allowed]
        key = "sitting_tilted_v_shin_angle"
    else:
        # A shin decision is not meaningful when it is cropped/not visible.
        candidates = [("not_visible", "Not visible", "")]
        key = "sitting_tilted_v_shin_angle"
    return {"id": "sitting_tilted_v_detail", "title": "Seated Tilted V — Raised Shin",
            "prompt": "Raised-leg shin angle:",
            "options": [{"id": "__silent_default__" if i == 0 else f"tilted_v_shin_{v}",
                         "label": label, "updates": {key: v}}
                        for i, (v, label, _) in enumerate(candidates)]}


def _build_sitting_tilted_v_thigh_node(state: dict) -> dict:
    choices = [("upward", "Upward"), ("steep_upward", "Steeply upward")]
    return {"id": "sitting_tilted_v_thigh", "title": "Seated Tilted V — Raised Thigh Angle",
            "prompt": "Raised-thigh angle:",
            "options": [{"id": "__silent_default__" if i == 0 else f"tilted_v_thigh_{v}",
                         "label": label, "updates": {"sitting_tilted_v_thigh_pitch": v}}
                        for i, (v, label) in enumerate(choices)]}


def _build_sitting_tilted_v_direction_node(state: dict) -> dict:
    choices = [("outward", "Outward"), ("inline", "Inline"), ("sharply_outward", "Sharply outward")]
    return {"id": "sitting_tilted_v_direction", "title": "Seated Tilted V — Thigh Direction",
            "prompt": "Raised-thigh direction:",
            "options": [{"id": "__silent_default__" if i == 0 else f"tilted_v_direction_{v}",
                         "label": label, "updates": {"sitting_tilted_v_thigh_direction": v}}
                        for i, (v, label) in enumerate(choices)]}


def _build_sitting_tilted_v_lower_direction_node(state: dict) -> dict:
    choices = [("outward", "Outward"), ("inline", "Inline"), ("sharply_outward", "Sharply outward")]
    return {"id": "sitting_tilted_v_lower_direction", "title": "Seated Tilted V — Lower Thigh Direction",
            "prompt": "Lower-thigh direction:",
            "options": [{"id": "__silent_default__" if i == 0 else f"tilted_v_lower_direction_{v}",
                         "label": label, "updates": {"sitting_tilted_v_lower_direction": v}}
                        for i, (v, label) in enumerate(choices)]}


def _build_sitting_tilted_v_lower_node(state: dict) -> dict:
    choices = [("level", "Level"), ("sharp", "Sharply bent"), ("folded", "Folded")]
    return {"id": "sitting_tilted_v_lower", "title": "Seated Tilted V — Lower Leg",
            "prompt": "Lower-leg fold:",
            "options": [{"id": "__silent_default__" if i == 0 else f"tilted_v_lower_{v}",
                         "label": label, "updates": {"sitting_tilted_v_lower_fold": v}}
                        for i, (v, label) in enumerate(choices)]}


def _build_sitting_tilted_v_feet_node(state: dict) -> dict:
    return {
        "id": "sitting_tilted_v_feet",
        "title": "Seated Tilted V — Feet Distance",
        "prompt": "Select the distance between the visible feet:",
        "options": [
            {
                "id": "__silent_default__",
                "label": "Unspecified / standard spacing (no added feet-distance clause)",
                "updates": {"sitting_tilted_v_feet": "none"},
            },
            {
                "id": "tilted_v_feet_close",
                "label": "Feet close together (', with the feet close together')",
                "updates": {"sitting_tilted_v_feet": "close"},
            },
            {
                "id": "tilted_v_feet_touching",
                "label": "Feet touching (', with the feet touching')",
                "updates": {"sitting_tilted_v_feet": "touching"},
            },
            {
                "id": "tilted_v_feet_wide",
                "label": "Feet wide apart (', with the feet wide apart')",
                "updates": {"sitting_tilted_v_feet": "wide"},
            },
        ],
    }


def _sitting_perch_sit_templates(state: dict) -> list[tuple[str, str, str]]:
    vis = compute_visibility_flags(state)
    shins_visible = vis["shins_visible"] and not _sitting_crossed_lower_legs_cropped(state)
    flush_side = is_flush_side_view(state)
    pair_labels = get_leg_pair_labels(state)

    if not vis["knees_visible"]:
        templates = [
            (
                "perch_crop_together_steep",
                "Legs held together — thighs angled steeply downwards (default)",
                "The legs are held together, with the thighs angled steeply downwards.",
            ),
            (
                "perch_crop_together_down",
                "Legs held together — thighs angled downwards",
                "The legs are held together, with the thighs angled downwards.",
            ),
        ]
        if not flush_side:
            templates.extend([
                (
                    "perch_crop_hip_steep",
                    "Legs at hip width — thighs angled steeply downwards",
                    "The legs are at hip width, with the thighs angled steeply downwards.",
                ),
                (
                    "perch_crop_apart_steep",
                    "Legs spread apart — thighs angled steeply downwards and outward",
                    "The legs are spread apart, with the thighs angled steeply downwards and outward.",
                ),
            ])
        for active, other in (pair_labels, pair_labels[::-1]):
            templates.append((
                f"perch_crop_stagger_{active}",
                f"Staggered thighs — {active} thigh angled forward and downwards, {other} thigh angled steeply downwards",
                f"The legs are staggered, with the {active} leg positioned forward, the {active} thigh angled downwards and the {other} thigh angled steeply downwards.",
            ))
        return templates

    if not shins_visible:
        templates = [
            (
                "perch_knee_together_slight_steep",
                "Legs held together & slightly bent — thighs angled steeply downwards (default)",
                "The legs are held together and slightly bent, with the thighs angled steeply downwards.",
            ),
            (
                "perch_knee_together_straight_steep",
                "Legs held together & straight — thighs angled steeply downwards",
                "The legs are held together and straight, with the thighs angled steeply downwards.",
            ),
            (
                "perch_knee_together_slight_down",
                "Legs held together & slightly bent — thighs angled downwards",
                "The legs are held together and slightly bent, with the thighs angled downwards.",
            ),
        ]
        if not flush_side:
            templates.extend([
                (
                    "perch_knee_hip_slight_steep",
                    "Legs at hip width & slightly bent — thighs angled steeply downwards",
                    "The legs are at hip width and slightly bent, with the thighs angled steeply downwards.",
                ),
                (
                    "perch_knee_apart_slight_steep",
                    "Legs spread apart & slightly bent — thighs angled steeply downwards and outward",
                    "The legs are spread apart and slightly bent, with the thighs angled steeply downwards and outward.",
                ),
            ])
        return templates

    templates = [
        (
            "perch_together_slight_vert",
            "Legs held together & slightly bent — thighs angled steeply downwards towards the ground, shins vertical (default)",
            "The legs are held together and slightly bent, with the thighs angled steeply downwards towards the ground and the shins vertical__TOE_PROP__.",
        ),
        (
            "perch_together_mod_vert",
            "Legs held together & moderately bent — thighs angled steeply downwards towards the ground, shins vertical",
            "The legs are held together and moderately bent, with the thighs angled steeply downwards towards the ground and the shins vertical__TOE_PROP__.",
        ),
        (
            "perch_together_slight_bwd",
            "Legs held together & slightly bent — thighs angled steeply downwards towards the ground, shins angled backward",
            "The legs are held together and slightly bent, with the thighs angled steeply downwards towards the ground and the shins angled backward__TOE_PROP__.",
        ),
        (
            "perch_together_mod_bwd",
            "Legs held together & moderately bent — thighs angled steeply downwards towards the ground, shins angled backward",
            "The legs are held together and moderately bent, with the thighs angled steeply downwards towards the ground and the shins angled backward__TOE_PROP__.",
        ),
        (
            "perch_together_slight_fwd",
            "Legs held together & slightly bent — thighs angled steeply downwards towards the ground, shins angled forward",
            "The legs are held together and slightly bent, with the thighs angled steeply downwards towards the ground and the shins angled forward__TOE_PROP__.",
        ),
        (
            "perch_together_mod_fwd",
            "Legs held together & moderately bent — thighs angled steeply downwards towards the ground, shins angled forward",
            "The legs are held together and moderately bent, with the thighs angled steeply downwards towards the ground and the shins angled forward__TOE_PROP__.",
        ),
        (
            "perch_together_straight",
            "Legs held together & straight — thighs angled steeply downwards towards the ground",
            "The legs are held together and straight, with the thighs angled steeply downwards towards the ground__TOE_PROP__.",
        ),
        (
            "perch_together_down_vert",
            "Legs held together & slightly bent — thighs angled downwards towards the ground, shins vertical",
            "The legs are held together and slightly bent, with the thighs angled downwards towards the ground and the shins vertical__TOE_PROP__.",
        ),
    ]
    if not flush_side:
        templates.extend([
            (
                "perch_together_slight_splayed",
                "Legs held together & slightly bent — thighs angled steeply downwards towards the ground, shins splayed slightly outward",
                "The legs are held together and slightly bent, with the thighs angled steeply downwards towards the ground and the shins splayed slightly outward__TOE_PROP__.",
            ),
            (
                "perch_together_mod_splayed",
                "Legs held together & moderately bent — thighs angled steeply downwards towards the ground, shins splayed slightly outward",
                "The legs are held together and moderately bent, with the thighs angled steeply downwards towards the ground and the shins splayed slightly outward__TOE_PROP__.",
            ),
            (
                "perch_hip_slight_vert",
                "Legs at hip width & slightly bent — thighs angled steeply downwards towards the ground, shins vertical",
                "The legs are at hip width and slightly bent, with the thighs angled steeply downwards towards the ground and the shins vertical__TOE_PROP__.",
            ),
            (
                "perch_hip_mod_vert",
                "Legs at hip width & moderately bent — thighs angled steeply downwards towards the ground, shins vertical",
                "The legs are at hip width and moderately bent, with the thighs angled steeply downwards towards the ground and the shins vertical__TOE_PROP__.",
            ),
            (
                "perch_hip_straight",
                "Legs at hip width & straight — thighs angled steeply downwards towards the ground",
                "The legs are at hip width and straight, with the thighs angled steeply downwards towards the ground__TOE_PROP__.",
            ),
            (
                "perch_apart_slight_vert",
                "Legs spread apart & slightly bent — thighs angled steeply downwards and outward, shins vertical",
                "The legs are spread apart and slightly bent, with the thighs angled steeply downwards and outward and the shins vertical__TOE_PROP__.",
            ),
            (
                "perch_apart_mod_vert",
                "Legs spread apart & moderately bent — thighs angled steeply downwards and outward, shins vertical",
                "The legs are spread apart and moderately bent, with the thighs angled steeply downwards and outward and the shins vertical__TOE_PROP__.",
            ),
            (
                "perch_apart_straight",
                "Legs spread apart & straight — thighs angled steeply downwards and outward",
                "The legs are spread apart and straight, with the thighs angled steeply downwards and outward__TOE_PROP__.",
            ),
        ])
    for leg1, leg2 in (pair_labels, pair_labels[::-1]):
        templates.append((
            f"perch_asym_{leg1}_bent_{leg2}_straight",
            f"Asymmetrical — {leg1} leg bent (shin vertical), {leg2} leg straight toward the ground",
            f"Asymmetrical; the {leg1} leg is bent at the knee with the thigh angled downwards and the shin vertical, while the {leg2} leg is straight with the thigh angled steeply downwards towards the ground__TOE_PROP__.",
        ))
    return templates


def _build_sitting_perch_sit_detail_node(state: dict) -> dict:
    templates = _sitting_perch_sit_templates(state)
    options = []
    for idx, (cid, label, _) in enumerate(templates):
        options.append({
            "id": "__silent_default__" if idx == 0 else cid,
            "label": label,
            "updates": {"sitting_perch_sit_choice": cid},
        })
    return {
        "id": "sitting_perch_sit_detail",
        "title": "Seated Perch-Sit — Leg Configuration",
        "prompt": "Select the perch-sit leg geometry (half-sitting, half-standing with a steep downward thigh slope):",
        "options": options,
    }


def _is_sitting_structured_legs_active(state: dict) -> bool:
    if state.get("root_posture") != "sitting":
        return False
    arch = state.get("pose_archetype", "")
    if arch == "sitting_l_tuck":
        return any(key in state for key in ("sitting_l_tuck_thigh_fold", "sitting_l_tuck_thigh_relation",
                                            "sitting_l_tuck_thigh_occlusion", "sitting_l_tuck_knee_bend",
                                            "sitting_l_tuck_shin_relation"))
    if arch == "sitting_half_tuck":
        return any(key in state for key in ("sitting_half_tuck_thigh_angle", "sitting_half_tuck_thigh_relation",
                                            "sitting_half_tuck_cross_depth", "sitting_half_tuck_thigh_occlusion",
                                            "sitting_half_tuck_knee_bend", "sitting_half_tuck_shin_angle",
                                            "sitting_half_tuck_shin_visibility"))
    if arch in ("sitting_thigh_lift", "sitting_spread", "sitting_splay_sit", "sitting_m_spread", "sitting_hip_sit", "sitting_perch_sit", "sitting_tilted_v"):
        return True
    if arch == "sitting_leg_lift" and state.get("sitting_leg_lift_v2"):
        return state.get("sitting_lift_count", "both") in ("both", "single")
    if arch == "sitting_rear_braced" and state.get("sitting_rear_braced_flow") and state.get("sitting_rear_braced_module") == "knee-pop":
        return True
    return False


def _effective_sitting_splay_thigh_spacing(state: dict) -> str:
    spacing = state.get("sitting_splay_thigh_spacing", "")
    if spacing:
        return spacing
    legacy = state.get("sitting_splay_thigh_attitude", "")
    chosen = state.get("sitting_splay_choice", "")
    if legacy == "hip_width_level" or "hip" in chosen:
        return "hip_width"
    if legacy == "unspecified":
        return "unspecified"
    return "together"


def _effective_sitting_splay_thigh_angle(state: dict) -> str:
    return state.get("sitting_splay_thigh_angle") or "level"


def _compile_sitting_splay_legs(state: dict, toe_str: str = "") -> str:
    asym = state.get("sitting_splay_mode") == "asymmetrical"
    vis = compute_visibility_flags(state)
    chosen = state.get("sitting_splay_choice", "")
    spacing = _effective_sitting_splay_thigh_spacing(state)
    angle = _effective_sitting_splay_thigh_angle(state)
    degree = state.get("sitting_splay_degree", "")
    if not degree and "wide" in chosen:  # legacy workspace migration
        degree = "sharp"
    amount = {"slight": "slightly", "moderate": "moderately", "sharp": "sharply"}.get(degree, "")
    pattern = state.get("sitting_splay_pattern", "") or ("lower_splayed" if "one_splayed_other_vert" in chosen else "both_splayed")
    splay_modifier = (amount + " ") if amount else ""

    if pattern == "lower_splayed":
        pair = get_leg_pair_labels(state)
        low = state.get("sitting_splay_side", "")
        other = pair[1] if low == pair[0] else pair[0] if low == pair[1] else ""
        shin_detail = (f"the {low} shin is splayed {splay_modifier}outward, while the {other} shin is vertical"
                       if low and other else f"one shin is splayed {splay_modifier}outward, while the other is vertical")
    elif pattern == "other_splayed":
        pair = get_leg_pair_labels(state)
        low = state.get("sitting_splay_side", "")
        other = pair[1] if low == pair[0] else pair[0] if low == pair[1] else ""
        shin_detail = (f"the {other} shin is splayed {splay_modifier}outward, while the {low} shin is vertical"
                       if low and other else f"the other shin is splayed {splay_modifier}outward, while one shin is vertical")
    elif pattern == "unseen" or not vis["knees_visible"]:
        shin_detail = ""
    else:
        shin_detail = f"the shins splayed {splay_modifier}outward"

    spacing_phrase = {"together": "held together", "loosely_together": "loosely held together", "hip_width": "at hip width", "apart": "spread apart"}.get(spacing, "")
    angle_phrase = {"level": "level", "upward": "angled upward", "downward": "angled downward"}.get(angle, "")
    thigh_phrase = " and ".join(part for part in (spacing_phrase, angle_phrase) if part)

    if asym:
        pair = get_leg_pair_labels(state)
        low = state.get("sitting_splay_side", "")
        if low in pair:
            other = pair[1] if low == pair[0] else pair[0]
            low_leg, other_leg = f"the {low} leg", f"the {other} leg"
            low_knee, other_knee = f"the {low} knee", f"the {other} knee"
        else:
            low, other = "one", "other"
            low_leg, other_leg = "one leg", "the other leg"
            low_knee, other_knee = "its knee", "the other knee"
        if vis["knees_visible"]:
            base = (f"Asymmetrical; {low_leg} is bent and turned inward lower than {other_leg}, "
                    f"with {low_knee} positioned just below {other_knee}")
        else:
            base = f"Asymmetrical; the {low} thigh is turned inward lower than the {other} thigh"
        details = []
        if thigh_phrase:
            details.append("the thighs " + thigh_phrase)
        if shin_detail:
            details.append(shin_detail)
        rotation = state.get("sitting_splay_knee_rotation", "neutral")
        if rotation in ("inward", "outward") and shin_detail:
            target = "knees of the splayed legs" if pattern == "both_splayed" else "knee of the splayed leg"
            details.append(f"the {target} are turned {rotation}" if target.startswith("knees") else f"the {target} is turned {rotation}")
        if details:
            base += ", with " + ", ".join(details[:-1]) + (" and " if len(details) > 1 else "") + details[-1]
    else:
        base = {
            "together": "The legs are held together and bent",
            "loosely_together": "The legs are loosely held together and bent",
            "hip_width": "The legs are at hip width and bent",
            "apart": "The legs are spread apart and bent",
        }.get(spacing, "The legs are bent")
        details = []
        if angle_phrase:
            details.append("the thighs " + angle_phrase)
        if shin_detail:
            details.append(shin_detail)
        if details:
            base += ", with " + " and ".join(details)
    if toe_str:
        base += toe_str
    return base + ("." if not base.endswith(".") else "")


def _compile_tilted_v_from_dimensions(state: dict, toe_str: str = "") -> str:
    """Build the complete Tilted V caption from independently selected dimensions."""
    vis = compute_visibility_flags(state)
    shins = vis["shins_visible"] and not _sitting_crossed_lower_legs_cropped(state)
    knees = vis["knees_visible"]
    surf = "ground" if state.get("sitting_surface_type", "floor") == "floor" else "raised surface"
    width = {"apart": "spread apart", "full": "spread fully apart"}.get(state.get("sitting_tilted_v_width", "wide"), "spread wide apart")
    up, _, _, low, _, _, crop_up, crop_low = _sitting_single_side_phrases(state, "sitting_tilted_v_side")
    direction = state.get("sitting_tilted_v_thigh_direction", "outward")
    pitch = "steeply upward" if state.get("sitting_tilted_v_thigh_pitch") == "steep_upward" else "upward"
    out = {"inline": "", "outward": " and outward", "sharply_outward": " and sharply outward"}.get(direction, " and outward")
    low_direction = state.get("sitting_tilted_v_lower_direction", "outward")
    low_out = {"inline": " straight ahead", "outward": " outward", "sharply_outward": " sharply outward"}.get(low_direction, " outward")
    fold = state.get("sitting_tilted_v_lower_fold", "level")
    if not knees:
        raised = f"{crop_up} angled {pitch}{out}"
        if fold == "folded":
            lower = f"{crop_low} tightly folded"
        elif fold == "sharp":
            lower = f"{crop_low} sharply bent"
        else:
            lower = f"{crop_low} level and angled{low_out}"
        return f"The legs are {width}, with {raised} and {lower}."
    if not shins:
        raised = f"{up} bent at the knee with the thigh angled {pitch}{out}"
        if fold == "folded":
            lower = f"{low} tightly folded"
        elif fold == "sharp":
            lower = f"{low} sharply bent at the knee with the thigh level and angled{low_out}"
        else:
            lower = f"{low} bent at the knee with the thigh level and angled{low_out}"
        return f"The legs are {width}, with {raised}, and {lower}."
    shin = {"vertical": "the shin vertical", "forward": "the shin angled forward", "backward": "the shin angled backward"}.get(state.get("sitting_tilted_v_shin_angle", "vertical"), "the shin vertical")
    raised = f"{up} bent at the knee with the thigh angled {pitch}{out} and {shin}{toe_str}"
    if fold == "folded":
        lower = f"{low} tightly folded along the {surf} and angled{low_out}, with the shin tucked under the thigh"
    elif fold == "sharp":
            lower = f"{low} sharply bent at the knee with the thigh level and angled{low_out} and the shin level along the {surf}"
    else:
        lower = f"{low} bent at the knee with the thigh level and angled{low_out} and the shin level along the {surf}"
    return f"The legs are {width}, with {raised}, and {lower}."


def _compile_sitting_structured_legs(state: dict, toe_str: str = "") -> str:
    arch = state.get("pose_archetype", "")
    if arch == "sitting_l_tuck" and any(key in state for key in (
            "sitting_l_tuck_thigh_fold", "sitting_l_tuck_thigh_relation", "sitting_l_tuck_thigh_occlusion",
            "sitting_l_tuck_knee_bend", "sitting_l_tuck_shin_relation")):
        return _compile_sitting_l_tuck_dimensions(state)
    if arch == "sitting_tilted_v":
        return _compile_tilted_v_from_dimensions(state, toe_str)
    if arch == "sitting_thigh_lift":
        if any(key in state for key in ("sitting_thigh_lift_spacing", "sitting_thigh_lift_angle", "sitting_thigh_lift_direction", "sitting_thigh_lift_bend", "sitting_thigh_lift_shin", "sitting_thigh_lift_other_leg", "sitting_thigh_lift_other_thigh")):
            return _compile_sitting_thigh_lift_dimensions(state, toe_str).rstrip(".") + _compile_sitting_thigh_lift_cross(state) + "."
        templates = _sitting_thigh_lift_templates(state)
        chosen = state.get("sitting_thigh_lift_choice", "")
    elif arch == "sitting_leg_lift":
        return _compile_sitting_leg_lift_dimensions(state)
    elif arch == "sitting_spread":
        if any(key in state for key in ("sitting_spread_width", "sitting_spread_thigh_pitch", "sitting_spread_thigh_abduction", "sitting_spread_bend", "sitting_spread_shin")):
            return _compile_sitting_spread_dimensions(state, toe_str)
        templates = _sitting_spread_templates(state)
        chosen = state.get("sitting_spread_choice", "")
    elif arch == "sitting_splay_sit":
        templates = []
        chosen = state.get("sitting_splay_choice", "")
    elif arch == "sitting_m_spread":
        if any(key in state for key in ("sitting_m_spread_thigh_pitch", "sitting_m_spread_thigh_abduction",
                                        "sitting_m_spread_bend", "sitting_m_spread_shin")):
            return _compile_sitting_m_spread_dimensions(state, toe_str)
        templates = _sitting_m_spread_templates(state)
        chosen = state.get("sitting_m_spread_choice", "")
    elif arch == "sitting_hip_sit":
        templates = _sitting_hip_sit_templates(state)
        chosen = state.get("sitting_hip_sit_choice", "")
    elif arch == "sitting_perch_sit":
        templates = _sitting_perch_sit_templates(state)
        chosen = state.get("sitting_perch_sit_choice", "")
    else:
        templates = _sitting_knee_pop_templates(state)
        chosen = state.get("sitting_knee_pop_choice", "")
    if arch == "sitting_splay_sit":
        return _compile_sitting_splay_legs(state, toe_str)
    if arch == "sitting_half_tuck":
        return _compile_sitting_half_tuck_legs(state)
    clause = next((c for cid, _, c in templates if cid == chosen), templates[0][2])
    clause = clause.replace("__TOE_PROP__", toe_str)
    if arch == "sitting_thigh_lift":
        clause = clause.rstrip(".") + _compile_sitting_thigh_lift_cross(state) + "."
    return clause


def _raw_sitting_leg_entry(state: dict, phase3_fn=None) -> str:
    if phase3_fn is None:
        phase3_fn = _resolve_post_leg_phase3_entry
    if _is_leg_config_omitted(state):
        return phase3_fn(state)
    arch = state.get("pose_archetype", "")
    if arch == "sitting_crossed":
        return "sitting_crossed_over_leg"
    if arch == "sitting_rear_braced" and state.get("sitting_rear_braced_flow") and state.get("sitting_rear_braced_module") == "knee-pop":
        return "sitting_knee_pop_side"
    if arch == "sitting_l_tuck":
        return "sitting_l_tuck_thigh_fold"
    if arch == "sitting_half_tuck":
        return "sitting_half_tuck_thigh_angle"
    if arch == "sitting_spread":
        return "sitting_spread_width"
    if arch == "sitting_splay_sit":
        return "sitting_splay_mode"
    if arch == "sitting_m_spread":
        return "sitting_m_spread_width"
    if arch == "sitting_hip_sit":
        return "sitting_hip_sit_detail"
    if arch == "sitting_perch_sit":
        return "sitting_perch_sit_detail"
    if arch == "sitting_tilted_v":
        return "sitting_tilted_v_side"
    if arch == "sitting_thigh_lift" or (arch == "sitting_leg_lift" and state.get("sitting_leg_lift_v2")):
        return "sitting_lift_count"
    return "sitting_leg_details"


def _needs_pelvis_leg_regime(state: dict) -> bool:
    if _is_leg_config_omitted(state):
        return False
    if state.get("_silenced_camera_azimuth", False):
        return False
    if not _is_longitudinal_or_broadside_azimuth(state.get("camera_azimuth", "")):
        return False
    root = state.get("root_posture", "standing")
    if root == "sitting":
        arch = state.get("pose_archetype", "")
        if arch in (
            "sitting_perch_sit",
            "sitting_hip_sit",
            "sitting_l_tuck",
            "sitting_half_tuck",
            "sitting_side_tuck",
            "sitting_butterfly",
            "sitting_straddle_sit",
        ):
            return False
        if arch == "sitting_spread" and not compute_visibility_flags(state)["knees_visible"]:
            return False
        if arch == "sitting_leg_lift" and not state.get("sitting_leg_lift_v2"):
            return False
        return True
    if root == "lying_on_back":
        if state.get("pose_archetype") == "supine_butterfly":
            return False
        return True
    if root == "lying_on_stomach":
        return True
    return False


def _build_pelvis_leg_regime_node(state: dict) -> dict:
    non_stacked_mode = _non_stacked_leg_anchor_mode(state)
    ns_pair = "left / right" if non_stacked_mode == "left_right" else "near / far"
    side_default = _has_camera_side_qualifier(state)
    if side_default:
        options = [
            {
                "id": "__silent_default__",
                "label": "Pelvis on its side — use upper / lower leg (matches anterior/posterior side view)",
                "updates": {"pelvis_side_stack": True},
            },
            {
                "id": "unstacked_pelvis",
                "label": f"Unstacked / symmetrical pelvis — use {ns_pair} leg",
                "updates": {"pelvis_side_stack": False},
            },
        ]
    else:
        options = [
            {
                "id": "__silent_default__",
                "label": f"Unstacked / symmetrical pelvis — use {ns_pair} leg",
                "updates": {"pelvis_side_stack": False},
            },
            {
                "id": "side_stacked_upper_lower",
                "label": "Pelvis on its side — use upper / lower leg (one hip stacked above the other)",
                "updates": {"pelvis_side_stack": True},
            },
        ]
    return {
        "id": "pelvis_leg_regime",
        "title": "Pelvis Stack & Leg Identification Regime",
        "prompt": "In longitudinal views of semi-reclined and reclined poses, is the pelvis rolled/stacked onto its side (upper / lower leg) or unstacked?",
        "options": options,
    }


def _resolve_sitting_post_surface_leg_entry(state: dict, phase3_fn=None) -> str:
    if phase3_fn is None:
        phase3_fn = _resolve_post_leg_phase3_entry
    if _is_leg_config_omitted(state):
        return phase3_fn(state)
    if _needs_pelvis_leg_regime(state):
        return "pelvis_leg_regime"
    return _raw_sitting_leg_entry(state, phase3_fn)


_SITTING_KNEE_ROTATION_ARCHETYPES = (
    "sitting_standard",
    "sitting_perch_sit",
    "sitting_rear_braced",
    "sitting_thigh_lift",
    "sitting_leg_lift",
    "sitting_spread",
    "sitting_m_spread",
    "sitting_ledge_sit",
)

_SITTING_KNEE_ROTATION_RESET = {
    "sitting_knee_rot_inward": "none",
    "sitting_knee_rot_outward": "none",
    "sitting_knee_rot_tier": "",
}

_SITTING_KNEE_ROTATION_TIER_WORDS = {
    "slight": "slightly",
    "moderate": "moderately",
    "sharp": "sharply",
}


def _sitting_visible_knee_anchors(state: dict) -> list[str]:
    if state.get("root_posture") != "sitting":
        return []
    if _is_leg_config_omitted(state) or state.get("_silenced_leg_config", False):
        return []
    if not compute_visibility_flags(state)["knees_visible"]:
        return []
    hidden = _secondary_hidden_leg_parts(state, "knee")
    return [a for a in get_leg_pair_labels(state) if a not in hidden]


def _sitting_clause_occludes_knees(state: dict) -> bool:
    if _is_sitting_structured_legs_active(state):
        return False
    clause = (state.get("sitting_leg_clause") or "").strip()
    if not clause:
        return False
    side = r"(?:left|right|near|far|upper|lower)"
    if re.fullmatch(rf"The {side} thigh is [^.]+?\.", clause):
        return True
    if re.fullmatch(rf"The {side} leg is angled [^.]+?, with the thigh level\.", clause):
        return True
    if re.fullmatch(r"The legs are (?:held together|loosely held together|at hip width|spread (?:wide |fully )?apart), with the thighs [^.]+?\.", clause):
        return True
    if re.fullmatch(rf"The legs are staggered, with the {side} leg positioned forward, the {side} thigh [^.]+? and the {side} thigh level\.", clause):
        return True
    return False


def _sitting_knee_rotation_eligible(state: dict) -> bool:
    arch = state.get("pose_archetype", "sitting_standard")
    if arch not in _SITTING_KNEE_ROTATION_ARCHETYPES:
        return False
    if arch == "sitting_spread" and state.get("sitting_spread_choice") in ("spread_full_straight", "spread_wide_straight"):
        return False
    if arch == "sitting_perch_sit" and state.get("sitting_perch_sit_choice") in (
        "perch_together_straight",
        "perch_hip_straight",
        "perch_apart_straight",
        "perch_knee_together_straight_steep",
    ):
        return False
    if state.get("sitting_crossed_flow") or _is_sitting_crossed_active(state) or bool(state.get("crossed_legs_modifier")):
        return False
    if not _sitting_visible_knee_anchors(state):
        return False
    if _sitting_clause_occludes_knees(state):
        return False
    return True


def _sitting_has_knee_rotation(state: dict) -> bool:
    return (
        state.get("sitting_knee_rot_inward", "none") != "none"
        or state.get("sitting_knee_rot_outward", "none") != "none"
    )


def _resolve_sitting_post_leg_entry(state: dict, phase3_fn=None) -> str:
    if phase3_fn is None:
        phase3_fn = _resolve_post_leg_phase3_entry
    if _sitting_knee_rotation_eligible(state):
        return "sitting_knee_rotation"
    if _sitting_stagger_eligible(state):
        return "sitting_stagger"
    if _sitting_foot_stance_eligible(state):
        return "sitting_foot_stance"
    return phase3_fn(state)


def _build_sitting_knee_rotation_node(state: dict) -> dict:
    anchors = _sitting_visible_knee_anchors(state)
    if not anchors:
        anchors = list(get_leg_pair_labels(state))
    both_available = len(anchors) >= 2 and not is_flush_side_view(state)
    options = [
        {
            "id": "__silent_default__",
            "label": "Neutral — no inward or outward knee rotation (silent default)",
            "updates": {
                "sitting_knee_rot_inward": "none",
                "sitting_knee_rot_outward": "none",
                "sitting_knee_rot_tier": "",
            },
        }
    ]
    if both_available:
        options.append({
            "id": "knee_rot_both_inward",
            "label": "Both knees rotated inward",
            "updates": {
                "sitting_knee_rot_inward": "both",
                "sitting_knee_rot_outward": "none",
                "sitting_knee_rot_tier": "moderate",
            },
        })
    for leg in anchors:
        options.append({
            "id": f"knee_rot_inward_{leg}",
            "label": f"{leg.capitalize()} knee rotated inward",
            "leg_side": LEG_SIDE_CLASSES[leg],
            "updates": {
                "sitting_knee_rot_inward": leg,
                "sitting_knee_rot_outward": "none",
                "sitting_knee_rot_tier": "moderate",
            },
        })
    if len(anchors) >= 2:
        options.append({
            "id": "knee_rot_inward_unspecified",
            "label": "One knee rotated inward (side unspecified)",
            "updates": {
                "sitting_knee_rot_inward": "unspecified",
                "sitting_knee_rot_outward": "none",
                "sitting_knee_rot_tier": "moderate",
            },
        })
    if both_available:
        options.append({
            "id": "knee_rot_both_outward",
            "label": "Both knees rotated outward",
            "updates": {
                "sitting_knee_rot_inward": "none",
                "sitting_knee_rot_outward": "both",
                "sitting_knee_rot_tier": "moderate",
            },
        })
    for leg in anchors:
        options.append({
            "id": f"knee_rot_outward_{leg}",
            "label": f"{leg.capitalize()} knee rotated outward",
            "leg_side": LEG_SIDE_CLASSES[leg],
            "updates": {
                "sitting_knee_rot_inward": "none",
                "sitting_knee_rot_outward": leg,
                "sitting_knee_rot_tier": "moderate",
            },
        })
    if len(anchors) >= 2:
        options.append({
            "id": "knee_rot_outward_unspecified",
            "label": "One knee rotated outward (side unspecified)",
            "updates": {
                "sitting_knee_rot_inward": "none",
                "sitting_knee_rot_outward": "unspecified",
                "sitting_knee_rot_tier": "moderate",
            },
        })
    if both_available:
        for in_leg, out_leg in ((anchors[0], anchors[1]), (anchors[1], anchors[0])):
            options.append({
                "id": f"knee_rot_inward_{in_leg}_outward_{out_leg}",
                "label": f"{in_leg.capitalize()} knee rotated inward, {out_leg} knee rotated outward",
                "leg_side": LEG_SIDE_CLASSES[in_leg],
                "updates": {
                    "sitting_knee_rot_inward": in_leg,
                    "sitting_knee_rot_outward": out_leg,
                    "sitting_knee_rot_tier": "moderate",
                },
            })
    return {
        "id": "sitting_knee_rotation",
        "title": "Sitting — Knee Rotation",
        "prompt": "Are one or both knees rotated inward or outward? Neutral knees are silent.",
        "options": options,
    }


def _build_sitting_knee_rotation_tier_node(state: dict) -> dict:
    inw = state.get("sitting_knee_rot_inward", "none")
    outw = state.get("sitting_knee_rot_outward", "none")
    if inw != "none" and outw == "none":
        dir_hint = "inward"
    elif outw != "none" and inw == "none":
        dir_hint = "outward"
    else:
        dir_hint = "inward / outward"
    return {
        "id": "sitting_knee_rotation_tier",
        "title": "Sitting — Knee Rotation Degree",
        "prompt": "Choose the knee rotation tier (if both knees are rotated, the selected tier applies to both):",
        "options": [
            {
                "id": "__silent_default__",
                "label": f"Rotated moderately — default ('rotated moderately {dir_hint}')",
                "updates": {"sitting_knee_rot_tier": "moderate"},
            },
            {
                "id": "knee_rot_tier_slight",
                "label": f"Rotated slightly ('rotated slightly {dir_hint}')",
                "updates": {"sitting_knee_rot_tier": "slight"},
            },
            {
                "id": "knee_rot_tier_sharp",
                "label": f"Rotated sharply ('rotated sharply {dir_hint}')",
                "updates": {"sitting_knee_rot_tier": "sharp"},
            },
        ],
    }


def _append_sitting_knee_rotation(state: dict, clause: str) -> str:
    if not _sitting_knee_rotation_eligible(state) or not _sitting_has_knee_rotation(state):
        return clause
    anchors = _sitting_visible_knee_anchors(state)
    if not anchors:
        return clause
    tier_word = _SITTING_KNEE_ROTATION_TIER_WORDS.get(
        state.get("sitting_knee_rot_tier") or "moderate",
        "moderately",
    )
    inw = state.get("sitting_knee_rot_inward", "none")
    outw = state.get("sitting_knee_rot_outward", "none")

    def _subject(target: str) -> str:
        if target == "both":
            return "the knees" if len(anchors) >= 2 else f"the {anchors[0]} knee"
        if target in anchors:
            return f"the {target} knee"
        return "one knee"

    if inw != "none" and outw != "none":
        if inw in anchors and outw in anchors and inw != outw:
            detail = f"the {inw} knee rotated {tier_word} inward and the {outw} knee rotated {tier_word} outward"
        else:
            detail = f"one knee rotated {tier_word} inward and the other knee rotated {tier_word} outward"
    elif inw != "none":
        detail = f"{_subject(inw)} rotated {tier_word} inward"
    elif outw != "none":
        detail = f"{_subject(outw)} rotated {tier_word} outward"
    else:
        return clause
    return _coordinate_leg_with_clause(clause, detail)


_SITTING_FOOT_STANCE_SIMPLE_CLAUSES = {
    "none": "",
    "together": ", with the feet together",
    "close": ", with the feet close together",
    "touching": ", with the feet touching",
    "in_a_line": ", with the feet in a line",
    "hip_width": ", with the feet at hip width",
    "wide": ", with the feet wide apart",
}

_SITTING_FOOT_STAGGER_WORDS = {
    "stagger_slight": "slightly staggered",
    "stagger": "staggered",
    "stagger_wide": "widely staggered",
}

_SITTING_LOWER_CROSS_TIER_ADVERBS = {
    "partial": "partially ",
    "moderate": "moderately ",
    "deep": "deeply ",
}


def _sitting_both_feet_visible(state: dict) -> bool:
    return _sitting_tilted_v_feet_visible(state)


def _sitting_feet_or_ankle_up_visible(state: dict) -> bool:
    """Seated front-to-back stagger is visible in feet shots and ankle-up / feet-cropped shots."""
    vis = compute_visibility_flags(state)
    if vis["legs_visible"] == "none" or not vis["shins_visible"]:
        return False
    if _sitting_crossed_lower_legs_cropped(state) or state.get("_seated_shin_omitted", False):
        return False
    if any(
        region == "legs"
        and level in ("hip", "thigh", "knee")
        and count in ("one", "both", "left", "right", "near", "far", "lower", "upper")
        for region, count, level, _ in _secondary_details(state)
    ):
        return False
    if vis["feet_visible"]:
        return True
    framing = state.get("primary_framing", "Full-body framing")
    if framing in ("Ankle-up framing", "Ankle-cropped framing"):
        return True
    if framing in (
        "Full-body framing",
        "Foreshortened framing",
        "Foreshortened full-body framing",
        "Lower-body framing",
    ) or (
        framing in ("Waist-up framing", "Waist-cropped framing")
        and state.get("waist_crop_direction") == "lower_body_only"
    ):
        return True
    return False


def _sitting_stagger_eligible(state: dict) -> bool:
    if state.get("root_posture") != "sitting":
        return False
    if _is_leg_config_omitted(state) or state.get("_silenced_leg_config", False):
        return False
    arch = state.get("pose_archetype", "sitting_standard")
    if arch == "sitting_leg_lift":
        return bool(state.get("sitting_leg_lift_v2")) and state.get("sitting_lift_count", "both") == "both"
    if not _sitting_feet_or_ankle_up_visible(state):
        return False
    if arch in (
        "sitting_crossed",
        "sitting_high_cross",
        "sitting_butterfly",
        "sitting_half_butterfly",
        "sitting_tilted_v",
        "sitting_straddle_sit",
        "sitting_glute_shelf",
        "sitting_straddling",
        "straddling",
        "sitting_thigh_lift",
    ):
        return False
    if arch == "sitting_rear_braced" and state.get("sitting_rear_braced_flow") and state.get("sitting_rear_braced_module") == "knee-pop":
        return False
    if state.get("sitting_crossed_flow") or _is_sitting_crossed_active(state) or bool(state.get("crossed_legs_modifier")):
        return False
    base_clause = (
        _compile_sitting_structured_legs(state, "")
        if _is_sitting_structured_legs_active(state)
        else (state.get("sitting_leg_clause") or "")
    ).strip()
    if re.match(r"^The (?:left|right|near|far|upper|lower) (?:leg|thigh) is\b", base_clause):
        return False
    if re.search(r"\b(?:staggered|feet|ankles)\b", base_clause):
        return False
    if re.search(r"\btightly folded\b|\btucked under the thigh\b", base_clause):
        return False
    return True


def _build_sitting_stagger_node(state: dict) -> dict:
    shin_lift = state.get("pose_archetype") == "sitting_leg_lift" and state.get("sitting_lift_count", "both") == "both"
    choices = [
        {
            "id": "__silent_default__",
            "label": "Level — double shin lift (no stagger)" if shin_lift else "Aligned — silent default (no stagger described)",
            "updates": {"sitting_stagger_tier": "", "sitting_stagger_side": ""},
        }
    ]
    for tier, label in _STANDING_STAGGER_LABELS.items():
        choices.append({
            "id": "stagger_" + tier,
            "label": (label.capitalize() + " — staggered shin lift") if shin_lift else label.capitalize(),
            "updates": {"sitting_stagger_tier": tier, "sitting_stagger_side": ""},
        })
    return {
        "id": "sitting_stagger",
        "title": "Shin-Lift — Double or Staggered" if shin_lift else "Sitting — Front-to-Back Stagger",
        "prompt": "Are the two raised shins level with each other or staggered front-to-back?" if shin_lift else "Choose the front-to-back separation independently of lateral foot placement; select the forward leg next.",
        "options": choices,
    }


def _build_sitting_stagger_side_node(state: dict) -> dict:
    shin_lift = state.get("pose_archetype") == "sitting_leg_lift" and state.get("sitting_lift_count", "both") == "both"
    unit = "shin" if shin_lift else "leg"
    anchors = get_leg_pair_labels(state)
    options = [
        {
            "id": "__silent_default__",
            "label": f"Unspecified — leave the forward {unit} unnamed",
            "stagger_side_context": [state.get("sitting_stagger_tier")],
            "updates": {"sitting_stagger_side": "unspecified"},
        }
    ]
    for side in anchors:
        options.append({
            "id": "stagger_side_" + side,
            "label": side.capitalize() + f" {unit} forward",
            "leg_side": LEG_SIDE_CLASSES[side],
            "stagger_side_context": [state.get("sitting_stagger_tier")],
            "updates": {"sitting_stagger_side": side},
        })
    return {
        "id": "sitting_stagger_side",
        "title": "Shin-Lift — Forward Shin" if shin_lift else "Sitting — Forward Leg",
        "prompt": "Which shin is positioned forward?" if shin_lift else "Choose which leg is forward, or leave its side unspecified.",
        "options": options,
    }


def _add_sitting_stagger(state: dict, clause: str) -> str:
    tier = state.get("sitting_stagger_tier", "")
    side = state.get("sitting_stagger_side", "")
    if state.get("pose_archetype") == "sitting_leg_lift":
        return clause
    if not _sitting_stagger_eligible(state) or tier not in _STANDING_STAGGER_LABELS:
        return clause
    if side not in (*get_leg_pair_labels(state), "unspecified"):
        return clause
    subject = "one leg" if side == "unspecified" else f"the {side} leg"
    return clause.rstrip(".") + f". The legs are in a {_STANDING_STAGGER_LABELS[tier]}, with {subject} positioned forward."


def _sitting_shin_cross_eligible(state: dict) -> bool:
    if state.get("root_posture") != "sitting":
        return False
    if _is_leg_config_omitted(state) or state.get("_silenced_leg_config", False):
        return False
    if not _sitting_feet_or_ankle_up_visible(state):
        return False
    arch = state.get("pose_archetype", "sitting_standard")
    if arch in (
        "sitting_crossed",
        "sitting_high_cross",
        "sitting_butterfly",
        "sitting_half_butterfly",
        "sitting_tilted_v",
        "sitting_straddle_sit",
        "sitting_glute_shelf",
        "sitting_straddling",
        "straddling",
    ):
        return False
    if arch == "sitting_rear_braced" and state.get("sitting_rear_braced_flow") and state.get("sitting_rear_braced_module") == "knee-pop":
        return False
    if arch in ("sitting_thigh_lift", "sitting_leg_lift") and state.get("sitting_lift_count", "both") != "both":
        return False
    if state.get("sitting_crossed_flow") or _is_sitting_crossed_active(state) or bool(state.get("crossed_legs_modifier")):
        return False
    base_clause = (
        _compile_sitting_structured_legs(state, "")
        if _is_sitting_structured_legs_active(state)
        else (state.get("sitting_leg_clause") or "")
    ).strip()
    if re.match(r"^The (?:left|right|near|far|upper|lower) (?:leg|thigh) is\b", base_clause):
        return False
    if re.search(r"\b(?:feet|ankles)\b", base_clause):
        return False
    if re.search(r"\btightly folded\b|\btucked under the thigh\b", base_clause):
        return False
    return True


def _sitting_both_feet_stance_eligible(state: dict) -> bool:
    if state.get("root_posture") != "sitting":
        return False
    if _is_leg_config_omitted(state) or state.get("_silenced_leg_config", False):
        return False
    if not _sitting_both_feet_visible(state):
        return False
    arch = state.get("pose_archetype", "sitting_standard")
    if arch in (
        "sitting_crossed",
        "sitting_high_cross",
        "sitting_butterfly",
        "sitting_straddle_sit",
        "sitting_glute_shelf",
        "sitting_straddling",
        "straddling",
    ):
        return False
    if state.get("sitting_crossed_flow") or _is_sitting_crossed_active(state):
        return False
    if not _is_sitting_structured_legs_active(state):
        if state.get("crossed_legs_modifier"):
            return False
        clause = (state.get("sitting_leg_clause") or "").strip()
        if state.get("_seated_shin_omitted") and not re.search(r"\bankles\b", clause):
            return False
        if re.match(r"^The (?:left|right|near|far|upper|lower) (?:leg|thigh) is\b", clause):
            return False
        if re.search(r"\b(?:feet|ankles)\b", clause):
            return False
    return True


def _sitting_foot_stance_eligible(state: dict) -> bool:
    return _sitting_both_feet_stance_eligible(state) or _sitting_shin_cross_eligible(state)


def _sitting_foot_needs_lower_cross_tier(state: dict) -> bool:
    return state.get("sitting_foot_stance") in ("crossed_shins", "crossed_ankles")


def _sitting_foot_needs_side(state: dict) -> bool:
    stance = state.get("sitting_foot_stance")
    if stance in ("crossed_shins", "crossed_ankles"):
        return state.get("sitting_lower_cross_tier") != "soft_press"
    return stance in ("stagger_slight", "stagger", "stagger_wide")


def _build_sitting_foot_stance_node(state: dict) -> dict:
    both_feet = _sitting_both_feet_stance_eligible(state)
    shin_cross_ok = _sitting_shin_cross_eligible(state)
    reset_cross = {"sitting_foot_side": "", "sitting_lower_cross_tier": ""}
    if not both_feet:
        return {
            "id": "sitting_foot_stance",
            "title": "Sitting — Shin Cross",
            "prompt": "Select whether the visible shins are crossed (leg description only; independent of shin orientation):",
            "options": [
                {
                    "id": "__silent_default__",
                    "label": "Uncrossed shins (silent default — no added shin-cross clause)",
                    "updates": {"sitting_foot_stance": "none", **reset_cross},
                },
                {
                    "id": "sit_feet_crossed_shins",
                    "label": "Crossed at the shins (', [tier] crossed at the shins' — leg description only; choose cross tier & over-shin next)",
                    "updates": {"sitting_foot_stance": "crossed_shins", "sitting_lower_cross_tier": ""},
                },
            ],
        }
    options = [
        {
            "id": "__silent_default__",
            "label": "Unspecified / standard foot placement (silent default — no added foot clause)",
            "updates": {"sitting_foot_stance": "none", **reset_cross},
        },
        {
            "id": "sit_feet_together",
            "label": "Feet together (', with the feet together')",
            "updates": {"sitting_foot_stance": "together", **reset_cross},
        },
        {
            "id": "sit_feet_close",
            "label": "Feet close together (', with the feet close together')",
            "updates": {"sitting_foot_stance": "close", **reset_cross},
        },
        {
            "id": "sit_feet_touching",
            "label": "Feet touching (', with the feet touching')",
            "updates": {"sitting_foot_stance": "touching", **reset_cross},
        },
        {
            "id": "sit_feet_in_a_line",
            "label": "Feet in a line — single file (', with the feet in a line')",
            "updates": {"sitting_foot_stance": "in_a_line", **reset_cross},
        },
        {
            "id": "sit_feet_hip",
            "label": "Feet at hip width (', with the feet at hip width')",
            "updates": {"sitting_foot_stance": "hip_width", **reset_cross},
        },
        {
            "id": "sit_feet_wide",
            "label": "Feet wide apart (', with the feet wide apart')",
            "updates": {"sitting_foot_stance": "wide", **reset_cross},
        },
        {
            "id": "sit_feet_stagger_slight",
            "label": "Feet slightly staggered (choose forward foot next)",
            "updates": {"sitting_foot_stance": "stagger_slight", "sitting_lower_cross_tier": ""},
            "legacy_sitting_foot_stagger": True,
        },
        {
            "id": "sit_feet_stagger",
            "label": "Feet staggered (choose forward foot next)",
            "updates": {"sitting_foot_stance": "stagger", "sitting_lower_cross_tier": ""},
            "legacy_sitting_foot_stagger": True,
        },
        {
            "id": "sit_feet_stagger_wide",
            "label": "Feet widely staggered (choose forward foot next)",
            "updates": {"sitting_foot_stance": "stagger_wide", "sitting_lower_cross_tier": ""},
            "legacy_sitting_foot_stagger": True,
        },
    ]
    if shin_cross_ok:
        options.append({
            "id": "sit_feet_crossed_shins",
            "label": "Crossed at the shins (', [tier] crossed at the shins' — leg description only; choose cross tier & over-shin next)",
            "updates": {"sitting_foot_stance": "crossed_shins", "sitting_lower_cross_tier": ""},
        })
    options.append({
        "id": "sit_feet_crossed_ankles",
        "label": "Crossed at the ankles (', [tier] crossed at the ankles' — leg description only; choose cross tier & over-ankle next)",
        "updates": {"sitting_foot_stance": "crossed_ankles", "sitting_lower_cross_tier": ""},
    })
    return {
        "id": "sitting_foot_stance",
        "title": "Sitting — Foot Spacing, Single File & Shin / Ankle Cross",
        "prompt": "Select any visible foot spacing, single-file alignment, shin cross, or ankle cross:",
        "options": options,
    }


def _build_sitting_lower_cross_tier_node(state: dict) -> dict:
    is_shins = state.get("sitting_foot_stance") == "crossed_shins"
    sg = "shin" if is_shins else "ankle"
    pl = "shins" if is_shins else "ankles"
    title_part = "Shin Cross" if is_shins else "Ankle Cross"
    return {
        "id": "sitting_lower_cross_tier",
        "title": f"Sitting {title_part} — Extent of Crossing",
        "prompt": f"Choose a soft {sg} press or grade how far the crossed {sg} overlaps the supporting {sg} (leg description only):",
        "options": [
            {
                "id": "__silent_default__",
                "label": f"Unspecified — do not grade the crossing (', crossed at the {pl}')",
                "cross_tier_context": [pl],
                "updates": {"sitting_lower_cross_tier": ""},
            },
            {
                "id": "cross_tier_soft_press",
                "label": f"Soft {sg} press — {pl} pressed gently together, not crossed (', with the {pl} pressed gently together')",
                "cross_tier_context": [pl],
                "updates": {"sitting_lower_cross_tier": "soft_press", "sitting_foot_side": ""},
            },
            {
                "id": "cross_tier_partial",
                "label": f"Partial cross — overlaps the supporting {sg} without reaching its centre (', partially crossed at the {pl}')",
                "cross_tier_context": [pl],
                "updates": {"sitting_lower_cross_tier": "partial"},
            },
            {
                "id": "cross_tier_moderate",
                "label": f"Moderate cross — reaches or passes the centre but not the outer edge of the supporting {sg} (', moderately crossed at the {pl}')",
                "cross_tier_context": [pl],
                "updates": {"sitting_lower_cross_tier": "moderate"},
            },
            {
                "id": "cross_tier_deep",
                "label": f"Deep cross — passes beyond the supporting {sg}'s outer edge (', deeply crossed at the {pl}')",
                "cross_tier_context": [pl],
                "updates": {"sitting_lower_cross_tier": "deep"},
            },
        ],
    }


def _build_sitting_foot_side_node(state: dict) -> dict:
    pair_labels = get_leg_pair_labels(state)
    stance = state.get("sitting_foot_stance")
    if stance in ("crossed_shins", "crossed_ankles"):
        is_shins = stance == "crossed_shins"
        sg = "shin" if is_shins else "ankle"
        pl = "shins" if is_shins else "ankles"
        options = [
            {
                "id": "__silent_default__",
                "label": f"Unspecified — leave the over-{sg} side unnamed",
                "updates": {"sitting_foot_side": "unspecified"},
            },
        ]
        for over_leg, under_leg in _crossed_leg_pairs(pair_labels):
            options.append({
                "id": f"sit_foot_side_{over_leg}",
                "label": f"{over_leg.capitalize()} {sg} crossed over {under_leg} {sg}",
                "leg_side": LEG_SIDE_CLASSES[over_leg],
                "updates": {"sitting_foot_side": over_leg},
            })
        return {
            "id": "sitting_foot_side",
            "title": f"Sitting — {'Shin' if is_shins else 'Ankle'} Cross Side",
            "prompt": f"Which {sg} is crossed over the other {sg} (or leave unspecified)?",
            "options": options,
        }

    leg1, leg2 = pair_labels
    return {
        "id": "sitting_foot_side",
        "title": "Sitting — Forward Staggered Foot",
        "prompt": "Which foot is positioned forward (or leave unspecified)?",
        "options": [
            {
                "id": "__silent_default__",
                "label": "Unspecified — leave the forward foot unnamed",
                "updates": {"sitting_foot_side": "unspecified"},
            },
            {
                "id": f"sit_foot_side_{leg1}",
                "label": f"{leg1.capitalize()} foot positioned forward",
                "leg_side": LEG_SIDE_CLASSES[leg1],
                "updates": {"sitting_foot_side": leg1},
            },
            {
                "id": f"sit_foot_side_{leg2}",
                "label": f"{leg2.capitalize()} foot positioned forward",
                "leg_side": LEG_SIDE_CLASSES[leg2],
                "updates": {"sitting_foot_side": leg2},
            },
        ],
    }


def _compile_sitting_foot_stance(state: dict) -> str:
    if not _sitting_foot_stance_eligible(state):
        return ""
    stance = state.get("sitting_foot_stance", "none")
    both_feet = _sitting_both_feet_stance_eligible(state)
    if stance in ("", "none") and both_feet and state.get("pose_archetype") == "sitting_tilted_v":
        legacy_tv = state.get("sitting_tilted_v_feet", "none")
        if legacy_tv in _SITTING_FOOT_STANCE_SIMPLE_CLAUSES and legacy_tv != "none":
            stance = legacy_tv
    if stance in _SITTING_FOOT_STANCE_SIMPLE_CLAUSES:
        return _SITTING_FOOT_STANCE_SIMPLE_CLAUSES[stance] if both_feet else ""
    if stance in _SITTING_FOOT_STAGGER_WORDS:
        if not both_feet:
            return ""
        if _sitting_stagger_eligible(state) and state.get("sitting_stagger_tier") in _STANDING_STAGGER_LABELS:
            return ""
        stagger_word = _SITTING_FOOT_STAGGER_WORDS[stance]
        side = state.get("sitting_foot_side", "")
        pair = get_leg_pair_labels(state)
        if side in pair:
            return f", with the feet {stagger_word} and the {side} foot positioned forward"
        return f", with the feet {stagger_word}"
    if stance == "crossed_shins":
        if not _sitting_shin_cross_eligible(state):
            return ""
        tier = state.get("sitting_lower_cross_tier", "")
        if tier == "soft_press":
            return ", with the shins pressed gently together"
        adv = _SITTING_LOWER_CROSS_TIER_ADVERBS.get(tier, "")
        side = state.get("sitting_foot_side", "")
        valid_pairs = dict(_crossed_leg_pairs(get_leg_pair_labels(state)))
        if side in valid_pairs:
            under = valid_pairs[side]
            return f", {adv}crossed at the shins with the {side} shin over the {under} shin"
        return f", {adv}crossed at the shins"
    if stance == "crossed_ankles":
        if not both_feet:
            return ""
        tier = state.get("sitting_lower_cross_tier", "")
        if tier == "soft_press":
            return ", with the ankles pressed gently together"
        adv = _SITTING_LOWER_CROSS_TIER_ADVERBS.get(tier, "")
        side = state.get("sitting_foot_side", "")
        valid_pairs = dict(_crossed_leg_pairs(get_leg_pair_labels(state)))
        if side in valid_pairs:
            under = valid_pairs[side]
            return f", {adv}crossed at the ankles with the {side} ankle over the {under} ankle"
        return f", {adv}crossed at the ankles"
    return ""


def _append_sitting_foot_stance(state: dict, clause: str) -> str:
    suffix = _compile_sitting_foot_stance(state)
    if not suffix:
        return clause
    if suffix.startswith(", with "):
        return _coordinate_leg_with_clause(clause, suffix[len(", with "):])
    return f"{clause.rstrip('.')}{suffix}."


def _build_sitting_l_tuck_thigh_fold_node(state: dict) -> dict:
    support = _sitting_crossed_surface_noun(state)
    return {"id": "sitting_l_tuck_thigh_fold", "title": "L-Tuck — Shared Thigh Fold",
            "prompt": "Choose one shared thigh fold for both thighs:", "options": [
        {"id": "ltuck_fold_slight", "label": f"Slightly folded upwards towards the pelvis, resting along the {support}", "updates": {"sitting_l_tuck_thigh_fold": "slightly_folded"}},
        {"id": "ltuck_fold_moderate", "label": "Moderately folded upwards and approximately perpendicular to the pelvis", "updates": {"sitting_l_tuck_thigh_fold": "moderately_folded"}},
        {"id": "ltuck_fold_drawn", "label": "Drawn upwards towards the torso", "updates": {"sitting_l_tuck_thigh_fold": "drawn_up"}},
    ]}


def _build_sitting_l_tuck_thigh_relation_node(state: dict) -> dict:
    return {"id": "sitting_l_tuck_thigh_relation", "title": "L-Tuck — Thigh Crossing",
            "prompt": "How far do the thighs cross?", "options": [
        {"id": "ltuck_cross_partial", "label": "Partially crossed", "updates": {
            "sitting_l_tuck_thigh_relation": "crossed", "sitting_l_tuck_cross_depth": "partial"}},
        {"id": "ltuck_cross_moderate", "label": "Moderately crossed", "updates": {
            "sitting_l_tuck_thigh_relation": "crossed", "sitting_l_tuck_cross_depth": "moderate"}},
        {"id": "ltuck_cross_deep", "label": "Deeply crossed", "updates": {
            "sitting_l_tuck_thigh_relation": "crossed", "sitting_l_tuck_cross_depth": "deep"}},
    ]}


def _build_sitting_l_tuck_cross_depth_node(state: dict) -> dict:
    return {"id": "sitting_l_tuck_cross_depth", "title": "L-Tuck — Thigh Cross Depth",
            "prompt": "How deeply do the thighs cross?", "options": [
        {"id": "ltuck_cross_partial", "label": "Partially crossed", "updates": {"sitting_l_tuck_cross_depth": "partial"}},
        {"id": "ltuck_cross_moderate", "label": "Moderately crossed", "updates": {"sitting_l_tuck_cross_depth": "moderate"}},
        {"id": "ltuck_cross_deep", "label": "Deeply crossed", "updates": {"sitting_l_tuck_cross_depth": "deep"}},
    ]}


def _build_sitting_l_tuck_thigh_occlusion_node(state: dict) -> dict:
    return {"id": "sitting_l_tuck_thigh_occlusion", "title": "L-Tuck — Thigh Occlusion",
            "prompt": "In the bottom-end view, how much are the thighs occluded?", "options": [
        {"id": "ltuck_thighs_partially_occluded", "label": "Thighs partially occluded", "updates": {"sitting_l_tuck_thigh_occlusion": "partially_occluded"}},
        {"id": "ltuck_thighs_fully_occluded", "label": "Thighs fully occluded", "updates": {"sitting_l_tuck_thigh_occlusion": "fully_occluded"}},
    ]}


def _build_sitting_l_tuck_knee_bend_node(state: dict) -> dict:
    return {"id": "sitting_l_tuck_knee_bend", "title": "L-Tuck — Shared Knee Bend",
            "prompt": "Choose the shared knee-bend tier:", "options": [
        {"id": "ltuck_knees_slight", "label": "Slightly bent", "updates": {"sitting_l_tuck_knee_bend": "slightly_bent"}},
        {"id": "ltuck_knees_moderate", "label": "Moderately bent", "updates": {"sitting_l_tuck_knee_bend": "moderately_bent"}},
        {"id": "ltuck_knees_sharp", "label": "Sharply bent", "updates": {"sitting_l_tuck_knee_bend": "sharply_bent"}},
    ]}


def _build_sitting_l_tuck_shin_relation_node(state: dict) -> dict:
    return {"id": "sitting_l_tuck_shin_relation", "title": "L-Tuck — Shin Alignment",
            "prompt": "Are the shins perfectly together?", "options": [
        {"id": "ltuck_shins_together", "label": "Perfectly together", "updates": {"sitting_l_tuck_shin_relation": "perfectly_together"}},
        {"id": "ltuck_shins_not_together", "label": "Not perfectly together", "updates": {"sitting_l_tuck_shin_relation": "not_perfectly_together"}},
    ]}


def _compile_sitting_l_tuck_dimensions(state: dict) -> str:
    support = _sitting_crossed_surface_noun(state)
    fold = {"slightly_folded": f"slightly folded upwards towards the pelvis, resting along the {support}",
            "moderately_folded": "moderately folded upwards and approximately perpendicular to the pelvis",
            "drawn_up": "drawn upwards towards the torso"}.get(
                state.get("sitting_l_tuck_thigh_fold", "moderately_folded"),
                "moderately folded upwards and approximately perpendicular to the pelvis")
    if state.get("sitting_l_tuck_thigh_relation") == "crossed":
        relation = {"partial": "partially crossed", "moderate": "moderately crossed", "deep": "deeply crossed"}.get(
            state.get("sitting_l_tuck_cross_depth", "moderate"), "moderately crossed")
    elif state.get("sitting_l_tuck_thigh_relation") == "stacked":
        relation = "stacked perfectly together"
    else:
        relation = ""
    occlusion = {"partially_occluded": "partially occluded", "fully_occluded": "fully occluded"}.get(
        state.get("sitting_l_tuck_thigh_occlusion", "partially_occluded"), "partially occluded")
    knee = {"slightly_bent": "slightly bent", "moderately_bent": "moderately bent", "sharply_bent": "sharply bent"}.get(
        state.get("sitting_l_tuck_knee_bend", "moderately_bent"), "moderately bent")
    shins = "perfectly together" if state.get("sitting_l_tuck_shin_relation", "perfectly_together") == "perfectly_together" else "not perfectly together"
    relation_clause = f" and {relation}" if relation else ""
    return (f"The thighs are {fold}{relation_clause}. In the bottom-end view, they are {occlusion}. "
            f"Both knees are {knee}, and the shins are {shins}.")


def _build_sitting_half_tuck_thigh_angle_node(state: dict) -> dict:
    return {"id": "sitting_half_tuck_thigh_angle", "title": "Half-Tuck — Lower Thigh Fold",
            "prompt": f"The upper leg stays extended along the {_sitting_crossed_surface_noun(state)}. Choose how the lower thigh folds towards the torso:", "options": [
        {"id": "half_tuck_thigh_slightly_folded", "label": f"Slightly folded upwards towards the pelvis; resting along the {_sitting_crossed_surface_noun(state)}", "updates": {"sitting_half_tuck_thigh_angle": "slightly_folded"}},
        {"id": "half_tuck_thigh_moderately_folded", "label": "Moderately folded upwards and approximately perpendicular to the pelvis", "updates": {"sitting_half_tuck_thigh_angle": "moderately_folded"}},
        {"id": "half_tuck_thigh_drawn_up", "label": "Drawn upwards towards the torso", "updates": {"sitting_half_tuck_thigh_angle": "drawn_up"}},
    ]}


def _build_sitting_half_tuck_thigh_crossing_node(state: dict) -> dict:
    return {"id": "sitting_half_tuck_thigh_crossing", "title": "Half-Tuck — Thigh Crossing",
            "prompt": "How far does the extended upper thigh cross over the folded lower thigh?", "options": [
        {"id": "half_tuck_cross_slight", "label": "Partially crossed", "updates": {
            "sitting_half_tuck_thigh_relation": "crossed", "sitting_half_tuck_cross_depth": "slightly_crossed"}},
        {"id": "half_tuck_cross_moderate", "label": "Moderately crossed", "updates": {
            "sitting_half_tuck_thigh_relation": "crossed", "sitting_half_tuck_cross_depth": "moderately_crossed"}},
        {"id": "half_tuck_cross_deep", "label": "Deeply crossed", "updates": {
            "sitting_half_tuck_thigh_relation": "crossed", "sitting_half_tuck_cross_depth": "deeply_crossed"}},
    ]}


def _build_sitting_half_tuck_cross_depth_node(state: dict) -> dict:
    return {"id": "sitting_half_tuck_cross_depth", "title": "Half-Tuck — Thigh Cross Depth",
            "prompt": "How far does the extended upper thigh cross over the folded lower thigh?", "options": [
        {"id": "half_tuck_cross_slight", "label": "Partially crossed", "updates": {"sitting_half_tuck_cross_depth": "slightly_crossed"}},
        {"id": "half_tuck_cross_moderate", "label": "Moderately crossed", "updates": {"sitting_half_tuck_cross_depth": "moderately_crossed"}},
        {"id": "half_tuck_cross_deep", "label": "Deeply crossed", "updates": {"sitting_half_tuck_cross_depth": "deeply_crossed"}},
    ]}


def _build_sitting_half_tuck_thigh_occlusion_node(state: dict) -> dict:
    return {"id": "sitting_half_tuck_thigh_occlusion", "title": "Half-Tuck — Thigh Occlusion",
            "prompt": "How much are the thighs occluded in the image?", "options": [
        {"id": "half_tuck_thigh_unoccluded", "label": "Thighs visible, not occluded", "updates": {"sitting_half_tuck_thigh_occlusion": "none"}},
        {"id": "half_tuck_thigh_partially_occluded", "label": "Thighs partially occluded", "updates": {"sitting_half_tuck_thigh_occlusion": "partially_occluded"}},
        {"id": "half_tuck_thigh_mostly_occluded", "label": "Thighs mostly occluded", "updates": {"sitting_half_tuck_thigh_occlusion": "mostly_occluded"}},
        {"id": "half_tuck_thigh_fully_occluded", "label": "Thighs fully occluded", "updates": {"sitting_half_tuck_thigh_occlusion": "fully_occluded"}},
    ]}


def _build_sitting_half_tuck_knee_bend_node(state: dict) -> dict:
    return {"id": "sitting_half_tuck_knee_bend", "title": "Half-Tuck — Lower Leg Fold",
            "prompt": "Choose how tightly the lower leg folds back; this is the lower-leg pose choice:", "options": [
        {"id": "half_tuck_knee_slightly_folded", "label": "Lower leg slightly folded back", "updates": {"sitting_half_tuck_knee_bend": "slightly_folded"}},
        {"id": "half_tuck_knee_moderately_folded", "label": "Lower leg moderately folded back", "updates": {"sitting_half_tuck_knee_bend": "moderately_folded"}},
        {"id": "half_tuck_knee_tightly_folded", "label": "Lower leg tightly folded back", "updates": {"sitting_half_tuck_knee_bend": "tightly_folded"}},
    ]}





def _build_sitting_half_tuck_shin_visibility_node(state: dict) -> dict:
    return {"id": "sitting_half_tuck_shin_visibility", "title": "Half-Tuck — Lower Leg Visibility",
            "prompt": "Is the lower leg visible, or occluded beneath the thighs?", "options": [
        {"id": "__silent_default__", "label": "Lower leg occluded beneath the thighs (default)", "updates": {"sitting_half_tuck_shin_visibility": "occluded"}},
        {"id": "half_tuck_shins_visible", "label": "Lower leg visible", "updates": {"sitting_half_tuck_shin_visibility": "visible"}},
    ]}


def _compile_sitting_half_tuck_legs(state: dict) -> str:
    raw_angle = state.get("sitting_half_tuck_thigh_angle", "moderately_folded")
    support = _sitting_crossed_surface_noun(state)
    angle = {
        "slightly_folded": f"slightly folded upwards towards the pelvis and resting along the {support}",
        "moderately_folded": "moderately folded upwards and approximately perpendicular to the pelvis",
        "drawn_up": "drawn upwards towards the torso",
        # Interpret values from both previous tier revisions in saved workspaces.
        "downward": f"slightly folded upwards towards the pelvis and resting along the {support}",
        "level": "moderately folded upwards and approximately perpendicular to the pelvis",
        "upward": "drawn upwards towards the torso",
        "sharply_folded": "drawn upwards towards the torso",
    }.get(raw_angle, "moderately folded upwards and approximately perpendicular to the pelvis")
    bend_value = state.get("sitting_half_tuck_knee_bend")
    if bend_value is None:
        # Legacy workspaces that only stored the former shin-fold choice still
        # map to the single lower-leg fold description.
        bend_value = {
            "slightly_folded_back": "slightly_folded",
            "moderately_folded_back": "moderately_folded",
            "tightly_folded_back": "tightly_folded",
            "forward": "slightly_folded", "backward": "moderately_folded",
            "level": "moderately_folded", "drawn_up": "tightly_folded",
        }.get(state.get("sitting_half_tuck_shin_angle"), "moderately_folded")
    bend = {
        "slightly_folded": "slightly folded back",
        "moderately_folded": "moderately folded back",
        "tightly_folded": "tightly folded back",
        # Retain compatibility with saved values from the former bend tiers.
        "moderate": "moderately folded back", "sharp": "tightly folded back", "folded": "tightly folded back",
    }.get(bend_value, "moderately folded back")
    crossing = state.get("sitting_half_tuck_thigh_relation", "uncrossed")
    if crossing == "crossed":
        cross_depth = {
            "slightly_crossed": "partially crosses over the folded lower thigh",
            "moderately_crossed": "moderately crosses over the folded lower thigh",
            "deeply_crossed": "deeply crosses over the folded lower thigh",
        }.get(state.get("sitting_half_tuck_cross_depth", "moderately_crossed"),
              "moderately crosses over the folded lower thigh")
    elif crossing == "uncrossed":
        cross_depth = "remains alongside the extended upper thigh without crossing"
    else:
        cross_depth = ""
    thigh_visibility = {
        "none": "not occluded",
        "partially_occluded": "partially occluded",
        "mostly_occluded": "mostly occluded",
        "fully_occluded": "fully occluded",
    }.get(state.get("sitting_half_tuck_thigh_occlusion", "none"), "not occluded")
    vis = compute_visibility_flags(state)
    crossing_clause = f" and {cross_depth}" if cross_depth else ""
    caption = (f"The legs are asymmetrical: the upper leg is extended along the {support}, "
               f"while the lower thigh is {angle}{crossing_clause}; the thighs are {thigh_visibility}")
    lower_leg_occluded = (vis["shins_visible"]
                          and state.get("sitting_half_tuck_shin_visibility", "occluded") == "occluded")
    if vis["knees_visible"]:
        lower_leg_clause = f"its lower leg is {bend}"
        if lower_leg_occluded:
            lower_leg_clause += " but occluded beneath the upper thigh"
        caption += f", and {lower_leg_clause}"
    elif lower_leg_occluded:
        caption += "; its lower leg is occluded beneath the upper thigh"
    return caption + "."


def _build_sitting_leg_details_node(state: dict) -> dict:
    vis = compute_visibility_flags(state)
    flush_side = is_flush_side_view(state)
    shins_visible = vis["shins_visible"] and state.get("secondary_crop") != "lower_legs_cropped"
    pair_labels = get_leg_pair_labels(state)
    archetype = state.get("pose_archetype", "sitting_standard")
    surf_type = state.get("sitting_surface_type", "floor")
    surf_noun = (_sitting_crossed_surface_noun(state) if archetype == "sitting_l_tuck"
                 else "raised surface" if surf_type == "raised_surface" else "ground")
    # Do not bundle or restrict downward thigh pitches by surface or rear-braced archetype:
    # seated subjects on slopes, steps, cropped/unnamed seats, or rear-braced poses can still angle thighs downward.
    can_lower_thigh = True
    options = []

    # 1. Seated Butterfly
    if archetype == "sitting_butterfly":
        if not vis["knees_visible"]:
            for sp_id, sp_txt in [
                ("apart", "spread apart, with the thighs level and angled outward"),
                ("wide", "spread wide apart, with the thighs level and angled outward"),
                ("full", "spread fully apart, with the thighs level and angled sharply outward"),
            ]:
                options.append({
                    "id": f"bf_crop_{sp_id}",
                    "label": f"Cropped above knees: The legs are {sp_txt}.",
                    "updates": {"sitting_leg_clause": f"The legs are {sp_txt}."},
                })
        elif flush_side:
            for lat_id, lat_txt in [
                ("lat", "opened laterally"),
                ("deep", "opened deeply laterally"),
                ("full", "opened fully laterally"),
            ]:
                for bend_id, bend_txt in [("slight", "slightly bent"), ("bent", "moderately bent"), ("sharp", "sharply bent")]:
                    for ft_id, ft_txt in [("close", "close together"), ("touching", "touching")]:
                        clause = (
                            f"The legs are {lat_txt} and {bend_txt}, with the thighs level "
                            f"and the shins level along the ground, with the feet {ft_txt} and the soles facing each other."
                        )
                        options.append({
                            "id": f"bf_side_{lat_id}_{bend_id}_{ft_id}",
                            "label": clause,
                            "updates": {"sitting_leg_clause": clause},
                        })
        else:
            for sp_id, sp_txt, th_out in [
                ("apart", "spread apart", " and angled outward"),
                ("wide", "spread wide apart", " and angled outward"),
                ("full", "spread fully apart", " and angled sharply outward"),
            ]:
                for bend_id, bend_txt in [("slight", "slightly bent"), ("bent", "moderately bent"), ("sharp", "sharply bent")]:
                    for ft_id, ft_txt in [("close", "close together"), ("touching", "touching")]:
                        clause = (
                            f"The legs are {sp_txt} and {bend_txt}, with the thighs level{th_out} "
                            f"and the shins level along the ground, with the feet {ft_txt} and the soles facing each other."
                        )
                        options.append({
                            "id": f"bf_{sp_id}_{bend_id}_{ft_id}",
                            "label": clause,
                            "updates": {"sitting_leg_clause": clause},
                        })

    # 2. Seated Half-Butterfly
    elif archetype == "sitting_half_butterfly":
        for first_leg, second_leg in (pair_labels, pair_labels[::-1]):
            for sp_id, sp_txt, out_txt in [
                ("apart", "spread apart", " and outward"),
                ("wide", "spread wide apart", " and outward"),
                ("full", "spread fully apart", " and sharply outward"),
            ]:
                for shin1_id, shin1_txt in [
                    ("vert", "vertical"),
                    ("fwd", "angled forward"),
                    ("bwd", "angled backward"),
                ]:
                    for leg2_id, leg2_txt in [
                        ("level", "bent at the knee with the thigh level and angled outward and the shin level along the ground"),
                        ("sharp_level", "sharply bent at the knee with the thigh level and angled sharply outward and the shin level along the ground"),
                        ("folded", "tightly folded along the ground and angled outward, with the shin tucked under the thigh"),
                    ]:
                        for ft_id, ft_Join in [
                            ("none", ""),
                            ("close", ", with the feet close together"),
                            ("touching", ", with the feet touching"),
                        ]:
                            clause = (
                                f"The legs are {sp_txt}, with the {first_leg} leg bent at the knee with the thigh angled upward{out_txt} "
                                f"and the shin {shin1_txt}__TOE_PROP__, and the {second_leg} leg {leg2_txt}{ft_Join}."
                            )
                            options.append({
                                "id": f"hbf_{first_leg}_{sp_id}_{shin1_id}_{leg2_id}_{ft_id}",
                                "label": clause.replace("__TOE_PROP__", ""),
                                "updates": {"sitting_leg_clause": clause},
                            })

    # 3. Seated Straddle-Sit
    elif archetype == "sitting_straddle_sit":
        if flush_side:
            for lat_id, lat_txt in [
                ("lat", "opened laterally"),
                ("deep", "opened deeply laterally"),
                ("full", "opened fully laterally"),
            ]:
                clause = f"The legs are {lat_txt} in a straddle-sit, tightly folded along the ground."
                options.append({
                    "id": f"stradsit_side_{lat_id}",
                    "label": clause,
                    "updates": {"sitting_leg_clause": clause},
                })
        else:
            for sp_id, sp_txt in [
                ("apart", "spread apart"),
                ("wide", "spread wide apart"),
                ("full", "spread fully apart"),
            ]:
                clause = f"The legs are {sp_txt} in a straddle-sit, tightly folded along the ground."
                options.append({
                    "id": f"stradsit_{sp_id}",
                    "label": clause,
                    "updates": {"sitting_leg_clause": clause},
                })
            for single_leg in ["left", "right", "near"]:
                for out_id, out_txt in [("out", "outward"), ("wide", "wide outward"), ("sharp", "sharply outward")]:
                    clause = f"The {single_leg} leg is angled {out_txt} in a straddle-sit, tightly folded along the ground."
                    options.append({
                        "id": f"stradsit_single_{single_leg}_{out_id}",
                        "label": clause,
                        "updates": {"sitting_leg_clause": clause},
                    })

    # 4. Seated Side-Tuck
    elif archetype == "sitting_side_tuck":
        for sp_id, sp_txt in [("together", "held together"), ("loosely_together", "loosely held together"), ("hip", "at hip width")]:
            for bend_id, bend_txt in [("slight", "slightly bent"), ("bent", "moderately bent"), ("sharp", "sharply bent")]:
                for raise_id, raise_txt in [
                    ("none", ""),
                    ("upper", ", with the upper leg raised higher"),
                    ("left", ", with the left leg raised higher"),
                    ("right", ", with the right leg raised higher"),
                    ("near", ", with the near leg raised higher"),
                    ("far", ", with the far leg raised higher"),
                ]:
                    clause = (
                        f"The legs are tucked to the side, {sp_txt}, and {bend_txt}, "
                        f"with the thighs level and the shins level along the ground{raise_txt}."
                    )
                    options.append({
                        "id": f"sidetuck_{sp_id}_{bend_id}_{raise_id}",
                        "label": clause,
                        "updates": {"sitting_leg_clause": clause},
                    })

    # 5. Seated L-Tuck (Upright or Semi-Reclined)
    elif archetype == "sitting_l_tuck":
        for tier_id, tier_txt in [
            ("slightly_folded", f"slightly folded upwards towards the pelvis and resting along the {surf_noun}"),
            ("moderately_folded", "moderately folded upwards and approximately perpendicular to the pelvis"),
            ("drawn_up", "drawn upwards towards the torso"),
        ]:
            # State 1: Flush Stacked, State 2: Overlapped, State 3: Offset, State 4: Staggered (mod), State 5: Staggered (wide)
            stack_templates = [
                (
                    "flush",
                    f"The legs are held together and bent at the knees, with the thighs {tier_txt} and the shins held roughly horizontal along the {surf_noun}.",
                ),
                (
                    "flush_tucked",
                    f"The legs are held together and sharply bent at the knees, with the thighs {tier_txt} and the shins tucked toward the glutes.",
                ),
                (
                    "overlapped",
                    f"The legs are partially overlapped and bent at the knees, with the thighs {tier_txt} and the shins held roughly horizontal along the {surf_noun}.",
                ),
                (
                    "offset_higher",
                    f"The legs are bent at the knees, with the thighs {tier_txt} and the upper leg raised slightly higher than the lower leg, with the shins held roughly horizontal along the {surf_noun}.",
                ),
                (
                    "offset_fwd",
                    f"The legs are bent at the knees, with the thighs {tier_txt} and the upper leg shifted slightly forward of the lower leg, with the shins held roughly horizontal along the {surf_noun}.",
                ),
                (
                    "stagger_mod",
                    f"The legs are staggered and bent at the knees, with the thighs {tier_txt} and the upper leg shifted forward of the lower leg, with the shins held roughly horizontal along the {surf_noun}.",
                ),
                (
                    "stagger_wide",
                    f"The legs are widely staggered and bent at the knees, with the upper thigh drawn up toward the chest and the lower thigh perpendicular to the torso along the {surf_noun}, with the shins held roughly horizontal along the {surf_noun}.",
                ),
            ]
            for st_id, clause in stack_templates:
                options.append({
                    "id": f"ltuck_{tier_id}_{st_id}",
                    "label": clause,
                    "updates": {"sitting_leg_clause": clause},
                })
            # Explicitly offer crossed-thigh L-tuck variants at each shared fold tier.
            for cross_id, cross_label in (("partial", "partially crossed"),
                                          ("moderate", "moderately crossed"),
                                          ("deep", "deeply crossed")):
                clause = (f"The thighs are {cross_label}, with both thighs {tier_txt} "
                          f"and the shins held roughly horizontal along the {surf_noun}.")
                options.append({
                    "id": f"ltuck_{tier_id}_cross_{cross_id}",
                    "label": clause,
                    "updates": {"sitting_leg_clause": clause},
                })

    # 6. Seated Half-Tuck (Upright or Semi-Reclined)
    elif archetype == "sitting_half_tuck":
        for low_id, low_txt in [
            ("bent_level", f"bent at the knee with the thigh level and the shin level along the {surf_noun}"),
            ("sharp_level", f"sharply bent at the knee with the thigh level and the shin level along the {surf_noun}"),
            ("folded", f"tightly folded along the {surf_noun}, with the shin tucked under the thigh"),
        ]:
            clause = f"Asymmetrical; the upper leg is extended along the {surf_noun}, while the lower leg is {low_txt}."
            options.append({
                "id": f"halftuck_{low_id}",
                "label": clause,
                "updates": {"sitting_leg_clause": clause},
            })

    # 7. Seated Leg-Lift (Upright or Semi-Reclined)
    elif archetype == "sitting_leg_lift":
        for up_id, up_txt in [
            ("t1_str", "raised, with the thigh angled upward and the shin extended upward"),
            ("t2_str", "raised, with the thigh angled steeply upward and the shin extended upward"),
            ("t3_str", "raised, with the thigh raised vertically and the shin vertical in the air"),
            ("t4_str", "raised, with the thigh angled steeply upward towards the torso and the shin extended upward"),
            ("t4_fwd_bent", "raised and bent at the knee, with the thigh angled forward and steeply upward towards the torso and the shin angled upward"),
            ("t2_bent_lvl", "raised and bent at the knee, with the thigh angled steeply upward and the shin level in the air"),
            ("t5_chest", "raised and bent at the knee, with the thigh drawn up against the side of the chest and the shin vertical"),
        ]:
            for low_id, low_txt in [
                ("ext", f"extended along the {surf_noun}"),
                ("bent_perp", f"bent at the knee along the {surf_noun}, with the thigh perpendicular to the torso"),
                ("bent_fwd", f"bent at the knee along the {surf_noun}, with the thigh angled forward"),
                ("bent_inline", f"bent at the knee along the {surf_noun}, with the thigh inline with the torso"),
            ]:
                clause = f"Asymmetrical; the upper leg is {up_txt}, while the lower leg is {low_txt}."
                options.append({
                    "id": f"sitleglift_{up_id}_{low_id}",
                    "label": clause,
                    "updates": {"sitting_leg_clause": clause},
                })

    # 8. Seated High-Cross (Regime 1b)
    elif archetype == "sitting_high_cross":
        cross_pairs = _crossed_leg_pairs(pair_labels)
        for over_leg, under_leg in cross_pairs:
            for bend_id, bend_txt in [("slight", "slightly bent"), ("bent", "bent")]:
                clause = (
                    f"The legs are {bend_txt} and crossed at the knee, with the thighs angled upward "
                    f"and the {over_leg} leg crossed over the {under_leg} leg."
                )
                options.append({
                    "id": f"highcross_{bend_id}_{over_leg}",
                    "label": clause,
                    "updates": {
                        "sitting_leg_clause": clause,
                        "crossed_legs_modifier": ", with the legs crossed",
                    },
                })

    # 9. Standard & Rear-Braced Sitting (Low Surface, Raised Surface/Stool/Chair, Floor, Partial Thigh Wedge, Crossed Regimes, Asymmetrical)
    else:
        # 9A. Partial Thigh Wedge Only (rear/angled-rear view where knees/shins are occluded in front of body/arms)
        # A visible level thigh need not be abducted. Pitch and lateral angle
        # are independent, and either leg can be the visible thigh.
        pitch_choices = [
            ("drawn_up", "drawn up toward the chest"),
            ("up", "angled upward"),
            ("slight_up", "angled slightly upward"),
            ("level", "level"),
        ]
        if can_lower_thigh:
            pitch_choices += [("mild_down", "angled mildly downwards"),
                              ("down", "angled downwards towards the ground")]
        for single_leg in pair_labels:
            for pitch_id, pitch in pitch_choices:
                if pitch_id == "level":
                    lateral_tiers = (("", ""),)
                elif pitch_id == "drawn_up":
                    lateral_tiers = (
                        ("", ""), ("_slight_out", " and angled slightly outward"),
                        ("_out", " and angled outward"), ("_wide_out", " and angled wide outward"),
                        ("_sharp_out", " and angled sharply outward"))
                else:
                    lateral_tiers = (
                        ("", ""), ("_slight_out", " and slightly outward"),
                        ("_out", " and outward"), ("_wide_out", " and wide outward"),
                        ("_sharp_out", " and sharply outward"))
                for lateral_id, lateral in lateral_tiers:
                    clause = f"The {single_leg} thigh is {pitch}{lateral}."
                    options.append({
                        "id": f"sit_wedge_single_{single_leg}_{pitch_id}{lateral_id}",
                        "label": f"Partial Thigh Wedge: {clause}",
                        "updates": {"sitting_leg_clause": clause, "crossed_legs_modifier": ""},
                    })
        for single_leg in ["left", "right", "near"]:
            for out_id, out_txt in [
                ("slight", "slightly outward"),
                ("out", "outward"),
                ("wide", "wide outward"),
                ("sharp", "sharply outward"),
            ]:
                clause = f"The {single_leg} leg is angled {out_txt}, with the thigh level."
                options.append({
                    "id": f"sit_wedge_single_{single_leg}_{out_id}",
                    "label": f"Partial Thigh Wedge Only (knees/shins occluded): {clause}",
                    "updates": {"sitting_leg_clause": clause, "crossed_legs_modifier": ""},
                })
        for sp_id, sp_txt in [
            ("together", "held together, with the thighs level"),
            ("hip", "at hip width, with the thighs level"),
            ("apart", "spread apart, with the thighs level and angled outward"),
            ("wide", "spread wide apart, with the thighs level and angled outward"),
            ("full", "spread fully apart, with the thighs level and angled sharply outward"),
            ("up_apart", "spread apart, with the thighs angled upward and outward"),
            ("up_wide", "spread wide apart, with the thighs angled upward and outward"),
        ]:
            if flush_side and sp_id not in ("together",):
                continue
            clause = f"The legs are {sp_txt}."
            options.append({
                "id": f"sit_wedge_both_{sp_id}",
                "label": f"Thighs Only Visible (knees/shins cropped or occluded): {clause}",
                "updates": {"sitting_leg_clause": clause, "crossed_legs_modifier": ""},
            })

        # Staggered legs: the forward/target thigh has its own pitch while
        # the opposite thigh remains level. The split controls the forward leg.
        for active, other in (pair_labels, pair_labels[::-1]):
            for pitch_id, pitch in pitch_choices:
                clause = (f"The legs are staggered, with the {active} leg positioned forward, "
                          f"the {active} thigh {pitch} and the {other} thigh level.")
                options.append({
                    "id": f"sit_wedge_stagger_{active}_{pitch_id}",
                    "label": f"Staggered thighs: {clause}",
                    "updates": {"sitting_leg_clause": clause, "crossed_legs_modifier": ""},
                })

        # 9B. Legacy Low Surface Sit Mechanics (hidden in UI; kept addressable for saved workspaces)
        if flush_side:
            for bend_id, bend_txt in [("slight", "slightly bent"), ("bent", "bent")]:
                clause = f"The legs are held together and {bend_txt}, with the thighs level and the shins angled forward__TOE_PROP__."
                options.append({
                    "id": f"sit_low_side_{bend_id}",
                    "label": f"Low-Surface Sit (Flush Side): {clause.replace('__TOE_PROP__', '')}",
                    "legacy_sitting_low_legs": True,
                    "updates": {"sitting_leg_clause": clause, "crossed_legs_modifier": ""},
                })
        else:
            for sp_id, sp_txt, th_out in [
                ("together", "held together", ""),
                ("loosely_together", "loosely held together", ""),
                ("hip", "at hip width", ""),
                ("apart", "spread apart", " and angled outward"),
                ("wide", "spread wide apart", " and angled outward"),
            ]:
                for bend_id, bend_txt in [("slight", "slightly bent"), ("bent", "bent")]:
                    clause = (
                        f"The legs are {sp_txt} and {bend_txt}, with the thighs level{th_out} "
                        f"and the shins angled forward__TOE_PROP__."
                    )
                    options.append({
                        "id": f"sit_low_{sp_id}_{bend_id}",
                        "label": f"Low-Surface Sit: {clause.replace('__TOE_PROP__', '')}",
                        "legacy_sitting_low_legs": True,
                        "updates": {"sitting_leg_clause": clause, "crossed_legs_modifier": ""},
                    })

        # 9C. Bent Seated Legs (Surface-Agnostic: slightly / moderately / sharply bent + full thigh elevation scale + parallel, side-swept, mildly diverging, or staggered shins)
        leg1, leg2 = pair_labels
        stagger_shin_pairs = [
            ("stg_vfwd", "vertical", "angled forward"),
            ("stg_vbwd", "vertical", "angled backward"),
            ("stg_fbwd", "angled forward", "angled backward"),
        ]
        if flush_side:
            for bend_id, bend_txt in [("slight", "slightly bent"), ("bent", "moderately bent"), ("sharp", "sharply bent")]:
                for shin_id, shin_txt in [
                    ("vert", "vertical"),
                    ("bwd", "angled backward"),
                    ("fwd", "angled forward"),
                ]:
                    if not shins_visible and shin_id != "vert":
                        continue
                    shin_part = f" and the shins {shin_txt}__TOE_PROP__" if shins_visible else ""
                    clause = f"The legs are held together and {bend_txt}, with the thighs level{shin_part}."
                    options.append({
                        "id": f"sit_raised_side_{bend_id}_{shin_id}",
                        "label": f"Bent Seated Legs (Flush Side): {clause.replace('__TOE_PROP__', '')}",
                        "updates": {"sitting_leg_clause": clause, "crossed_legs_modifier": ""},
                    })
                if shins_visible:
                    for stg_id, s1_txt, s2_txt in stagger_shin_pairs:
                        for first_leg, second_leg in ((leg1, leg2), (leg2, leg1)):
                            clause = (
                                f"The legs are held together and {bend_txt}, with the thighs level, "
                                f"the {first_leg} shin {s1_txt} and the {second_leg} shin {s2_txt}__TOE_PROP__."
                            )
                            options.append({
                                "id": f"sit_raised_side_{bend_id}_{stg_id}_{first_leg}",
                                "label": f"Bent Seated Legs (Flush Side): {clause.replace('__TOE_PROP__', '')}",
                                "updates": {"sitting_leg_clause": clause, "crossed_legs_modifier": ""},
                            })
        else:
            for sp_id, sp_txt, th_out in [
                ("together", "held together", ""),
                ("loosely_together", "loosely held together", ""),
                ("hip", "at hip width", ""),
                ("apart", "spread apart", " and angled outward"),
                ("wide", "spread wide apart", " and angled outward"),
            ]:
                shin_choices = [
                    ("vert", "vertical"),
                    ("bwd", "angled backward"),
                    ("fwd", "angled forward"),
                    ("side", "angled to the side"),
                    ("fwd_side", "angled forward and to the side"),
                ]
                if sp_id in ("together", "hip"):
                    shin_choices.extend([
                        ("splayed_slight", "splayed slightly outward"),
                        ("fwd_splayed_slight", "angled forward and splayed slightly outward"),
                    ])
                for bend_id, bend_txt in [("slight", "slightly bent"), ("bent", "moderately bent"), ("sharp", "sharply bent")]:
                    for shin_id, shin_txt in shin_choices:
                        if not shins_visible and shin_id != "vert":
                            continue
                        shin_part = f" and the shins {shin_txt}__TOE_PROP__" if shins_visible else ""
                        clause = (
                            f"The legs are {sp_txt} and {bend_txt}, with the thighs level{th_out}"
                            f"{shin_part}."
                        )
                        options.append({
                            "id": f"sit_raised_{sp_id}_{bend_id}_{shin_id}",
                            "label": f"Bent Seated Legs: {clause.replace('__TOE_PROP__', '')}",
                            "updates": {"sitting_leg_clause": clause, "crossed_legs_modifier": ""},
                        })
                    if shins_visible:
                        for stg_id, s1_txt, s2_txt in stagger_shin_pairs:
                            for first_leg, second_leg in ((leg1, leg2), (leg2, leg1)):
                                clause = (
                                    f"The legs are {sp_txt} and {bend_txt}, with the thighs level{th_out}, "
                                    f"the {first_leg} shin {s1_txt} and the {second_leg} shin {s2_txt}__TOE_PROP__."
                                )
                                options.append({
                                    "id": f"sit_raised_{sp_id}_{bend_id}_{stg_id}_{first_leg}",
                                    "label": f"Bent Seated Legs: {clause.replace('__TOE_PROP__', '')}",
                                    "updates": {"sitting_leg_clause": clause, "crossed_legs_modifier": ""},
                                })

        # 9D. Floor / Surface Hook-Sit, Knees Drawn Up, and Extended Forward / V-Spread Straight Legs
        if flush_side:
            for bend_id, bend_txt in [("slight", "slightly bent"), ("bent", "moderately bent"), ("sharp", "sharply bent")]:
                for th_id, th_txt, sh_txt in [
                    ("up_vert", "angled upward", "vertical"),
                    ("up_fwd", "angled upward", "angled forward"),
                ]:
                    oid = f"sit_hook_side_{th_id}" if bend_id == "bent" else f"sit_hook_side_{bend_id}_{th_id}"
                    clause = f"The legs are held together and {bend_txt}, with the thighs {th_txt} and the shins {sh_txt}__TOE_PROP__."
                    options.append({
                        "id": oid,
                        "label": f"Seated Hook / Chest-Tuck (Flush Side): {clause.replace('__TOE_PROP__', '')}",
                        "updates": {"sitting_leg_clause": clause, "crossed_legs_modifier": ""},
                    })
            for th_id, th_txt, sh_txt in [
                ("drawn_vert", "drawn up toward the chest", "vertical"),
                ("drawn_down", "drawn up toward the chest", "angled downward"),
            ]:
                clause = f"The legs are held together and sharply bent, with the thighs {th_txt} and the shins {sh_txt}__TOE_PROP__."
                options.append({
                    "id": f"sit_hook_side_{th_id}",
                    "label": f"Seated Hook / Chest-Tuck (Flush Side): {clause.replace('__TOE_PROP__', '')}",
                    "updates": {"sitting_leg_clause": clause, "crossed_legs_modifier": ""},
                })
            options.append({
                "id": "sit_ext_side",
                "label": "Extended Forward (Flush Side): The legs are held together and extended forward along the ground.",
                "updates": {
                    "sitting_leg_clause": "The legs are held together and extended forward along the ground.",
                    "crossed_legs_modifier": "",
                },
            })
        else:
            for sp_id, sp_txt, out_txt in [
                ("together", "held together", ""),
                ("loosely_together", "loosely held together", ""),
                ("hip", "at hip width", ""),
                ("apart", "spread apart", " and outward"),
                ("wide", "spread wide apart", " and outward"),
                ("full", "spread fully apart", " and sharply outward"),
            ]:
                for bend_id, bend_txt in [("slight", "slightly bent"), ("bent", "moderately bent"), ("sharp", "sharply bent")]:
                    for shin_id, shin_txt in [("vert", "vertical"), ("fwd", "angled forward"), ("bwd", "angled backward")]:
                        oid = f"sit_hook_{sp_id}_{shin_id}" if bend_id == "bent" else f"sit_hook_{sp_id}_{bend_id}_{shin_id}"
                        clause = (
                            f"The legs are {sp_txt} and {bend_txt}, with the thighs angled upward{out_txt} "
                            f"and the shins {shin_txt}__TOE_PROP__."
                        )
                        options.append({
                            "id": oid,
                            "label": f"Seated Hook-Sit (Thighs Angled Upward): {clause.replace('__TOE_PROP__', '')}",
                            "updates": {"sitting_leg_clause": clause, "crossed_legs_modifier": ""},
                        })
            for sp_id, sp_txt in [("together", "held together"), ("loosely_together", "loosely held together"), ("hip", "at hip width"), ("apart", "spread apart")]:
                for shin_id, shin_txt in [("vert", "vertical"), ("down", "angled downward")]:
                    clause = (
                        f"The legs are {sp_txt} and sharply bent, with the thighs drawn up toward the chest "
                        f"and the shins {shin_txt}__TOE_PROP__."
                    )
                    options.append({
                        "id": f"sit_drawn_{sp_id}_{shin_id}",
                        "label": f"Seated Chest-Tuck: {clause.replace('__TOE_PROP__', '')}",
                        "updates": {"sitting_leg_clause": clause, "crossed_legs_modifier": ""},
                    })
            for sp_id, sp_txt in [
                ("together", "held together and extended forward along the ground"),
                ("hip", "at hip width and extended forward along the ground"),
                ("apart", "spread apart and extended outward along the ground"),
                ("wide", "spread wide apart and extended outward along the ground"),
                ("split", "spread fully apart in a straddle split and extended outward along the ground"),
            ]:
                clause = f"The legs are {sp_txt}."
                options.append({
                    "id": f"sit_ext_{sp_id}",
                    "label": f"Extended Straight Legs: {clause}",
                    "updates": {"sitting_leg_clause": clause, "crossed_legs_modifier": ""},
                })

        # 9E. Consolidated Crossed-Leg Regimes — Knee-Over-Knee routes into the delta workflow
        options.append({
            "id": "sit_enter_knee_cross",
            "label": "Knee-over-knee cross",
            "updates": {
                **_SITTING_CROSSED_RESET,
                "sitting_crossed_flow": True,
                "sitting_leg_clause": "",
                "crossed_legs_modifier": ", with the legs crossed",
            },
        })
        cross_pairs = _crossed_leg_pairs(pair_labels)
        for over_leg, under_leg in cross_pairs:
            # Historical Regime 1a options kept addressable for saved workspaces/tests
            for bend_id, bend_txt in [("slight", "slightly bent"), ("bent", "bent")]:
                clause_1a = (
                    f"The legs are {bend_txt} and crossed at the knee, "
                    f"with the {over_leg} leg crossed over the {under_leg} leg."
                )
                options.append({
                    "id": f"sit_reg1a_{bend_id}_{over_leg}",
                    "label": f"Crossed Regime 1a (Standard Knee-Over-Knee): {clause_1a}",
                    "legacy_sitting_crossed": True,
                    "updates": {
                        "sitting_leg_clause": clause_1a,
                        "crossed_legs_modifier": ", with the legs crossed",
                    },
                })
            # Regime 2: Bent Leg Crossed Over Extended Leg
            clause_2 = (
                f"The legs are crossed, with the {over_leg} leg bent at the knee "
                f"and crossed over the extended {under_leg} leg."
            )
            options.append({
                "id": f"sit_reg2_{over_leg}",
                "label": f"Crossed Regime 2 (Bent Over Extended): {clause_2}",
                "updates": {
                    "sitting_leg_clause": clause_2,
                    "crossed_legs_modifier": ", with the legs crossed",
                },
            })

        # Regime 3: Floor Tailor-Sit (Sukhasana)
        clause_3 = (
            "The legs are spread apart, bent, and crossed in front of the pelvis, "
            "with the thighs level and the shins level along the ground."
        )
        options.append({
            "id": "sit_reg3_tailor",
            "label": f"Crossed Regime 3 (Floor Tailor-Sit): {clause_3}",
            "updates": {
                "sitting_leg_clause": clause_3,
                "crossed_legs_modifier": ", with the legs crossed",
            },
        })

        # Regime 4: Thigh-Up / Cropped Crossed Thighs
        for first_leg, second_leg in (pair_labels, pair_labels[::-1]):
            for th_pitch in ["level", "angled upward"]:
                clause_4 = (
                    f"The legs are crossed at the thighs, with the thighs {th_pitch} "
                    f"and the {first_leg} thigh crossed in front of the {second_leg} thigh."
                )
                options.append({
                    "id": f"sit_reg4_{first_leg}_{th_pitch.replace(' ', '_')}",
                    "label": f"Crossed Regime 4 (Thighs Crossed): {clause_4}",
                    "updates": {
                        "sitting_leg_clause": clause_4,
                        "crossed_legs_modifier": ", with the thighs crossed",
                    },
                })

        # Regime 5: Crossed at the Ankles
        for th_id, th_txt, sh_txt in [
            ("lvl_vert", "level", " and the shins vertical"),
            ("lvl_fwd", "level", " and the shins angled forward"),
            ("lvl_gnd", "level", " and the shins level along the ground"),
            ("drawn_vert", "drawn up toward the chest", " and the shins vertical"),
            ("vert_none", "raised vertically", ""),
        ]:
            clause_5 = (
                f"The legs are held together and bent, with the thighs {th_txt}{sh_txt}, crossed at the ankles."
            )
            options.append({
                "id": f"sit_reg5_{th_id}",
                "label": f"Crossed Regime 5 (Crossed at the Ankles): {clause_5}",
                "updates": {
                    "sitting_leg_clause": clause_5,
                    "crossed_legs_modifier": "",
                },
            })

        # 9F. Bilateral V-Spread Mixed-Mode & Asymmetrical Sits
        for first_leg, second_leg in (pair_labels, pair_labels[::-1]):
            # Floor Sit V-Spread (one extended outward, one bent)
            for sp_id, sp_txt in [("apart", "spread apart"), ("wide", "spread wide apart"), ("full", "spread fully apart")]:
                for th2_id, th2_txt, sh2_txt in [
                    ("up_vert", "angled upward and angled outward", "vertical"),
                    ("up_fwd", "angled upward and angled outward", "angled forward"),
                    ("lvl_gnd", "level and angled outward", "level along the ground"),
                ]:
                    clause_v = (
                        f"The legs are {sp_txt}, with the {first_leg} leg extended outward along the ground, "
                        f"and the {second_leg} leg bent at the knee with the thigh {th2_txt} and the shin {sh2_txt}__TOE_PROP__."
                    )
                    options.append({
                        "id": f"sit_v_asym_{first_leg}_{sp_id}_{th2_id}",
                        "label": f"Floor V-Spread Asymmetrical: {clause_v.replace('__TOE_PROP__', '')}",
                        "updates": {"sitting_leg_clause": clause_v, "crossed_legs_modifier": ""},
                    })

            # Raised-Surface Asymmetrical Sit (one bent, one straight)
            for sh1_id, sh1_txt in [("bwd", "angled backward"), ("vert", "vertical")]:
                for th2_id, th2_txt in [("vert", "vertical"), ("fwd", "angled forward")]:
                    clause_rs = (
                        f"Asymmetrical; the {first_leg} leg is bent at the knee with the thigh angled forward "
                        f"and the shin {sh1_txt}, while the {second_leg} leg is straight, with the thigh {th2_txt}."
                    )
                    options.append({
                        "id": f"sit_rs_asym_{first_leg}_{sh1_id}_{th2_id}",
                        "label": f"High-Perched Raised Surface Asymmetrical: {clause_rs}",
                        "updates": {"sitting_leg_clause": clause_rs, "crossed_legs_modifier": ""},
                    })

                    if can_lower_thigh and shins_visible:
                        for pitch_id, pitch in (("mild_down", "angled mildly downwards"),
                                                ("down", "angled downwards towards the ground")):
                            pitched = clause_rs.replace("thigh angled forward",
                                                        f"thigh angled forward and {pitch}", 1)
                            options.append({
                                "id": f"sit_rs_asym_{first_leg}_{sh1_id}_{th2_id}__thigh_{pitch_id}",
                                "label": f"High-Perched Raised Surface Asymmetrical: {pitched}",
                                "updates": {"sitting_leg_clause": pitched, "crossed_legs_modifier": ""},
                            })

        # Uncrossed Side-Hip Folded Knee Resting on Extended Lower Leg
        for bend_id, bend_txt in [("slight", "slightly bent"), ("bent", "moderately bent"), ("sharp", "sharply bent")]:
            clause_rest = (
                f"Asymmetrical; the upper leg is {bend_txt} at the knee with the thigh level and the knee angled inward, "
                f"resting on the lower leg, while the lower leg is extended along the ground."
            )
            options.append({
                "id": f"sit_rest_on_lower_{bend_id}",
                "label": f"Uncrossed Knee Resting on Lower Leg: {clause_rest}",
                "updates": {"sitting_leg_clause": clause_rest, "crossed_legs_modifier": ""},
            })

    if archetype not in ("sitting_butterfly", "sitting_half_butterfly", "sitting_straddle_sit",
                          "sitting_side_tuck", "sitting_l_tuck", "sitting_half_tuck",
                          "sitting_leg_lift", "sitting_high_cross"):
        # Raised and low-surface bilateral sits previously tied outward angle
        # to width. Keep the old explicit outward choices, add a neutral level
        # choice, and offer both downward pitch tiers with or without outward.
        extras = []
        for opt in options:
            if not opt["id"].startswith(("sit_wedge_both_", "sit_low_", "sit_raised_")):
                continue
            if not vis["knees_visible"] and opt["id"].startswith("sit_low_"):
                continue
            clause = opt["updates"].get("sitting_leg_clause", "")
            if "thighs level" not in clause:
                continue
            lateral = (" and angled sharply outward" if "thighs level and angled sharply outward" in clause
                       else " and angled outward" if "thighs level and angled outward" in clause else "")
            original = "thighs level" + lateral
            variants = []
            if lateral:
                variants.append(("neutral", "thighs level"))
            outward_word = "sharply outward" if "sharply" in lateral else "outward"
            for pitch_id, pitch, needs_angled in (
                ("drawn_up", "drawn up toward the chest", True),
                ("up", "angled upward", False),
                ("slight_up", "angled slightly upward", False),
            ):
                variants.append((pitch_id, "thighs " + pitch))
                if lateral:
                    if pitch_id == "up" and opt["id"] in ("sit_wedge_both_apart", "sit_wedge_both_wide"):
                        continue
                    joiner = " and angled " if needs_angled else " and "
                    variants.append((pitch_id + "_out", "thighs " + pitch + joiner + outward_word))
            for pitch_id, pitch in (("mild_down", "angled mildly downwards"),
                                    ("down", "angled downwards towards the ground")) if can_lower_thigh else ():
                variants.append((pitch_id, "thighs " + pitch))
                if lateral:
                    variants.append((pitch_id + "_out", "thighs " + pitch + " and " + outward_word))
            for suffix, replacement in variants:
                variant = copy.deepcopy(opt)
                variant["id"] += "__thigh_" + suffix
                variant["label"] = variant["label"].replace(original, replacement)
                variant["updates"]["sitting_leg_clause"] = clause.replace(original, replacement)
                if not shins_visible:
                    variant["label"] = re.sub(r" and the shins [^.]+\.", ".", variant["label"])
                    variant["updates"]["sitting_leg_clause"] = re.sub(
                        r" and the shins [^.]+\.", ".", variant["updates"]["sitting_leg_clause"])
                extras.append(variant)
        options.extend(extras)

    if archetype == "sitting_l_tuck" and can_lower_thigh:
        # Preserve the side-stack and the other thigh's original L-tuck axis
        # while independently choosing the pitch of either staggered thigh.
        for tier_id, other_pitch in (("slightly_folded", f"slightly folded upwards towards the pelvis and resting along the {surf_noun}"),
                                     ("moderately_folded", "moderately folded upwards and approximately perpendicular to the pelvis"),
                                     ("drawn_up", "drawn upwards towards the torso")):
            for target, other in (("upper", "lower"), ("lower", "upper")):
                for pitch_id, pitch in (("mild_down", "angled mildly downwards"),
                                        ("down", "angled downwards towards the ground")):
                    knee = " and bent at the knees" if vis["knees_visible"] else ""
                    shin = f", with the shins held roughly horizontal along the {surf_noun}" if shins_visible else ""
                    clause = (f"The legs are staggered{knee}, with the upper leg shifted forward of the lower leg, "
                              f"the {target} thigh {pitch} and the {other} thigh {other_pitch}{shin}.")
                    options.append({"id": f"ltuck_{tier_id}_stagger_{target}_{pitch_id}",
                                    "label": clause, "updates": {"sitting_leg_clause": clause}})
        for target in ("upper", "lower"):
            for pitch_id, pitch in (("mild_down", "angled mildly downwards"),
                                    ("down", "angled downwards towards the ground")):
                upper_pitch = pitch if target == "upper" else "drawn up toward the chest"
                lower_pitch = pitch if target == "lower" else f"perpendicular to the torso along the {surf_noun}"
                knee = " and bent at the knees" if vis["knees_visible"] else ""
                shin = f", with the shins held roughly horizontal along the {surf_noun}" if shins_visible else ""
                clause = (f"The legs are widely staggered{knee}, with the upper thigh {upper_pitch} "
                          f"and the lower thigh {lower_pitch}{shin}.")
                options.append({"id": f"ltuck_stagger_wide_{target}_{pitch_id}",
                                "label": clause, "updates": {"sitting_leg_clause": clause}})

    if archetype == "sitting_ledge_sit" and not vis["knees_visible"]:
        # In a thigh crop, describe visible thigh geometry only.
        options = [opt for opt in options if opt["id"].startswith("sit_wedge_")]
    for opt in options:
        opt.setdefault("updates", {}).setdefault("sitting_crossed_flow", False)

    options = organize_leg_pair_options(options)

    return {
        "id": "sitting_leg_details",
        "title": "Sitting — Leg Configuration",
        "prompt": "Select the exact convention clause for the seated leg geometry:",
        "options": options,
    }


# ----------------------------------------------------------------------------
# 7. STRADDLING NODES
# ----------------------------------------------------------------------------

def _build_straddling_archetype_node(state: dict) -> dict:
    options = [
        {
            "id": "straddle_block",
            "label": "Straddling a block",
            "updates": {
                "pose_archetype": "straddling",
                "straddling_base_text": "Straddling a block",
                "secondary_figure_embedded_in_root": False,
            },
        },
        {
            "id": "straddle_stool",
            "label": "Straddling a stool",
            "updates": {
                "pose_archetype": "straddling",
                "straddling_base_text": "Straddling a stool",
                "secondary_figure_embedded_in_root": False,
            },
        },
        {
            "id": "straddle_chair",
            "label": "Straddling a chair",
            "updates": {
                "pose_archetype": "straddling",
                "straddling_base_text": "Straddling a chair",
                "secondary_figure_embedded_in_root": False,
            },
        },
        {
            "id": "straddle_raised_surface",
            "label": "Straddling a raised surface",
            "updates": {
                "pose_archetype": "straddling",
                "straddling_base_text": "Straddling a raised surface",
                "secondary_figure_embedded_in_root": False,
            },
        },
        {
            "id": "straddle_lower_figure",
            "label": "Straddling a lower figure (Rule A Secondary Figure)",
            "updates": {
                "pose_archetype": "straddling",
                "straddling_base_text": "Straddling a lower figure",
                "secondary_figure_embedded_in_root": True,
            },
        },
        {
            "id": "straddle_bg_figure",
            "label": "Straddling a background figure (Rule A Secondary Figure)",
            "updates": {
                "pose_archetype": "straddling",
                "straddling_base_text": "Straddling a background figure",
                "secondary_figure_embedded_in_root": True,
            },
        },
        {
            "id": "straddle_fg_figure",
            "label": "Straddling a foreground figure (Rule A Secondary Figure)",
            "updates": {
                "pose_archetype": "straddling",
                "straddling_base_text": "Straddling a foreground figure",
                "secondary_figure_embedded_in_root": True,
            },
        },
    ]
    return {
        "id": "straddling_archetype",
        "title": "Straddling — Prop / Figure Selection",
        "prompt": "Select the object or figure being straddled:",
        "options": options,
    }


def _straddling_thigh_phrase(elev_id: str, out_txt: str = "") -> str:
    base = {"up": "angled upward", "lvl": "level", "down": "angled downwards"}[elev_id]
    if not out_txt:
        return base
    return f"level and angled {out_txt}" if elev_id == "lvl" else f"{base} and {out_txt}"


def _build_straddling_leg_details_node(state: dict) -> dict:
    vis = compute_visibility_flags(state)
    flush_side = is_flush_side_view(state)
    shins_visible = vis["shins_visible"] and state.get("secondary_crop") != "lower_legs_cropped"
    pair_labels = get_leg_pair_labels(state)
    sh_choices = [("bwd", "angled backward"), ("vert", "vertical")] if shins_visible else [("vert", "")]
    options = []

    strad_outward_tiers = [
        ("", ""),
        ("slight", "slightly outward"),
        ("mod", "moderately outward"),
        ("sharp", "sharply outward"),
    ]

    if not vis["knees_visible"]:
        if flush_side:
            for elev_id, suffix in [("up", "_up"), ("lvl", ""), ("down", "_down")]:
                th_txt = _straddling_thigh_phrase(elev_id)
                clause = f"The near leg is angled forward, with the thigh {th_txt}."
                options.append({
                    "id": f"strad_crop_side{suffix}",
                    "label": f"Cropped above knees (Flush Side): {clause}",
                    "updates": {"straddling_leg_clause": clause},
                })
        else:
            for elev_id in ("up", "lvl", "down"):
                for out_id, out_txt in strad_outward_tiers:
                    th_txt = _straddling_thigh_phrase(elev_id, out_txt)
                    for single_leg in pair_labels:
                        clause = f"The {single_leg} thigh is {th_txt}."
                        oid = (f"strad_crop_single_{single_leg}_level"
                               if elev_id == "lvl" and not out_id
                               else f"strad_crop_single_{single_leg}_{elev_id}" + (f"_{out_id}" if out_id else ""))
                        options.append({
                            "id": oid,
                            "label": f"Cropped above knees: {clause}",
                            "updates": {"straddling_leg_clause": clause},
                        })
            for sp_id, sp_base in [
                ("apart", "spread apart"),
                ("wide", "spread wide apart"),
                ("full", "spread fully apart"),
            ]:
                out_choices = ([("", ""), ("sharp", "sharply outward")]
                               if sp_id == "full" else strad_outward_tiers)
                for elev_id in ("up", "lvl", "down"):
                    for out_id, out_txt in out_choices:
                        th_txt = _straddling_thigh_phrase(elev_id, out_txt)
                        if not out_id:
                            oid = f"strad_crop_{sp_id}_level" if elev_id == "lvl" else f"strad_crop_{sp_id}_{elev_id}_neutral"
                        elif elev_id == "lvl" and ((sp_id == "full" and out_id == "sharp") or (sp_id != "full" and out_id == "slight")):
                            oid = f"strad_crop_{sp_id}"
                        else:
                            oid = f"strad_crop_{sp_id}_{elev_id}_{out_id}"
                        options.append({
                            "id": oid,
                            "label": f"Cropped above knees: The legs are {sp_base}, with the thighs {th_txt}.",
                            "updates": {"straddling_leg_clause": f"The legs are {sp_base}, with the thighs {th_txt}."},
                        })
        options = organize_leg_pair_options(options)
        return {
            "id": "straddling_leg_details",
            "title": "Straddling — Leg Configuration (Thighs Only)",
            "prompt": "Select the straddling thigh geometry:",
            "options": options,
        }

    if flush_side:
        for bend_id, bend_txt in [("bent", "bent"), ("sharp", "sharply bent")]:
            for elev_id in ("up", "lvl", "down"):
                th_txt = _straddling_thigh_phrase(elev_id)
                for sh_id, sh_txt in sh_choices:
                    shin = f" and the shin {sh_txt}__TOE_PROP__" if shins_visible else ""
                    clause = f"The near leg is {bend_txt} at the knee, with the thigh {th_txt}{shin}."
                    oid = (f"strad_side_single_{bend_id}_{sh_id}"
                           if elev_id == "lvl"
                           else f"strad_side_single_{bend_id}_{elev_id}_{sh_id}")
                    options.append({
                        "id": oid,
                        "label": f"Single Near Leg Visible (Flush Side): {clause.replace('__TOE_PROP__', '')}",
                        "updates": {"straddling_leg_clause": clause},
                    })
        for lat_id, lat_txt in [
            ("lat_bent", "opened laterally and bent"),
            ("deep_bent", "opened deeply laterally and bent"),
            ("frog", "opened fully laterally in a frog split"),
        ]:
            for elev_id in ("up", "lvl", "down"):
                th_txt = _straddling_thigh_phrase(elev_id)
                for sh_id, sh_txt in sh_choices:
                    shin = f" and the shins {sh_txt}__TOE_PROP__" if shins_visible else ""
                    clause = f"The legs are {lat_txt}, with the thighs {th_txt}{shin}."
                    oid = (f"strad_side_both_{lat_id}_{sh_id}"
                           if elev_id == "lvl"
                           else f"strad_side_both_{lat_id}_{elev_id}_{sh_id}")
                    options.append({
                        "id": oid,
                        "label": f"Both Legs Visible (Flush Side): {clause.replace('__TOE_PROP__', '')}",
                        "updates": {"straddling_leg_clause": clause},
                    })
    else:
        # 1. Single Leg Visible (other leg 100% occluded by prop/body)
        non_far_legs = ("near",) if pair_labels == ("near", "far") else pair_labels
        for bend_id, bend_txt in [("bent", "bent"), ("sharp", "sharply bent")]:
            for elev_id in ("up", "lvl", "down"):
                for out_id, out_txt in strad_outward_tiers:
                    th_txt = _straddling_thigh_phrase(elev_id, out_txt)
                    legs_for_opt = pair_labels if (not out_id and elev_id == "lvl") else non_far_legs
                    for single_leg in legs_for_opt:
                        for sh_id, sh_txt in sh_choices:
                            shin = f", and the shin {sh_txt}__TOE_PROP__" if shins_visible else ""
                            clause = f"The {single_leg} leg is {bend_txt} at the knee, with the thigh {th_txt}{shin}."
                            if not out_id:
                                oid = (f"strad_neutral_{single_leg}_{bend_id}_{sh_id}"
                                       if elev_id == "lvl"
                                       else f"strad_neutral_{single_leg}_{bend_id}_{elev_id}_{sh_id}")
                            else:
                                oid = f"strad_single_{single_leg}_{bend_id}_{elev_id}_{out_id}_{sh_id}"
                            options.append({
                                "id": oid,
                                "label": f"Single Leg Visible ({single_leg}): {clause.replace('__TOE_PROP__', '')}",
                                "updates": {"straddling_leg_clause": clause},
                            })

        # 2. Both Legs Visible (Same Mode — Bent / Frog Split)
        for sp_id, sp_txt in [
            ("apart_bent", "spread apart and bent"),
            ("apart_sharp", "spread apart and sharply bent"),
            ("wide_bent", "spread wide apart and bent"),
            ("wide_sharp", "spread wide apart and sharply bent"),
            ("frog", "spread fully apart in a frog split"),
        ]:
            out_choices = ([("", ""), ("sharp", "sharply outward")]
                           if sp_id == "frog" else strad_outward_tiers)
            for elev_id in ("up", "lvl", "down"):
                base_sp = ("frog_lvl" if sp_id == "frog" else sp_id) if elev_id == "lvl" else f"{sp_id}_{elev_id}"
                for out_id, out_txt in out_choices:
                    th_txt = _straddling_thigh_phrase(elev_id, out_txt)
                    for sh_id, sh_txt in sh_choices:
                        shin = f" and the shins {sh_txt}__TOE_PROP__" if shins_visible else ""
                        clause = f"The legs are {sp_txt}, with the thighs {th_txt}{shin}."
                        if not out_id:
                            oid = f"strad_both_{base_sp}_{sh_id}_neutral"
                        elif elev_id == "lvl" and ((sp_id == "frog" and out_id == "sharp") or (sp_id != "frog" and out_id == "slight")):
                            oid = f"strad_both_{base_sp}_{sh_id}"
                        else:
                            oid = f"strad_both_{base_sp}_{out_id}_{sh_id}"
                        options.append({
                            "id": oid,
                            "label": f"Both Legs Bent: {clause.replace('__TOE_PROP__', '')}",
                            "updates": {"straddling_leg_clause": clause},
                        })

        # 3. Both Legs Visible (Straight-Leg Straddle Split)
        clause_split = (
            "The legs are spread fully apart in a straddle split, "
            "with the thighs level and angled sharply outward and the shins extended outward."
        )
        options.append({
            "id": "strad_both_straight_split",
            "label": f"Straight-Leg Straddle Split: {clause_split}",
            "updates": {"straddling_leg_clause": clause_split},
        })

        # 4. Mixed-Mode Prop-Straddle (one bent, one straight)
        for first_leg, second_leg in (pair_labels, pair_labels[::-1]):
            for sp_id, sp_txt, out1, out2 in [
                ("wide", "spread wide apart", "slightly outward", "moderately outward"),
                ("full", "spread fully apart", "sharply outward", "sharply outward"),
            ]:
                clause_mix = (
                    f"The legs are {sp_txt}, with the {first_leg} leg bent at the knee with the thigh angled upward "
                    f"and {out1} and the shin vertical, and the {second_leg} leg straight, "
                    f"with the thigh angled {out2}__TOE_PROP__."
                )
                options.append({
                    "id": f"strad_mix_{first_leg}_{sp_id}",
                    "label": f"Mixed-Mode Straddle ({first_leg} bent, {second_leg} straight): {clause_mix.replace('__TOE_PROP__', '')}",
                    "updates": {"straddling_leg_clause": clause_mix},
                })

    options = organize_leg_pair_options(options)

    return {
        "id": "straddling_leg_details",
        "title": "Straddling — Leg Configuration",
        "prompt": "Select the straddling leg geometry:",
        "options": options,
    }


# ----------------------------------------------------------------------------
# 8. LYING ON BACK (SUPINE) NODES
# ----------------------------------------------------------------------------

def _build_lying_on_back_archetype_node(state: dict) -> dict:
    vis = compute_visibility_flags(state)
    legs_vis = vis["legs_visible"]
    knees_vis = vis["knees_visible"]
    shins_vis = vis["shins_visible"]

    options = []

    if legs_vis == "none":
        options.append({
            "id": "supine_no_legs",
            "label": "Lying on back (100% of legs/thighs cropped or occluded — requires arm placement clause)",
            "updates": {
                "pose_archetype": "supine_standard",
                "supine_base_text": "Lying on back",
                "crossed_legs_modifier": "",
                "macro_inner_thigh_state": None,
                "in_high_heels": False,
                "propped_on_toes": False,
            },
        })
        return {
            "id": "lying_on_back_archetype",
            "title": "Lying on Back — Pose Archetype (Legs Not Visible)",
            "prompt": "Confirm supine root posture when legs are 100% cropped/occluded:",
            "options": options,
        }

    # Standard Lying on back (extended, hook-lying, crossed legs, or non-V-spread asymmetrical)
    options.append({
        "id": "supine_standard",
        "label": "Lying on back — extended, hook-lying (knees bent, feet on ground), crossed-leg, or non-V-spread asymmetrical",
        "updates": {
            "pose_archetype": "supine_standard",
            "supine_base_text": "Lying on back",
            "crossed_legs_modifier": "",
            "macro_inner_thigh_state": None,
        },
    })

    # Macro Inner-Thigh Slab (when knees are cropped out)
    if not knees_vis:
        for slab_id, slab_txt in [
            ("pressed", "pressed together"),
            ("parted", "parted"),
            ("fully_parted", "fully parted"),
        ]:
            options.append({
                "id": f"supine_macro_slab_{slab_id}",
                "label": f"Lying on back, with the inner thighs {slab_txt} (macro thigh-cropped slab; requires arm placement)",
                "updates": {
                    "pose_archetype": "supine_macro_thigh_slab",
                    "supine_base_text": f"Lying on back, with the inner thighs {slab_txt}",
                    "macro_inner_thigh_state": slab_txt,
                    "crossed_legs_modifier": "",
                    "in_high_heels": False,
                    "propped_on_toes": False,
                },
            })

    # Supine Archetype Cascades when cropped above knees vs. full/shin visibility
    if knees_vis and shins_vis:
        options.extend([
            {
                "id": "supine_butterfly",
                "label": "Lying on back in a butterfly pose (soles facing each other along ground; footwear quarantined)",
                "updates": {
                    "pose_archetype": "supine_butterfly",
                    "supine_base_text": "Lying on back in a butterfly pose",
                    "crossed_legs_modifier": "",
                    "macro_inner_thigh_state": None,
                    "in_high_heels": False,
                    "propped_on_toes": False,
                },
            },
            {
                "id": "supine_half_butterfly",
                "label": "Lying on back in a half-butterfly pose [in high heels] (one knee raised, one leg folded/level along ground)",
                "updates": {
                    "pose_archetype": "supine_half_butterfly",
                    "supine_base_text": "Lying on back in a half-butterfly pose",
                    "crossed_legs_modifier": "",
                    "macro_inner_thigh_state": None,
                },
            },
            {
                "id": "supine_m_spread",
                "label": "Lying on back in an M-spread pose [in high heels] (both thighs raised/spread, knees bent in air or feet grounded)",
                "updates": {
                    "pose_archetype": "supine_m_spread",
                    "supine_base_text": "Lying on back in an M-spread pose",
                    "crossed_legs_modifier": "",
                    "macro_inner_thigh_state": None,
                },
            },
            {
                "id": "supine_pike",
                "label": "Lying on back in a pike pose (thighs vertical/steeply upward toward chest + shins extended upward; footwear quarantined)",
                "updates": {
                    "pose_archetype": "supine_pike",
                    "supine_base_text": "Lying on back in a pike pose",
                    "crossed_legs_modifier": "",
                    "macro_inner_thigh_state": None,
                    "in_high_heels": False,
                    "propped_on_toes": False,
                },
            },
            {
                "id": "supine_half_pike",
                "label": "Lying on back in a half-pike pose (both thighs drawn to chest; one shin extended upward, one knee sharply bent; footwear quarantined)",
                "updates": {
                    "pose_archetype": "supine_half_pike",
                    "supine_base_text": "Lying on back in a half-pike pose",
                    "crossed_legs_modifier": "",
                    "macro_inner_thigh_state": None,
                    "in_high_heels": False,
                    "propped_on_toes": False,
                },
            },
            {
                "id": "supine_straddle_split",
                "label": "Lying on back in a straddle split pose (180° straight-leg split in the air; footwear quarantined)",
                "updates": {
                    "pose_archetype": "supine_straddle_split",
                    "supine_base_text": "Lying on back in a straddle split pose",
                    "crossed_legs_modifier": "",
                    "macro_inner_thigh_state": None,
                    "in_high_heels": False,
                    "propped_on_toes": False,
                },
            },
            {
                "id": "supine_frog_straddle",
                "label": "Lying on back in a frog straddle pose (180° full thigh split with bent knees; footwear quarantined)",
                "updates": {
                    "pose_archetype": "supine_frog_straddle",
                    "supine_base_text": "Lying on back in a frog straddle pose",
                    "crossed_legs_modifier": "",
                    "macro_inner_thigh_state": None,
                    "in_high_heels": False,
                    "propped_on_toes": False,
                },
            },
            {
                "id": "supine_leg_lift",
                "label": "Lying on back in a leg-lift pose (one leg raised in air, other leg grounded; footwear quarantined)",
                "updates": {
                    "pose_archetype": "supine_leg_lift",
                    "supine_base_text": "Lying on back in a leg-lift pose",
                    "crossed_legs_modifier": "",
                    "macro_inner_thigh_state": None,
                    "in_high_heels": False,
                    "propped_on_toes": False,
                },
            },
        ])

    # Always available when thighs/legs are visible (also serve as Cascade targets when distal segments are cropped/occluded)
    options.extend([
        {
            "id": "supine_v_spread",
            "label": "Lying on back in a V-spread pose (tilted/asymmetrical thigh V-wedge, OR cascade for M-spread / half-butterfly / leg-lift when distal legs cropped/occluded)",
            "updates": {
                "pose_archetype": "supine_v_spread",
                "supine_base_text": "Lying on back in a V-spread pose",
                "crossed_legs_modifier": "",
                "macro_inner_thigh_state": None,
                "in_high_heels": False,
                "propped_on_toes": False,
            },
        },
        {
            "id": "supine_tuck",
            "label": "Lying on back in a tuck pose (thighs vertical/drawn up to chest with shins level in air or folded, OR cascade for pike / half-pike when cropped)",
            "updates": {
                "pose_archetype": "supine_tuck",
                "supine_base_text": "Lying on back in a tuck pose",
                "crossed_legs_modifier": "",
                "macro_inner_thigh_state": None,
                "in_high_heels": False,
                "propped_on_toes": False,
            },
        },
        {
            "id": "supine_straddle",
            "label": "Lying on back in a straddle pose (shared-thigh straddle with one shin extended & one knee bent along ground, OR cascade for straddle split / frog straddle when cropped)",
            "updates": {
                "pose_archetype": "supine_straddle",
                "supine_base_text": "Lying on back in a straddle pose",
                "crossed_legs_modifier": "",
                "macro_inner_thigh_state": None,
                "in_high_heels": False,
                "propped_on_toes": False,
            },
        },
    ])

    return {
        "id": "lying_on_back_archetype",
        "title": "Lying on Back — Supine Archetype",
        "prompt": "Select the supine pose archetype (Cropped-Leg Archetype Cascades are automatically enforced based on framing):",
        "options": options,
    }


def _build_lying_on_back_leg_details_node(state: dict) -> dict:
    vis = compute_visibility_flags(state)
    flush_side = is_flush_side_view(state)
    pair_labels = get_leg_pair_labels(state)
    archetype = state.get("pose_archetype", "supine_standard")
    options = []

    # 1. Supine Butterfly
    if archetype == "supine_butterfly":
        for sp_id, sp_txt, out_txt in [
            ("apart", "spread apart", " and angled outward"),
            ("wide", "spread wide apart", " and angled outward"),
            ("full", "spread fully apart", " and angled sharply outward"),
        ]:
            for bend_id, bend_txt in [("bent", "bent"), ("sharp", "sharply bent")]:
                for ft_id, ft_txt in [("close", "close together"), ("touching", "touching")]:
                    clause = (
                        f"The legs are {sp_txt} and {bend_txt}, with the thighs level{out_txt} "
                        f"and the shins level along the ground, with the feet {ft_txt} and the soles facing each other."
                    )
                    options.append({
                        "id": f"sup_bf_{sp_id}_{bend_id}_{ft_id}",
                        "label": clause,
                        "updates": {"supine_leg_clause": clause},
                    })

    # 2. Supine Half-Butterfly
    elif archetype == "supine_half_butterfly":
        for first_leg, second_leg in (pair_labels, pair_labels[::-1]):
            for sp_id, sp_txt in [("apart", "spread apart"), ("wide", "spread wide apart"), ("full", "spread fully apart")]:
                for th1_id, th1_txt, sh1_txt in [
                    ("up_vert", "angled upward and outward", "vertical"),
                    ("up_down", "angled upward and outward", "angled downward"),
                    ("vert_down", "raised vertically and angled outward", "angled downward"),
                ]:
                    for leg2_id, leg2_txt in [
                        ("lvl", "bent at the knee with the thigh level and angled outward and the shin level along the ground"),
                        ("sharp_lvl", "sharply bent at the knee with the thigh level and angled sharply outward and the shin level along the ground"),
                        ("folded", "tightly folded along the ground and angled outward, with the shin tucked under the thigh"),
                    ]:
                        clause = (
                            f"The legs are {sp_txt}, with the {first_leg} leg bent at the knee with the thigh {th1_txt} "
                            f"and the shin {sh1_txt}__TOE_PROP__, and the {second_leg} leg {leg2_txt}."
                        )
                        options.append({
                            "id": f"sup_hbf_{first_leg}_{sp_id}_{th1_id}_{leg2_id}",
                            "label": clause.replace("__TOE_PROP__", ""),
                            "updates": {"supine_leg_clause": clause},
                        })

    # 3. Supine M-Spread
    elif archetype == "supine_m_spread":
        for sp_id, sp_txt, out_txt in [
            ("apart", "spread apart", " and angled outward"),
            ("wide", "spread wide apart", " and angled outward"),
            ("full", "spread fully apart", " and angled sharply outward"),
        ]:
            for bend_id, bend_txt in [("bent", "bent"), ("sharp", "sharply bent")]:
                for th_id, th_txt in [
                    ("up", "angled upward"),
                    ("steep", "angled steeply upward"),
                    ("vert", "raised vertically"),
                    ("drawn", "drawn up toward the chest"),
                ]:
                    for sh_id, sh_txt in [
                        ("down", "angled downward"),
                        ("vert", "vertical"),
                        ("lvl_air", "level in the air"),
                        ("up_air", "angled upward in the air"),
                        ("tucked", "tucked toward the glutes"),
                    ]:
                        clause = (
                            f"The legs are {sp_txt} and {bend_txt}, with the thighs {th_txt}{out_txt} "
                            f"and the shins {sh_txt}__TOE_PROP__."
                        )
                        options.append({
                            "id": f"sup_m_{sp_id}_{bend_id}_{th_id}_{sh_id}",
                            "label": clause.replace("__TOE_PROP__", ""),
                            "updates": {"supine_leg_clause": clause},
                        })

    # 4. Supine V-Spread (Tilted/Asymmetrical Thigh V-Wedge OR Distal-Cropped Cascade)
    elif archetype == "supine_v_spread":
        for sp_id, sp_txt, out_txt in [
            ("apart_up", "spread apart", "angled upward and outward"),
            ("wide_up", "spread wide apart", "angled upward and outward"),
            ("wide_steep", "spread wide apart", "angled steeply upward and outward"),
            ("wide_vert", "spread wide apart", "raised vertically and angled outward"),
            ("full_up", "spread fully apart", "angled upward and sharply outward"),
        ]:
            clause = f"The legs are {sp_txt}, with the thighs {out_txt}."
            options.append({
                "id": f"sup_v_sym_{sp_id}",
                "label": f"Symmetrical / Cropped V-Spread: {clause}",
                "updates": {"supine_leg_clause": clause},
            })
        for first_leg, second_leg in (pair_labels, pair_labels[::-1]):
            for sp_id, sp_txt in [("apart", "spread apart"), ("wide", "spread wide apart")]:
                clause_asym = (
                    f"The legs are {sp_txt}, with the {first_leg} thigh raised vertically and angled outward "
                    f"and the {second_leg} thigh angled upward and outward."
                )
                options.append({
                    "id": f"sup_v_asym_{first_leg}_{sp_id}",
                    "label": f"Asymmetrical Thigh V-Wedge: {clause_asym}",
                    "updates": {"supine_leg_clause": clause_asym},
                })

    # 5. Supine Pike
    elif archetype == "supine_pike":
        for sp_id, sp_txt, out_txt in [
            ("together", "held together", ""),
                ("loosely_together", "loosely held together", ""),
            ("hip", "at hip width", ""),
            ("apart", "spread apart", " and angled outward"),
            ("wide", "spread wide apart", " and angled outward"),
        ]:
            for th_id, th_txt in [
                ("vert", "raised vertically"),
                ("drawn", "drawn up toward the chest"),
                ("steep", "angled steeply upward toward the chest"),
            ]:
                for sh_id, sh_txt in [
                    ("ext_up", "extended upward"),
                    ("vert_air", "vertical in the air"),
                    ("overhead", "angled upward overhead"),
                ]:
                    clause = (
                        f"The legs are {sp_txt} and straight, with the thighs {th_txt}{out_txt} "
                        f"and the shins {sh_txt}."
                    )
                    options.append({
                        "id": f"sup_pike_{sp_id}_{th_id}_{sh_id}",
                        "label": clause,
                        "updates": {"supine_leg_clause": clause},
                    })

    # 6. Supine Half-Pike
    elif archetype == "supine_half_pike":
        for first_leg, second_leg in (pair_labels, pair_labels[::-1]):
            for sp_id, sp_txt in [("together", "held together"), ("loosely_together", "loosely held together"), ("hip", "at hip width"), ("apart", "spread apart")]:
                clause = (
                    f"The legs are {sp_txt} with the thighs drawn up toward the chest; "
                    f"the {first_leg} leg is straight with the shin extended upward, "
                    f"while the {second_leg} leg is sharply bent at the knee with the shin angled downward."
                )
                options.append({
                    "id": f"sup_hpike_{first_leg}_{sp_id}",
                    "label": clause,
                    "updates": {"supine_leg_clause": clause},
                })

    # 7. Supine Tuck
    elif archetype == "supine_tuck":
        if not vis["knees_visible"]:
            for sp_id, sp_txt in [("together", "held together"), ("loosely_together", "loosely held together"), ("hip", "at hip width"), ("apart", "spread apart")]:
                for th_id, th_txt in [("vert", "raised vertically"), ("drawn", "drawn up toward the chest")]:
                    clause = f"The legs are {sp_txt}, with the thighs {th_txt}."
                    options.append({
                        "id": f"sup_tuck_crop_{sp_id}_{th_id}",
                        "label": f"Cropped Tuck: {clause}",
                        "updates": {"supine_leg_clause": clause},
                    })
        else:
            for sp_id, sp_txt in [("together", "held together"), ("loosely_together", "loosely held together"), ("hip", "at hip width"), ("apart", "spread apart")]:
                for bend_id, bend_txt in [("bent", "bent"), ("sharp", "sharply bent")]:
                    for th_id, th_txt in [("vert", "raised vertically"), ("drawn", "drawn up toward the chest")]:
                        for sh_id, sh_txt in [
                            ("lvl_air", "level in the air"),
                            ("down", "angled downward"),
                            ("tucked", "tucked toward the glutes"),
                        ]:
                            clause = (
                                f"The legs are {sp_txt} and {bend_txt}, with the thighs {th_txt} "
                                f"and the shins {sh_txt}."
                            )
                            options.append({
                                "id": f"sup_tuck_{sp_id}_{bend_id}_{th_id}_{sh_id}",
                                "label": clause,
                                "updates": {"supine_leg_clause": clause},
                            })

    # 8. Supine Straddle Split (Straight-Leg 180° Split in Air)
    elif archetype == "supine_straddle_split":
        for th_id, th_txt in [
            ("vert", "raised vertically and angled sharply outward"),
            ("up", "angled upward and sharply outward"),
            ("lvl", "level and angled sharply outward"),
        ]:
            clause = (
                f"The legs are spread fully apart in a straddle split, "
                f"with the thighs {th_txt} and the shins extended outward."
            )
            options.append({
                "id": f"sup_ssplit_{th_id}",
                "label": clause,
                "updates": {"supine_leg_clause": clause},
            })

    # 9. Supine Frog Straddle (180° Thigh Split with Bent Knees)
    elif archetype == "supine_frog_straddle":
        for bend_id, bend_txt in [("bent", "bent"), ("sharp", "sharply bent")]:
            for sh_id, sh_txt in [
                ("up_air", "angled upward in the air"),
                ("vert_air", "vertical in the air"),
                ("lvl_air", "level in the air"),
                ("lvl_gnd", "level along the ground"),
            ]:
                clause = (
                    f"The legs are spread fully apart in a frog split and {bend_txt}, "
                    f"with the thighs angled sharply outward and the shins {sh_txt}."
                )
                options.append({
                    "id": f"sup_frogstrad_{bend_id}_{sh_id}",
                    "label": clause,
                    "updates": {"supine_leg_clause": clause},
                })

    # 10. Supine Straddle (Shared-Thigh Mixed Mode OR Cropped Wide/Full Straddle Cascade)
    elif archetype == "supine_straddle":
        for sp_id, sp_txt in [
            ("wide", "spread wide apart, with the thighs level and angled outward"),
            ("full", "spread fully apart, with the thighs level and angled sharply outward"),
            ("full_up", "spread fully apart, with the thighs angled upward and sharply outward"),
        ]:
            clause = f"The legs are {sp_txt}."
            options.append({
                "id": f"sup_strad_crop_{sp_id}",
                "label": f"Cropped Straddle Cascade: {clause}",
                "updates": {"supine_leg_clause": clause},
            })
        for first_leg, second_leg in (pair_labels, pair_labels[::-1]):
            clause_mix = (
                f"The legs are spread wide apart with the thighs level and angled outward; "
                f"the {first_leg} leg is straight with the shin extended outward along the ground, "
                f"while the {second_leg} leg is bent at the knee with the shin level along the ground."
            )
            options.append({
                "id": f"sup_strad_mix_{first_leg}",
                "label": f"Shared-Thigh Mixed Straddle: {clause_mix}",
                "updates": {"supine_leg_clause": clause_mix},
            })

    # 11. Supine Leg-Lift (One Leg Raised in Air, Other Leg Grounded)
    elif archetype == "supine_leg_lift":
        for first_leg, second_leg in (pair_labels, pair_labels[::-1]):
            for up_id, up_txt in [
                ("vert_str", "raised vertically, with the thigh vertical and the shin vertical in the air"),
                ("steep_str", "raised, with the thigh angled steeply upward and the shin extended upward"),
                ("drawn_bent", "raised and bent at the knee, with the thigh drawn up toward the chest and the shin level in the air"),
                ("vert_bent", "raised and bent at the knee, with the thigh raised vertically and the shin angled downward"),
            ]:
                for low_id, low_txt in [
                    ("ext", "extended along the ground"),
                    ("bent", "bent at the knee with the thigh angled upward and the shin angled downward"),
                ]:
                    clause = (
                        f"Asymmetrical; the {first_leg} leg is {up_txt}, "
                        f"while the {second_leg} leg is {low_txt}."
                    )
                    options.append({
                        "id": f"sup_leglift_{first_leg}_{up_id}_{low_id}",
                        "label": clause,
                        "updates": {"supine_leg_clause": clause},
                    })

    # 12. Standard Lying on Back (Extended, Hook-Lying, Crossed Regimes, Non-V-Spread Asymmetrical)
    else:
        if not vis["knees_visible"]:
            for sp_id, sp_txt in [
                ("together_lvl", "held together, with the thighs level"),
                ("hip_lvl", "at hip width, with the thighs level"),
                ("apart_lvl", "spread apart, with the thighs level and angled outward"),
                ("together_up", "held together, with the thighs angled upward"),
                ("hip_up", "at hip width, with the thighs angled upward"),
            ]:
                if flush_side and not sp_id.startswith("together"):
                    continue
                clause = f"The legs are {sp_txt}."
                options.append({
                    "id": f"sup_std_crop_{sp_id}",
                    "label": f"Cropped above knees: {clause}",
                    "updates": {"supine_leg_clause": clause, "crossed_legs_modifier": ""},
                })
        else:
            # 12A. Symmetrical Extended Along the Ground
            if flush_side:
                options.append({
                    "id": "sup_ext_side",
                    "label": "Extended (Flush Side): The legs are held together and extended along the ground.",
                    "updates": {
                        "supine_leg_clause": "The legs are held together and extended along the ground.",
                        "crossed_legs_modifier": "",
                    },
                })
            else:
                for sp_id, sp_txt in [
                    ("together", "held together"), ("loosely_together", "loosely held together"), ("hip", "at hip width"),
                    ("apart", "spread apart"),
                    ("wide", "spread wide apart"),
                ]:
                    clause = f"The legs are {sp_txt} and extended along the ground."
                    options.append({
                        "id": f"sup_ext_{sp_id}",
                        "label": f"Extended Along Ground: {clause}",
                        "updates": {"supine_leg_clause": clause, "crossed_legs_modifier": ""},
                    })

            # 12B. Symmetrical Hook-Lying (Knees Bent Upward, Feet on Ground)
            if flush_side:
                for bend_id, bend_txt in [("bent", "bent"), ("sharp", "sharply bent")]:
                    clause = (
                        f"The legs are held together and {bend_txt}, with the thighs angled upward "
                        f"and the shins angled downward__TOE_PROP__."
                    )
                    options.append({
                        "id": f"sup_hook_side_{bend_id}",
                        "label": f"Hook-Lying (Flush Side): {clause.replace('__TOE_PROP__', '')}",
                        "updates": {"supine_leg_clause": clause, "crossed_legs_modifier": ""},
                    })
            else:
                for sp_id, sp_txt, out_txt in [
                    ("together", "held together", ""),
                ("loosely_together", "loosely held together", ""),
                    ("hip", "at hip width", ""),
                    ("apart", "spread apart", " and outward"),
                ]:
                    for bend_id, bend_txt in [("slight", "slightly bent"), ("bent", "bent"), ("sharp", "sharply bent")]:
                        for sh_id, sh_txt in [("down", "angled downward"), ("vert", "vertical")]:
                            clause = (
                                f"The legs are {sp_txt} and {bend_txt}, with the thighs angled upward{out_txt} "
                                f"and the shins {sh_txt}__TOE_PROP__."
                            )
                            options.append({
                                "id": f"sup_hook_{sp_id}_{bend_id}_{sh_id}",
                                "label": f"Hook-Lying: {clause.replace('__TOE_PROP__', '')}",
                                "updates": {"supine_leg_clause": clause, "crossed_legs_modifier": ""},
                            })

            # 12C. Non-V-Spread Asymmetrical (One Leg Hook-Bent, One Leg Extended Inline)
            for first_leg, second_leg in (pair_labels, pair_labels[::-1]):
                for bend_id, bend_txt in [("bent", "bent"), ("sharp", "sharply bent")]:
                    clause_asym = (
                        f"Asymmetrical; the {first_leg} leg is {bend_txt} at the knee with the thigh angled upward "
                        f"and the shin angled downward__TOE_PROP__, while the {second_leg} leg is extended along the ground."
                    )
                    options.append({
                        "id": f"sup_asym_hook_{first_leg}_{bend_id}",
                        "label": f"Asymmetrical Hook-Bent + Extended: {clause_asym.replace('__TOE_PROP__', '')}",
                        "updates": {"supine_leg_clause": clause_asym, "crossed_legs_modifier": ""},
                    })

            # 12D. Consolidated Crossed-Leg Regimes in Supine (1a, 1b, 2, 4, 5)
            cross_pairs = _crossed_leg_pairs(pair_labels)
            for over_leg, under_leg in cross_pairs:
                clause_1a = (
                    f"The {over_leg} leg is crossed over the {under_leg} leg."
                )
                options.append({
                    "id": f"sup_reg1a_{over_leg}",
                    "label": f"Crossed Regime 1a (Flat Knee Cross): {clause_1a}",
                    "updates": {
                        "supine_leg_clause": clause_1a,
                        "crossed_legs_modifier": ", with the legs crossed",
                    },
                })
                clause_1b = (
                    f"The {over_leg} leg is crossed over the {under_leg} leg, with the thighs angled upward."
                )
                options.append({
                    "id": f"sup_reg1b_{over_leg}",
                    "label": f"Crossed Regime 1b (Upward-Pitched Knee Cross): {clause_1b}",
                    "updates": {
                        "supine_leg_clause": clause_1b,
                        "crossed_legs_modifier": ", with the legs crossed",
                    },
                })
                clause_2 = (
                    f"The legs are crossed, with the {over_leg} leg bent at the knee "
                    f"and crossed over the extended {under_leg} leg."
                )
                options.append({
                    "id": f"sup_reg2_{over_leg}",
                    "label": f"Crossed Regime 2 (Bent Over Extended): {clause_2}",
                    "updates": {
                        "supine_leg_clause": clause_2,
                        "crossed_legs_modifier": ", with the legs crossed",
                    },
                })
            clause_5_ext = "The legs are held together and extended along the ground, crossed at the ankles."
            clause_5_air = "The legs are held together and bent, with the thighs raised vertically, crossed at the ankles."
            options.extend([
                {
                    "id": "sup_reg5_ext",
                    "label": f"Crossed Regime 5 (Extended, Crossed at Ankles): {clause_5_ext}",
                    "updates": {
                        "supine_leg_clause": clause_5_ext,
                        "crossed_legs_modifier": ", with the legs crossed",
                    },
                },
                {
                    "id": "sup_reg5_air",
                    "label": f"Crossed Regime 5 (Raised Vertically, Crossed at Ankles): {clause_5_air}",
                    "updates": {
                        "supine_leg_clause": clause_5_air,
                        "crossed_legs_modifier": ", with the legs crossed",
                    },
                },
            ])

    options = organize_leg_pair_options(options)

    return {
        "id": "lying_on_back_leg_details",
        "title": "Lying on Back — Leg Configuration",
        "prompt": "Select the exact convention clause for the supine leg geometry:",
        "options": options,
    }


# ----------------------------------------------------------------------------
# 9. LYING ON SIDE NODES
# ----------------------------------------------------------------------------

def _build_lying_on_side_archetype_node(state: dict) -> dict:
    vis = compute_visibility_flags(state)
    legs_vis = vis["legs_visible"]
    facing = state.get("side_lying_facing", "anterior")

    prop_variants = [
        ("none", ""),
        ("elbows", ", propped up on the elbows"),
        ("one_elbow", ", propped up on one elbow"),
        ("one_hand", ", propped up on one hand"),
    ]

    options = []

    if legs_vis == "none":
        for p_id, p_txt in prop_variants:
            options.append({
                "id": f"side_cropped_std_{p_id}",
                "label": f"Lying on side{p_txt} (legs 100% cropped out)",
                "updates": {
                    "pose_archetype": "side_standard",
                    "side_base_text": f"Lying on side{p_txt}",
                    "prone_twist": False,
                    "side_glute_shelf_trailing_feet": False,
                    "crossed_legs_modifier": "",
                },
            })
            options.append({
                "id": f"side_cropped_ptwist_{p_id}",
                "label": f"Lying on side in a prone-twist pose{p_txt} (legs 100% cropped out)",
                "updates": {
                    "pose_archetype": "side_prone_twist",
                    "side_base_text": f"Lying on side in a prone-twist pose{p_txt}",
                    "prone_twist": True,
                    "side_glute_shelf_trailing_feet": False,
                    "crossed_legs_modifier": "",
                },
            })
        if "posterior" in facing:
            for gs_id, gs_txt in [
                ("none", ""),
                ("hand_ground", ", with one hand braced on the ground"),
                ("one_elbow", ", propped up on one elbow"),
                ("elbows", ", propped up on the elbows"),
            ]:
                options.append({
                    "id": f"side_glute_shelf_no_feet_{gs_id}",
                    "label": f"Lying on side in a glute-shelf pose{gs_txt} (posterior side view, 100% of thighs/legs self-occluded behind glutes)",
                    "updates": {
                        "pose_archetype": "side_glute_shelf",
                        "side_base_text": f"Lying on side in a glute-shelf pose{gs_txt}",
                        "prone_twist": False,
                        "side_glute_shelf_trailing_feet": False,
                        "crossed_legs_modifier": "",
                    },
                })
        return {
            "id": "lying_on_side_archetype",
            "title": "Lying on Side — Pose Archetype (Legs Not Visible)",
            "prompt": "Select the side-lying pose archetype:",
            "options": options,
        }

    for p_id, p_txt in prop_variants:
        # 1. Standard Lying on Side (Tiers 0–1 hip flexion: inline or shallow angle)
        options.append({
            "id": f"side_std_{p_id}",
            "label": f"Lying on side{p_txt} (thighs inline with torso or at a shallow angle)",
            "updates": {
                "pose_archetype": "side_standard",
                "side_base_text": f"Lying on side{p_txt}",
                "prone_twist": False,
                "side_glute_shelf_trailing_feet": False,
                "crossed_legs_modifier": "",
            },
        })
        # 2. Lying on Side in an L-Tuck Pose (Tiers 2–3 hip flexion: perpendicular or drawn up to chest)
        options.append({
            "id": f"side_ltuck_{p_id}",
            "label": f"Lying on side in an L-tuck pose{p_txt} (thighs perpendicular to torso or drawn up toward chest)",
            "updates": {
                "pose_archetype": "side_l_tuck",
                "side_base_text": f"Lying on side in an L-tuck pose{p_txt}",
                "prone_twist": False,
                "side_glute_shelf_trailing_feet": False,
                "crossed_legs_modifier": "",
            },
        })
        # 3. Lying on Side in a Leg-Lift Pose
        options.append({
            "id": f"side_leglift_{p_id}",
            "label": f"Lying on side in a leg-lift pose{p_txt} (upper leg actively raised/abducted into the air)",
            "updates": {
                "pose_archetype": "side_leg_lift",
                "side_base_text": f"Lying on side in a leg-lift pose{p_txt}",
                "prone_twist": False,
                "side_glute_shelf_trailing_feet": False,
                "crossed_legs_modifier": "",
            },
        })
        # 4. Lying on Side in a Prone-Twist Pose (Tiers 0–1 hip flexion)
        options.append({
            "id": f"side_ptwist_{p_id}",
            "label": f"Lying on side in a prone-twist pose{p_txt} (chest angled toward ground, hips on side, thighs inline/shallow)",
            "updates": {
                "pose_archetype": "side_prone_twist",
                "side_base_text": f"Lying on side in a prone-twist pose{p_txt}",
                "prone_twist": True,
                "side_glute_shelf_trailing_feet": False,
                "crossed_legs_modifier": "",
            },
        })
        # 5. Lying on Side in a Prone-Twist L-Tuck Pose (Tiers 2–3 hip flexion)
        options.append({
            "id": f"side_ptwist_ltuck_{p_id}",
            "label": f"Lying on side in a prone-twist L-tuck pose{p_txt} (chest angled toward ground, thighs perpendicular/drawn up)",
            "updates": {
                "pose_archetype": "side_prone_twist_l_tuck",
                "side_base_text": f"Lying on side in a prone-twist L-tuck pose{p_txt}",
                "prone_twist": True,
                "side_glute_shelf_trailing_feet": False,
                "crossed_legs_modifier": "",
            },
        })

    # 6. Posterior Side-Lying Glute-Shelf with Trailing Feet Visible Behind Glutes
    if "posterior" in facing:
        for gs_id, gs_txt in [
            ("none", ""),
            ("hand_ground", ", with one hand braced on the ground"),
            ("one_elbow", ", propped up on one elbow"),
        ]:
            options.append({
                "id": f"side_glute_shelf_trailing_feet_{gs_id}",
                "label": f"Lying on side in a glute-shelf pose{gs_txt} (thighs/knees 100% occluded behind glutes, trailing feet extending behind glutes)",
                "updates": {
                    "pose_archetype": "side_glute_shelf",
                    "side_base_text": f"Lying on side in a glute-shelf pose{gs_txt}",
                    "prone_twist": False,
                    "side_glute_shelf_trailing_feet": True,
                    "side_leg_clause": "The legs are held together and bent at the knees along the ground, with the feet extending behind the glutes.",
                    "crossed_legs_modifier": "",
                },
            })

    return {
        "id": "lying_on_side_archetype",
        "title": "Lying on Side — Pose Archetype",
        "prompt": "Select the side-lying pose archetype and upper-body prop state:",
        "options": options,
    }


def _build_lying_on_side_leg_details_node(state: dict) -> dict:
    vis = compute_visibility_flags(state)
    archetype = state.get("pose_archetype", "side_standard")
    options = []

    if archetype == "side_glute_shelf":
        clause = "The legs are held together and bent at the knees along the ground, with the feet extending behind the glutes."
        options.append({
            "id": "side_gs_trailing_feet",
            "label": clause,
            "updates": {"side_leg_clause": clause},
        })
        return {
            "id": "lying_on_side_leg_details",
            "title": "Lying on Side (Glute-Shelf) — Trailing Feet",
            "prompt": "Confirm the trailing-feet clause for posterior side-lying glute-shelf:",
            "options": options,
        }

    # 1. Side Leg-Lift (6-Tier Side-Stacked Lift Scale & Lower-Leg Regime)
    if archetype == "side_leg_lift":
        if not vis["knees_visible"]:
            for up_id, up_txt in [
                ("t1", "angled upward"),
                ("t2", "angled steeply upward"),
                ("t3", "raised vertically"),
                ("t4", "angled steeply upward towards the torso"),
                ("t4_fwd", "angled forward and steeply upward towards the torso"),
                ("t5", "drawn up against the side of the chest"),
            ]:
                for low_id, low_txt in [
                    ("inline", "extended inline with the torso"),
                    ("side", "extended to the side"),
                    ("cam", "extended toward the camera"),
                    ("perp", "perpendicular to the torso along the ground"),
                ]:
                    clause = (
                        f"Asymmetrical; the upper leg is raised, with the thigh {up_txt}, "
                        f"while the lower thigh is {low_txt}."
                    )
                    options.append({
                        "id": f"side_ll_crop_{up_id}_{low_id}",
                        "label": f"Cropped Side Leg-Lift: {clause}",
                        "updates": {"side_leg_clause": clause},
                    })
        else:
            for up_id, up_txt in [
                ("t0_lvl", "raised, with the thigh level and the shin level in the air"),
                ("t1_str", "raised, with the thigh angled upward and the shin extended upward"),
                ("t1_bent", "raised and bent at the knee, with the thigh angled upward and the shin level in the air"),
                ("t2_str", "raised, with the thigh angled steeply upward and the shin extended upward"),
                ("t2_bent", "raised and bent at the knee, with the thigh angled steeply upward and the shin level in the air"),
                ("t3_str", "raised, with the thigh raised vertically and the shin vertical in the air"),
                ("t3_bent", "raised and bent at the knee, with the thigh raised vertically and the shin angled downward"),
                ("t4_str", "raised, with the thigh angled steeply upward towards the torso and the shin extended upward"),
                ("t4_fwd_bent", "raised and bent at the knee, with the thigh angled forward and steeply upward towards the torso and the shin angled upward"),
                ("t5_chest", "raised and bent at the knee, with the thigh drawn up against the side of the chest and the shin vertical"),
            ]:
                for low_id, low_txt in [
                    ("ext", "extended along the ground"),
                    ("bent_inline", "bent at the knee along the ground, with the thigh inline with the torso"),
                    ("bent_shallow", "bent at the knee along the ground, with the thigh at a shallow angle to the torso"),
                    ("bent_perp", "bent at the knee along the ground, with the thigh perpendicular to the torso"),
                ]:
                    clause = f"Asymmetrical; the upper leg is {up_txt}, while the lower leg is {low_txt}."
                    options.append({
                        "id": f"side_ll_{up_id}_{low_id}",
                        "label": clause,
                        "updates": {"side_leg_clause": clause},
                    })

    # 2. Side L-Tuck & Prone-Twist L-Tuck (Tiers 2–3 Hip Flexion x 5 Leg-Stacking States)
    elif archetype in ("side_l_tuck", "side_prone_twist_l_tuck"):
        for tier_id, tier_txt in [
            ("perp_gnd", "perpendicular to the torso along the ground"),
            ("perp", "perpendicular to the torso"),
            ("drawn", "drawn up toward the chest"),
        ]:
            if not vis["knees_visible"]:
                options.extend([
                    {
                        "id": f"side_ltuck_crop_flush_{tier_id}",
                        "label": f"Cropped Flush Stacked: The legs are held together, with the thighs {tier_txt}.",
                        "updates": {"side_leg_clause": f"The legs are held together, with the thighs {tier_txt}."},
                    },
                    {
                        "id": f"side_ltuck_crop_stagger_{tier_id}",
                        "label": f"Cropped Staggered: The legs are staggered, with the thighs {tier_txt} and the upper thigh shifted forward of the lower thigh.",
                        "updates": {
                            "side_leg_clause": f"The legs are staggered, with the thighs {tier_txt} and the upper thigh shifted forward of the lower thigh."
                        },
                    },
                ])
            else:
                stack_clauses = [
                    (
                        "flush",
                        f"The legs are held together and bent at the knees, with the thighs {tier_txt} and the shins angled downward along the ground.",
                    ),
                    (
                        "flush_tucked",
                        f"The legs are held together and sharply bent at the knees, with the thighs {tier_txt} and the shins tucked toward the glutes.",
                    ),
                    (
                        "overlapped",
                        f"The legs are partially overlapped and bent at the knees, with the thighs {tier_txt} and the shins angled downward along the ground.",
                    ),
                    (
                        "offset_higher",
                        f"The legs are bent at the knees, with the thighs {tier_txt} and the upper leg raised slightly higher than the lower leg, with the shins angled downward.",
                    ),
                    (
                        "offset_fwd",
                        f"The legs are bent at the knees, with the thighs {tier_txt} and the upper leg shifted slightly forward of the lower leg, with the shins angled downward along the ground.",
                    ),
                    (
                        "stagger_mod",
                        f"The legs are staggered and bent at the knees, with the thighs {tier_txt} and the upper leg shifted forward of the lower leg, with the shins angled downward along the ground.",
                    ),
                    (
                        "stagger_wide",
                        "The legs are widely staggered and bent at the knees, with the upper thigh drawn up toward the chest and the lower thigh perpendicular to the torso along the ground, with the shins angled downward.",
                    ),
                ]
                for st_id, clause in stack_clauses:
                    options.append({
                        "id": f"side_ltuck_{tier_id}_{st_id}",
                        "label": clause,
                        "updates": {"side_leg_clause": clause},
                    })

    # 3. Standard Side-Lying & Prone-Twist (Tiers 0–1 Hip Flexion x 5 Leg-Stacking States + Asymmetrical)
    else:
        if not vis["knees_visible"]:
            for st_id, clause in [
                ("inline_flush", "The legs are held together, with the thighs inline with the torso."),
                ("shallow_flush", "The legs are held together, with the thighs at a shallow angle to the torso along the ground."),
                ("shallow_stagger", "The legs are staggered, with the upper thigh at a shallow angle to the torso and the lower thigh inline with the torso."),
            ]:
                options.append({
                    "id": f"side_std_crop_{st_id}",
                    "label": f"Cropped above knees: {clause}",
                    "updates": {"side_leg_clause": clause, "crossed_legs_modifier": ""},
                })
        else:
            std_clauses = [
                (
                    "t0_ext_flush",
                    "The legs are held together and extended, with the thighs inline with the torso.",
                ),
                (
                    "t0_bent_flush",
                    "The legs are held together and bent at the knees, with the thighs inline with the torso and the shins angled backward along the ground.",
                ),
                (
                    "t0_bent_air",
                    "The legs are held together and bent at the knees, with the thighs inline with the torso and the shins angled upward in the air.",
                ),
                (
                    "t1_bent_flush",
                    "The legs are held together and bent at the knees, with the thighs at a shallow angle to the torso along the ground and the shins angled backward.",
                ),
                (
                    "t1_overlapped",
                    "The legs are partially overlapped and bent at the knees, with the thighs at a shallow angle to the torso along the ground and the shins angled backward.",
                ),
                (
                    "t1_offset_higher",
                    "The legs are bent at the knees, with the thighs at a shallow angle to the torso and the upper leg raised slightly higher than the lower leg.",
                ),
                (
                    "t1_offset_fwd",
                    "The legs are bent at the knees, with the thighs at a shallow angle to the torso along the ground and the upper leg shifted slightly forward of the lower leg.",
                ),
                (
                    "t1_stagger_mod",
                    "The legs are staggered and bent at the knees, with the upper thigh at a shallow angle to the torso and shifted forward of the lower thigh, with the shins angled backward.",
                ),
                (
                    "t1_stagger_wide",
                    "The legs are widely staggered, with the upper leg bent at the knee with the thigh perpendicular to the torso along the ground, and the lower leg extended inline with the torso.",
                ),
                (
                    "asym_upper_ext_lower_bent",
                    "Asymmetrical; the upper leg is extended inline with the torso along the ground, while the lower leg is bent at the knee with the thigh at a shallow angle to the torso.",
                ),
            ]
            for st_id, clause in std_clauses:
                options.append({
                    "id": f"side_std_{st_id}",
                    "label": clause,
                    "updates": {"side_leg_clause": clause, "crossed_legs_modifier": ""},
                })

            # Crossed Regime 2 in Side-Lying
            clause_reg2 = (
                "The legs are crossed, with the upper leg bent at the knee "
                "and crossed over the extended lower leg."
            )
            options.append({
                "id": "side_std_reg2",
                "label": f"Crossed Regime 2 (Upper Bent Over Extended Lower): {clause_reg2}",
                "updates": {
                    "side_leg_clause": clause_reg2,
                    "crossed_legs_modifier": ", with the legs crossed",
                },
            })

    options = organize_leg_pair_options(options)

    return {
        "id": "lying_on_side_leg_details",
        "title": "Lying on Side — Leg Configuration",
        "prompt": "Select the exact side-lying leg stacking or lift configuration:",
        "options": options,
    }


# ----------------------------------------------------------------------------
# 10. LYING ON STOMACH (PRONE) NODES
# ----------------------------------------------------------------------------

def _build_lying_on_stomach_archetype_node(state: dict) -> dict:
    vis = compute_visibility_flags(state)
    legs_vis = vis["legs_visible"]

    prop_variants = [
        ("none", ""),
        ("elbows", ", propped up on the elbows"),
        ("hand_head", ", with the head propped on the hand"),
        ("arm_cam", ", with one arm extended toward the camera"),
    ]
    hip_variants = [
        ("flat", "", False),
        ("raised", ", with the hips raised", True),
    ]

    options = []

    if legs_vis == "none":
        for p_id, p_txt in prop_variants:
            for h_id, h_txt, h_bool in hip_variants:
                options.append({
                    "id": f"prone_cropped_std_{p_id}_{h_id}",
                    "label": f"Lying on stomach{p_txt}{h_txt} (legs 100% cropped out)",
                    "updates": {
                        "pose_archetype": "prone_standard",
                        "prone_base_text": f"Lying on stomach{p_txt}{h_txt}",
                        "prone_hips_raised": h_bool,
                        "crossed_legs_modifier": "",
                    },
                })
                options.append({
                    "id": f"prone_glute_shelf_{p_id}_{h_id}",
                    "label": f"Lying on stomach in a glute-shelf pose{p_txt}{h_txt} (head-end prone view, 100% of thighs/legs occluded behind pelvis)",
                    "updates": {
                        "pose_archetype": "prone_glute_shelf",
                        "prone_base_text": f"Lying on stomach in a glute-shelf pose{p_txt}{h_txt}",
                        "prone_hips_raised": h_bool,
                        "crossed_legs_modifier": "",
                    },
                })
        return {
            "id": "lying_on_stomach_archetype",
            "title": "Lying on Stomach — Pose Archetype (Legs Not Visible)",
            "prompt": "Select the prone pose archetype when legs are 100% cropped or occluded:",
            "options": options,
        }

    archetype_defs = [
        ("prone_standard", "Lying on stomach", "Standard prone (legs extended inline or knees bent with shins raised in air)"),
        ("prone_frog", "Lying on stomach in a frog pose", "Bilateral frog pose (thighs abducted + knees bent + shins level along ground)"),
        ("prone_w_spread", "Lying on stomach in a W-spread pose", "Bilateral W-spread pose (thighs abducted + knees bent + shins angled upward/vertical in air)"),
        ("prone_reverse_butterfly", "Lying on stomach in a reverse butterfly pose", "Bilateral reverse butterfly (thighs abducted + shins angled upward and inward + soles facing each other)"),
        ("prone_l_split", "Lying on stomach in an L-split pose", "Unilateral L-split along ground (one knee bent with shin in air, other leg extended to the side)"),
        ("prone_half_frog", "Lying on stomach in a half-frog pose", "Unilateral half-frog along ground (one leg bent/abducted along ground, other leg inline)"),
    ]

    for arch_id, arch_prefix, arch_desc in archetype_defs:
        for p_id, p_txt in prop_variants:
            if p_id == "arm_cam" and arch_id != "prone_standard":
                continue
            for h_id, h_txt, h_bool in hip_variants:
                full_text = f"{arch_prefix}{p_txt}{h_txt}"
                options.append({
                    "id": f"{arch_id}_{p_id}_{h_id}",
                    "label": f"{full_text} — {arch_desc}",
                    "updates": {
                        "pose_archetype": arch_id,
                        "prone_base_text": full_text,
                        "prone_hips_raised": h_bool,
                        "crossed_legs_modifier": "",
                    },
                })

    return {
        "id": "lying_on_stomach_archetype",
        "title": "Lying on Stomach — Prone Archetype",
        "prompt": "Select the prone pose archetype, upper-body prop, and hip-elevation state:",
        "options": options,
    }


def _build_lying_on_stomach_leg_details_node(state: dict) -> dict:
    vis = compute_visibility_flags(state)
    flush_side = is_flush_side_view(state)
    pair_labels = get_leg_pair_labels(state)
    archetype = state.get("pose_archetype", "prone_standard")
    options = []

    # 1. Prone Frog Pose
    if archetype == "prone_frog":
        if not vis["knees_visible"]:
            for sp_id, sp_txt in [
                ("wide", "spread wide apart, with the thighs level and angled outward"),
                ("full", "spread fully apart, with the thighs level and angled sharply outward"),
            ]:
                options.append({
                    "id": f"prone_frog_crop_{sp_id}",
                    "label": f"Cropped above knees: The legs are {sp_txt}.",
                    "updates": {"prone_leg_clause": f"The legs are {sp_txt}."},
                })
        elif flush_side:
            for lat_id, lat_txt in [
                ("deep", "opened deeply laterally and bent"),
                ("frog", "opened fully laterally in a frog split"),
            ]:
                clause = f"The legs are {lat_txt}, with the thighs level and the shins level along the ground."
                options.append({
                    "id": f"prone_frog_side_{lat_id}",
                    "label": clause,
                    "updates": {"prone_leg_clause": clause},
                })
        else:
            for sp_id, sp_txt, out_txt in [
                ("wide_bent", "spread wide apart and bent", "angled outward"),
                ("wide_sharp", "spread wide apart and sharply bent", "angled outward"),
                ("frog", "spread fully apart in a frog split", "angled sharply outward"),
            ]:
                for th_pitch in ["level", "angled backward"]:
                    for ft_id, ft_txt in [
                        ("none", ""),
                        ("close", ", with the feet close together"),
                        ("touching", ", with the feet touching"),
                    ]:
                        clause = (
                            f"The legs are {sp_txt}, with the thighs {th_pitch} and {out_txt} "
                            f"and the shins level along the ground{ft_txt}."
                        )
                        options.append({
                            "id": f"prone_frog_{sp_id}_{th_pitch.replace(' ', '_')}_{ft_id}",
                            "label": clause,
                            "updates": {"prone_leg_clause": clause},
                        })

    # 2. Prone W-Spread Pose
    elif archetype == "prone_w_spread":
        for sp_id, sp_txt, out_txt in [
            ("wide_bent", "spread wide apart and bent", "angled outward"),
            ("wide_sharp", "spread wide apart and sharply bent", "angled outward"),
            ("frog", "spread fully apart in a frog split", "angled sharply outward"),
        ]:
            for th_pitch in ["angled backward", "level"]:
                for sh_id, sh_txt in [("up", "angled upward in the air"), ("vert", "vertical in the air")]:
                    clause = (
                        f"The legs are {sp_txt}, with the thighs {th_pitch} and {out_txt} "
                        f"and the shins {sh_txt}."
                    )
                    options.append({
                        "id": f"prone_w_{sp_id}_{th_pitch.replace(' ', '_')}_{sh_id}",
                        "label": clause,
                        "updates": {"prone_leg_clause": clause},
                    })

    # 3. Prone Reverse Butterfly Pose
    elif archetype == "prone_reverse_butterfly":
        for sp_id, sp_txt, out_txt in [
            ("wide_bent", "spread wide apart and bent", "angled outward"),
            ("wide_sharp", "spread wide apart and sharply bent", "angled outward"),
            ("frog", "spread fully apart in a frog split", "angled sharply outward"),
        ]:
            for th_pitch in ["angled backward", "level"]:
                for ft_id, ft_txt in [("close", "close together"), ("touching", "touching")]:
                    clause = (
                        f"The legs are {sp_txt}, with the thighs {th_pitch} and {out_txt} "
                        f"and the shins angled upward and inward, with the feet {ft_txt} and the soles facing each other."
                    )
                    options.append({
                        "id": f"prone_revbf_{sp_id}_{th_pitch.replace(' ', '_')}_{ft_id}",
                        "label": clause,
                        "updates": {"prone_leg_clause": clause},
                    })

    # 4. Prone L-Split Pose
    elif archetype == "prone_l_split":
        for first_leg, second_leg in (pair_labels, pair_labels[::-1]):
            for bend_id, bend_txt in [("bent", "bent"), ("sharp", "sharply bent")]:
                for sh_id, sh_txt in [
                    ("up_air", "angled upward in the air"),
                    ("vert_air", "vertical in the air"),
                    ("glutes", "angled upward toward the glutes"),
                ]:
                    clause = (
                        f"The legs are in an L-split along the ground, with the {first_leg} leg {bend_txt} at the knee "
                        f"with the shin {sh_txt}, and the {second_leg} leg extended to the side."
                    )
                    options.append({
                        "id": f"prone_lsplit_{first_leg}_{bend_id}_{sh_id}",
                        "label": clause,
                        "updates": {"prone_leg_clause": clause},
                    })

    # 5. Prone Half-Frog Pose (All 3 Visibility States)
    elif archetype == "prone_half_frog":
        # State 1: Both thighs visible
        for first_leg, second_leg in (pair_labels, pair_labels[::-1]):
            for th1_id, th1_txt in [
                ("out", "angled outward"),
                ("sharp_out", "angled sharply outward"),
                ("perp", "perpendicular to the torso"),
            ]:
                for sh1_id, sh1_txt in [
                    ("bwd", "angled backward"),
                    ("lvl", "level along the ground"),
                    ("up_air", "angled upward in the air"),
                    ("vert_air", "vertical in the air"),
                ]:
                    for leg2_id, leg2_txt in [
                        ("ext", "extended along the ground, with the thigh inline with the torso"),
                        ("bent_up", "bent at the knee with the thigh inline with the torso and the shin angled upward in the air"),
                        ("bent_vert", "bent at the knee with the thigh inline with the torso and the shin vertical in the air"),
                    ]:
                        clause = (
                            f"Asymmetrical; the {first_leg} leg is bent at the knee along the ground "
                            f"with the thigh {th1_txt} and the shin {sh1_txt}, "
                            f"while the {second_leg} leg is {leg2_txt}."
                        )
                        options.append({
                            "id": f"prone_hf_s1_{first_leg}_{th1_id}_{sh1_id}_{leg2_id}",
                            "label": f"State 1 (Both Thighs Visible): {clause}",
                            "updates": {"prone_leg_clause": clause},
                        })

        # State 2: Rear thigh occluded behind torso, rear shin visible in air behind body
        for th1_id, th1_txt in [("out", "angled outward"), ("perp", "perpendicular to the torso")]:
            for sh1_id, sh1_txt in [("bwd", "angled backward"), ("lvl", "level along the ground")]:
                for sh2_id, sh2_txt in [("up", "angled upward"), ("vert", "vertical")]:
                    clause_s2 = (
                        f"Asymmetrical; the near leg is bent at the knee along the ground "
                        f"with the thigh {th1_txt} and the shin {sh1_txt}, "
                        f"while the far shin is {sh2_txt} in the air behind the body."
                    )
                    options.append({
                        "id": f"prone_hf_s2_{th1_id}_{sh1_id}_{sh2_id}",
                        "label": f"State 2 (Far Thigh Occluded, Far Shin Visible): {clause_s2}",
                        "updates": {"prone_leg_clause": clause_s2},
                    })

        # State 3: Rear leg & shin 100% occluded behind near hip/torso
        for bend_id, bend_txt in [("bent", "bent"), ("sharp", "sharply bent")]:
            for th1_id, th1_txt in [
                ("out", "angled outward"),
                ("sharp_out", "angled sharply outward"),
                ("perp", "perpendicular to the torso"),
            ]:
                for sh1_id, sh1_txt in [("bwd", "angled backward"), ("lvl", "level along the ground")]:
                    clause_s3 = (
                        f"The near leg is {bend_txt} at the knee along the ground, "
                        f"with the thigh {th1_txt} and the shin {sh1_txt}."
                    )
                    options.append({
                        "id": f"prone_hf_s3_{bend_id}_{th1_id}_{sh1_id}",
                        "label": f"State 3 (Far Leg 100% Occluded): {clause_s3}",
                        "updates": {"prone_leg_clause": clause_s3},
                    })

    # 6. Standard Prone (Extended Inline, 4-Tier Shin Elevation + Acute Fold, Asymmetrical, Crossed Ankles)
    else:
        if not vis["knees_visible"]:
            for sp_id, sp_txt in [
                ("together", "held together"), ("loosely_together", "loosely held together"), ("hip", "at hip width"),
                ("apart", "spread apart"),
                ("wide", "spread wide apart"),
            ]:
                if flush_side and sp_id != "together":
                    continue
                clause = f"The legs are {sp_txt}, with the thighs inline with the torso."
                options.append({
                    "id": f"prone_std_crop_{sp_id}",
                    "label": f"Cropped above knees: {clause}",
                    "updates": {"prone_leg_clause": clause, "crossed_legs_modifier": ""},
                })
        else:
            # 6A. Extended Inline Along Ground
            if flush_side:
                options.append({
                    "id": "prone_ext_side",
                    "label": "Extended Inline (Flush Side): The legs are held together and extended, with the thighs inline with the torso.",
                    "updates": {
                        "prone_leg_clause": "The legs are held together and extended, with the thighs inline with the torso.",
                        "crossed_legs_modifier": "",
                    },
                })
            else:
                for sp_id, sp_txt in [
                    ("together", "held together"), ("loosely_together", "loosely held together"), ("hip", "at hip width"),
                    ("apart", "spread apart"),
                    ("wide", "spread wide apart"),
                ]:
                    clause = f"The legs are {sp_txt} and extended, with the thighs inline with the torso."
                    options.append({
                        "id": f"prone_ext_{sp_id}",
                        "label": f"Extended Inline: {clause}",
                        "updates": {"prone_leg_clause": clause, "crossed_legs_modifier": ""},
                    })

            # 6B. Bent Knees with 4-Tier Shin Elevation + Acute Prone Fold
            spacings = [("together", "held together"), ("loosely_together", "loosely held together")] if flush_side else [
                ("together", "held together"), ("loosely_together", "loosely held together"), ("hip", "at hip width"),
                ("apart", "spread apart"),
                ("wide", "spread wide apart"),
            ]
            for sp_id, sp_txt in spacings:
                for bend_id, bend_txt, sh_id, sh_txt in [
                    ("slight", "slightly bent", "slight_air", "slightly raised off the ground"),
                    ("bent", "bent", "up_air", "angled upward in the air"),
                    ("bent", "bent", "vert_air", "vertical in the air"),
                    ("sharp", "sharply bent", "glutes", "angled upward toward the glutes"),
                ]:
                    clause = (
                        f"The legs are {sp_txt} and {bend_txt} at the knees, "
                        f"with the thighs inline with the torso and the shins {sh_txt}."
                    )
                    options.append({
                        "id": f"prone_bent_{sp_id}_{bend_id}_{sh_id}",
                        "label": f"Prone Shin Elevation: {clause}",
                        "updates": {"prone_leg_clause": clause, "crossed_legs_modifier": ""},
                    })

            # 6C. Crossed at the Ankles in Prone (Regime 5 — Double-Up Rule Active)
            for sh_id, sh_txt in [
                ("up_air", "angled upward in the air"),
                ("vert_air", "vertical in the air"),
                ("glutes", "angled upward toward the glutes"),
            ]:
                clause_c5 = (
                    f"The legs are held together and bent at the knees, "
                    f"with the thighs inline with the torso and the shins {sh_txt}, crossed at the ankles."
                )
                options.append({
                    "id": f"prone_reg5_{sh_id}",
                    "label": f"Crossed Regime 5 (Prone Shins Raised, Crossed at Ankles): {clause_c5}",
                    "updates": {
                        "prone_leg_clause": clause_c5,
                        "crossed_legs_modifier": ", with the legs crossed",
                    },
                })

            # 6D. Asymmetrical Prone (One Leg Bent with Shin in Air, One Leg Extended Inline)
            for first_leg, second_leg in (pair_labels, pair_labels[::-1]):
                for sh_id, sh_txt in [
                    ("slight_air", "slightly raised off the ground"),
                    ("up_air", "angled upward in the air"),
                    ("vert_air", "vertical in the air"),
                    ("glutes", "angled upward toward the glutes"),
                ]:
                    clause_asym = (
                        f"Asymmetrical; the {first_leg} leg is bent at the knee with the thigh inline with the torso "
                        f"and the shin {sh_txt}, while the {second_leg} leg is extended along the ground, "
                        f"with the thigh inline with the torso."
                    )
                    options.append({
                        "id": f"prone_asym_{first_leg}_{sh_id}",
                        "label": f"Asymmetrical Prone Shin Lift: {clause_asym}",
                        "updates": {"prone_leg_clause": clause_asym, "crossed_legs_modifier": ""},
                    })

    options = organize_leg_pair_options(options)

    return {
        "id": "lying_on_stomach_leg_details",
        "title": "Lying on Stomach — Leg Configuration",
        "prompt": "Select the exact convention clause for the prone leg geometry:",
        "options": options,
    }
NODE_BUILDERS = {
    # Phase 1: Upstream Gatekeepers
    "primary_framing": _build_framing_node,
    "hip_up_leg_visibility": _build_hip_up_leg_visibility_node,
    "secondary_crop": _build_secondary_crop_and_occlusion_node,
    "camera_azimuth_bracket": _build_camera_azimuth_bracket_node,
    "camera_azimuth_detail": _build_camera_azimuth_detail_node,
    "camera_longitudinal_side": _build_camera_longitudinal_side_node,
    "camera_elevation_group": _build_camera_elevation_group_node,
    "camera_elevation_tier": _build_camera_elevation_tier_node,
    "camera_perspective": _build_camera_perspective_node,

    # Phase 2 Group A: Standing, Bending Over, Pelvic Undershot, Crouching, Kneeling
    "standing_archetype": _build_standing_archetype_node,
    "standing_hip_cock_toggle": _build_standing_hip_cock_toggle_node,
    "standing_propped_surface": _build_standing_propped_surface_node,
    "standing_step_knee_bend": _build_standing_step_knee_node,
    "standing_thigh_cross_knee_bend": _build_standing_thigh_cross_knee_node,
    "standing_cross_tier": _build_standing_cross_tier_node,
    "standing_split_bend": _build_standing_split_bend_node,
    "standing_split_torso_direction": _build_standing_split_torso_node,
    "standing_step_thigh_orientation": _build_standing_step_thigh_node,
    "standing_knee_pop_thigh_orientation": _build_standing_knee_pop_thigh_node,
    "standing_thigh_contact": _build_standing_thigh_contact_node,
    "standing_side_sway_shift": _build_side_sway_shift_node,
    "standing_side_sway_side": _build_side_sway_side_node,
    "standing_flush_knee_bend": _build_flush_wall_knee_node,
    "standing_generic_forward_degree": _build_generic_both_forward_degree_node,
    "standing_generic_both_knee_bend": _build_generic_both_knees_node,
    "standing_generic_width": _build_generic_standing_width_node,
    "standing_generic_detail": _build_generic_standing_detail_node,
    "standing_generic_shift": _build_generic_standing_shift_node,
    "standing_generic_bend": _build_generic_standing_bend_node,
    "standing_generic_side": _build_generic_standing_side_node,
    "standing_stagger": _build_standing_stagger_node,
    "standing_stagger_side": _build_standing_stagger_side_node,
    "standing_leg_details": _build_standing_leg_details_node,
    "standing_foot_stance": _build_standing_foot_stance_node,
    "standing_distal_orientation": _build_standing_distal_orientation_node,
    "standing_distal_angle_tier": _build_standing_distal_angle_tier_node,
    "standing_lift_height": _build_standing_lift_height_node,
    "bending_over_archetype": _build_bending_over_archetype_node,
    "nadir_undershot_archetype": _build_nadir_undershot_archetype_node,
    "crouching_archetype": _build_crouching_archetype_node,
    "crouching_leg_details": _build_crouching_leg_details_node,
    "crouching_foot_stance": _build_crouching_foot_stance_node,
    "kneeling_archetype": _build_kneeling_archetype_node,
    "kneeling_leg_details": _build_kneeling_leg_details_node,
    "kneeling_shin_details": _build_kneeling_shin_details_node,

    # Phase 2 Group B: Sitting, Straddling, Lying on Back, Lying on Side, Lying on Stomach
    "pelvis_leg_regime": _build_pelvis_leg_regime_node,
    "sitting_archetype": _build_sitting_archetype_node,
    "sitting_recline": _build_sitting_recline_node,
    "sitting_rear_brace": _build_sitting_rear_brace_node,
    "sitting_rear_braced_module": _build_sitting_rear_braced_module_node,
    "sitting_surface": _build_sitting_surface_node,
    "sitting_seat_height": _build_sitting_seat_height_node,
    "sitting_lift_count": _build_sitting_lift_count_node,
    "sitting_lift_side": _build_sitting_lift_side_node,
    "sitting_thigh_lift_spacing": (lambda state, node_id="sitting_thigh_lift_spacing": _build_sitting_thigh_lift_dimension_node(node_id, state)),
    "sitting_thigh_lift_cross_over": _build_sitting_thigh_lift_cross_over_node,
    "sitting_thigh_lift_cross_depth": _build_sitting_thigh_lift_cross_depth_node,
    "sitting_thigh_lift_angle": (lambda state, node_id="sitting_thigh_lift_angle": _build_sitting_thigh_lift_dimension_node(node_id, state)),
    "sitting_thigh_lift_direction": (lambda state, node_id="sitting_thigh_lift_direction": _build_sitting_thigh_lift_dimension_node(node_id, state)),
    "sitting_thigh_lift_bend": (lambda state, node_id="sitting_thigh_lift_bend": _build_sitting_thigh_lift_dimension_node(node_id, state)),
    "sitting_thigh_lift_shin": (lambda state, node_id="sitting_thigh_lift_shin": _build_sitting_thigh_lift_dimension_node(node_id, state)),
    "sitting_thigh_lift_other_leg": (lambda state, node_id="sitting_thigh_lift_other_leg": _build_sitting_thigh_lift_dimension_node(node_id, state)),
    "sitting_thigh_lift_other_shin_direction": (lambda state, node_id="sitting_thigh_lift_other_shin_direction": _build_sitting_thigh_lift_dimension_node(node_id, state)),
    "sitting_thigh_lift_other_shin_degree": _build_sitting_thigh_lift_other_shin_degree_node,
    "sitting_thigh_lift_other_thigh": (lambda state, node_id="sitting_thigh_lift_other_thigh": _build_sitting_thigh_lift_dimension_node(node_id, state)),
    "sitting_thigh_lift_other_thigh_direction": _build_sitting_thigh_lift_other_thigh_direction_node,
    "sitting_thigh_lift_other_thigh_degree": _build_sitting_thigh_lift_other_thigh_degree_node,
    "sitting_thigh_lift_detail": _build_sitting_thigh_lift_detail_node,
    "sitting_leg_lift_detail": _build_sitting_leg_lift_detail_node,
    "sitting_leg_lift_thigh_cross": _build_sitting_leg_lift_thigh_cross_node,
    "sitting_leg_lift_thigh_cross_depth": _build_sitting_leg_lift_thigh_cross_depth_node,
    "sitting_knee_pop_side": _build_sitting_knee_pop_side_node,
    "sitting_knee_pop_bend": _build_sitting_knee_pop_bend_node,
    "sitting_knee_pop_detail": _build_sitting_knee_pop_detail_node,
    "sitting_spread_width": (lambda state, node_id="sitting_spread_width": _build_sitting_spread_dimension_node(node_id, state)),
    "sitting_spread_thigh_pitch": (lambda state, node_id="sitting_spread_thigh_pitch": _build_sitting_spread_dimension_node(node_id, state)),
    "sitting_spread_thigh_pitch_degree": (lambda state, node_id="sitting_spread_thigh_pitch_degree": _build_sitting_spread_dimension_node(node_id, state)),
    "sitting_spread_thigh_abduction": (lambda state, node_id="sitting_spread_thigh_abduction": _build_sitting_spread_dimension_node(node_id, state)),
    "sitting_spread_bend": (lambda state, node_id="sitting_spread_bend": _build_sitting_spread_dimension_node(node_id, state)),
    "sitting_spread_shin": (lambda state, node_id="sitting_spread_shin": _build_sitting_spread_dimension_node(node_id, state)),
    "sitting_spread_shin_degree": (lambda state, node_id="sitting_spread_shin_degree": _build_sitting_spread_dimension_node(node_id, state)),
    "sitting_spread_detail": _build_sitting_spread_detail_node,
    "sitting_splay_mode": _build_sitting_splay_mode_node,
    "sitting_splay_side": _build_sitting_splay_side_node,
    "sitting_splay_thigh_spacing": _build_sitting_splay_thigh_spacing_node,
    "sitting_splay_thigh_angle": _build_sitting_splay_thigh_angle_node,
    "sitting_splay_pattern": _build_sitting_splay_pattern_node,
    "sitting_splay_detail": _build_sitting_splay_detail_node,
    "sitting_splay_degree": _build_sitting_splay_degree_node,
    "sitting_splay_knee_rotation": _build_sitting_splay_knee_rotation_node,
    "sitting_m_spread_width": _build_sitting_m_spread_width_node,
    "sitting_m_spread_thigh_pitch": (lambda state: _build_sitting_m_spread_dimension_node("sitting_m_spread_thigh_pitch", state)),
    "sitting_m_spread_thigh_abduction": (lambda state: _build_sitting_m_spread_dimension_node("sitting_m_spread_thigh_abduction", state)),
    "sitting_m_spread_bend": (lambda state: _build_sitting_m_spread_dimension_node("sitting_m_spread_bend", state)),
    "sitting_m_spread_shin": (lambda state: _build_sitting_m_spread_dimension_node("sitting_m_spread_shin", state)),
    "sitting_m_spread_shin_degree": (lambda state: _build_sitting_m_spread_dimension_node("sitting_m_spread_shin_degree", state)),
    "sitting_m_spread_detail": _build_sitting_m_spread_detail_node,
    "sitting_hip_sit_detail": _build_sitting_hip_sit_detail_node,
    "sitting_perch_sit_detail": _build_sitting_perch_sit_detail_node,
    "sitting_tilted_v_side": _build_sitting_tilted_v_side_node,
    "sitting_tilted_v_width": _build_sitting_tilted_v_width_node,
    "sitting_tilted_v_detail": _build_sitting_tilted_v_detail_node,
    "sitting_tilted_v_thigh": _build_sitting_tilted_v_thigh_node,
    "sitting_tilted_v_direction": _build_sitting_tilted_v_direction_node,
    "sitting_tilted_v_lower": _build_sitting_tilted_v_lower_node,
    "sitting_tilted_v_lower_direction": _build_sitting_tilted_v_lower_direction_node,
    "sitting_tilted_v_feet": _build_sitting_tilted_v_feet_node,
    "sitting_knee_rotation": _build_sitting_knee_rotation_node,
    "sitting_knee_rotation_tier": _build_sitting_knee_rotation_tier_node,
    "sitting_stagger": _build_sitting_stagger_node,
    "sitting_stagger_side": _build_sitting_stagger_side_node,
    "sitting_foot_stance": _build_sitting_foot_stance_node,
    "sitting_lower_cross_tier": _build_sitting_lower_cross_tier_node,
    "sitting_foot_side": _build_sitting_foot_side_node,
    "sitting_crossed_over_leg": _build_sitting_crossed_over_leg_node,
    "sitting_crossed_module": _build_sitting_crossed_module_node,
    "sitting_crossed_recline": _build_sitting_crossed_recline_node,  # legacy-only; not part of the active flow
    "sitting_crossed_knee_gap": _build_sitting_crossed_knee_gap_node,
    "sitting_crossed_thigh_pitch": _build_sitting_crossed_thigh_pitch_node,
    "sitting_crossed_under_leg": _build_sitting_crossed_under_leg_node,
    "sitting_crossed_under_shin": _build_sitting_crossed_under_shin_node,
    "sitting_crossed_over_shin": _build_sitting_crossed_over_shin_node,
    "sitting_crossed_over_foot": _build_sitting_crossed_over_foot_node,
    "sitting_l_tuck_thigh_fold": _build_sitting_l_tuck_thigh_fold_node,
    "sitting_l_tuck_thigh_relation": _build_sitting_l_tuck_thigh_relation_node,
    "sitting_l_tuck_cross_depth": _build_sitting_l_tuck_cross_depth_node,
    "sitting_l_tuck_thigh_occlusion": _build_sitting_l_tuck_thigh_occlusion_node,
    "sitting_l_tuck_knee_bend": _build_sitting_l_tuck_knee_bend_node,
    "sitting_l_tuck_shin_relation": _build_sitting_l_tuck_shin_relation_node,
    "sitting_half_tuck_thigh_angle": _build_sitting_half_tuck_thigh_angle_node,
    "sitting_half_tuck_thigh_crossing": _build_sitting_half_tuck_thigh_crossing_node,
    "sitting_half_tuck_cross_depth": _build_sitting_half_tuck_cross_depth_node,
    "sitting_half_tuck_thigh_occlusion": _build_sitting_half_tuck_thigh_occlusion_node,
    "sitting_half_tuck_knee_bend": _build_sitting_half_tuck_knee_bend_node,
    "sitting_half_tuck_shin_visibility": _build_sitting_half_tuck_shin_visibility_node,
    "sitting_leg_details": _build_sitting_leg_details_node,
    "straddling_archetype": _build_straddling_archetype_node,
    "straddling_leg_details": _build_straddling_leg_details_node,
    "lying_on_back_archetype": _build_lying_on_back_archetype_node,
    "lying_on_back_leg_details": _build_lying_on_back_leg_details_node,
    "lying_on_side_archetype": _build_lying_on_side_archetype_node,
    "lying_on_side_leg_details": _build_lying_on_side_leg_details_node,
    "lying_on_stomach_archetype": _build_lying_on_stomach_archetype_node,
    "lying_on_stomach_leg_details": _build_lying_on_stomach_leg_details_node,

    # Phase 3 & 4: Shared Orthogonal Nodes, Camera Tilt & Placement
    "footwear": _build_footwear_node,
    "arm_configuration": _build_arm_configuration_node,
    "arm_limb_holding": _build_arm_limb_holding_and_reach_node,
    "pose_action": _build_pose_action_node,
    "full_alignment": _build_full_alignment_node,
    "torso_pitch": _build_torso_pitch_node,
    "torso_recline_side_lean": _build_torso_recline_side_lean_node,
    "torso_pitch_sideways_pair_tier": _build_torso_pitch_sideways_pair_tier_node,
    "torso_pitch_pair_sagittal_lean_degree": _build_torso_pitch_pair_sagittal_lean_degree_node,
    "torso_pitch_sideways_degree": _build_torso_pitch_sideways_degree_node,
    "torso_lean_degree": _build_torso_lean_degree_node,
    "torso_lateral_bend_degree": _build_torso_lateral_bend_degree_node,
    "torso_side_support": _build_torso_side_support_node,
    "torso_lateral_and_arch": _build_torso_lateral_and_arch_node,
    "torso_support_type": _build_torso_support_type_node,
    "torso_support_object": _build_torso_support_object_node,
    "torso_support_arm_count": _build_torso_support_arm_count_node,
    "torso_support_arm_part": _build_torso_support_arm_part_node,
    "torso_support_arm_target_category": _build_torso_support_arm_target_category_node,
    "torso_support_arm_target": _build_torso_support_arm_target_node,
    "torso_slouch_arch": _build_torso_slouch_arch_node,
    "torso_chest_and_twist": _build_torso_chest_and_twist_node,
    "torso_chest_pitch_degree": _build_torso_chest_pitch_degree_node,
    "torso_twist_direction": _build_torso_twist_direction_node,
    "torso_twist_degree": _build_torso_twist_degree_node,
    "shoulder_tilt": _build_shoulder_tilt_node,
    "shoulder_rotation": _build_shoulder_rotation_node,
    "pelvis_orientation": _build_pelvis_orientation_node,
    "secondary_figure": _build_secondary_figure_node,
    "secondary_figure_detail": _build_secondary_figure_rule_b_detail_node,
    "camera_tilt_direction": _build_camera_tilt_direction_node,
    "camera_tilt_strength": _build_camera_tilt_strength_node,
    "composition_placement": _build_composition_placement_node,
}


def _cropped_knees_hidden_override(state: dict) -> bool:
    """Visibility overrides for crops where knees are explicitly not visible."""
    return ((state.get("primary_framing") == "Knee-up framing" and state.get("knee_up_knees_visible", True) is False)
            or (state.get("primary_framing") == "Hip-up framing" and state.get("hip_up_legs_visible") is True))


_HIDDEN_KNEE_DETAIL = re.compile(r"\b(?:bend|bent|knees?|shins?|calves|feet|foot|toes?)\b|\b(?:and|legs?(?:\s+(?:is|are))?)\s+straight\b", re.IGNORECASE)


def _cropped_visible_leg_options(node_id: str, state: dict, node: dict) -> dict:
    """Offer visible thigh details, not flexion or other cropped anatomy.

    Keep this explicit override separate from the ordinary crop pathways. Old
    saved records and every other framing retain their original options.
    """
    if not _cropped_knees_hidden_override(state):
        return node
    if node_id == "standing_archetype" or node_id == "standing_leg_details":
        for opt in node.get("options", []):
            oid = opt.get("id", "").removeprefix("choose_module_")
            if oid == "standing_split":
                opt["label"] = "Standing split pose (choose the visible raised thigh position)"
            elif oid == "standing_l_split":
                opt["label"] = "Standing L-split pose (choose the visible raised thigh angle)"
    if not node_id.endswith("_leg_details"):
        return node
    safe = []
    for opt in node.get("options", []):
        updates = opt.get("updates", {})
        clauses = [v for k, v in updates.items() if isinstance(v, str) and "clause" in k]
        if not any(_HIDDEN_KNEE_DETAIL.search(clause) for clause in clauses):
            safe.append(opt)
    if node_id == "kneeling_leg_details" and not any(o.get("id", "").startswith("kn_crop_") for o in safe):
        # The legacy kneeling choices couple thigh angle to knee flexion. Offer
        # separate visible-only alternatives rather than guessing the flexion.
        for width in ("held together", "loosely held together", "at hip width", "spread apart", "spread wide apart"):
            for angle in ("vertical", "angled forward", "angled backward"):
                suffix = " and angled outward" if width == "spread wide apart" else ""
                clause = f"The legs are {width}, with the thighs {angle}{suffix}"
                safe.append({"id": f"kn_crop_{width.replace(' ', '_')}_{angle.replace(' ', '_')}",
                             "label": clause, "updates": {"kneeling_leg_clause": clause}})
    node["options"] = safe
    return node


def _thigh_only_shift_wording(state: dict, text: Optional[str]) -> Optional[str]:
    """Describe shifted upper legs as thighs when only thighs show.

    This is presentation only: retain the canonical option updates and saved
    clauses so a later framing change can still use the original wording.
    """
    if not text or compute_visibility_flags(state)["legs_visible"] != "thighs_only":
        return text
    return _replace_shifted_leg(text)


def _replace_shifted_leg(text: str) -> str:
    return re.sub(r"\bleg(?= (?:is )?(?:shifted|shifts)\b)",
                  lambda m: "Thigh" if m[0][0].isupper() else "thigh", text,
                  flags=re.IGNORECASE)


def _thigh_only_shift_node(node_id: str, state: dict, node: dict) -> dict:
    shift_nodes = ("standing_side_sway_shift", "standing_side_sway_side",
                   "standing_generic_shift", "standing_generic_detail")
    if (not node_id.endswith("_leg_details") and node_id not in shift_nodes) or (
            compute_visibility_flags(state)["legs_visible"] != "thighs_only"):
        return node
    for opt in node.get("options", []):
        if isinstance(opt.get("label"), str):
            opt["label"] = _replace_shifted_leg(opt["label"])
    if node_id in ("standing_side_sway_shift", "standing_side_sway_side", "standing_generic_shift"):
        for key in ("title", "prompt"):
            if isinstance(node.get(key), str):
                node[key] = re.sub(r"\bleg\b", lambda m: "Thigh" if m[0][0].isupper() else "thigh",
                                   node[key], flags=re.IGNORECASE)
        if node_id == "standing_side_sway_side":
            for opt in node.get("options", []):
                opt["label"] = re.sub(r"\bleg\b", "thigh", opt.get("label", ""), flags=re.IGNORECASE)
    return node


def _cropped_safe_leg_caption(state: dict, clause: Optional[str]) -> Optional[str]:
    # Incompatible historical/custom configurations must never leak assertions
    # about invisible anatomy; leave them unchanged in saved state for undo.
    if (state.get("standing_both_forward_from_side") and clause
            and re.match(r"^The legs are (?:held together|at hip width|spread (?:moderately |wide )?apart), with the thighs angled forward\b", clause)
            and not _walking_both_thighs_visible(state)):
        return None
    knees_hidden = (not compute_visibility_flags(state)["knees_visible"] or any(
        region == "legs" and level in ("hip", "thigh", "knee") and count in
        ("one", "both", "left", "right", "near", "far", "lower", "upper")
        for region, count, level, _ in _secondary_details(state)))
    if state.get("standing_both_forward_from_side") and clause and knees_hidden:
        clause = re.sub(r", with one knee straight and the other (?:slightly |moderately |sharply )?bent\b", "", clause)
        clause = re.sub(r"(?<=forward) and (?:slightly )?bent at the knee\b", "", clause)
    clause = _thigh_only_shift_wording(state, clause)
    if not _cropped_knees_hidden_override(state):
        return clause
    if state.get("_silenced_leg_config"):
        return None
    if clause and _HIDDEN_KNEE_DETAIL.search(clause):
        # Preserve visible width and thigh direction for a narrow set of old
        # generated clauses; never attempt to rewrite arbitrary custom text.
        match = re.fullmatch(
            r"(The legs are (?:held together|loosely held together|at hip width|spread apart|spread wide apart))"
            r" and (?:(?:slightly|moderately|sharply) )?(?:bent|straight)"
            r"(, with the thighs (?:vertical|angled forward|angled outward|angled forward and outward))?\.?",
            clause)
        return (match[1] + (match[2] or "") + ".") if match else None
    return clause


def _walking_active(state: dict) -> bool:
    return state.get("pose_locomotion") is True and state.get("root_posture", "standing") == "standing"


def _walking_both_thighs_visible(state: dict) -> bool:
    return not any(region == "legs" and level == "hip" and count in
                   ("one", "both", "left", "right", "near", "far", "lower", "upper")
                   for region, count, level, _ in _secondary_details(state))


def _walking_both_feet_visible(state: dict) -> bool:
    return (compute_visibility_flags(state)["feet_visible"] and not any(
        ((region == "legs" and level in ("hip", "thigh", "knee", "ankle")) or
         (region == "feet" and level == "entire")) and count in
        ("one", "both", "left", "right", "near", "far", "lower", "upper")
        for region, count, level, _ in _secondary_details(state)))


def _walking_node(node_id: str, state: dict, node: dict) -> dict:
    """Keep a walking route deliberately short and avoid lateral mechanics."""
    if not _walking_active(state):
        return node
    if node_id == "standing_archetype":
        option = {"id": "standing_walking", "label": "Walking",
                  "updates": {"pose_archetype": "standing_walking", "standing_mode": "walking",
                              "standing_leg_clause": "", "standing_hip_cock": False,
                              "_silenced_leg_config": False, "standing_stagger_active": False}}
        node["options"] = _order_standing_archetypes([option], set())
        node["title"] = "Walking — Pose"
        node["prompt"] = "Select Walking to continue with the simplified walking configuration."
    elif node_id == "standing_leg_details":
        options = []
        for key, clause in (("together", "The legs are held together"), ("loose_together", "The legs are loosely held together"), ("hip_width", "The legs are at hip width")):
            options.append({"id": "walking_legs_" + key, "label": clause,
                "updates": {"standing_leg_clause": clause, "standing_trailing_leg_clause": "",
                            "standing_foot_stance_clause": "", "_silenced_leg_config": False,
                            "_silenced_standing_leg_details": False, "standing_stagger_active": True, "standing_stagger_tier": "", "standing_stagger_side": ""}})
        # Preserve an injected silent default in the extended UI.
        node["options"] = [o for o in node.get("options", []) if o.get("id") == "__silent_default__"] + options
        node["title"] = "Walking — Leg Configuration"
        node["prompt"] = "Choose the visible leg width, or omit it. Front-to-back stagger and feet are separate."
    elif node_id == "standing_foot_stance":
        allowed = {"__silent_default__", "omit_foot_stance", "stance_together", "stance_close_together", "stance_at_hip_width", "stance_in_a_line"}
        node["options"] = [o for o in node.get("options", []) if o.get("id") in allowed]
    elif node_id == "footwear":
        node["options"] = [o for o in node.get("options", []) if o.get("id") in ("__silent_default__", "none", "high_heels_planted")]
    elif node_id == "torso_pitch":
        node["options"] = [o for o in node.get("options", []) if "side" not in o.get("updates", {}).get("torso_base_pitch", "").lower() and o.get("updates", {}).get("torso_lean_direction") != "side"]
        node["modifiers"] = []
    elif node_id == "torso_lateral_and_arch":
        node["options"] = [o for o in node.get("options", []) if o.get("updates", {}).get("torso_lateral_mode", "none") in ("none", "slouched")]
    elif node_id in ("arm_configuration", "arm_limb_holding"):
        # Bracing/ground-support selections are static poses, not walking; in
        # particular, lateral vertical support implies a sideways torso lean.
        node["options"] = [o for o in node.get("options", []) if not re.search(
            r"\b(?:outward|outwards|braced|propped|leaning|backrest|support|ground|figure)\b", o.get("label", ""), re.I)]
    elif node_id == "pelvis_orientation":
        node["modifiers"] = [m for m in node.get("modifiers", []) if m.get("id") != "pelvis_side_sway"]
    return node


def _walking_route(node_id: str, state: dict) -> Optional[str]:
    if not _walking_active(state):
        return None
    vis = compute_visibility_flags(state)
    if node_id == "standing_archetype":
        return "standing_leg_details" if vis["legs_visible"] != "none" and _walking_both_thighs_visible(state) else _resolve_post_leg_phase3_entry(state)
    if node_id == "standing_leg_details":
        if state.get("_silenced_leg_config"):
            return _resolve_post_leg_phase3_entry(state)
        if _walking_both_feet_visible(state):
            return "standing_foot_stance"
        if _standing_stagger_visible(state):
            return "standing_stagger"
        return _resolve_post_leg_phase3_entry(state)
    if node_id == "standing_stagger":
        return "standing_stagger_side" if state.get("standing_stagger_tier") in _STANDING_STAGGER_LABELS else _resolve_post_leg_phase3_entry(state)
    if node_id in ("standing_stagger_side", "standing_foot_stance"):
        return _resolve_post_leg_phase3_entry(state)
    return None


def _walking_caption_state(state: dict) -> dict:
    """Suppress incompatible old mechanics without mutating saved answers."""
    if not _walking_active(state):
        return state
    clean = dict(state)
    clean.update(standing_generic_flow=False, standing_side_sway_flow=False,
                 standing_stagger_active=bool(state.get("standing_stagger_active")),
                 standing_trailing_leg_clause="", crossed_legs_modifier="", pelvis_side_sway=False,
                 standing_toe_in_combo=False, standing_distal_inward="none", standing_distal_outward="none",
                 standing_distal_splayed=False, standing_toes_propped="none", propped_on_toes=False,
                 standing_lifted_foot="none", standing_lift_thigh="", standing_lift_knee_bend="",
                 standing_base_lift_tier="", standing_wall_braced=False,
                 standing_step_knee_active=False, standing_step_thigh_active=False,
                 standing_knee_pop_thigh_active=False, standing_thigh_contact_active=False,
                 standing_cross_tier_active=False, standing_thigh_cross_knee_active=False,
                 torso_lateral_mode=("slouched" if state.get("torso_lateral_mode") == "slouched" else "none"), torso_side_support_flow=False,
                 torso_pitch_support_flow=False, torso_lateral_support_flow=False, torso_lateral_support=False,
                 standing_split_torso_direction="", unseen_support=False)
    if (not _walking_both_thighs_visible(state) or state.get("standing_mode") != "walking"
            or state.get("standing_leg_clause", "") not in ("The legs are held together", "The legs are at hip width")):
        clean["_silenced_leg_config"] = True
    if not _walking_both_feet_visible(state) or clean.get("standing_foot_stance_clause", "") not in ("", ", with the feet together", ", with the feet close together", ", with the feet at hip width", ", with the feet in a line"):
        clean["standing_foot_stance_clause"] = ""
    if "side" in state.get("torso_base_pitch", "").lower():
        clean["torso_base_pitch"] = ""
        clean["_silenced_torso_pitch"] = True
    for key in ("structural_arm_rule_a", "structural_arm_rule_bc", "arm_pose_clause"):
        if re.search(r"\b(?:outward|outwards|sideways|braced|propped|leaning|support|on the figure)\b", str(clean.get(key, "")), re.I):
            clean[key] = ""
    return clean


def _motion_pose_head(state: dict, base: str) -> str:
    if _walking_active(state):
        az = "" if state.get("_silenced_camera_azimuth") else state.get("camera_azimuth", "").lower()
        direction = (" across the frame" if "side view" in az or "broadside" in az else
                     " away from camera" if "rear view" in az else
                     " towards camera" if "front view" in az else "")
        base = "Walking" + direction
        if state.get("in_high_heels") and is_footwear_eligible(state):
            base += " in high heels"
        if state.get("pose_dance"):
            base += " while dancing"
    elif state.get("pose_dance") and state.get("root_posture", "standing") == "standing":
        base = _add_pelvic_pose_module(base, "dance")
    return base


def get_node(node_id: Optional[str], state: dict) -> dict:
    """Return the step definition dictionary for the requested node_id given current state."""
    if not node_id:
        node_id = "primary_framing"
    if _secondary_node_id(node_id):
        return _build_secondary_detail_node(node_id, state)
    origin = _surface_node_origin(node_id)
    if origin:
        return _build_support_surface_node(origin, state)
    detail_origin = _surface_detail_node_origin(node_id)
    if detail_origin:
        return _build_support_surface_detail_node(detail_origin, state)
    builder = NODE_BUILDERS.get(node_id)
    if builder is None:
        raise ValueError(f"Unknown node_id: {node_id!r}")
    return _thigh_only_shift_node(node_id, state, _walking_node(node_id, state, _cropped_visible_leg_options(node_id, state, _annotate_surface_options(node_id, builder(state)))))


def get_step_definition(step_id: Optional[str], state: dict) -> dict:
    """Alias for get_node() to support UI callers expecting get_step_definition."""
    return get_node(step_id, state)


def _is_leg_config_omitted(state: dict) -> bool:
    """Evaluate all Convention rules for dynamic omission of LEG CONFIGURATION."""
    vis = compute_visibility_flags(state)
    if vis["legs_visible"] == "none":
        return True

    arch = state.get("pose_archetype", "")
    if arch in (
        "standing_glute_shelf",
        "sitting_glute_shelf",
        "prone_glute_shelf",
        "glute_crest",
        "glute_crest_undershot",
        "standing_macro_thigh_slab",
        "supine_macro_thigh_slab",
    ):
        return True

    if arch == "side_glute_shelf" and not state.get("side_glute_shelf_trailing_feet", False):
        return True

    root = state.get("root_posture", "standing")
    if root == "bending_over" and not state.get("bending_over_needs_legs", True):
        return True

    if root == "pelvic_undershot" and not vis["knees_visible"]:
        return True

    return False


def _is_torso_omitted(state: dict) -> bool:
    """Evaluate all Convention rules for dynamic omission of TORSO ORIENTATION."""
    vis = compute_visibility_flags(state)
    if not vis["torso_visible"]:
        return True
    arch = state.get("pose_archetype", "")
    if arch in ("glute_crest", "glute_crest_undershot"):
        return True
    if state.get("root_posture") == "pelvic_undershot" and state.get("primary_framing") in ("Close-up", "Thigh-up"):
        return True
    return False


def _is_pelvis_omitted(state: dict) -> bool:
    """Evaluate all Convention rules for dynamic omission of PELVIS ORIENTATION."""
    vis = compute_visibility_flags(state)
    if not vis["pelvis_visible"]:
        return True
    arch = state.get("pose_archetype", "")
    if arch in ("glute_crest", "glute_crest_undershot"):
        return True
    if state.get("root_posture") == "pelvic_undershot" and state.get("primary_framing") in ("Close-up", "Thigh-up"):
        return True
    return False


def _resolve_torso_or_next(state: dict) -> str:
    if state.get("full_alignment"):
        return "secondary_figure"
    if not state.get("_full_alignment_asked", False):
        return "full_alignment"
    if not _is_torso_omitted(state):
        if state.get("root_posture") == "sitting" and _sitting_recline_prefix(state) in ("semi-reclined", "fully reclined"):
            return "torso_recline_side_lean"
        return "torso_pitch"
    return _resolve_pelvis_or_next(state)


def _resolve_pelvis_or_next(state: dict) -> str:
    if not _is_pelvis_omitted(state):
        return "pelvis_orientation"
    return "secondary_figure"


# Root postures where Phase 3.2a (Structural Arm Bracing & Support) remains active.
# Currently empty while structural arm bracing is handled via custom plates in Pose Actions;
# add a root_posture name here (e.g. "lying_on_side") to reinstate Phase 3.2a for that pose type.
STRUCTURAL_ARM_BRACING_ENABLED_POSTURES: set[str] = set()


def _is_structural_arm_bracing_enabled(state: dict) -> bool:
    """Return True if Phase 3.2a (Structural Arm Bracing & Support) is enabled for this state."""
    if state.get("enable_structural_arm_bracing"):
        return True
    if state.get("structural_arm_rule_a") or state.get("unseen_support"):
        return True
    return state.get("root_posture", "standing") in STRUCTURAL_ARM_BRACING_ENABLED_POSTURES


# Root postures where the inline Action Detail (`pose_action`) step remains active in `2. Pose`.
# Currently empty because solo actions are handled in the dedicated `Pose Actions` tab (`pose-actions`).
POSE_ACTION_ENABLED_POSTURES: set[str] = set()


def _is_pose_action_step_enabled(state: dict) -> bool:
    return state.get("root_posture", "") in POSE_ACTION_ENABLED_POSTURES


def _resolve_post_arm_phase_entry(state: dict) -> str:
    if _is_pose_action_step_enabled(state):
        return "pose_action"
    return _resolve_torso_or_next(state)


def _resolve_arm_phase_entry(state: dict) -> str:
    """Resolve entry into Phase 3.2 arm nodes after leg steps / footwear."""
    vis = compute_visibility_flags(state)
    if vis["legs_visible"] == "none" or _is_structural_arm_bracing_enabled(state):
        return "arm_configuration"
    if _is_leg_config_omitted(state):
        return _resolve_post_arm_phase_entry(state)
    return "arm_limb_holding"


def _resolve_post_leg_phase3_entry(state: dict) -> str:
    if is_footwear_eligible(state):
        return "footwear"
    return _resolve_arm_phase_entry(state)


def resolve_next_node_id(current_node_id: Optional[str], state: dict) -> str:
    """
    Deterministic DAG router. Given the current node ID and updated state,
    returns the next node ID or "DONE".
    """
    if not current_node_id:
        return "primary_framing"

    vis = compute_visibility_flags(state)
    root = state.get("root_posture", "standing")
    arch = state.get("pose_archetype", "")

    surface_next = _surface_route(current_node_id, state)
    if surface_next:
        return surface_next
    origin = _surface_any_node_origin(current_node_id)
    if origin:
        return resolve_next_node_id(origin, {**state, _surface_context_key(origin): ""})

    # ------------------------------------------------------------------------
    # PHASE 1: UPSTREAM GATEKEEPERS
    # ------------------------------------------------------------------------
    if current_node_id == "primary_framing":
        return "hip_up_leg_visibility" if state.get("primary_framing") == "Hip-up framing" and state.get("hip_up_ask_legs") else "secondary_crop"
    if current_node_id == "hip_up_leg_visibility":
        return "secondary_crop"

    secondary_next = _secondary_next(current_node_id, state)
    if secondary_next:
        return secondary_next

    if current_node_id == "camera_azimuth_bracket":
        bracket = state.get("azimuth_bracket", "")
        # Brackets that still require selecting left/right or sub-direction in camera_azimuth_detail:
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
        # If elevation was already locked by the bracket (e.g., nadir or zenith/nadir reclining):
        if bracket in ("nadir_override", "zenith_upright", "zenith_reclining", "nadir_below", "zenith_nadir_reclining"):
            return "camera_perspective"
        if _needs_camera_longitudinal_side(state):
            return "camera_longitudinal_side"
        return "camera_elevation_group"

    if current_node_id == "camera_azimuth_detail":
        bracket = state.get("azimuth_bracket", "")
        if bracket in (
            "upright_front_undershot",
            "head_angled_overhead",
            "foot_angled_overhead",
            "head_low_angle",
            "foot_low_angle",
        ) and state.get("camera_elevation"):
            return "camera_perspective"
        if _needs_camera_longitudinal_side(state):
            return "camera_longitudinal_side"
        return "camera_elevation_group"

    if current_node_id == "camera_longitudinal_side":
        return "camera_elevation_group"

    if current_node_id == "camera_elevation_group":
        if state.get("elevation_group") == "eye_level":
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

    # ------------------------------------------------------------------------
    # PHASE 2: POSTURE-SPECIFIC NODES — GROUP A
    walking_next = _walking_route(current_node_id, state)
    if walking_next:
        return walking_next

    # ------------------------------------------------------------------------
    # 1. Standing
    if current_node_id == "standing_archetype":
        if _is_leg_config_omitted(state):
            return _resolve_post_leg_phase3_entry(state)
        if not state.get("standing_pelvis_posthoc") and arch in (
            "standing_standard",
            "standing_weight_shift",
            "standing_wide_stance",
            "standing_split_stance",
            "standing_cross_step",
            "standing_knee_cross",
            "standing_propped",
        ):
            return "standing_hip_cock_toggle"
        return "standing_leg_details"

    if current_node_id == "standing_hip_cock_toggle":
        if state.get("standing_mode") == "propped":
            return "standing_propped_surface"
        return "standing_leg_details"

    if current_node_id == "standing_propped_surface":
        return "standing_leg_details"

    if current_node_id == "standing_split_torso_direction":
        return resolve_next_node_id("standing_leg_details", {**state, "standing_split_torso_active": False})

    if current_node_id == "standing_split_bend":
        return _resolve_post_leg_phase3_entry(state)

    if current_node_id == "standing_cross_tier":
        return resolve_next_node_id("standing_leg_details", {**state, "_standing_cross_tier_suppressed": True})

    if current_node_id == "standing_thigh_cross_knee_bend":
        return resolve_next_node_id("standing_leg_details", {**state, "standing_thigh_cross_knee_active": False, "_standing_cross_tier_suppressed": True})

    if current_node_id == "standing_step_knee_bend":
        return resolve_next_node_id("standing_leg_details", {**state, "standing_step_knee_active": False})

    if current_node_id == "standing_step_thigh_orientation":
        return resolve_next_node_id("standing_leg_details", {**state, "standing_step_knee_active": False, "standing_step_thigh_active": False})

    if current_node_id == "standing_knee_pop_thigh_orientation":
        return resolve_next_node_id("standing_leg_details", {**state, "standing_knee_pop_thigh_active": False})

    if current_node_id == "standing_side_sway_shift":
        if state.get("standing_side_sway_shift_tier") in ("slightly outward", "outward", "wide outward"):
            return "standing_side_sway_side"
        return resolve_next_node_id("standing_leg_details", {**state, "_sway_flow_suppressed": True})
    if current_node_id == "standing_side_sway_side":
        return resolve_next_node_id("standing_leg_details", {**state, "_sway_flow_suppressed": True})

    if current_node_id == "standing_generic_width":
        return "standing_generic_detail"
    if current_node_id == "standing_generic_detail":
        detail = state.get("standing_generic_detail", "")
        if (detail == "both_forward" and state.get("standing_mode") == "flush_wall_lean"
                and all(_generic_visible_side(state, side, "knee") for side in get_leg_pair_labels(state))):
            return "standing_flush_knee_bend"
        if detail == "both_forward" and _generic_both_forward_active(state):
            return "standing_generic_forward_degree"
        if detail == "shift":
            return "standing_generic_shift"
        if detail == "one_bent":
            return "standing_generic_bend"
        if detail in ("forward", "forward_bent", "backward", "overlap"):
            return "standing_generic_side"
        return resolve_next_node_id("standing_leg_details", {**state, "_standing_generic_suppressed": True})
    if current_node_id == "standing_generic_forward_degree":
        if _generic_both_knees_visible(state):
            return "standing_generic_both_knee_bend"
        return resolve_next_node_id("standing_leg_details", {**state, "_standing_generic_suppressed": True})
    if current_node_id == "standing_generic_both_knee_bend":
        return resolve_next_node_id("standing_leg_details", {**state, "_standing_generic_suppressed": True})
    if current_node_id == "standing_flush_knee_bend":
        return resolve_next_node_id("standing_leg_details", {**state, "_standing_generic_suppressed": True})
    if current_node_id in ("standing_generic_shift", "standing_generic_bend"):
        return "standing_generic_side"
    if current_node_id == "standing_generic_side":
        if state.get("standing_generic_side") == "both" and state.get("standing_generic_detail") in ("forward", "forward_bent"):
            if state.get("standing_mode") == "flush_wall_lean":
                if all(_generic_visible_side(state, side, "knee") for side in get_leg_pair_labels(state)):
                    return "standing_flush_knee_bend"
            elif _generic_both_forward_active(state):
                return "standing_generic_forward_degree"
        return resolve_next_node_id("standing_leg_details", {**state, "_standing_generic_suppressed": True})

    if current_node_id == "standing_thigh_contact":
        return resolve_next_node_id("standing_leg_details", {**state, "standing_stagger_active": False,
            "_standing_thigh_contact_suppressed": True, "_standing_generic_suppressed": True})

    if current_node_id in ("standing_stagger", "standing_stagger_side"):
        if current_node_id == "standing_stagger" and state.get("standing_stagger_tier") in _STANDING_STAGGER_LABELS:
            return "standing_stagger_side"
        return resolve_next_node_id("standing_leg_details", {**state, "standing_stagger_active": False,
            "standing_knee_pop_thigh_active": False, "standing_step_knee_active": False, "standing_step_thigh_active": False,
            "standing_split_bend_active": False, "standing_thigh_cross_knee_active": False, "_standing_cross_tier_suppressed": True, "_standing_generic_suppressed": True, "_sway_flow_suppressed": True})

    if current_node_id == "standing_leg_details":
        if (state.get("root_posture", "standing") == "standing" and state.get("standing_mode") == "side_sway"
                and state.get("standing_side_sway_flow") and not state.get("_sway_flow_suppressed") and not state.get("_silenced_leg_config")):
            return "standing_side_sway_shift"
        if _generic_standing_active(state) and not state.get("_standing_generic_suppressed"):
            return "standing_generic_width" if state.get("standing_generic_width") == "spread" else "standing_generic_detail"
        if state.get("standing_mode") in ("standing_split", "standing_l_split") and root == "standing":
            if _standing_split_torso_visible(state):
                return "standing_split_torso_direction"
            if _standing_split_knee_visible(state, "raised") or _standing_split_knee_visible(state, "supporting"):
                return "standing_split_bend"
            return _resolve_post_leg_phase3_entry(state)
        if _standing_cross_tier_context(state)[0]:
            return "standing_cross_tier"
        if _standing_thigh_cross_knee_target(state):
            return "standing_thigh_cross_knee_bend"
        if _needs_standing_knee_pop_thigh(state):
            return "standing_knee_pop_thigh_orientation"
        if _needs_standing_step_knee(state):
            return "standing_step_knee_bend"
        if _needs_standing_step_thigh(state):
            return "standing_step_thigh_orientation"
        if _needs_standing_stagger(state):
            return "standing_stagger"
        if _needs_standing_thigh_contact(state):
            return "standing_thigh_contact"
        if (
            vis["feet_visible"]
            and (not state.get("skip_standing_foot_stance", False) or _standing_soft_thigh_press(state))
            and root in ("standing", "bending_over")
        ):
            return "standing_foot_stance"
        if root == "standing" and vis["legs_visible"] != "none":
            return "standing_distal_orientation"
        return _resolve_post_leg_phase3_entry(state)

    if current_node_id == "standing_foot_stance":
        return "standing_distal_orientation" if root == "standing" else _resolve_post_leg_phase3_entry(state)

    if current_node_id == "standing_distal_orientation":
        if _standing_has_distal_angle(state):
            return "standing_distal_angle_tier"
        return "standing_lift_height" if _needs_standing_lift_height(state) else _resolve_post_leg_phase3_entry(state)

    if current_node_id == "standing_distal_angle_tier":
        return "standing_lift_height" if _needs_standing_lift_height(state) else _resolve_post_leg_phase3_entry(state)

    if current_node_id == "standing_lift_height":
        return _resolve_post_leg_phase3_entry(state)

    # 2. Bending Over
    if current_node_id == "bending_over_archetype":
        if state.get("bending_over_needs_legs", True) and not _is_leg_config_omitted(state):
            return "standing_leg_details"
        return _resolve_post_leg_phase3_entry(state)

    # 3. Pelvic Undershot
    if current_node_id == "nadir_undershot_archetype":
        if vis["knees_visible"] and not _is_leg_config_omitted(state):
            return "standing_leg_details"
        return _resolve_post_leg_phase3_entry(state)

    # 4. Crouching
    if current_node_id == "crouching_archetype":
        if _is_leg_config_omitted(state) or state.get("crouch_mode") == "cropped":
            return _resolve_post_leg_phase3_entry(state)
        return "crouching_leg_details"

    if current_node_id == "crouching_leg_details":
        if vis["feet_visible"] and not state.get("crouch_skip_feet", False):
            return "crouching_foot_stance"
        return _resolve_post_leg_phase3_entry(state)

    if current_node_id == "crouching_foot_stance":
        return _resolve_post_leg_phase3_entry(state)

    # 5. Kneeling
    if current_node_id == "kneeling_archetype":
        if _is_leg_config_omitted(state) or state.get("kneeling_category") in ("cropped", "glute_crest"):
            return _resolve_post_leg_phase3_entry(state)
        return "kneeling_leg_details"

    if current_node_id == "kneeling_leg_details":
        if vis["shins_visible"] and not state.get("kneeling_skip_shins", False):
            return "kneeling_shin_details"
        return _resolve_post_leg_phase3_entry(state)

    if current_node_id == "kneeling_shin_details":
        return _resolve_post_leg_phase3_entry(state)

    # ------------------------------------------------------------------------
    # PHASE 2: POSTURE-SPECIFIC NODES — GROUP B
    # ------------------------------------------------------------------------
    # 6. Sitting
    if current_node_id == "sitting_archetype":
        if arch in ("sitting_straddling", "straddling"):
            return "straddling_archetype"
        if arch == "sitting_rear_braced" and state.get("sitting_rear_braced_flow"):
            return "sitting_rear_brace"
        if state.get("sitting_recline_flow") and arch in _SITTING_NAMED_RECLINE_MODULES:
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
        if _is_leg_config_omitted(state):
            return _resolve_post_leg_phase3_entry(state)
        return _resolve_sitting_post_surface_leg_entry(state)

    if current_node_id == "pelvis_leg_regime":
        if root == "lying_on_back":
            return "lying_on_back_leg_details"
        if root == "lying_on_stomach":
            return "lying_on_stomach_leg_details"
        return _raw_sitting_leg_entry(state)

    if current_node_id == "sitting_recline":
        return "sitting_surface"

    if current_node_id == "sitting_rear_brace":
        return "sitting_rear_braced_module"

    if current_node_id == "sitting_rear_braced_module":
        return "sitting_surface"

    if current_node_id == "sitting_surface":
        if _sitting_seat_height_eligible(state):
            return "sitting_seat_height"
        return _resolve_sitting_post_surface_leg_entry(state)

    if current_node_id == "sitting_seat_height":
        return _resolve_sitting_post_surface_leg_entry(state)

    if current_node_id == "sitting_lift_count":
        cnt = state.get("sitting_lift_count", "both")
        if cnt == "single_side_hip":
            return "sitting_leg_details"
        if cnt == "single":
            return "sitting_lift_side"
        if arch == "sitting_thigh_lift":
            return "sitting_thigh_lift_spacing"
        return "sitting_leg_lift_detail"

    if current_node_id == "sitting_lift_side":
        if arch == "sitting_thigh_lift":
            return "sitting_thigh_lift_angle"
        return "sitting_leg_lift_detail"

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
        if current_node_id == "sitting_thigh_lift_angle":
            return "sitting_thigh_lift_direction"
        if current_node_id == "sitting_thigh_lift_bend" and state.get("sitting_lift_count") == "single":
            return "sitting_thigh_lift_other_leg"
        if current_node_id == "sitting_thigh_lift_direction" and not compute_visibility_flags(state)["knees_visible"]:
            return "sitting_thigh_lift_other_thigh" if state.get("sitting_lift_count") == "single" else _resolve_sitting_post_leg_entry(state)
        if current_node_id in ("sitting_thigh_lift_bend", "sitting_thigh_lift_shin") and not compute_visibility_flags(state)["knees_visible"]:
            return "sitting_thigh_lift_other_thigh" if state.get("sitting_lift_count") == "single" else _resolve_sitting_post_leg_entry(state)
        if current_node_id == "sitting_thigh_lift_shin" and state.get("sitting_lift_count") == "both":
            return _resolve_sitting_post_leg_entry(state)
        if current_node_id == "sitting_thigh_lift_other_leg" and state.get("sitting_thigh_lift_other_leg", "seated") != "seated":
            return _resolve_sitting_post_leg_entry(state)
        if current_node_id == "sitting_thigh_lift_other_shin_direction":
            if state.get("sitting_thigh_lift_other_shin_direction", "vertical") == "vertical":
                return "sitting_thigh_lift_other_thigh"
        if current_node_id == "sitting_thigh_lift_other_thigh_direction":
            if state.get("sitting_thigh_lift_other_thigh_direction", "neutral") != "outward":
                return _resolve_sitting_post_leg_entry(state)
        return thigh_lift_flow[current_node_id]

    if current_node_id == "sitting_thigh_lift_other_thigh_degree":
        return _resolve_sitting_post_leg_entry(state)

    if current_node_id == "sitting_thigh_lift_detail":
        return _resolve_sitting_post_leg_entry(state)
    if current_node_id == "sitting_leg_lift_detail":
        if arch == "sitting_leg_lift" and state.get("sitting_lift_count", "both") == "both":
            return "sitting_stagger"
        return "sitting_leg_lift_thigh_cross" if arch == "sitting_leg_lift" else _resolve_sitting_post_leg_entry(state)
    if current_node_id == "sitting_stagger" and arch == "sitting_leg_lift":
        return "sitting_stagger_side" if state.get("sitting_stagger_tier") in _STANDING_STAGGER_LABELS else "sitting_leg_lift_thigh_cross"
    if current_node_id == "sitting_stagger_side" and arch == "sitting_leg_lift":
        return "sitting_leg_lift_thigh_cross"
    if current_node_id == "sitting_leg_lift_thigh_cross":
        return ("sitting_leg_lift_thigh_cross_depth"
                if state.get("sitting_leg_lift_thigh_cross_over") not in (None, "", "none")
                else _resolve_sitting_post_leg_entry(state))
    if current_node_id == "sitting_leg_lift_thigh_cross_depth":
        return _resolve_sitting_post_leg_entry(state)

    if current_node_id == "sitting_knee_pop_side":
        return "sitting_knee_pop_bend" if compute_visibility_flags(state)["knees_visible"] else "sitting_knee_pop_detail"

    if current_node_id == "sitting_knee_pop_bend":
        return "sitting_knee_pop_detail"

    if current_node_id == "sitting_knee_pop_detail":
        return _resolve_sitting_post_leg_entry(state)

    spread_flow = {
        "sitting_spread_width": "sitting_spread_thigh_pitch",
        "sitting_spread_thigh_pitch": "sitting_spread_thigh_pitch_degree",
        "sitting_spread_thigh_pitch_degree": "sitting_spread_thigh_abduction",
        "sitting_spread_thigh_abduction": "sitting_spread_bend",
        "sitting_spread_bend": "sitting_spread_shin",
        "sitting_spread_shin": "sitting_spread_shin_degree",
    }
    if current_node_id in spread_flow:
        vis = compute_visibility_flags(state)
        if current_node_id == "sitting_spread_thigh_pitch":
            return ("sitting_spread_thigh_pitch_degree" if state.get("sitting_spread_thigh_pitch") == "upward"
                    else "sitting_spread_thigh_abduction")
        if current_node_id == "sitting_spread_thigh_abduction" and not vis["knees_visible"]:
            return "sitting_spread_shin" if vis["shins_visible"] else _resolve_sitting_post_leg_entry(state)
        if current_node_id == "sitting_spread_bend":
            if not vis["knees_visible"] or not vis["shins_visible"] or state.get("sitting_spread_bend") == "straight":
                return _resolve_sitting_post_leg_entry(state)
        if current_node_id == "sitting_spread_shin" and state.get("sitting_spread_shin") == "vertical":
            return _resolve_sitting_post_leg_entry(state)
        return spread_flow[current_node_id]
    if current_node_id in ("sitting_spread_shin_degree", "sitting_spread_detail"):
        return _resolve_sitting_post_leg_entry(state)

    if current_node_id == "sitting_splay_mode":
        if state.get("sitting_splay_mode") == "asymmetrical":
            return "sitting_splay_side"
        return "sitting_splay_thigh_spacing"

    if current_node_id == "sitting_splay_side":
        return "sitting_splay_thigh_spacing"

    if current_node_id == "sitting_splay_thigh_spacing":
        return "sitting_splay_thigh_angle"

    if current_node_id == "sitting_splay_thigh_angle":
        return "sitting_splay_pattern" if state.get("sitting_splay_mode") == "asymmetrical" else "sitting_splay_degree"

    if current_node_id == "sitting_splay_pattern":
        if state.get("sitting_splay_pattern") == "unseen":
            return _resolve_sitting_post_leg_entry(state)
        return "sitting_splay_degree"

    if current_node_id == "sitting_splay_detail":
        return _resolve_sitting_post_leg_entry(state)

    if current_node_id == "sitting_splay_degree":
        if state.get("sitting_splay_mode") == "asymmetrical" and compute_visibility_flags(state)["knees_visible"]:
            return "sitting_splay_knee_rotation"
        return _resolve_sitting_post_leg_entry(state)

    if current_node_id == "sitting_splay_knee_rotation":
        return _resolve_sitting_post_leg_entry(state)

    m_spread_flow = {
        "sitting_m_spread_width": "sitting_m_spread_thigh_pitch",
        "sitting_m_spread_thigh_pitch": "sitting_m_spread_thigh_abduction",
        "sitting_m_spread_thigh_abduction": "sitting_m_spread_bend",
        "sitting_m_spread_bend": "sitting_m_spread_shin",
        "sitting_m_spread_shin": "sitting_m_spread_shin_degree",
    }
    if current_node_id in m_spread_flow:
        visibility = compute_visibility_flags(state)
        if current_node_id == "sitting_m_spread_thigh_abduction" and not visibility["knees_visible"]:
            return "sitting_m_spread_shin" if visibility["shins_visible"] else _resolve_sitting_post_leg_entry(state)
        if current_node_id == "sitting_m_spread_bend" and (
            not visibility["knees_visible"] or not visibility["shins_visible"]
            or state.get("sitting_m_spread_bend") == "straight"):
            return _resolve_sitting_post_leg_entry(state)
        if current_node_id == "sitting_m_spread_shin" and state.get("sitting_m_spread_shin") == "vertical":
            return _resolve_sitting_post_leg_entry(state)
        return m_spread_flow[current_node_id]
    if current_node_id in ("sitting_m_spread_shin_degree", "sitting_m_spread_detail"):
        return _resolve_sitting_post_leg_entry(state)

    if current_node_id == "sitting_hip_sit_detail":
        return _resolve_sitting_post_leg_entry(state)

    if current_node_id == "sitting_perch_sit_detail":
        return _resolve_sitting_post_leg_entry(state)

    if current_node_id == "sitting_tilted_v_side":
        return "sitting_tilted_v_width"

    if current_node_id == "sitting_tilted_v_width":
        return "sitting_tilted_v_thigh"

    if current_node_id == "sitting_tilted_v_thigh":
        return "sitting_tilted_v_direction"

    if current_node_id == "sitting_tilted_v_direction":
        return "sitting_tilted_v_detail"

    if current_node_id == "sitting_tilted_v_detail":
        if compute_visibility_flags(state)["knees_visible"]:
            return "sitting_tilted_v_lower_direction"
        return _resolve_sitting_post_leg_entry(state)

    if current_node_id == "sitting_tilted_v_lower_direction":
        return "sitting_tilted_v_lower"

    if current_node_id == "sitting_tilted_v_lower":
        return _resolve_sitting_post_leg_entry(state)

    if current_node_id == "sitting_tilted_v_feet":
        return _resolve_post_leg_phase3_entry(state)

    if current_node_id == "sitting_knee_rotation":
        if _sitting_has_knee_rotation(state):
            return "sitting_knee_rotation_tier"
        if _sitting_stagger_eligible(state):
            return "sitting_stagger"
        if _sitting_foot_stance_eligible(state):
            return "sitting_foot_stance"
        return _resolve_post_leg_phase3_entry(state)

    if current_node_id == "sitting_knee_rotation_tier":
        if _sitting_stagger_eligible(state):
            return "sitting_stagger"
        if _sitting_foot_stance_eligible(state):
            return "sitting_foot_stance"
        return _resolve_post_leg_phase3_entry(state)

    if current_node_id == "sitting_stagger":
        if state.get("sitting_stagger_tier") in _STANDING_STAGGER_LABELS:
            return "sitting_stagger_side"
        if _sitting_foot_stance_eligible(state):
            return "sitting_foot_stance"
        return _resolve_post_leg_phase3_entry(state)

    if current_node_id == "sitting_stagger_side":
        if _sitting_foot_stance_eligible(state):
            return "sitting_foot_stance"
        return _resolve_post_leg_phase3_entry(state)

    if current_node_id == "sitting_foot_stance":
        if _sitting_foot_needs_lower_cross_tier(state):
            return "sitting_lower_cross_tier"
        if _sitting_foot_needs_side(state):
            return "sitting_foot_side"
        return _resolve_post_leg_phase3_entry(state)

    if current_node_id == "sitting_lower_cross_tier":
        if _sitting_foot_needs_side(state):
            return "sitting_foot_side"
        return _resolve_post_leg_phase3_entry(state)

    if current_node_id == "sitting_foot_side":
        return _resolve_post_leg_phase3_entry(state)

    if current_node_id == "sitting_crossed_over_leg":
        return "sitting_crossed_module"

    if current_node_id == "sitting_crossed_module":
        # Recline is expressed by torso orientation (including the universal
        # semi-reclined clause for sharply backward torso pitch), not a second
        # crossed-leg-specific Upright / Semi-Reclined / Fully reclined node.
        return "sitting_crossed_knee_gap"

    if current_node_id == "sitting_crossed_recline":
        # Legacy saved sessions may still point here; continue without showing
        # the retired recline selector.
        return "sitting_crossed_knee_gap"

    if current_node_id == "sitting_crossed_knee_gap":
        base_mod, _ = _split_sitting_crossed_module(state.get("sitting_crossed_module", ""))
        if _sitting_crossed_lower_legs_cropped(state):
            return "sitting_crossed_thigh_pitch"
        if base_mod in ("leg-hook cross", "leg-hook under-thigh cross"):
            return "sitting_crossed_under_shin"
        if compute_visibility_flags(state)["feet_visible"]:
            return "sitting_crossed_under_leg"
        return "sitting_crossed_under_shin"

    if current_node_id == "sitting_crossed_thigh_pitch":
        return _resolve_post_leg_phase3_entry(state)

    if current_node_id == "sitting_crossed_under_leg":
        if state.get("sitting_crossed_under_state") == "unseen":
            return "sitting_crossed_over_shin"
        return "sitting_crossed_under_shin"

    if current_node_id == "sitting_crossed_under_shin":
        return "sitting_crossed_over_shin"

    if current_node_id == "sitting_crossed_over_shin":
        if compute_visibility_flags(state)["feet_visible"] and state.get("sitting_crossed_over_shin") != "hooked_ankle":
            return "sitting_crossed_over_foot"
        return _resolve_post_leg_phase3_entry(state)

    if current_node_id == "sitting_crossed_over_foot":
        return _resolve_post_leg_phase3_entry(state)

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
        return _resolve_sitting_post_leg_entry(state)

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
                if compute_visibility_flags(state)["shins_visible"]
                else _resolve_sitting_post_leg_entry(state))
    if current_node_id == "sitting_half_tuck_shin_visibility":
        return _resolve_sitting_post_leg_entry(state)

    if current_node_id == "sitting_leg_details":
        if state.get("sitting_crossed_flow"):
            return "sitting_crossed_over_leg"
        return _resolve_sitting_post_leg_entry(state)

    # 7. Straddling
    if current_node_id == "straddling_archetype":
        if _is_leg_config_omitted(state):
            return _resolve_post_leg_phase3_entry(state)
        return "straddling_leg_details"

    if current_node_id == "straddling_leg_details":
        return _resolve_post_leg_phase3_entry(state)

    # 8. Lying on Back
    if current_node_id == "lying_on_back_archetype":
        if _is_leg_config_omitted(state):
            return _resolve_post_leg_phase3_entry(state)
        if _needs_pelvis_leg_regime(state):
            return "pelvis_leg_regime"
        return "lying_on_back_leg_details"

    if current_node_id == "lying_on_back_leg_details":
        return _resolve_post_leg_phase3_entry(state)

    # 9. Lying on Side
    if current_node_id == "lying_on_side_archetype":
        if _is_leg_config_omitted(state):
            return _resolve_post_leg_phase3_entry(state)
        return "lying_on_side_leg_details"

    if current_node_id == "lying_on_side_leg_details":
        return _resolve_post_leg_phase3_entry(state)

    # 10. Lying on Stomach
    if current_node_id == "lying_on_stomach_archetype":
        if _is_leg_config_omitted(state):
            return _resolve_post_leg_phase3_entry(state)
        if _needs_pelvis_leg_regime(state):
            return "pelvis_leg_regime"
        return "lying_on_stomach_leg_details"

    if current_node_id == "lying_on_stomach_leg_details":
        return _resolve_post_leg_phase3_entry(state)

    # ------------------------------------------------------------------------
    # PHASE 3 & 4: SHARED ORTHOGONAL NODES, CAMERA TILT & PLACEMENT
    # ------------------------------------------------------------------------
    if current_node_id == "footwear":
        return _resolve_arm_phase_entry(state)

    if current_node_id == "arm_configuration":
        if _is_leg_config_omitted(state):
            return _resolve_post_arm_phase_entry(state)
        return "arm_limb_holding"

    if current_node_id == "arm_limb_holding":
        return _resolve_post_arm_phase_entry(state)

    if current_node_id == "pose_action":
        return _resolve_torso_or_next(state)

    if current_node_id == "full_alignment":
        if state.get("full_alignment"):
            return "secondary_figure"
        state["_full_alignment_asked"] = True
        return _resolve_torso_or_next(state)
    if current_node_id == "torso_pitch":
        if state.get("torso_sideways_pair_flow"):
            return "torso_pitch_sideways_pair_tier"
        if _needs_side_support_choice(state):
            return "torso_side_support"
        if state.get("torso_lean_pending"):
            return "torso_lean_degree"
        if state.get("torso_bent_laterally") and not state.get("torso_lateral_bend_degree"):
            return "torso_lateral_bend_degree"
        if _needs_torso_support_flow(state):
            return "torso_support_type"
        return "torso_slouch_arch"
    if current_node_id == "torso_side_support":
        return "torso_slouch_arch"
    if current_node_id == "torso_recline_side_lean":
        return "torso_support_type" if _needs_torso_support_flow(state) else "torso_slouch_arch"

    if current_node_id == "torso_pitch_sideways_pair_tier":
        if state.get("torso_pair_sagittal_pending"):
            return "torso_pitch_pair_sagittal_lean_degree"
        return "torso_pitch_sideways_degree"
    if current_node_id == "torso_pitch_pair_sagittal_lean_degree":
        return "torso_pitch_sideways_degree"
    if current_node_id == "torso_pitch_sideways_degree":
        return "torso_support_type" if _needs_torso_support_flow(state) else "torso_slouch_arch"

    support_next = _resolve_torso_support_next(current_node_id, state)
    if support_next is not None:
        return support_next

    if current_node_id == "torso_slouch_arch":
        return "torso_chest_and_twist"

    if current_node_id == "torso_chest_and_twist":
        return _torso_chest_twist_detail_entry(state) or ("shoulder_tilt" if _needs_shoulder_tilt(state) else _resolve_pelvis_or_next(state))
    if current_node_id == "torso_chest_pitch_degree":
        return "torso_twist_direction" if state.get("torso_axial_twist") and not state.get("_silenced_torso_twist") else ("shoulder_tilt" if _needs_shoulder_tilt(state) else _resolve_pelvis_or_next(state))
    if current_node_id == "torso_twist_direction":
        return "torso_twist_degree"
    if current_node_id == "torso_twist_degree":
        return "shoulder_tilt" if _needs_shoulder_tilt(state) else _resolve_pelvis_or_next(state)

    if current_node_id == "shoulder_tilt":
        return "shoulder_rotation" if _shoulder_rotation_available(state) else _resolve_pelvis_or_next(state)

    if current_node_id == "shoulder_rotation":
        return _resolve_pelvis_or_next(state)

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


def get_next_step(current_step: Optional[str], state: dict) -> str:
    """Alias for resolve_next_node_id() to support UI callers expecting get_next_step."""
    return resolve_next_node_id(current_step, state)


# ============================================================================
# DETERMINISTIC FIELD COMPILER
# ============================================================================

_POSE_WITH_SUBJ = (
    r"(?:(?:the|one|both)\s+(?:other\s+)?(?:(?:left|right|near|far|upper|lower)\s+)?"
    r"(?:hand|hands|arm|arms|forearm|forearms|elbow|elbows|wrist|wrists|palm|palms|finger|fingers|"
    r"leg|legs|thigh|thighs|inner thighs|knee|knees|ankle|ankles|foot|feet|"
    r"hip|hips|back|head|chest|side|sides|breast|breasts|shoulder|shoulders|torso|waist|neck|chin|face|hair|body|model)\b\s+\w+|"
    r"(?:a|an|the)\s+(?:(?:upright|seated|reclining|foreground|background|lower)\s+)*figure\b\s+\w+)"
)
_POSE_WITH_SPLIT_RE = re.compile(
    rf",\s+and\s+(?={_POSE_WITH_SUBJ})"
    rf"|,\s+(?={_POSE_WITH_SUBJ})"
    rf"|\s+and\s+(?={_POSE_WITH_SUBJ})"
)


def _join_pose_with_items(items: List[str]) -> str:
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        sep = ", and " if (" and " in items[0] or "," in items[0]) else " and "
        return f"{items[0]}{sep}{items[1]}"
    return ", ".join(items[:-1]) + f", and {items[-1]}"


def _append_pose_clause(base: str, clause: str) -> str:
    """Append a POSE DESCRIPTION modifier while coordinating parallel 'with ...' clauses."""
    if not clause:
        return base
    c = clause.strip()
    if not c:
        return base
    if not re.match(r"^,?\s*with\s+", c, flags=re.IGNORECASE):
        part = c if c.startswith(", ") else ", " + c.lstrip(", ")
        if part.lstrip(", ") in base:
            return base
        if ", with " in base:
            head, _, tail = base.partition(", with ")
            return f"{head}{part}, with {tail}"
        return base + part

    item = re.sub(r"^,?\s*with\s+", "", c, flags=re.IGNORECASE).strip().rstrip(".")
    if not item or item in base:
        return base
    new_items = [p.strip() for p in _POSE_WITH_SPLIT_RE.split(item) if p.strip()]
    clean_base = base.rstrip(".")
    if ", with " in clean_base:
        head, _, tail = clean_base.partition(", with ")
        items = [p.strip() for p in _POSE_WITH_SPLIT_RE.split(tail) if p.strip()]
        for sub in new_items:
            if sub not in items:
                items.append(sub)
        return f"{head}, with {_join_pose_with_items(items)}"
    emb = re.match(r"^(.*\bleaning (?:backward|forward|to the side)) with (.+)$", clean_base)
    if emb:
        items = [p.strip() for p in _POSE_WITH_SPLIT_RE.split(emb.group(2)) if p.strip()]
        for sub in new_items:
            if sub not in items:
                items.append(sub)
        return f"{emb.group(1)} with {_join_pose_with_items(items)}"
    return f"{clean_base}, with {_join_pose_with_items(new_items)}"


def _append_structural_arm_clauses(base: str, rule_a: str, rule_bc: str) -> str:
    """Join independently selected single-hand bracing and holding clauses.

    Keep saved choices untouched. Only infer the other hand when the brace or
    prop explicitly uses one hand and the hold explicitly uses one hand; do
    not infer which hand is free for arm, elbow, or two-handed descriptions.
    """
    if (base.startswith("Standing in a flush lean against the wall")
            and rule_a in (", with the back resting against a vertical surface", ", leaning back against a vertical surface")):
        rule_a = ""

    single_hand_brace_re = (
        r"(?:^,?\s*|\b)with one hand (?:braced (?:(?:on|against|atop|along|in front of|to|beside|over) [^,]+|"
        r"behind the body(?: on [^,]+)?)|resting on the figure)$"
    )
    if rule_a:
        is_single_hand_brace = bool(re.search(single_hand_brace_re, rule_a.strip()))
        is_single_hand_prop = bool(re.fullmatch(r",?\s*propped up on one hand", rule_a.strip()))
    else:
        is_single_hand_brace = bool(re.search(single_hand_brace_re, base))
        is_single_hand_prop = bool(re.search(r"\bpropped up on one hand$", base))

    if rule_a and rule_a not in base and rule_a.lstrip(", ") not in base:
        base = _append_pose_clause(base, rule_a)
    if not rule_bc or rule_bc in base or rule_bc.lstrip(", ") in base:
        return base

    hold = re.fullmatch(r",?\s*with one hand ((?:holding|grabbing) [^,]+)", rule_bc.strip())
    if hold:
        action = hold[1]
        if (
            "and the other hand " + action in base
            or "with the other hand " + action in base
            or ", the other hand " + action in base
        ):
            return base
        if is_single_hand_brace or is_single_hand_prop:
            return _append_pose_clause(base, ", with the other hand " + action)
    return _append_pose_clause(base, rule_bc)


def _add_pelvic_pose_module(base: str, module: str, primary_module: str = "") -> str:
    """Place a pelvic module in the primary pose, before footwear and clauses."""
    head, sep, tail = base.partition(",")
    if re.search(rf"\b{re.escape(module)}\b", head, re.IGNORECASE):
        return base
    if re.search(r"\bpose\b", head, re.IGNORECASE):
        head = re.sub(r"\bpose\b", f"{module} pose", head, count=1, flags=re.IGNORECASE)
    else:
        heels = re.search(r"\s+in high heels\b", head, re.IGNORECASE)
        at = heels.start() if heels else len(head)
        modules = f"{primary_module} {module}" if primary_module else module
        head = head[:at] + f" in a {modules} pose" + head[at:]
    return head + sep + tail


def _remove_hip_cock_module(base: str) -> str:
    """Remove the earlier inferred hip-cock without losing other modules."""
    base = re.sub(r", with the hip cocked to the side\b", "", base, flags=re.IGNORECASE)
    head, sep, tail = base.partition(",")
    head = re.sub(r"\bhip[- ]cock\b\s*", "", head, flags=re.IGNORECASE)
    head = re.sub(r"\s+in a pose(?=\s+in high heels\b|$)", "", head, flags=re.IGNORECASE)
    return head + sep + tail


def _remove_hip_tilt_module(base: str) -> str:
    """Remove a legacy pose-head hip-tilt when a different pelvis is selected."""
    head, sep, tail = base.partition(",")
    head = re.sub(r"\bhip[- ]tilt\b\s*", "", head, flags=re.IGNORECASE)
    head = re.sub(r"\s+in a pose(?=\s+in high heels\b|$)", "", head, flags=re.IGNORECASE)
    return head + sep + tail


def _apply_pelvis_hip_cock(base: str, crossed_mod: str, state: dict) -> Tuple[str, str]:
    """Apply hip-cock for any explicitly visible lateral tilt or cocked pelvis.

    Preserve earlier pose defaults only when no pelvis decision exists. Legacy
    hip-tilt selections are normalized to the same hip-cock pose module.
    """
    selected = state.get("pelvis_pose_module")
    visible = not state.get("_silenced_pelvis") and not _is_pelvis_omitted(state)
    cocked = visible and (selected in ("hip-cock", "hip-tilt") or state.get("pelvis_hip_cocked")
                          or state.get("pelvis_lateral_tilt"))
    if not cocked:
        if selected is None:
            return base, crossed_mod
        return _remove_hip_tilt_module(_remove_hip_cock_module(base)), crossed_mod
    base = _remove_hip_tilt_module(base)
    # The standing fallback compiler may have written this as a loose clause.
    # The selected pelvic module replaces it, rather than repeating it.
    base = re.sub(r", with the hip cocked to the side\b", "", base, flags=re.IGNORECASE)
    thigh_cross = ", with the thighs crossed"
    head = base.partition(",")[0]
    if (thigh_cross in base or crossed_mod == thigh_cross) and not re.search(r"\b(?:pose|hip[- ](?:cock|tilt))\b", head, re.IGNORECASE):
        base = base.replace(thigh_cross, "", 1)
        base = _add_pelvic_pose_module(base, "hip-cock", "thigh-cross")
        if crossed_mod == thigh_cross:
            crossed_mod = ""
    else:
        base = _add_pelvic_pose_module(base, "hip-cock")
    return base, crossed_mod


def _add_pelvis_side_sway(base: str, state: dict) -> str:
    """Add the independently selected pose module without changing pelvis text."""
    if not state.get("pelvis_side_sway", False):
        return base
    head, sep, tail = base.partition(",")
    if re.search(r"\bside[- ]sway\b", head, re.IGNORECASE):
        return base
    # Leg-geometry modules precede toe-in and pelvic modules. Other existing
    # primary pose modules keep their order; no second side-sway is introduced.
    modifier = re.search(r"\b(?:toe-in|hip-cock|hip-tilt)\b", head, re.IGNORECASE)
    if modifier and re.search(r"\bpose\b", head, re.IGNORECASE):
        head = head[:modifier.start()] + "side-sway " + head[modifier.start():]
        return head + sep + tail
    return _add_pelvic_pose_module(base, "side-sway")


def _crouching_figure_description(base: str, state: dict) -> str:
    """Describe only the spatial relationship selected in the pose workflow."""
    relation = state.get("crouch_figure_relation")
    if relation == "over":
        return base.replace("Crouching", "Crouching over a lower figure", 1)
    if relation == "straddling":
        return base + ", straddling a lower figure"
    return base


def _crouching_secondary_figure_clause(state: dict, clause: str) -> str:
    # When Camera already describes the same lower figure, refer back to it
    # rather than implying a second lower figure. Preserve explicit bracing.
    relation = state.get("crouch_figure_relation") if state.get("root_posture") == "crouching" else ""
    if not relation or state.get("secondary_figure_mode") != "rule_b":
        return clause
    if relation == "straddling" and clause == ", with a lower figure between the legs":
        return ""
    return re.sub(r"\ba ((?:(?:upright|seated|reclining) )?lower figure)\b", r"the \1", clause, count=1)


def _compile_pose_description(state: dict) -> str:
    """
    Compile Field 1: POSE DESCRIPTION.
    Strictly enforces no trailing period, Footwear Eligibility Gate,
    glute-shelf Zero-Thigh Quarantine, and Crossed-Leg Double-Up Rule.
    """
    state = _standing_cross_compile_state(_surface_compile_state(state))
    root = state.get("root_posture", "standing")
    arch = state.get("pose_archetype", "")
    heels_eligible = is_footwear_eligible(state)
    heels_str = " in high heels" if (state.get("in_high_heels") and heels_eligible) else ""

    if root == "standing":
        if _standing_soft_thigh_press(state):
            base = "Standing in a soft thigh press" + (" hip-cock" if state.get("standing_hip_cock") or arch == "standing_cross_step_hip_cock" else "") + " pose" + heels_str
        elif arch == "standing_glute_shelf":
            base = "Standing in a glute-shelf pose"
        elif arch == "standing_hip_hike":
            base = f"Standing in a hip-hike pose{heels_str}"
        elif arch == "standing_macro_thigh_slab":
            slab = state.get("macro_inner_thigh_state", "pressed together")
            base = f"Standing, with the inner thighs {slab}"
        else:
            mode = state.get("standing_mode", "standard")
            if mode == "propped":
                prefix = state.get("propped_pose_prefix", "Standing propped against a wall")
                base = f"{prefix}{heels_str}"
            elif mode == "weight_shift":
                base = f"Standing in a weight-shift pose{heels_str}"
            elif mode == "wide_stance":
                base = f"Standing in a wide-stance pose{heels_str}"
            elif mode == "split_stance":
                base = f"Standing in a split-stance pose{heels_str}"
            elif mode == "cross_step":
                base = f"Standing in a cross-step pose{heels_str}"
            elif mode == "knee_cross":
                if state.get("standing_hip_cock"):
                    base = f"Standing in a knee-cross hip-tilt pose{heels_str}"
                else:
                    base = f"Standing in a knee-cross pose{heels_str}"
            elif mode == "arabesque":
                base = f"Standing in an arabesque pose{heels_str}"
            elif mode in ("standing_split", "standing_l_split"):
                name = "standing L-split" if mode == "standing_l_split" else "standing split"
                base = f"Standing in a {name} pose{heels_str}"
            elif mode == "leg_lift":
                base = f"Standing in a leg-lift pose{heels_str}"
            elif mode in ("semi_crouch", "knee_bend"):
                base = f"Standing in a semi-crouch pose{heels_str}"
            elif mode == "knee_pop":
                base = f"Standing in a knee-pop pose{heels_str}"
            elif mode == "hip_dip_straddle":
                base = f"Standing in a hip-dip straddle pose{heels_str}"
            elif mode == "tree":
                base = f"Standing in a tree pose{heels_str}"
            elif mode == "figure_four":
                base = f"Standing in a figure-four pose{heels_str}"
            elif mode == "propped_leg":
                base = f"Standing in a propped-leg pose{heels_str}"
            else:
                base = f"Standing{heels_str}"

            if state.get("standing_hip_cock") and mode != "knee_cross":
                base += ", with the hip cocked to the side"
        if (state.get("standing_side_sway_flow") or "standing_distal_inward" in state or _standing_side_sway_wide_shift(state)
                or ((state.get("pelvis_pose_module") is not None or state.get("pelvis_side_sway"))
                    and arch.startswith("standing_"))
                or (_standing_cross_tier_context(state)[0] and state.get("standing_cross_tier") in ("partial", "moderate", "deep"))
                or arch in ("standing_side_step", "standing_side_step_hip_cock",
                            "standing_knee_cross", "standing_knee_cross_hip_tilt", "standing_thighs_crossed")):
            base = _standing_distal_standalone_base(state)
        else:
            base = _standing_add_toe_in(base, state)

    elif root == "bending_over":
        raw = state.get("bending_over_text", "Bending over")
        if heels_str and raw.startswith("Bending over") and "in high heels" not in raw:
            base = raw.replace("Bending over", f"Bending over{heels_str}", 1)
        else:
            base = raw

    elif root == "pelvic_undershot":
        base = state.get("nadir_undershot_text", "Pelvic undershot")

    elif root == "crouching":
        mode = state.get("crouch_mode", "standard")
        if arch == "crouching_glute_shelf":
            base = f"Crouching in a glute-shelf pose{heels_str}"
        elif mode == "compact":
            base = f"Crouching in a compact crouch{heels_str}"
        elif mode == "wide":
            base = f"Crouching in a wide squat{heels_str}"
        elif mode == "split":
            base = f"Crouching in a split crouch{heels_str}"
        elif mode == "pistol":
            base = f"Crouching in a pistol squat{heels_str}"
        elif mode == "skater":
            base = f"Crouching in a skater squat{heels_str}"
        elif mode == "side_lunge":
            base = f"Crouching in a side lunge{heels_str}"
        else:
            base = f"Crouching{heels_str}"

        base = _crouching_figure_description(base, state)
        rear_brace = state.get("crouch_rear_brace_clause", "")
        if rear_brace:
            base += rear_brace

    elif root == "kneeling":
        raw = state.get("kneeling_base_text", "Kneeling")
        base = f"{raw}{heels_str}"

    elif root == "sitting" and arch == "straddling":
        raw = state.get("straddling_base_text", "Straddling a raised surface")
        base = f"{raw}{heels_str}"
    elif root == "sitting":
        base = _compile_sitting_pose_head(state, heels_str)

    elif root == "straddling":
        raw = state.get("straddling_base_text", "Straddling a raised surface")
        base = f"{raw}{heels_str}"

    elif root == "lying_on_back":
        raw = state.get("supine_base_text", "Lying on back")
        base = f"{raw}{heels_str}"

    elif root == "lying_on_side":
        base = state.get("side_base_text", "Lying on side")

    elif root == "lying_on_stomach":
        base = state.get("prone_base_text", "Lying on stomach")

    else:
        base = "Standing"

    if root == "standing" and arch == "standing_flush_wall_lean":
        base = _standing_add_toe_in("Standing in a flush lean against the wall" + heels_str, state)
    if root == "standing":
        base = _add_standing_foot_lift_module(base, state)

    base = _bare_side_sway_if_no_shift(base, state)
    # The explicit pelvis selection supersedes an earlier implied hip-cock.
    crossed_mod = state.get("crossed_legs_modifier", "")
    if (
        _standing_soft_thigh_press(state)
        or (root == "standing" and arch == "standing_thighs_crossed" and crossed_mod == ", with the thighs crossed")
        or (root == "sitting" and _is_sitting_crossed_active(state) and bool(_compose_sitting_crossed_core(state)))
    ):
        crossed_mod = ""
    base, crossed_mod = _apply_pelvis_hip_cock(base, crossed_mod, state)
    base = _add_pelvis_side_sway(base, state)
    base = _add_standing_cross_pose_tier(state, base)
    # Append Crossed-Leg Modifier (Double-Up Rule) if active and not already embedded
    if crossed_mod and crossed_mod not in base:
        base = _append_pose_clause(base, crossed_mod)

    base = _motion_pose_head(state, base)

    # Append Arm Configuration & Structural Support Clauses
    if _is_leg_config_omitted(state):
        arm_clause = state.get("arm_pose_clause", "")
        if arch == "standing_flush_wall_lean" and arm_clause in (", with the back resting against a vertical surface", ", leaning back against a vertical surface"):
            arm_clause = ""
        base = _append_side_support_and_arms(base, state, arm_clause, "")
    else:
        rule_a = state.get("structural_arm_rule_a", "")
        rule_bc = state.get("structural_arm_rule_bc", "")
        base = _append_side_support_and_arms(base, state, rule_a, rule_bc)

    # Append Secondary Figure Clause if not already embedded in root
    sec_fig = _crouching_secondary_figure_clause(state, state.get("secondary_figure_clause", ""))
    if sec_fig and sec_fig not in base and (not state.get("secondary_figure_embedded_in_root", False)
            or state.get("secondary_figure_mode") == "rule_a"):
        base = _append_pose_clause(base, sec_fig)

    return _append_head_tilt(state, base)


_LEG_WITH_SUBJ = (
    r"(?:(?:the|one|both)\s+(?:(?:left|right|near|far|upper|lower|other|raised|standing|supporting)\s+)?"
    r"(?:leg|legs|thigh|thighs|knee|knees|shin|shins|ankle|ankles|foot|feet|soles)\b\s+\w+)"
)
_LEG_ITEM_SPLIT_RE = re.compile(
    rf",\s+and\s+(?={_LEG_WITH_SUBJ})"
    rf"|,\s+(?={_LEG_WITH_SUBJ})"
    rf"|\s+and\s+(?={_LEG_WITH_SUBJ})"
)
_LEG_TOP_PAIR_SPLIT_RE = re.compile(
    r",\s+and\s+(?=(?:the|one)\s+(?:(?:left|right|near|far|upper|lower|other)\s+)?leg\b)"
    r"|,\s+(?=(?:the|one)\s+(?:(?:left|right|near|far|upper|lower|other)\s+)?(?:leg|feet|knees|shins|soles)\b)"
)
_LOCAL_UNQUALIFIED_DISTAL_RE = re.compile(r"^the\s+(?:thigh|shin|foot|knee|ankle)\b")


def _join_leg_with_items(items: List[str]) -> str:
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        sep = ", and " if (" and " in items[0] or "," in items[0]) else " and "
        return f"{items[0]}{sep}{items[1]}"
    return ", ".join(items[:-1]) + f", and {items[-1]}"


def _split_leg_with_tail(tail: str) -> List[str]:
    if " with " in tail:
        return [p.strip() for p in _LEG_TOP_PAIR_SPLIT_RE.split(tail) if p.strip()]
    return [p.strip() for p in _LEG_ITEM_SPLIT_RE.split(tail) if p.strip()]


def _coordinate_leg_with_clause(clause: str, detail: str) -> str:
    """Coordinate a 'with ...' leg/foot/knee detail into an existing leg clause cleanly."""
    d = re.sub(r"^,?\s*with\s+", "", detail.strip(), flags=re.IGNORECASE).strip().rstrip(".")
    if not d:
        return clause
    text = clause.rstrip(".")
    if ". " in text:
        first, rest = text.split(". ", 1)
        return _coordinate_leg_with_clause(first + ".", d).rstrip(".") + ". " + rest + "."
    new_items = [p.strip() for p in _LEG_ITEM_SPLIT_RE.split(d) if p.strip()] or [d]
    if ", while " in text:
        before_w, _, after_w = text.partition(", while ")
        if ", with " not in after_w:
            return f"{text}, with {_join_leg_with_items(new_items)}."
        w_head, _, w_tail = after_w.partition(", with ")
        if _LOCAL_UNQUALIFIED_DISTAL_RE.match(w_tail):
            return f"{before_w}, while {w_head} with {w_tail}, with {_join_leg_with_items(new_items)}."
        w_items = _split_leg_with_tail(w_tail)
        for sub in new_items:
            if sub not in w_items:
                w_items.append(sub)
        return f"{before_w}, while {w_head}, with {_join_leg_with_items(w_items)}."
    if ", with " not in text:
        return f"{text}, with {_join_leg_with_items(new_items)}."
    head, _, tail = text.partition(", with ")
    toe_suffix = ""
    if tail.endswith(", propped on the toes") and d.startswith("the feet "):
        tail = tail[: -len(", propped on the toes")]
        toe_suffix = ", propped on the toes"
    items = _split_leg_with_tail(tail)
    for sub in new_items:
        if sub not in items:
            items.append(sub)
    return f"{head}, with {_join_leg_with_items(items)}{toe_suffix}."


def _normalize_leg_with_chain(clause: str) -> str:
    """Collapse stacked ', with ..., with ...' in non-standing leg clauses into fluent single-'with' lists."""
    text = clause.rstrip(".")
    if text.count(", with ") < 2:
        return clause
    if ". " in text:
        parts = [p.strip() for p in text.split(". ") if p.strip()]
        return " ".join(_normalize_leg_with_chain(p + ".") for p in parts)
    if ", while " in text:
        return clause
    parts = text.split(", with ")
    head = parts[0]
    merged_tail = parts[1]
    for extra in parts[2:]:
        if _LOCAL_UNQUALIFIED_DISTAL_RE.match(extra):
            merged_tail = f"{merged_tail} with {extra}"
        else:
            coordinated = _coordinate_leg_with_clause(f"{head}, with {merged_tail}.", extra)
            merged_tail = coordinated[len(head) + len(", with ") : -1]
    return f"{head}, with {merged_tail}."


def _normalize_saved_visible_thigh_clause(clause: str) -> str:
    """Update old generated single-thigh wording without modifying saved state.

    Only match the exact former option clauses, leaving custom descriptions and
    meaningful statements such as "Only the left leg is visible" untouched.
    """
    match = re.fullmatch(
        r"The (left|right|near|far|upper|lower) leg is visible, with the thigh "
        r"(drawn up toward the chest|angled upward|angled slightly upward|level|angled mildly downwards|angled downwards towards the ground)"
        r"( and (?:slightly|wide|sharply) outward| and outward)?\.", clause)
    if not match:
        return clause
    return f"The {match[1]} thigh is {match[2]}{match[3] or ''}."


def _compile_leg_configuration(state: dict) -> Optional[str]:
    """
    Compile Field 2: LEG CONFIGURATION.
    Returns None when dynamically omitted; otherwise always ends with a period.
    """
    state = _standing_cross_compile_state(_surface_compile_state(state))
    if _walking_active(state) and state.get("_silenced_leg_config"):
        return None
    if _hidden_standing_base_foot(state):
        return None
    if _is_leg_config_omitted(state):
        return None
    if _standing_soft_thigh_press(state) and not _standing_cross_tier_context(state)[0]:
        return None

    vis = compute_visibility_flags(state)
    root = state.get("root_posture", "standing")
    toe_str = ", propped on the toes" if (state.get("propped_on_toes") and is_footwear_eligible(state)) else ""

    if root in ("standing", "bending_over", "pelvic_undershot"):
        clause = state.get("standing_leg_clause", "The legs are at hip width and straight.")
        trailing = state.get("standing_trailing_leg_clause", "")
        clause = _add_standing_step_knee_bend(state, clause)
        clause = _add_side_sway_shift(state, clause)
        clause, trailing = _assumptive_standing_leg_clause(state, clause, trailing)
        clause, trailing = _standing_unilateral_crop_clause(state, clause, trailing)
        if not clause and state.get("pose_archetype") == "standing_knee_pop":
            return None
        clause = _add_generic_standing_detail(state, clause)
        clause = _add_standing_cross_tier(state, clause)
        if _standing_soft_thigh_press(state):
            trailing = ""
        clause = _add_standing_thigh_cross_knee_bend(state, clause)
        clause = _add_standing_split_bend(state, clause)
        foot_state = _standing_visible_feet_state(state)
        if root == "standing" and ("standing_distal_inward" in state or foot_state is not state):
            toe_str = ""
        use_feet = (
            vis["feet_visible"]
            and (not state.get("skip_standing_foot_stance", False) or _standing_soft_thigh_press(state))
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
        clause = _standing_distal_clause(foot_state, clause)
        clause = _add_standing_lift_mechanics(state, clause)
        clause = _add_standing_wall_brace_clause(state, clause)
        clause = _add_standing_step_thigh_orientation(state, clause)
        clause = _add_standing_knee_pop_thigh_orientation(state, clause)
        clause = _add_standing_stagger(state, clause)
        clause = _standing_degree_wording(state, clause)
        clause = _add_standing_thigh_contact(state, clause)

    elif root == "crouching":
        clause = _normalize_leg_with_chain(state.get(
            "crouch_leg_clause",
            "The legs are at hip width and sharply bent, with the thighs angled upward and the shins angled forward.",
        ))
        if vis["feet_visible"] and not state.get("crouch_skip_feet", False):
            foot_clause = state.get("crouch_foot_clause", "")
            if foot_clause:
                foot_clause = foot_clause.replace("__TOE_PROP__", toe_str)
                if foot_clause.startswith(", with "):
                    clause = _coordinate_leg_with_clause(clause, foot_clause)
                else:
                    clause = clause.rstrip(".") + foot_clause

    elif root == "kneeling":
        clause = _normalize_leg_with_chain(state.get(
            "kneeling_leg_clause",
            "The legs are held together and bent at the knees, with the thighs vertical.",
        ))
        clause = _assumptive_kneeling_leg_clause(state, clause)
        if vis["shins_visible"] and not state.get("kneeling_skip_shins", False):
            shin_clause = state.get("kneeling_shin_clause", "")
            if shin_clause:
                shin_clause = shin_clause.replace("__TOE_PROP__", toe_str)
                if shin_clause.startswith(", with "):
                    clause = _coordinate_leg_with_clause(clause, shin_clause)
                else:
                    clause = clause.rstrip(".") + shin_clause

    elif root == "sitting" and state.get("pose_archetype") == "straddling":
        clause = _normalize_leg_with_chain(
            state.get("straddling_leg_clause", "The legs are spread apart and bent, with the thighs level and angled outward and the shins vertical.")
        )
        clause = clause.replace("__TOE_PROP__", toe_str)
    elif root == "sitting" and _is_sitting_crossed_active(state):
        clause = _compile_sitting_crossed_legs(state)
    elif root == "sitting" and _is_sitting_structured_legs_active(state):
        clause = _normalize_leg_with_chain(_compile_sitting_structured_legs(state, toe_str))
        clause = _append_sitting_knee_rotation(state, clause)
        clause = _append_sitting_foot_stance(state, clause)
        clause = _add_sitting_stagger(state, clause)
    elif root == "sitting":
        clause = state.get(
            "sitting_leg_clause",
            "The legs are held together and bent, with the thighs level and the shins vertical.",
        )
        clause = _normalize_leg_with_chain(clause.replace("__TOE_PROP__", toe_str))
        clause = _append_sitting_knee_rotation(state, clause)
        clause = _append_sitting_foot_stance(state, clause)
        clause = _add_sitting_stagger(state, clause)

    elif root == "straddling":
        clause = _normalize_leg_with_chain(state.get(
            "straddling_leg_clause",
            "The legs are spread apart and bent, with the thighs level and angled outward and the shins vertical.",
        ))
        clause = clause.replace("__TOE_PROP__", toe_str)

    elif root == "lying_on_back":
        clause = _normalize_leg_with_chain(state.get(
            "supine_leg_clause",
            "The legs are held together and extended along the ground.",
        ))
        clause = clause.replace("__TOE_PROP__", toe_str)

    elif root == "lying_on_side":
        clause = _normalize_leg_with_chain(state.get(
            "side_leg_clause",
            "The legs are held together and extended, with the thighs inline with the torso.",
        ))
        clause = clause.replace("__TOE_PROP__", "")

    elif root == "lying_on_stomach":
        clause = _normalize_leg_with_chain(state.get(
            "prone_leg_clause",
            "The legs are held together and extended, with the thighs inline with the torso.",
        ))
        clause = clause.replace("__TOE_PROP__", "")

    else:
        clause = "The legs are at hip width and straight."

    clause = clause.replace("__TOE_PROP__", "").strip()
    if root in ("sitting", "straddling"):
        clause = _normalize_saved_visible_thigh_clause(clause)
    if not clause.endswith("."):
        clause += "."
    return _cropped_safe_leg_caption(state, clause)


def _join_parallel_details(details: List[str]) -> str:
    """Coordinate independently selected descriptions without repeating 'with'."""
    if len(details) < 2:
        return details[0] if details else ""
    if len(details) == 2:
        return " and ".join(details)
    return ", ".join(details[:-1]) + ", and " + details[-1]


def _compose_torso_lateral_head(base: str, lat_mode: str) -> str:
    """Combine sagittal torso pitch and side lean / lateral C-bend cleanly."""
    if lat_mode in ("", "none", "slouched"):
        return base
    if lat_mode == "side_lean":
        if not base:
            return "Leaning to the side"
        if base == "Upright":
            return "Upright, leaning to the side"
        if base in ("Upright, leaning forward", "Upright, leaning backward"):
            return base + " and to the side"
        if base.startswith("Horizontal"):
            return base + " and leaning to the side"
        return base + ", leaning to the side"
    if lat_mode == "side_pitch":
        if not base or base == "Upright":
            return "Pitched to the side"
        if base in ("Pitched forward", "Pitched backward"):
            return base + " and to the side"
        if "," in base:
            return base + " and pitched to the side"
        return base + ", pitched to the side"
    if lat_mode == "side_sharp_pitch":
        if not base or base == "Upright":
            return "Sharply pitched to the side"
        if base in ("Sharply pitched forward", "Sharply pitched backward"):
            return base + " and to the side"
        if "," in base:
            return base + " and sharply pitched to the side"
        return base + ", sharply pitched to the side"
    if lat_mode in ("bent_laterally_slightly", "bent_laterally_moderately", "bent_laterally_sharply"):
        degree = lat_mode.removeprefix("bent_laterally_")
        bend = f"{degree} bent laterally"
        return (base + " and " + bend) if base else bend.capitalize()
    if lat_mode in ("bent_laterally_left", "bent_laterally_right", "bent_laterally_side"):
        bend = {
            "bent_laterally_left": "bent laterally left",
            "bent_laterally_right": "bent laterally right",
            "bent_laterally_side": "bent laterally to the side",
        }[lat_mode]
        return (base + " and " + bend) if base else bend.capitalize()
    # Legacy saved-workspace modes
    if base:
        return {
            "comma_leaning_side": base + ", leaning to the side",
            "and_to_the_side": base + " and to the side",
            "and_leaning_side": base + " and leaning to the side",
            "and_angled_side": base + " and angled to the side",
        }.get(lat_mode, base)
    if lat_mode in ("comma_leaning_side", "and_leaning_side"):
        return "Leaning to the side"
    if lat_mode in ("and_to_the_side", "and_angled_side"):
        return "Angled to the side"
    return ""


def _compose_torso_orientation(state: dict, base: str, lat_mode: str, arched: bool,
                               decoupled: str, twist: bool, slouched: bool = False) -> str:
    """Compose the torso's independently selected attributes as one phrase."""
    lat_support = bool(state.get("torso_lateral_support")) and not state.get("_silenced_torso_lat")
    has_support = base.endswith(" with support") or lat_support
    if base.endswith(" with support"):
        base = base[:-len(" with support")]
    if has_support and (_side_support_clause(state) or _torso_support_clause(state)) and not state.get("unseen_support"):
        has_support = False

    torso = _compose_torso_lateral_head(base, lat_mode)
    if slouched or lat_mode == "slouched":
        torso = (torso + " and slouched") if torso else "Slouched"

    # A split direction can be part of the base itself or an independent
    # "with the torso tilted" detail. Keep it within the same coordination.
    split = _add_standing_split_torso_direction(state, torso)
    details = ["support"] if has_support else []
    if not torso and split.startswith("With "):
        details.append(split[5:])
    elif torso and split.startswith(torso + ", with "):
        details.append(split[len(torso) + len(", with "):])
    else:
        torso = split
    if arched:
        details.append("the back arched")
    if decoupled == "upright":
        details.append("the chest upright")
    elif decoupled == "pitched upward":
        chest_degree = {"slightly_upward": "slightly", "moderately_upward": "moderately",
                        "sharply_upward": "sharply"}.get(state.get("torso_decoupled_chest_degree", ""), "")
        details.append(f"the chest pitched {chest_degree} upward" if chest_degree else "the chest pitched upward")
    if twist:
        twist_degree = {"slight": "slightly", "moderate": "moderately", "strong": "strongly"}.get(
            state.get("torso_axial_twist_degree", ""), "")
        twist_direction = state.get("torso_axial_twist_direction", "")
        direction_phrase = {
            "towards_camera": "towards the camera", "away_from_camera": "away from the camera",
            "upward": "upward", "downward": "downward",
        }.get(twist_direction, "")
        if twist_degree and direction_phrase:
            details.append(f"the upper torso twisted {twist_degree} {direction_phrase}")
        else:
            details.append("the upper torso twisted")
    shoulder = _append_shoulder_rotation(state, _append_shoulder_tilt(state, ""))
    if shoulder.startswith("With "):
        details.append(shoulder[5:])
    if not details:
        return torso.rstrip(".")
    if not torso:
        return "With " + _join_parallel_details(details)
    separator = " with " if has_support or "," in torso or " and " in torso else ", with "
    return torso.rstrip(".") + separator + _join_parallel_details(details)


def _compile_torso_orientation(state: dict) -> Optional[str]:
    """Compile Field 3: TORSO ORIENTATION, without a final period."""
    if _is_torso_omitted(state):
        return None
    slouched = bool(state.get("torso_slouched", False)) if state.get("torso_slouch_arch_active", True) else False
    return _compose_torso_orientation(state, state.get("torso_base_pitch", "Upright"),
                                      state.get("torso_lateral_mode", "none"),
                                      state.get("torso_arched", False),
                                      state.get("torso_decoupled_chest", "none"),
                                      state.get("torso_axial_twist", False),
                                      slouched)


def _compile_pelvis_orientation(state: dict) -> Optional[str]:
    """
    Compile Field 4: PELVIS ORIENTATION.
    Returns None when dynamically omitted; otherwise NEVER ends with a period.
    """
    if _is_pelvis_omitted(state) or state.get("_silenced_pelvis", False):
        return None

    return format_pelvis_orientation(state)


CAMERA_SHOT_MODIFIERS = {"telephoto": "Telephoto shot", "50mm": "50mm shot", "35mm": "35mm shot"}


def _compile_camera_details(state: dict) -> str:
    """
    Compile Field 5: CAMERA DETAILS.
    Always ends with a trailing period.
    """
    az = state.get("camera_azimuth", "Front view")
    el = state.get("camera_elevation", "Eye-level")
    persp = state.get("camera_perspective_suffix", "")
    shot = CAMERA_SHOT_MODIFIERS.get(state.get("camera_shot_modifier"))
    details = f"{az}, {el}{persp}"
    if shot: details = details.rstrip(' ,') + ', ' + shot.lower()
    return details + '.'


def _format_composition(state: dict) -> Optional[str]:
    """Compose framing, placement, crop/occlusion, and camera tilt as a phrase.

    Framing and placement can each be silenced independently. Keep the
    existing state values and omit crop/occlusion when framing is silenced.
    """
    framing = "" if state.get("_silenced_primary_framing", False) else state.get("primary_framing", "Full-body framing")
    slot = state.get("off_center_slot", "")
    placement = ""
    if not state.get("_silenced_comp_placement", False):
        placement = "centered" if not slot or slot == "Centered" else f"off-center to the {slot}"

    tilt = state.get("camera_tilt_clause", "")
    if state.get("camera_tilt_direction") not in ("clockwise", "counterclockwise"):
        tilt = ""
    if tilt:
        tilt = tilt[0].lower() + tilt[1:]

    if framing:
        details = []
        if placement:
            details.append(f"the model {placement}")
        for key in ("composition_crop_clause", "composition_occlusion_clause"):
            clause = state.get(key, "").strip().lstrip(",").strip()
            if clause.lower().startswith("with "):
                clause = clause[5:]
            if clause:
                details.append(clause)
        details.extend(_secondary_clause(*detail) for detail in _secondary_details(state))
        if len(details) == 1:
            framing += " with " + details[0]
        elif len(details) == 2:
            framing += " with " + " and ".join(details)
        elif details:
            framing += " with " + ", ".join(details[:-1]) + ", and " + details[-1]
        if tilt:
            framing += f", at a {tilt}" if details else f" at a {tilt}"
        return framing.rstrip(". ") + "."

    if placement:
        result = f"The model is {placement}"
        if tilt:
            result += f", with the camera tilted at a {tilt}"
        return result + "."
    if tilt:
        return f"The camera is tilted at a {tilt}."
    return None


def _compile_composition(state: dict) -> Optional[str]:
    return _format_composition(state)


def _check_suggested_pose_category(state: dict) -> Optional[str]:
    """
    Check if the selected anatomical geometry suggests cross-routing to another
    entry profile category (e.g., Standing + Horizontal torso -> Bending Over).
    """
    root = state.get("root_posture", "standing")
    torso_pitch = state.get("torso_base_pitch", "")
    elevation = state.get("camera_elevation", "")
    torso_visible = compute_visibility_flags(state)["torso_visible"]

    if root == "standing" and torso_visible and torso_pitch in ("Horizontal", "Angled steeply downward"):
        return "Bending Over (Hinged at Hips) — torso is pitched deeply/horizontally forward while standing."
    if root in ("standing", "straddling") and elevation == "Directly below (nadir)":
        return "Pelvic Undershot (Directly Below Nadir) — camera is directly below the pelvis."
    if root == "sitting" and torso_visible and state.get("sitting_semi_reclined") and torso_pitch == "Horizontal":
        return "Lying on Back (Supine) or Lying on Side — torso is fully horizontal rather than semi-reclined."
    return None


def _punctuate_caption_section(value: str) -> Optional[str]:
    """Format a caption section without modifying the saved source text."""
    # Move stops out of closing quotation marks/brackets before formatting.
    text = re.sub(r'''(\.+)(["'”’\)\]]+)(?=\s|[.,]|$)''', r'\2\1', value.strip())
    text = text.strip(' \t\r\n.,')
    if not text:
        return None
    # Periods inside a section separate clauses rather than sentences. Collapse
    # repeated stops, line breaks and adjacent commas into one separator.
    text = re.sub(r'\s*(?:,\s*)*[.\r\n](?:[.,\r\n]|\s)*', ', ', text)
    text = text.strip(' ,')
    return text + '.' if text else None


def finalize_caption(state: dict, result: dict) -> dict:
    """Punctuate exported caption sections, leaving structured fragments intact."""
    if state.get('group_mode'):
        keys = ['POSE DESCRIPTION', 'SPATIAL ARRANGEMENT', 'INTERACTION', 'CAMERA DETAILS', 'COMPOSITION']
    else:
        keys = ['POSE DESCRIPTION', 'ACTION', 'LEG CONFIGURATION', 'TORSO ORIENTATION',
                'PELVIS ORIENTATION', 'CAMERA DETAILS', 'COMPOSITION']
    import appearance, production
    keys.extend(key for key, _ in appearance.caption_fields(state) + production.caption_fields(state))
    lock_key = 'group_suggestion_locks' if state.get('group_mode') else 'suggestion_locks'
    locks = state.get(lock_key, {})
    if isinstance(locks, dict):
        for key in keys:
            entries = locks.get(key)
            if isinstance(entries, list):
                texts = [entry.get('text', '').strip() for entry in entries
                         if isinstance(entry, dict) and isinstance(entry.get('text'), str) and entry['text'].strip()]
                if texts:
                    # Explicit user locks override this field only; the scratch
                    # workflow state remains intact and returns when unlocked.
                    result[key] = ', '.join(texts)
    lines = []
    for key in keys:
        value = result.get(key)
        if value:
            value = _punctuate_caption_section(value)
            if value:
                lines.append(f'{key}: {value}')
    result['formatted_text'] = '\n'.join(lines)
    return result


def compile_all_fields(state: dict) -> dict:
    """
    Compile structured caption fields in canonical order, applying
    strict punctuation and dynamic field omission rules.
    Returns a dict with individual fields and 'formatted_text'.
    """
    state = _walking_caption_state(state)
    pose_desc = _compile_pose_description(state)
    action = _compile_pose_action(state)
    leg_config = _cropped_safe_leg_caption(state, _compile_leg_configuration(state))
    torso_orient = _compile_torso_orientation(state)
    pelvis_orient = _compile_pelvis_orientation(state)
    camera_details = _compile_camera_details(state)
    composition = _compile_composition(state)
    suggested_category = _check_suggested_pose_category(state)

    ordered_pairs = [
        ("POSE DESCRIPTION", pose_desc),
        ("ACTION", action),
        ("LEG CONFIGURATION", leg_config),
        ("TORSO ORIENTATION", torso_orient),
        ("PELVIS ORIENTATION", pelvis_orient),
        ("CAMERA DETAILS", camera_details),
        ("COMPOSITION", composition),
    ]

    result = {}
    lines = []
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
    result["formatted_text"] = "\n".join(lines)
    import group
    return finalize_caption(state, group.apply_caption(state, result))

