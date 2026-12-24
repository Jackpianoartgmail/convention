"""Meaningful, reversible drill-down for multi-dimensional Pose choices.

The leaves are the original workflow options and their original updates.  The
intermediate choices only filter them; they never infer anatomy or captions.
"""
import hashlib
import re
from collections import OrderedDict

ORIGINS = frozenset((
    'sitting_leg_details',
    'straddling_leg_details',
    'pelvis_orientation',
    'sitting_crossed_under_shin',
    'sitting_crossed_over_shin',
    'torso_pitch',
    'torso_lateral_and_arch',
    'standing_leg_details',
    'crouching_leg_details',
    'kneeling_leg_details',
    'kneeling_shin_details',
    'sitting_perch_sit_detail',
    'sitting_spread_detail',
    'sitting_m_spread_detail',
    'sitting_hip_sit_detail',
    'sitting_tilted_v_detail',
    'sitting_thigh_lift_detail',
    'sitting_leg_lift_detail',
    'lying_on_back_leg_details',
    'lying_on_stomach_leg_details',
    'lying_on_side_leg_details',
))
SHIN_OMISSIBLE_ORIGINS = frozenset(('sitting_leg_details', 'straddling_leg_details'))
PREFIX = 'seated_leg_tier__'
MAX_DEPTH = 12
LIMIT = 8


def key(origin, depth):
    return f'_seated_leg_tier_{origin}_{depth}'


def node_id(origin, depth):
    return f'{PREFIX}{origin}__{depth}'


def parse(node):
    if not node.startswith(PREFIX):
        return None
    origin, sep, depth = node[len(PREFIX):].rpartition('__')
    if not sep or origin not in ORIGINS or not depth.isdigit() or int(depth) >= MAX_DEPTH:
        return None
    return origin, int(depth)


def _identity(bucket):
    raw_id = bucket.get('id') or (bucket.get('variants') or [{}])[0].get('id', '')
    return str(raw_id).removeprefix('leg_pair__')


def _bilateral_spacing(bucket):
    ident, text = _identity(bucket), bucket['label'].lower()
    if 'opened fully laterally in a frog split' in text:
        return 'The legs are opened fully laterally in a frog split'
    if 'frog split' in text:
        return 'The legs are spread fully apart in a frog split'
    if 'spread fully apart' in text or ident == 'sit_ext_split':
        return 'The legs are spread fully apart'
    if 'spread wide apart' in text:
        return 'The legs are spread wide apart'
    if 'spread moderately apart' in text:
        return 'The legs are spread moderately apart'
    if 'spread apart' in text:
        return 'The legs are spread apart'
    if 'loosely held together' in text or 'loosely_together' in ident or '_loose_together' in ident:
        return 'The legs are loosely held together'
    if 'held together' in text or '_together' in ident:
        return 'The legs are held together'
    if 'at hip width' in text or 'hip width' in text or '_hip' in ident:
        return 'The legs are at hip width'
    if 'opened fully laterally' in text:
        return 'The legs are opened fully laterally'
    if 'opened deeply laterally' in text:
        return 'The legs are opened deeply laterally'
    if 'opened laterally' in text:
        return 'The legs are opened laterally'
    return None


def _opening(bucket, origin):
    ident = _identity(bucket)
    if origin == 'straddling_leg_details':
        if ident.startswith(('strad_single_', 'strad_neutral_', 'strad_crop_single_', 'strad_side_single_', 'strad_crop_side')):
            return 'One leg visible'
        if ident.startswith('strad_mix_'):
            return 'One leg bent, one straight'
        if ident == 'strad_both_straight_split':
            return 'Straight-leg straddle split'
        return 'Both legs visible'
    if ident.startswith('sitleglift_'):
        for prefix, label in (
            ('sitleglift_t1_str_', 'Upper leg straight, thigh angled upward'),
            ('sitleglift_t2_str_', 'Upper leg straight, thigh angled steeply upward'),
            ('sitleglift_t3_str_', 'Upper leg straight, raised vertically'),
            ('sitleglift_t4_str_', 'Upper leg straight, angled steeply toward torso'),
            ('sitleglift_t2_bent_lvl_', 'Upper leg bent, thigh steeply upward, shin level'),
            ('sitleglift_t4_fwd_bent_', 'Upper leg bent, thigh angled forward and steeply upward'),
            ('sitleglift_t5_chest_', 'Upper leg bent, thigh drawn against chest'),
        ):
            if ident.startswith(prefix):
                return label
    if ident.startswith('ltuck_'):
        if '_flush' in ident:
            return 'The legs are held together'
        if '_overlapped' in ident:
            return 'Partially overlapped'
        if '_offset_' in ident:
            return 'Offset (upper leg higher or slightly forward)'
        if 'stagger_wide' in ident:
            return 'Widely staggered'
        return 'Staggered'
    if ident.startswith('stradsit_single_'):
        return 'One leg visible'
    if ident.startswith('stradsit_'):
        return 'Both legs visible'
    if ident.startswith(('bf_', 'hbf_', 'sidetuck_', 'sit_wedge_both_', 'sit_low_', 'sit_raised_', 'sit_hook_', 'sit_drawn_', 'sit_ext_')):
        spacing = _bilateral_spacing(bucket)
        if spacing:
            return spacing
    for prefix, label in (
        ('sit_wedge_single_', 'One visible thigh / partial thigh wedge'),
        ('sit_wedge_stagger_', 'Staggered visible thighs'),
        ('sit_enter_knee_cross', 'Crossed legs'),
        ('sit_reg', 'Crossed legs'),
        ('sit_v_', 'Asymmetrical floor V-spread'),
        ('sit_rs_', 'Asymmetrical raised-surface sit'),
        ('sit_rest_', 'Knee resting on lower leg'),
        ('halftuck_', 'Half-tuck'),
        ('highcross_', 'High-cross'),
    ):
        if ident.startswith(prefix):
            return label
    return 'Seated leg configuration'


def _module(bucket):
    ident = _identity(bucket)
    for prefix, label in (
        ('ltuck_slightly_folded_', 'Slightly folded upwards towards the pelvis'),
        ('ltuck_moderately_folded_', 'Moderately folded upwards — thigh approximately perpendicular to the pelvis'),
        ('ltuck_drawn_up_', 'Drawn upwards towards the torso'),
    ):
        if ident.startswith(prefix):
            return label
    for prefix, label in (
        ('sit_wedge_both_', 'Both visible thighs (knees/shins cropped or occluded)'),
        ('sit_low_', 'Low-surface seated legs'),
        ('sit_raised_', 'Bent seated legs'),
        ('sit_hook_', 'Hook-sit, thighs angled upward'),
        ('sit_drawn_', 'Chest-tuck, thighs drawn toward chest'),
        ('sit_ext_', 'Straight legs extended'),
        ('sit_enter_knee_cross', 'Knee-over-knee cross'),
        ('sit_reg1a_', 'Knee-over-knee cross'),
        ('sit_reg2_', 'Bent leg crossed over extended leg'),
        ('sit_reg3_', 'Floor tailor-sit'),
        ('sit_reg4_', 'Crossed at the thighs'),
        ('sit_reg5_', 'Crossed at the ankles'),
        ('ltuck_perp_air_', 'Base thigh perpendicular to torso (in air)'),
        ('ltuck_perp_', 'Base thigh perpendicular to torso (along surface)'),
        ('ltuck_drawn_', 'Base thigh drawn up toward chest'),
    ):
        if ident.startswith(prefix):
            return label
    return 'Same module'


def _width(bucket):
    return _bilateral_spacing(bucket) or 'Unspaced'


def _bend(bucket):
    ident, text = _identity(bucket), bucket['label'].lower()
    if ident.startswith(('hbf_', 'sitleglift_')):
        return 'Fixed'
    if 'sharply bent' in text:
        return 'Sharply bent'
    if 'moderately bent' in text:
        return 'Moderately bent'
    if 'slightly bent' in text:
        return 'Slightly bent'
    if 'bent' in text:
        return 'Bent'
    if 'straight' in text or 'extended' in text:
        return 'Straight / extended'
    return 'Folded / tucked'


def _thigh_elevation(bucket):
    ident, text = _identity(bucket), bucket['label'].lower()
    if ident.startswith(('hbf_', 'sitleglift_')):
        return 'Fixed'
    if ident.startswith('sit_rs_asym_'):
        if '__thigh_mild_down' in ident:
            return 'Bent thigh angled forward and mildly downwards'
        if '__thigh_down' in ident:
            return 'Bent thigh angled forward and downwards towards the ground'
        return 'Bent thigh angled forward'
    if ident.startswith('ltuck_'):
        if 'mild_down' in ident:
            return 'Staggered thigh angled mildly downwards'
        if ident.endswith('_down'):
            return 'Staggered thigh angled downwards towards the ground'
        return 'Standard L-tuck thigh'
    if 'angled mildly downwards' in text:
        return 'Angled mildly downwards'
    if 'angled downwards towards the ground' in text:
        return 'Angled downwards towards the ground'
    if 'angled downwards' in text:
        return 'Angled downwards'
    if 'drawn up toward the chest' in text or 'drawn toward the chest' in text:
        return 'Drawn up toward the chest'
    if 'raised vertically' in text:
        return 'Raised vertically'
    if 'perpendicular to the torso' in text:
        return 'Perpendicular to the torso'
    if ('thighs angled slightly upward' in text or 'thigh angled slightly upward' in text
            or 'thigh is angled slightly upward' in text or 'thighs are angled slightly upward' in text):
        return 'Angled slightly upward'
    if ('thighs angled upward' in text or 'thigh angled upward' in text
            or 'thigh is angled upward' in text or 'thighs are angled upward' in text):
        return 'Angled upward'
    return 'Level'


def _thigh_outward(bucket):
    ident, text = _identity(bucket), bucket['label'].lower()
    if ident.startswith(('hbf_', 'sitleglift_', 'sit_rs_asym_', 'ltuck_')):
        return 'Fixed'
    text = re.split(r'(?:,\s+|\s+and\s+)(?:the\s+|one\s+)?(?:left\s+|right\s+|near\s+|far\s+|upper\s+|lower\s+)?shins?\b', text)[0]
    if 'slightly outward' in text:
        return 'Angled slightly outward'
    if 'moderately outward' in text:
        return 'Angled moderately outward'
    if 'wide outward' in text:
        return 'Angled wide outward'
    if 'sharply outward' in text:
        return 'Angled sharply outward'
    if 'angled outward' in text or 'and outward' in text:
        return 'Angled outward'
    return 'No outward angle'


def _shin(bucket):
    ident, text = _identity(bucket), bucket['label'].lower()
    if ident.startswith(('sitleglift_', 'sit_wedge_')) or 'shin' not in text:
        return 'Fixed'
    if '_stg_vfwd_' in ident:
        return 'Vertical-forward'
    if '_stg_vbwd_' in ident:
        return 'Vertical-back'
    if '_stg_fbwd_' in ident:
        return 'Forward-back'
    if ident.startswith('hbf_'):
        if '_vert_' in ident:
            return 'Raised-leg shin vertical'
        if '_fwd_' in ident:
            return 'Raised-leg shin angled forward'
        return 'Raised-leg shin angled backward'
    if 'angled forward and splayed slightly outward' in text:
        return 'Shin angled forward and splayed slightly outward'
    if 'splayed slightly outward' in text:
        return 'Shin splayed slightly outward'
    if 'angled forward and to the side' in text:
        return 'Shin angled forward and to the side'
    if 'angled to the side' in text:
        return 'Shin angled to the side'
    if 'angled backward' in text:
        return 'Shin angled backward'
    if 'angled forward' in text:
        return 'Shin angled forward'
    if 'vertical' in text:
        return 'Shin vertical'
    if 'angled downward' in text:
        return 'Shin angled downward'
    if 'level along the ground' in text:
        return 'Shin level along the ground'
    return 'Shin tucked'


def _detail(bucket):
    ident = _identity(bucket)
    if ident.startswith('hbf_'):
        if '_sharp_level_' in ident:
            return 'Other leg sharply bent, shin along ground'
        if '_folded_' in ident:
            return 'Other leg tightly folded, shin tucked'
        return 'Other leg bent, shin along ground'
    return ident


def _prompt_for(dimension, buckets):
    idents = [_identity(b) for b in buckets]
    if dimension == 'opening':
        if all(i.startswith('sitleglift_') for i in idents):
            return 'Choose raised upper-leg geometry'
        if all(i.startswith('ltuck_') for i in idents):
            return 'Choose leg stacking or stagger'
        if all(i.startswith(('bf_', 'hbf_', 'sidetuck_')) for i in idents):
            return 'Choose leg spacing'
        return 'Choose the leg configuration'
    if dimension == 'module':
        if all(i.startswith('sit_reg') or i == 'sit_enter_knee_cross' for i in idents):
            return 'Choose crossed-leg style'
        if all(i.startswith('ltuck_') for i in idents):
            return 'Choose thigh attitude'
        return 'Choose the seated leg style'
    if dimension == 'detail' and all(i.startswith('hbf_') for i in idents):
        return 'Choose second-leg geometry'
    return {
        'width': 'Choose leg spacing',
        'bend': 'Choose knee bend',
        'thigh_elevation': 'Choose thigh elevation',
        'thigh_outward': 'Choose thigh outward angle',
        'shin': 'Choose shin orientation',
        'detail': 'Choose the leg geometry',
    }[dimension]


DIMENSIONS = (
    ('opening', _opening),
    ('module', _module),
    ('width', _width),
    ('bend', _bend),
    ('thigh_elevation', _thigh_elevation),
    ('thigh_outward', _thigh_outward),
    ('shin', _shin),
    ('detail', _detail),
)


_ORDER = {
    'bend': (
        'Straight / extended',
        'Slightly bent',
        'Gently bent',
        'Moderately bent',
        'Bent',
        'Sharply bent',
        'Tightly folded',
        'Folded / tucked',
        'Half squat',
        'Parallel squat',
        'Deep squat',
        'Squat on the heels',
    ),
    'thigh_elevation': (
        'Raised vertically',
        'Drawn up toward the chest',
        'Drawn toward the chest',
        'Angled steeply upward',
        'Angled upward',
        'Angled slightly upward',
        'Perpendicular to the torso',
        'Level',
        'Angled mildly downwards',
        'Angled downwards',
        'Angled downwards towards the ground',
        'Angled steeply downwards',
        'Bent thigh angled forward',
        'Bent thigh angled forward and mildly downwards',
        'Bent thigh angled forward and downwards towards the ground',
    ),
    'thigh_outward': (
        'No outward angle',
        'Angled slightly outward',
        'Angled moderately outward',
        'Angled outward',
        'Angled wide outward',
        'Angled sharply outward',
    ),
    'pelvis_family': (
        'Upright',
        'Rolled',
        'Tilted',
        'Dual tilt',
        'Pitched',
        'Horizontal',
    ),
    'pelvis_direction_mode': ('Forward', 'Backward', 'Dual tilt'),
    'pelvis_sagittal_tier': ('Slightly', 'Moderately', 'Sharply'),
    'pelvis_lateral_tier': ('Slightly tilted to the side', 'Moderately tilted to the side', 'Sharply tilted to the side'),
    'pelvis_direction': (
        'Tilted forward',
        'Tilted backward',
        'Pitched forward',
        'Sharply pitched forward',
        'Pitched backward',
        'Sharply pitched backward',
        'Pitched downward',
        'Sharply pitched downward',
        'Horizontal, facing upward',
        'Horizontal, facing downward',
        'Horizontal, fully on its side',
        'Horizontal, slightly rotated to the side',
    ),
    'crossed_shin_dir': (
        'Forward',
        'Forward and to the side',
        'To the side',
        'Vertical',
        'Backward',
        'Hooked behind ankle',
        'Horizontal along the surface',
    ),
    'torso_pitch_family': (
        'Upright',
        'Forward',
        'Backward',
        'Horizontal',
        'Pitched downward',
        'Sideways',
    ),
    'torso_lateral_family': (
        'Side lean / pitch',
        'Bent laterally',
    ),
    'standing_cross_style': (
        'Cross-step',
        'Knee-cross',
        'Low ankle scissor cross',
        'High thigh scissor cross',
        'Vertical thighs crossed',
        'Angled forward thighs crossed',
    ),
    'standing_lift_family': (
        'Low foot lift',
        'Thigh lift',
        'Shin lift',
    ),
    'kneeling_shin_pos': (
        'Level along ground',
        'Raised in the air',
        'One grounded, one upward in air',
        'Omit (occluded / cropped)',
    ),
    'ext_width': (
        'The legs are held together',
        'The legs are loosely held together',
        'The legs are at hip width',
        'The legs are spread moderately apart',
        'The legs are spread apart',
        'The legs are spread wide apart',
        'The legs are spread fully apart',
        'The legs are spread fully apart in a frog split',
        'Partial thigh overlap',
        'Sagittal stagger',
        'Asymmetrical',
        'Single leg visible',
    ),
    'ext_bend': (
        'Straight / extended',
        'Slightly bent',
        'Gently bent',
        'Moderately bent',
        'Bent',
        'Sharply bent',
        'Tightly folded',
        'Half squat',
        'Parallel squat',
        'Deep squat',
        'Squat on the heels',
    ),
}


def _pelvis_sagittal(bucket) -> str:
    sag = (bucket.get('updates') or {}).get('pelvis_sagittal')
    if sag:
        if sag.startswith('Sharply pitched '):
            return 'Pitched ' + sag[len('Sharply pitched '):]
        return sag
    lbl = re.sub(r'\s*\([^)]*\)', '', bucket.get('label', '')).strip()
    for prefix in _ORDER['pelvis_direction'] + ('Upright', 'Rolled forward'):
        if lbl.lower().startswith(prefix.lower()):
            return prefix
    return lbl


def _pelvis_family(bucket) -> str:
    sag = _pelvis_sagittal(bucket)
    updates = bucket.get('updates') or {}
    if updates.get('pelvis_lateral_tilt') and sag in ('Tilted forward', 'Tilted backward'):
        return 'Dual tilt'
    if updates.get('pelvis_lateral_tilt') and sag == 'Upright':
        return 'Side'
    if sag == 'Upright':
        return 'Upright'
    if sag.startswith('Rolled'):
        return 'Rolled'
    if sag.startswith('Tilted'):
        return 'Tilted'
    if 'pitched' in sag.lower():
        return 'Pitched'
    if sag.startswith('Horizontal'):
        return 'Horizontal'
    return sag or 'Other'


def _crossed_shin_dir(bucket) -> str:
    oid = bucket.get('id', '')
    if oid in ('under_vertical', 'over_vertical'):
        return 'Vertical'
    if oid == 'under_horizontal_ground':
        return 'Horizontal along the surface'
    if oid == 'hooked_ankle':
        return 'Hooked behind ankle'
    if '_fwd_side_' in oid:
        return 'Forward and to the side'
    if '_fwd_' in oid:
        return 'Forward'
    if '_side_' in oid:
        return 'To the side'
    if '_bwd_' in oid:
        return 'Backward'
    return bucket.get('label', '')


def _torso_pitch_family(bucket) -> str:
    oid = bucket.get('id', '')
    if oid in ('side_lean_moderate', 'side_lean_sharp', 'upright_side_lean'):
        return 'Sideways'
    if oid.startswith('upright'):
        return 'Upright'
    if 'forward' in oid:
        return 'Forward'
    if 'backward' in oid:
        return 'Backward'
    if oid.startswith('horizontal'):
        return 'Horizontal'
    if oid in ('steeply_downward', 'pitched_downward'):
        return 'Pitched downward'
    return bucket.get('label', '')


def _torso_lateral_family(bucket) -> str:
    oid = bucket.get('id', '')
    if oid.startswith('lateral_'):
        return 'Bent laterally'
    return 'Side lean / pitch'


def _standing_cross_style(bucket) -> str:
    ident = _identity(bucket)
    if 'cross_step' in ident:
        return 'Cross-step'
    if 'knee_cross' in ident:
        return 'Knee-cross'
    if 'low_scissor' in ident:
        return 'Low ankle scissor cross'
    if 'high_scissor' in ident:
        return 'High thigh scissor cross'
    if 'tu_cross_vert' in ident:
        return 'Vertical thighs crossed'
    if 'tu_cross_fwd' in ident:
        return 'Angled forward thighs crossed'
    return bucket.get('label', '')


def _standing_lift_family(bucket) -> str:
    ident = _identity(bucket)
    if 'foot_' in ident:
        return 'Low foot lift'
    if 'thigh_' in ident:
        return 'Thigh lift'
    if 'shin_' in ident:
        return 'Shin lift'
    return bucket.get('label', '')


def _kneeling_shin_pos(bucket) -> str:
    ident = _identity(bucket)
    text = bucket.get('label', '').lower()
    if ident == 'omit_shins' or 'omit' in text:
        return 'Omit (occluded / cropped)'
    if 'split' in ident or ('grounded' in text and 'in the air' in text) or ('grounded' in text and 'in air' in text):
        return 'One grounded, one upward in air'
    if ident.startswith('sh_ground') or 'along the ground' in text or 'along ground' in text:
        return 'Level along ground'
    return 'Raised in the air'


def _ext_regime(bucket, origin: str) -> str:
    ident = _identity(bucket)
    text = bucket.get('label', '').lower()
    if origin == 'crouching_leg_details':
        if ident.startswith('cr_frog_'):
            return 'Frog squat'
        if ident.startswith('cr_hs_'):
            return 'Squat on the heels'
        if ident.startswith('cr_asym_'):
            return 'Asymmetrical crouch'
        if ident.startswith('cr_single_'):
            return 'Single leg visible'
        return 'Standard squat'
    if origin == 'kneeling_leg_details':
        if ident.startswith('wsit_a_'):
            return 'Tightly folded W-sit'
        if ident.startswith('wsit_b_'):
            return 'Open W-sit'
        return 'Same regime'
    if origin == 'sitting_hip_sit_detail':
        if 'asymmetrical' in text or 'asym' in ident:
            return 'Asymmetrical'
        if 'partially overlapped' in text or 'overlapped' in ident:
            return 'Partially overlapped'
        if 'staggered' in text or 'stagger' in ident:
            return 'Staggered'
        return 'Stacked'
    if origin == 'sitting_tilted_v_detail':
        if 'raised shin vertical' in text or ('raised leg' in text and 'shin vertical' in text) or '_vert_' in ident:
            return 'Raised shin vertical'
        if 'raised shin forward' in text or 'shin angled forward' in text.split(';')[0] or '_fwd_' in ident:
            return 'Raised shin forward'
        if 'raised shin backward' in text or 'shin angled backward' in text.split(';')[0] or '_bwd_' in ident:
            return 'Raised shin backward'
        return 'Same regime'
    if origin == 'lying_on_back_leg_details':
        if ident.startswith('sup_ext_'):
            return 'Extended along the ground'
        if ident.startswith('sup_hook_'):
            return 'Hook-bent (knees raised)'
        if ident.startswith('sup_asym_'):
            return 'Asymmetrical'
        if ident.startswith('sup_reg') or 'crossed regime' in text:
            return 'Crossed legs'
        return 'Same regime'
    if origin == 'lying_on_stomach_leg_details':
        if ident.startswith('prone_ext_'):
            return 'Extended along the ground'
        if ident.startswith('prone_bent_'):
            return 'Bent (shins raised)'
        if ident.startswith('prone_reg') or 'crossed regime' in text:
            return 'Crossed at the ankles'
        if ident.startswith('prone_asym_'):
            return 'Asymmetrical shin lift'
        if ident.startswith('prone_hf_s1_'):
            return 'Both thighs visible'
        if ident.startswith('prone_hf_s2_'):
            return 'Far thigh occluded, far shin visible'
        if ident.startswith('prone_hf_s3_'):
            return 'Far leg occluded (near leg only)'
        return 'Same regime'
    if origin == 'lying_on_side_leg_details':
        if ident.startswith('side_std_t0_'):
            return 'Thighs inline with torso'
        if ident.startswith('side_std_t1_stagger_'):
            return 'Staggered'
        if ident.startswith('side_std_t1_'):
            return 'Thighs at shallow angle'
        if ident.startswith('side_std_asym_'):
            return 'Asymmetrical'
        if ident.startswith('side_std_reg') or 'crossed regime' in text:
            return 'Crossed legs'
        if ident.startswith('side_ll_t1_'):
            return 'Upper thigh angled upward'
        if ident.startswith('side_ll_t2_'):
            return 'Upper thigh angled steeply upward'
        if ident.startswith('side_ll_t3_'):
            return 'Upper thigh raised vertically'
        if ident.startswith('side_ll_t4_'):
            return 'Upper thigh angled toward torso'
        if ident.startswith('side_ll_t5_'):
            return 'Upper thigh drawn against chest'
        if ident.startswith('side_ltuck_'):
            if 'overlapped' in ident or 'partially overlapped' in text:
                return 'Partially overlapped'
            if 'offset' in ident or 'raised slightly higher' in text or 'shifted slightly forward' in text:
                return 'Offset (upper leg higher or forward)'
            if 'stagger_wide' in ident or 'widely staggered' in text:
                return 'Widely staggered'
            if 'stagger' in ident or 'staggered' in text:
                return 'Staggered'
            if 'asym' in ident or 'asymmetrical' in text:
                return 'Asymmetrical'
            return 'Held together'
        return 'Same regime'
    return 'Same regime'


def _ext_width(bucket) -> str:
    ident = _identity(bucket)
    text = bucket.get('label', '').lower()
    sp = _bilateral_spacing(bucket)
    if sp:
        return sp
    if 'hc_partial_overlap' in ident:
        return 'Partial thigh overlap'
    if 'staggered' in ident:
        return 'Sagittal stagger'
    if 'asymmetrical' in text or 'asym' in ident:
        return 'Asymmetrical'
    if 'single' in ident or 'single leg' in text:
        return 'Single leg visible'
    return 'Fixed'


def _standing_subaction(bucket) -> str:
    ident = _identity(bucket)
    text = bucket.get('label', '').lower()
    if ident.startswith('kp_'):
        if 'outward' in ident or 'thigh angled outward' in text:
            return 'Thigh angled outward'
        return 'Thigh angled forward'
    if '_shift1_' in ident or 'shifted' in text:
        return 'Leg shifted outward'
    if ident.startswith('gen_knees_in_both_'):
        return 'Both knees angled inward'
    if ident.startswith('gen_knee_in_asym_'):
        return 'Asymmetrical inward knee'
    if ident.startswith('gen_knee_in_'):
        return 'One knee angled inward'
    if ident.startswith('sm_'):
        return 'Thighs vertical / neutral'
    return 'Fixed'


def _ext_bend(bucket) -> str:
    text = bucket.get('label', '').lower()
    head = re.split(r'\bwhile\s+the\b|\band\s+the\s+(?:other|lower)\s+leg\b', text)[0]
    if 'half squat' in head:
        return 'Half squat'
    if 'parallel' in head and 'squat' in head:
        return 'Parallel squat'
    if 'squat on the heels' in head:
        return 'Squat on the heels'
    if 'deep' in head and 'squat' in head:
        return 'Deep squat'
    if 'tightly folded' in head:
        return 'Tightly folded'
    if 'sharply bent' in head:
        return 'Sharply bent'
    if 'moderately bent' in head:
        return 'Moderately bent'
    if 'gently bent' in head:
        return 'Gently bent'
    if 'slightly bent' in head:
        return 'Slightly bent'
    if 'bent' in head:
        return 'Bent'
    if 'straight' in head or 'extended' in head:
        return 'Straight / extended'
    return 'Fixed'


def _ext_thigh(bucket) -> str:
    text = bucket.get('label', '').lower()
    head = re.split(r'\bwhile\s+the\b|\band\s+the\s+(?:other|lower)\s+leg\b', text)[0]
    thigh_part = re.split(r'(?:,\s+|\s+and\s+)(?:the\s+)?shins?\b|;\s*shins?\b', head)[0]
    if 'drawn up toward the chest' in thigh_part or 'drawn up toward torso' in thigh_part or 'drawn up and angled outward' in thigh_part or 'drawn up against' in thigh_part:
        return 'Thighs drawn up toward torso'
    if 'raised vertically' in thigh_part:
        return 'Thighs raised vertically'
    if 'perpendicular to the torso' in thigh_part:
        return 'Thigh perpendicular to torso'
    if 'steeply upward' in thigh_part:
        return 'Thighs angled steeply upward'
    if 'steeply downwards' in thigh_part:
        return 'Thighs angled steeply downwards'
    if 'angled upward' in thigh_part:
        return 'Thighs angled upward'
    if 'angled forward' in thigh_part:
        return 'Thighs angled forward'
    if 'angled backward' in thigh_part:
        return 'Thighs angled backward'
    if 'angled downwards' in thigh_part or 'angled downward' in thigh_part:
        return 'Thighs angled downwards'
    if 'sharply outward' in thigh_part:
        return 'Thigh angled sharply outward'
    if 'angled outward' in thigh_part:
        return 'Thigh angled outward'
    if 'vertical' in thigh_part:
        return 'Thighs vertical'
    if 'level' in thigh_part:
        return 'Thighs level'
    return 'Fixed'


def _ext_shin(bucket) -> str:
    text = bucket.get('label', '').lower()
    head = re.split(r'\bwhile\s+the\b|\band\s+the\s+(?:other|lower)\s+leg\b', text)[0]
    if 'shin' not in head:
        return 'Fixed'
    if 'toward the glutes' in head or 'tucked toward the glutes' in head:
        return 'Shins toward the glutes'
    if 'slightly raised off the ground' in head:
        return 'Shins slightly raised'
    if 'angled upward overhead' in head:
        return 'Shins angled upward overhead'
    if 'angled upward and inward' in head:
        return 'Shins angled upward and inward'
    if 'angled upward in the air' in head or 'shins angled upward' in head or 'shin angled upward' in head:
        return 'Shins angled upward'
    if 'vertical in the air' in head:
        return 'Shins vertical in the air'
    if 'level in the air' in head or 'shins held level' in head:
        return 'Shins level in the air'
    if 'level along the ground' in head or 'level along ground' in head:
        return 'Shins level along ground'
    if 'splayed slightly outward' in head:
        return 'Shins splayed slightly outward'
    if 'splayed outward' in head or 'angled outward' in head.split('shin', 1)[-1]:
        return 'Shins angled outward'
    if 'shins inward' in head or 'angled inward' in head.split('shin', 1)[-1]:
        return 'Shins angled inward'
    if 'angled forward' in head.split('shin', 1)[-1]:
        return 'Shins angled forward'
    if 'angled backward' in head.split('shin', 1)[-1] or 'shins backward' in head:
        return 'Shins angled backward'
    if 'angled downward' in head.split('shin', 1)[-1]:
        return 'Shins angled downward'
    if 'extended upward' in head.split('shin', 1)[-1]:
        return 'Shins extended upward'
    if 'extended outward' in head.split('shin', 1)[-1]:
        return 'Shins extended outward'
    if 'vertical' in head.split('shin', 1)[-1]:
        return 'Shins vertical'
    return 'Fixed'


def _ext_second(bucket) -> str:
    text = bucket.get('label', '').lower()
    m = re.search(r'(?:while\s+the\s+|and\s+the\s+(?:other|lower)\s+leg\s+)([^.;]+)', text)
    if m:
        clause = m.group(1).strip(' ,.')
        return clause[0].upper() + clause[1:] if clause else 'Fixed'
    if 'feet close together' in text:
        return 'Feet close together'
    if 'feet touching' in text:
        return 'Feet touching'
    if 'feet at hip width' in text:
        return 'Feet at hip width'
    if 'feet wide apart' in text:
        return 'Feet wide apart'
    return 'Fixed'


_EXT_DIMENSIONS = (
    ('ext_regime', _ext_regime, 'Choose leg configuration'),
    ('ext_width', _ext_width, 'Choose leg spacing'),
    ('ext_bend', _ext_bend, 'Choose knee bend or squat depth'),
    ('ext_thigh', _ext_thigh, 'Choose thigh orientation'),
    ('ext_shin', _ext_shin, 'Choose shin orientation'),
    ('ext_second', _ext_second, 'Choose secondary leg or foot detail'),
)


def _ordered_items(dimension, result):
    order = _ORDER.get(dimension)
    if not order:
        return list(result.items())
    rank = {label: idx for idx, label in enumerate(order)}
    return sorted(result.items(), key=lambda item: (rank.get(item[0], len(order)), item[0]))


def _token(dimension, value):
    return dimension + '_' + hashlib.sha1(value.encode('utf-8')).hexdigest()[:12]


def _partition(buckets, dimension, prompt, fn):
    result = OrderedDict()
    for bucket in buckets:
        result.setdefault(fn(bucket), []).append(bucket)
    if 'Same module' in result or 'Same regime' in result or 'Fixed' in result:
        return None
    if 1 < len(result) <= len(buckets) and len(result) <= 15 and (
        len(result) < len(buckets)
        or dimension in ('pelvis_sagittal_tier', 'pelvis_lateral_tier')
    ):
        ordered = _ordered_items(dimension, result)
        return (dimension, prompt,
                [(_token(dimension, label), label, entries) for label, entries in ordered])
    return None


def groups(buckets, origin, used):
    """Find the next useful anatomical distinction without dropping choices."""
    if origin == 'pelvis_orientation':
        if 'pelvis_family' not in used:
            div = _partition(buckets, 'pelvis_family', 'Select base pelvic family', _pelvis_family)
            if div:
                return div
            return None
        fam = _pelvis_family(buckets[0]) if buckets else ''
        if fam == 'Side' and 'pelvis_lateral_tier' not in used:
            return _partition(
                buckets, 'pelvis_lateral_tier', 'Choose side-tilt degree',
                lambda b: (
                    "Slightly tilted to the side" if b.get('id', '').endswith('_mild') else
                    "Sharply tilted to the side" if b.get('id', '').endswith('_strong') else
                    "Moderately tilted to the side"
                ),
            )
        if fam == 'Tilted' and 'pelvis_direction_mode' not in used:
            has_dual_tilt = any(bool((b.get('updates') or {}).get('pelvis_lateral_tilt')) for b in buckets)
            def _tilt_direction_mode(bucket):
                updates = bucket.get('updates') or {}
                sag = _pelvis_sagittal(bucket)
                direction = sag.removeprefix('Tilted ').lower() if sag.startswith('Tilted ') else sag.lower()
                if has_dual_tilt and updates.get('pelvis_lateral_tilt'):
                    return 'Dual tilt'
                if direction in ('forward', 'backward'):
                    return direction.capitalize()
                return direction.capitalize()
            return _partition(buckets, 'pelvis_direction_mode', 'Choose tilted direction', _tilt_direction_mode)
        if 'pelvis_direction' not in used:
            prompt = {
                'Tilted': 'Choose forward or backward tilt direction',
                'Pitched': 'Choose pelvic pitch direction',
                'Horizontal': 'Choose horizontal pelvic orientation',
            }.get(fam, 'Choose pelvic direction')
            direction_label = lambda b: (
                _pelvis_sagittal(b).removeprefix('Tilted ').capitalize()
                if fam in ('Tilted', 'Dual tilt') and _pelvis_sagittal(b).startswith('Tilted ')
                else _pelvis_sagittal(b)
            )
            return _partition(buckets, 'pelvis_direction', prompt, direction_label)
        if fam in ('Tilted', 'Dual tilt') and buckets and all(
            bool((b.get('updates') or {}).get('pelvis_lateral_tilt')) for b in buckets
        ):
            if 'pelvis_sagittal_tier' not in used:
                return _partition(
                    buckets, 'pelvis_sagittal_tier', 'Choose forward / backward tilt degree',
                    lambda b: {"slight": "Slightly", "moderate": "Moderately", "sharp": "Sharply"}.get(
                        (b.get('updates') or {}).get('pelvis_sagittal_strength'), "Moderately"),
                )
            if 'pelvis_lateral_tier' not in used:
                return _partition(
                    buckets, 'pelvis_lateral_tier', 'Choose side-tilt degree',
                    lambda b: (
                        "Slightly tilted to the side" if b.get('id', '').endswith('_mild') else
                        "Sharply tilted to the side" if b.get('id', '').endswith('_strong') else
                        "Moderately tilted to the side"
                    ),
                )
        return None

    if origin in ('sitting_crossed_under_shin', 'sitting_crossed_over_shin'):
        if 'crossed_shin_dir' not in used:
            prompt = ('Choose lower shin direction'
                      if origin == 'sitting_crossed_under_shin'
                      else 'Choose upper shin direction or wrap')
            return _partition(buckets, 'crossed_shin_dir', prompt, _crossed_shin_dir)
        return None

    if origin == 'torso_pitch':
        if 'torso_pitch_family' not in used:
            return _partition(buckets, 'torso_pitch_family', 'Choose base torso pitch direction', _torso_pitch_family)
        return None

    if origin == 'torso_lateral_and_arch':
        if 'torso_lateral_family' not in used:
            return _partition(buckets, 'torso_lateral_family', 'Choose lateral torso action', _torso_lateral_family)
        return None

    if origin == 'kneeling_shin_details':
        if 'kneeling_shin_pos' not in used:
            return _partition(buckets, 'kneeling_shin_pos', 'Choose shin position', _kneeling_shin_pos)
        return None

    if origin == 'standing_leg_details':
        if len(buckets) <= 4 or any(
            _identity(b).startswith(('choose_module_', 'generic_stance_'))
            for b in buckets
        ):
            return None
        if any('r4_' in _identity(b) or 'tu_cross_' in _identity(b) for b in buckets):
            if 'standing_cross_style' not in used:
                return _partition(buckets, 'standing_cross_style', 'Choose crossed-leg style', _standing_cross_style)
            return None
        if all(_identity(b).startswith('leg_lift_') for b in buckets):
            if 'standing_lift_family' not in used:
                return _partition(buckets, 'standing_lift_family', 'Choose leg-lift type', _standing_lift_family)
            return None
        if 'ext_width' not in used:
            div = _partition(buckets, 'ext_width', 'Choose leg spacing', _ext_width)
            if div:
                return div
        if 'standing_subaction' not in used and len(buckets) > 3:
            div = _partition(buckets, 'standing_subaction', 'Choose leg configuration', _standing_subaction)
            if div:
                return div
        return None

    if origin in ('sitting_leg_details', 'straddling_leg_details'):
        for dimension, fn in DIMENSIONS:
            if dimension in used:
                continue
            if dimension == 'detail' and len(buckets) <= LIMIT:
                continue
            if dimension not in ('thigh_elevation', 'thigh_outward') and len(buckets) <= 4:
                continue
            result = OrderedDict()
            for bucket in buckets:
                value = fn(bucket, origin) if fn is _opening else fn(bucket)
                result.setdefault(value, []).append(bucket)
            if 'Same module' in result or 'Fixed' in result:
                continue
            if 1 < len(result) < len(buckets) and len(result) <= 15:
                ordered = _ordered_items(dimension, result)
                return (dimension, _prompt_for(dimension, buckets),
                        [(_token(dimension, label), label, entries) for label, entries in ordered])
        return None

    # Extended leg/shin detail origins (crouching, kneeling, specialized sitting, supine, prone, side-lying)
    if len(buckets) <= 4:
        return None
    for dimension, fn, prompt in _EXT_DIMENSIONS:
        if dimension in used:
            continue
        if dimension == 'ext_second' and len(buckets) <= 6:
            continue
        func = (lambda b, _fn=fn: _fn(b, origin)) if dimension == 'ext_regime' else fn
        div = _partition(buckets, dimension, prompt, func)
        if div:
            return div
    return None


def leaf_prompt(buckets, origin, used):
    """Return a specific prompt when the final leaf options vary along one axis."""
    if origin == 'pelvis_orientation':
        return 'Select specific pelvic configuration and any lateral tilt:'
    if origin == 'sitting_crossed_under_shin':
        return 'Choose lower shin angle degree:'
    if origin == 'sitting_crossed_over_shin':
        return 'Choose upper shin angle degree:'
    if origin == 'torso_pitch':
        return 'Select torso pitch tier and support:'
    if origin == 'torso_lateral_and_arch':
        return 'Select lateral torso tier and support:'
    if origin == 'kneeling_shin_details':
        return 'Choose shin detail:'
    if origin == 'standing_leg_details':
        if 'standing_cross_style' in used:
            return 'Choose knee-cross overlap tier:'
        if 'standing_lift_family' in used:
            return 'Choose lift height:'
        idents = [_identity(b) for b in buckets]
        if any(i.startswith(('fs_', 'ss_')) for i in idents):
            return 'Choose step distance:'
        if any(i.startswith(('sc_', 'kp_', 'fb_')) for i in idents):
            return 'Choose knee bend:'
        return 'Choose standing leg detail:'
    if origin in ('sitting_leg_details', 'straddling_leg_details'):
        for dimension, fn in DIMENSIONS:
            if dimension in used or dimension == 'detail':
                continue
            values = {fn(b, origin) if fn is _opening else fn(b) for b in buckets}
            if 'Same module' in values or 'Fixed' in values:
                continue
            if len(values) == len(buckets) and len(values) > 1:
                return _prompt_for(dimension, buckets) + ':'
        return 'Choose the visible leg details:'
    for dimension, fn, prompt in _EXT_DIMENSIONS:
        if dimension in used:
            continue
        func = (lambda b, _fn=fn: _fn(b, origin)) if dimension == 'ext_regime' else fn
        values = {func(b) for b in buckets}
        if 'Same regime' in values or 'Fixed' in values:
            continue
        if len(values) == len(buckets) and len(values) > 1:
            return prompt + ':'
    return 'Choose the visible leg details:'


_ANATOMICAL_NOUNS = frozenset({
    'shin', 'shins', 'thigh', 'thighs', 'leg', 'legs',
    'foot', 'feet', 'knee', 'knees', 'ankles', 'ankle', 'soles',
})

_SHIN_CLAUSE_RE = re.compile(
    r',?\s+and\s+the\s+shins?\s+'
    r'(?:vertical|angled\s+[a-z\s]+?|splayed\s+[a-z\s]+?|level\s+along\s+the\s+ground|tucked\s+[a-z\s]+?)'
    r'(?:__TOE_PROP__)?(?=[,.])'
)


def strip_shin_clause(clause: str) -> str:
    """Omit the shin attitude clause while keeping knee bend, thigh pitch, and trailing modifiers intact."""
    return _SHIN_CLAUSE_RE.sub('', clause or '', count=1)


_BEND = r'(?:(?:very |only )?(?:slightly|gently|moderately|sharply|tightly|deeply|softly|loosely) )?bent(?: (?:at|to) the knees?)?'
_BEND_RULES = (
    # "The left leg is slightly bent at the knee, with the thigh level" -> "The left thigh is level"
    (re.compile(r'\b([Tt]he (?:(?:left|right|near|far|upper|lower|visible) )?)leg is ' + _BEND + r',? with the thigh '),
     r'\1thigh is '),
    # "the left leg is sharply bent with the left thigh angled upward" -> "the left thigh is angled upward"
    (re.compile(r'\b([Tt]he )(left|right|near|far|upper|lower) leg is ' + _BEND + r',? with the \2 thigh '),
     r'\1\2 thigh is '),
    (re.compile(r'\b([Oo]ne )leg is ' + _BEND + r',? with its thigh '), r'\1thigh is '),
    (re.compile(r'\b([Tt]he (?:left|right|near|far|upper|lower)|[Oo]ne) leg is ' + _BEND + r' with the knee raised'),
     r'\1 knee is raised'),
    (re.compile(r' is ' + _BEND + r' and (?=lies\b)'), ' '),
    (re.compile(r'\b([Tt]he )legs are ' + _BEND + r',? with the thighs '), r'\1thighs are '),
    (re.compile(_BEND + r' and (?=crossed)'), ''),
    (re.compile(r', ' + _BEND + r', and '), ', and '),
    (re.compile(r',? and ' + _BEND + r'(?=[,.;]|$)'), ''),
    (re.compile(r' ' + _BEND), ''),
)


def strip_bend_clause(clause: str) -> str:
    """Omit the knee bend while keeping spacing, thigh and shin wording."""
    for pattern, replacement in _BEND_RULES:
        clause = pattern.sub(replacement, clause or '')
    return clause


_BEND_OMITTED = '_leg_bend_omitted'


def bend_signature(state) -> str:
    """Ties a silent knee bend to the pose it was chosen for."""
    return f"{state.get('root_posture', '')}:{state.get('pose_archetype', '')}"


def bend_omitted(state) -> bool:
    return state.get(_BEND_OMITTED) == bend_signature(state)


def is_bend_page(origin, dimension, prompt) -> bool:
    # A crouch's "squat depth" is its own answer, not a knee bend to leave out.
    return origin != 'crouching_leg_details' and (
        dimension in ('bend', 'ext_bend') or prompt.startswith('Choose knee bend'))


def clean_clause(label: str) -> str:
    text = (label or '').strip()
    if ': ' in text:
        _, rest = text.split(': ', 1)
        if rest[:1].isupper() or rest.lower().startswith(('the ', 'one ', 'both ', 'asymmetrical')):
            text = rest
    return text.rstrip('.')


_NO_SUMMARIZE_ORIGINS = frozenset((
    'pelvis_orientation',
    'sitting_crossed_under_shin',
    'sitting_crossed_over_shin',
    'torso_pitch',
    'torso_lateral_and_arch',
    'kneeling_shin_details',
))


def summarize_leaf_tier(buckets, origin, used):
    """Split leaf buckets into (shared_clause, unique_display_labels)."""
    if origin in _NO_SUMMARIZE_ORIGINS:
        return None, None
    if origin == 'standing_leg_details' and ('standing_cross_style' in used or 'standing_lift_family' in used):
        return None, None
    if not buckets:
        return None, None
    if len(buckets) == 1:
        clause = clean_clause(buckets[0].get('label', ''))
        return None, [clause[0].upper() + clause[1:] if clause else buckets[0].get('label', '')]

    clauses = [clean_clause(b.get('label', '')) for b in buckets]
    word_lists = [c.split() for c in clauses]
    p = 0
    while all(p < len(w) and w[p].lower().rstrip(',;:') == word_lists[0][p].lower().rstrip(',;:') for w in word_lists):
        p += 1
    if p >= 2 and word_lists[0][p - 1].lower().rstrip(',;:') in _ANATOMICAL_NOUNS:
        p -= 1
        if p >= 1 and word_lists[0][p - 1].lower() in ('the', 'both', 'one', 'other', 'upper', 'lower', 'raised'):
            p -= 1
    s = 0
    while all(len(w) - 1 - s >= p and w[len(w) - 1 - s].lower().rstrip(',;:') == word_lists[0][len(word_lists[0]) - 1 - s].lower().rstrip(',;:') for w in word_lists):
        s += 1

    prefix_words = list(word_lists[0][:p]) if p >= 3 else []
    while prefix_words and prefix_words[-1].lower().rstrip(',;:') in ('and', 'with', 'while', 'the', 'a', 'an'):
        prefix_words.pop()
    shared_prefix = ' '.join(prefix_words).rstrip(' ,;:')
    suffix_words = list(word_lists[0][len(word_lists[0]) - s:]) if s >= 3 else []
    shared_suffix = ' '.join(suffix_words).lstrip(' ,;:')
    shared = (f'{shared_prefix} … {shared_suffix}' if shared_prefix and shared_suffix
              else shared_prefix or (f'… {shared_suffix}' if shared_suffix else None))

    if origin in ('sitting_leg_details', 'straddling_leg_details'):
        for dimension, fn in DIMENSIONS:
            if dimension in used or dimension == 'detail':
                continue
            vals = [fn(b, origin) if fn is _opening else fn(b) for b in buckets]
            if 'Same module' in vals or 'Fixed' in vals:
                continue
            if len(set(vals)) == len(buckets):
                if dimension == 'shin':
                    return shared, [
                        ('Shins ' + v[5:]) if ('shins ' in c.lower() and v.startswith('Shin ')) else v
                        for c, v in zip(clauses, vals)
                    ]
                if dimension in ('thigh_elevation', 'thigh_outward', 'bend', 'width'):
                    return shared, vals

    if not shared:
        return None, None if origin not in ('sitting_leg_details', 'straddling_leg_details') else [c[0].upper() + c[1:] if c else c for c in clauses]

    labels = []
    other_mids = [' '.join(w[p:len(w) - (s if s >= 3 else 0)]).lower() for w in word_lists]
    for w in word_lists:
        mid = w[p:len(w) - (s if s >= 3 else 0)]
        while mid and mid[0].lower().rstrip(',;:') in ('and', 'with', 'the'):
            mid = mid[1:]
        txt = ' '.join(mid).strip(' ,;:')
        if not txt:
            txt = 'Feet apart (no foot contact)' if any('feet' in m for m in other_mids) else 'Standard (no extra modifier)'
        else:
            txt = txt[0].upper() + txt[1:]
        labels.append(txt)
    if len(set(labels)) < len(labels):
        return None, None if origin not in ('sitting_leg_details', 'straddling_leg_details') else [c[0].upper() + c[1:] if c else c for c in clauses]
    return shared, labels


def descend(buckets, origin, path):
    remaining = buckets
    used = set()
    chosen_labels = []
    for token in path:
        division = groups(remaining, origin, used)
        if not division:
            raise ValueError('The choices changed; choose the configuration again.')
        dim, _, choices = division
        match = next(((label, entries) for ident, label, entries in choices if ident == token), None)
        if match is None:
            raise ValueError('The choices changed; choose the configuration again.')
        chosen_labels.append(match[0])
        remaining = match[1]
        used.add(dim)
    return remaining, used, chosen_labels
