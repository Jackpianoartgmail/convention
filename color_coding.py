"""Visual grouping for every sorting page.

This module only describes display metadata. It never alters option IDs,
updates, captions, routing, or order. Colors are redundant with the option
labels, and mirrored sides use the existing dedicated side controls.
"""
import hashlib
import re

# The same family is always the same color, regardless of image state,
# ordering, or which other choices happen to be visible.
FAMILY_COLORS = {
    'neutral': 0, 'upright': 1, 'lean-forward': 2, 'lean-backward': 3,
    'lean-side': 4, 'pitch-forward': 5, 'pitch-backward': 6, 'pitch-side': 7,
    'horizontal-down': 8, 'horizontal-up': 9, 'horizontal-side': 10,
    'pitch-down': 11, 'pitch-down-sharp': 12, 'roll-forward': 13,
    'tilt-forward': 14, 'tilt-backward': 15, 'horizontal-oblique': 16,
    'pitch-forward-sharp': 17, 'pitch-backward-sharp': 18, 'pitch-side-sharp': 19,
    'no-lateral': 1, 'whole-lean': 4, 'compound-lean': 3, 'c-curve': 10,
    'floor-angle': 12, 'slouched': 4, 'arched': 6,
    'twist': 6, 'chest-upright': 2, 'chest-pitched': 9,
    'front': 2, 'front-oblique': 3, 'side': 4, 'rear-oblique': 5,
    'rear': 6, 'head-end': 7, 'bottom-end': 8, 'nadir': 9, 'zenith': 10,
    'level': 1, 'low': 5, 'elevated': 9,
    'phone': 5, 'hold-thigh': 2, 'hold-knee': 3, 'hold-shin': 4,
    'hold-ankle': 6, 'hold-foot': 7, 'hold-leg': 8, 'reach-camera': 9,
    'brace-ground': 2, 'brace-raised': 3, 'brace-surface': 4,
    'brace-behind': 5, 'brace-vertical': 6, 'brace-body': 8,
    'brace-figure': 11, 'brace-head': 9, 'brace-propped': 7,
    'heels': 3, 'heels-toes': 5, 'bare-toes': 7,
    'first-side': 2, 'second-side': 8, 'both-sides': 5,
    'frame': 1, 'mirror': 9, 'furniture': 3, 'structure': 5,
    'person': 6, 'own-body': 7, 'other-object': 8,
    'floor': 1, 'low-surface': 2, 'raised-surface': 3,
    'seat': 5, 'table': 6, 'outdoors': 7, 'built-ledge': 8,
    'limb-leg': 2, 'limb-foot': 3, 'limb-arm': 4, 'limb-hand': 5,
    'head': 6, 'upper-torso': 7, 'torso': 8, 'pelvis': 9,
    'lower-body': 10, 'torso-pelvis': 11, 'background': 12,
    'entry_profile:standing': 1, 'entry_profile:bending_over': 2,
    'entry_profile:pelvic_undershot': 3, 'entry_profile:crouching': 4,
    'entry_profile:kneeling': 5, 'entry_profile:sitting': 6,
    'entry_profile:straddling': 7, 'entry_profile:lying_on_back': 8,
    'entry_profile:lying_on_side': 9, 'entry_profile:lying_on_stomach': 10,
    'arm:hips': 1, 'arm:glutes': 2, 'arm:breasts': 3, 'arm:head': 4,
    'arm:overhead': 6, 'arm:chest': 7,
    'pose:power_stance': 1, 'pose:semi_crouch': 2, 'pose:hip_dip_straddle': 3,
    'pose:knee_cross': 4, 'pose:cross_step': 5, 'pose:thigh_squeeze': 6,
    'pose:side_step': 7, 'pose:side_sway': 8, 'pose:front_step': 9,
    'pose:front_brace': 10, 'pose:knee_pop': 11, 'pose:leg_lift': 12,
    'pose:high_cross': 13, 'pose:half_butterfly': 14, 'pose:tilted_v': 14, 'pose:butterfly': 15,
    'pose:half_tuck': 16, 'pose:l_tuck': 17, 'pose:glute_crest': 18,
    'pose:glute_arch': 19, 'pose:frog_squat': 20, 'pose:heel_squat': 2,
    'pose:frog': 3, 'pose:w_spread': 4, 'pose:hip_thrust': 5,
    'pose:rear_braced': 6, 'pose:propped_surface': 7, 'pose:ledge_sit': 8,
    'pose:straddle': 9, 'pose:glute_shelf': 10, 'pose:sit_spread': 8, 'pose:splay_sit': 11, 'pose:m_spread': 4, 'pose:hip_sit': 12, 'pose:perch_sit': 7,
    'frame-full': 1, 'frame-ankle': 2, 'frame-knee': 3, 'frame-thigh': 4,
    'frame-hip': 5, 'frame-waist': 6, 'frame-chest': 7, 'frame-foreshortened': 8,
    'level-eye': 1, 'level-chest': 2, 'level-torso': 3, 'level-waist': 4,
    'level-hip': 5, 'level-knee': 6, 'level-ground': 7,
    'tier-mild': 2, 'tier-normal': 4, 'tier-strong': 6,
    'leg-width:together': 2, 'leg-width:hip': 3,
    'leg-width:apart': 5, 'leg-width:wide': 8,
    'stagger:slight': 2, 'stagger:moderate': 5, 'stagger:long': 8, 'stagger:very-long': 11,
    'perspective-standard': 1, 'perspective-shoulder': 3, 'perspective-pov': 5,
    'tilt-clockwise': 3, 'tilt-counterclockwise': 6,
    'figure-support': 3, 'figure-contrast': 6, 'add-another': 3,
    'figure-background': 3, 'figure-foreground': 5, 'figure-lower': 7,
    'figure-left': 9, 'figure-right': 11,
    'frame-shoulder': 8, 'frame-arm': 6, 'frame-elbow': 4, 'frame-wrist': 2,
    'frame-partial': 9,
}
PALETTE_SIZE = 20


def _color_for_family(family):
    if family in FAMILY_COLORS:
        return FAMILY_COLORS[family]
    # Stable for uncommon and future groups; do not depend on Python's
    # randomized hash or on a particular image's visible option set.
    return 1 + int.from_bytes(hashlib.sha256(family.encode('utf-8')).digest()[:4], 'big') % PALETTE_SIZE


def _surface_family(oid):
    category = {'surfcat_soft': 'low-surface', 'surfcat_seats': 'seat', 'surfcat_tables': 'table',
                'surfcat_ledges': 'built-ledge', 'surfcat_water': 'raised-surface', 'surfcat_outdoors': 'outdoors',
                'surfcat_figure': 'person', 'lower_figure_crotch': 'person',
                'motorcycle_saddle': 'outdoors',
                'motorcycle': 'outdoors', 'motor_saddle': 'outdoors', 'wooden_fence': 'built-ledge', 'horse_saddle': 'outdoors'}
    if oid in category:
        return category[oid]
    if oid in ('ground', 'floor', 'surf_floor'):
        return 'floor'
    if oid in ('low', 'surf_low'):
        return 'low-surface'
    if oid in ('raised', 'other', 'surf_raised', 'straddle_raised_surface'):
        return 'raised-surface'
    if oid in ('bed', 'sofa', 'chair', 'reversed_chair', 'cushioned_surface', 'bench', 'stool', 'armrest', 'surf_chair', 'surf_stool', 'straddle_chair', 'straddle_stool',
               'armchair', 'lounge_chair', 'reclining_chair', 'sectional_sofa', 'chaise_lounge', 'loveseat', 'booth_seat', 'padded_bench', 'vanity_stool'):
        return 'seat'
    if oid in ('modular_sofa', 'platform_sofa', 'daybed', 'ottoman', 'futon', 'footstool'):
        return 'low-surface'
    if oid in ('transit_seat', 'transit_bench', 'terminal_seat', 'terminal_bench', 'car_seat'):
        return 'structure'
    if oid in ('table', 'desk', 'counter', 'dining_chair', 'office_chair', 'folding_chair', 'wooden_bench', 'weight_bench', 'bar_stool', 'wooden_stool', 'step_stool'):
        return 'table'
    if oid in ('window_ledge', 'ledge', 'step', 'kerb', 'low_wall', 'railing', 'pool_edge', 'sink', 'bathtub_rim', 'hot_tub_rim', 'infinity_pool_edge', 'platform', 'block', 'surf_block', 'straddle_block'):
        return 'built-ledge'
    if oid in ('rock', 'car_hood', 'park_bench', 'stone_bench', 'picnic_bench', 'patio_chair', 'sun_lounger'):
        return 'outdoors'
    if 'figure' in oid or oid.endswith('_fig'):
        return 'person'
    return 'other-object'


def _orientation_family(value):
    text = value.lower()
    if text.startswith('sharply pitched downward'):
        return 'pitch-down-sharp'
    if text.startswith('sharply pitched forward'):
        return 'pitch-forward-sharp'
    if text.startswith('sharply pitched backward'):
        return 'pitch-backward-sharp'
    if text.startswith('sharply pitched to the side'):
        return 'pitch-side-sharp'
    for prefix, family in (
        ('upright, leaning forward', 'lean-forward'), ('upright, leaning backward', 'lean-backward'),
        ('upright, leaning to the side', 'lean-side'), ('upright', 'upright'),
        ('rolled forward', 'roll-forward'), ('tilted forward', 'tilt-forward'),
        ('tilted backward', 'tilt-backward'), ('pitched forward', 'pitch-forward'),
        ('pitched backward', 'pitch-backward'), ('pitched to the side', 'pitch-side'),
        ('pitched downward', 'pitch-down'), ('horizontal, facing downward', 'horizontal-down'),
        ('horizontal, facing upward', 'horizontal-up'), ('horizontal, on its side', 'horizontal-side'),
        ('horizontal, fully on its side', 'horizontal-side'), ('horizontal, slightly rotated', 'horizontal-oblique'),
        ('rolled', 'roll-forward'), ('tilted', 'tilt-forward'),
        ('pitched', 'pitch-forward'), ('horizontal', 'horizontal-up'),
    ):
        if text.startswith(prefix):
            return family
    return 'orientation:' + text


def _arm_family(oid):
    if 'behind_body' in oid:
        return 'brace-behind'
    if 'raised_surface' in oid:
        return 'brace-raised'
    if 'vertical' in oid:
        return 'brace-vertical'
    if oid.endswith('_ground') and ('braced' in oid or oid.startswith(('head_', 'chest_'))):
        return 'brace-ground'
    if 'braced_surface' in oid:
        return 'brace-surface'
    if 'braced_knee' in oid or 'braced_thigh' in oid:
        return 'brace-body'
    if '_figure' in oid:
        return 'brace-figure'
    if oid.startswith('head_'):
        return 'brace-head'
    if oid.startswith(('propped_', 'leaning_forward_')):
        return 'brace-propped'
    if 'phone' in oid:
        return 'phone'
    if 'extended_camera' in oid:
        return 'reach-camera'
    if 'holding' in oid or 'wrapped' in oid:
        for part in ('ankle', 'thigh', 'knee', 'shin', 'foot', 'feet', 'leg'):
            if part in oid:
                return 'hold-' + ('foot' if part == 'feet' else part)
    for part in ('glutes', 'breasts', 'hips', 'hip', 'overhead', 'head', 'chest'):
        if part in oid:
            return 'arm:' + ('hips' if part == 'hip' else part)
    return 'arm:' + oid


def visual_family(node_id, option):
    """Return a descriptive grouping key for an option or paired bucket."""
    oid = option.get('id', '')
    if oid.startswith('leg_pair__'):
        oid = oid[len('leg_pair__'):]
    if oid.startswith('limb_count_group__'):
        oid = oid[len('limb_count_group__'):]
    if oid.startswith(('count_generated_one__', 'count_generated_both__')):
        oid = oid.split('__', 1)[1]
    label = option.get('label', '').strip()
    updates = option.get('updates', {})
    if oid == '__silent_default__' or oid in ('none', 'done', 'centered', 'omit_foot_stance', 'arms_at_sides_none'):
        return 'neutral'
    if node_id in ('arm_configuration', 'arm_limb_holding', 'sitting_rear_brace'):
        return _arm_family(oid)
    if node_id == 'torso_pitch' or node_id.startswith('seated_leg_tier__torso_pitch__'):
        if oid.startswith('seated_group__'):
            return {'Upright': 'upright', 'Forward': 'pitch-forward', 'Backward': 'pitch-backward',
                    'Horizontal': 'horizontal-up', 'Pitched downward': 'pitch-down'}.get(label, _orientation_family(label))
        return _orientation_family(updates.get('torso_base_pitch', label))
    if node_id == 'pelvis_orientation':
        return _orientation_family(updates.get('pelvis_sagittal', label))
    if node_id.startswith('seated_leg_tier__pelvis_orientation__'):
        if oid.startswith('seated_group__'):
            return _orientation_family(label)
        if oid == 'upright_hip_cocked':
            return 'lean-backward'
        if oid == 'upright_hiked_side':
            return 'lean-side'
        if updates.get('pelvis_lateral_tilt'):
            return {'mild': 'tier-mild', 'normal': 'tier-normal', 'strong': 'tier-strong'}.get(
                updates.get('pelvis_tilt_strength'), 'pitch-side'
            )
        return _orientation_family(updates.get('pelvis_sagittal', label))
    if node_id == 'torso_lateral_and_arch' or node_id.startswith('seated_leg_tier__torso_lateral_and_arch__'):
        if oid.startswith('seated_group__'):
            return 'c-curve' if 'Bent' in label else 'pitch-side'
        return {'none': 'no-lateral', 'slouched': 'no-lateral',
                'side_lean': 'lean-side', 'side_pitch': 'pitch-side', 'side_sharp_pitch': 'pitch-side-sharp',
                'bent_laterally_left': 'c-curve', 'bent_laterally_right': 'c-curve', 'bent_laterally_side': 'c-curve',
                'comma_leaning_side': 'whole-lean',
                'and_to_the_side': 'compound-lean', 'and_leaning_side': 'c-curve',
                'and_angled_side': 'floor-angle'}.get(updates.get('torso_lateral_mode'), 'no-lateral')
    if node_id in ('sitting_crossed_under_shin', 'sitting_crossed_over_shin') or node_id.startswith(('seated_leg_tier__sitting_crossed_under_shin__', 'seated_leg_tier__sitting_crossed_over_shin__')):
        if oid.startswith('seated_group__'):
            return {
                'Vertical': 'upright',
                'Horizontal along the surface': 'horizontal-up',
                'Hooked behind ankle': 'twist',
                'Forward': 'pitch-forward',
                'Forward and to the side': 'tier-normal',
                'To the side': 'pitch-side',
                'Backward': 'pitch-backward',
            }.get(label, 'tier-normal')
        if oid in ('under_vertical', 'over_vertical'):
            return 'upright'
        if oid == 'under_horizontal_ground':
            return 'horizontal-up'
        if oid == 'hooked_ankle':
            return 'twist'
        if 'slight' in oid:
            return 'tier-mild'
        if 'sharp' in oid:
            return 'tier-strong'
        return 'tier-normal'
    if node_id == 'torso_slouch_arch':
        if updates.get('torso_slouched'):
            return 'slouched'
        if updates.get('torso_arched'):
            return 'arched'
        return 'neutral'
    if node_id == 'torso_support_type':
        return {'object': 'structure', 'arm': 'limb-arm'}.get(updates.get('torso_support_mode'), 'neutral')
    if node_id == 'torso_support_object':
        if oid == 'custom_surface' or str(oid).startswith('custom_support_'):
            return 'other-object'
        if oid in ('wall', 'doorframe', 'pillar', 'railing', 'ledge', 'vertical_surface'):
            return 'structure'
        if oid in ('chair', 'backrest', 'chair_arm', 'armrest', 'sofa', 'headboard', 'cushion', 'table', 'countertop'):
            return 'furniture'
        return 'raised-surface'
    if node_id == 'torso_support_arm_count':
        return 'both-sides' if updates.get('torso_support_arm_count') == 'both' else 'tier-normal'
    if node_id == 'torso_support_arm_part':
        return {'hand': 'limb-hand', 'forearm': 'tier-normal', 'elbow': 'frame-elbow', 'arm': 'limb-arm'}.get(
            updates.get('torso_support_arm_part'), 'neutral'
        )
    if node_id == 'torso_support_arm_target':
        if oid == 'custom_surface' or str(oid).startswith('custom_support_'):
            return 'other-object'
        t = updates.get('torso_support_arm_target', '')
        if t in ('behind_body', 'behind_body_ground'):
            return 'pitch-backward'
        if t == 'in_front_body':
            return 'pitch-forward'
        if t == 'to_side':
            return 'lean-side'
        if t in ('ground', 'surface'):
            return 'low-surface'
        if t in ('thigh', 'knee'):
            return 'own-body'
        if t in ('wall', 'doorframe', 'railing', 'ledge', 'vertical_surface'):
            return 'structure'
        return 'furniture'
    if node_id == 'torso_chest_and_twist':
        return {'upright': 'chest-upright', 'pitched upward': 'chest-pitched'}.get(
            updates.get('torso_decoupled_chest'), 'twist' if updates.get('torso_axial_twist') else 'neutral')
    if node_id == 'primary_framing':
        if oid == 'full_body':
            return 'frame-full'
        if oid == 'lower_body':
            return 'lower-body'
        if oid == 'mixed_crop':
            return 'frame-partial'
        if 'ankle' in oid:
            return 'frame-ankle'
        if 'knee' in oid:
            return 'frame-knee'
        if 'thigh' in oid:
            return 'frame-thigh'
        if 'hip' in oid:
            return 'frame-hip'
        if 'waist' in oid:
            return 'frame-waist'
        if 'chest' in oid:
            return 'frame-chest'
        if 'foreshortened' in oid:
            return 'frame-foreshortened'
    if node_id == 'shoulder_tilt':
        return {'shoulder_tilt_left': 'first-side', 'shoulder_tilt_near': 'first-side',
                'shoulder_tilt_right': 'second-side', 'shoulder_tilt_far': 'second-side'}.get(oid, 'neutral')
    if node_id in ('standing_stagger', 'sitting_stagger'):
        return {'stagger_slight': 'stagger:slight', 'stagger_moderate': 'stagger:moderate',
                'stagger_long': 'stagger:long', 'stagger_very_long': 'stagger:very-long'}.get(oid, 'neutral')
    if node_id == 'standing_split_bend':
        return {'split_knee_straight': 'upright', 'split_knee_slight': 'tier-mild',
                'split_knee_moderate': 'tier-normal', 'split_knee_sharp': 'tier-strong'}.get(oid, 'neutral')
    if node_id == 'standing_generic_width':
        return {'generic_width_slight': 'tier-mild', 'generic_width_moderate': 'tier-normal',
                'generic_width_wide': 'tier-strong'}.get(oid, 'neutral')
    if node_id == 'standing_generic_bend':
        return {'generic_bend_slight': 'tier-mild', 'generic_bend_moderate': 'tier-normal',
                'generic_bend_sharp': 'tier-strong'}.get(oid, 'neutral')
    if node_id == 'standing_generic_shift':
        return {'generic_shift_slight': 'tier-mild', 'generic_shift_moderate': 'tier-normal',
                'generic_shift_wide': 'tier-strong'}.get(oid, 'neutral')
    if node_id == 'standing_thigh_contact':
        return {'thigh_contact_touching': 'upright', 'thigh_contact_small_gap': 'tier-mild',
                'thigh_contact_prominent_gap': 'tier-strong'}.get(oid, 'neutral')
    if node_id in ('standing_cross_tier', 'sitting_lower_cross_tier'):
        return {'cross_tier_soft_press': 'upright', 'cross_tier_partial': 'tier-mild', 'cross_tier_moderate': 'tier-normal',
                'cross_tier_deep': 'tier-strong'}.get(oid, 'neutral')
    if node_id == 'standing_thigh_cross_knee_bend':
        return {'thigh_cross_knee_straight': 'upright', 'thigh_cross_knee_slight': 'tier-mild',
                'thigh_cross_knee_moderate': 'tier-normal', 'thigh_cross_knee_sharp': 'tier-strong'}.get(oid, 'neutral')
    if node_id == 'standing_step_knee_bend':
        return {'step_knee_straight': 'upright', 'step_knee_slight': 'tier-mild',
                'step_knee_moderate': 'tier-normal', 'step_knee_bent': 'tier-strong'}.get(oid, 'neutral')
    if node_id in ('standing_step_thigh_orientation', 'standing_knee_pop_thigh_orientation'):
        return {'thigh_closed': 'chest-upright', 'thigh_open': 'lean-side'}.get(oid, 'neutral')
    if node_id == 'standing_lift_height':
        return {'lift_low': 'tier-mild', 'lift_middle': 'tier-normal', 'lift_high': 'tier-strong'}.get(oid, 'neutral')
    if node_id in ('standing_distal_angle_tier', 'camera_tilt_strength'):
        if 'mild' in oid:
            return 'tier-mild'
        if 'strong' in oid or 'sharp' in oid:
            return 'tier-strong'
        return 'tier-normal'
    if node_id == 'camera_perspective':
        return {'standard': 'perspective-standard', 'ots': 'perspective-shoulder', 'pov': 'perspective-pov'}.get(oid, 'neutral')
    if node_id == 'camera_tilt_direction':
        return 'tilt-counterclockwise' if 'counterclockwise' in oid else 'tilt-clockwise'
    if node_id == 'secondary_figure':
        return 'figure-contrast' if 'rule_b' in oid else 'figure-support'
    if node_id == 'secondary_figure_detail':
        for term, family in (('bg_', 'figure-background'), ('fg_', 'figure-foreground'),
                             ('lower_', 'figure-lower'), ('left_', 'figure-left'), ('right_', 'figure-right')):
            if term in oid:
                return family
    if node_id.startswith('secondary_detail_more_'):
        return 'add-another'
    if node_id.startswith('secondary_detail_level_'):
        return {'hip': 'frame-hip', 'thigh': 'frame-thigh', 'knee': 'frame-knee',
                'ankle': 'frame-ankle', 'shoulder': 'frame-shoulder', 'upper_arm': 'frame-arm',
                'elbow': 'frame-elbow', 'wrist': 'frame-wrist', 'partial': 'frame-partial',
                'partial_lower': 'frame-partial', 'entire': 'frame-full'}.get(oid, 'frame-partial')
    if node_id == 'footwear':
        return {'high_heels_planted': 'heels', 'high_heels_tiptoe': 'heels-toes',
                'barefoot_propped_on_toes': 'bare-toes'}.get(oid, 'neutral')
    if node_id == 'secondary_crop' or node_id.startswith('secondary_detail_region_'):
        return {'legs': 'limb-leg', 'knees': 'limb-leg', 'mixed_one_knee': 'limb-leg', 'mixed_one_leg': 'limb-leg', 'mixed_one_lower_leg': 'limb-leg', 'visible_thighs_feet': 'limb-leg', 'visible_thighs': 'limb-leg', 'visible_feet': 'limb-foot', 'feet': 'limb-foot', 'arms': 'limb-arm', 'hands': 'limb-hand',
                'head': 'head', 'head_shoulders': 'head', 'upper_torso': 'upper-torso',
                'torso': 'torso', 'pelvis': 'pelvis', 'lower_body': 'lower-body',
                'torso_pelvis': 'torso-pelvis', 'background': 'background'}.get(oid, 'neutral')
    if node_id.startswith('secondary_detail_count_'):
        return {'left': 'first-side', 'near': 'first-side', 'upper': 'first-side',
                'right': 'second-side', 'far': 'second-side', 'lower': 'second-side',
                'both': 'both-sides', 'one': 'neutral'}.get(oid, 'neutral')
    if node_id.startswith('secondary_detail_source_'):
        if oid in ('frame', 'mirror'):
            return oid
        if oid in ('chair', 'stool', 'table', 'bed', 'sofa', 'furniture'):
            return 'furniture'
        if oid in ('wall', 'door', 'counter', 'railing'):
            return 'structure'
        if oid.startswith('self_'):
            return 'own-body'
        return 'person' if oid == 'person' else 'other-object'
    if node_id.startswith(('support_surface__', 'support_surface_group__', 'support_surface_detail__')) or node_id in ('sitting_surface', 'straddling_archetype'):
        return 'raised-surface' if oid == 'surf_surface' else _surface_family(oid)
    if node_id == 'sitting_seat_height':
        if oid == 'seat_low':
            return 'low-surface'
        if oid == 'seat_standard':
            return 'tier-normal'
        return 'raised-surface'
    if node_id == 'sitting_crossed_module':
        if oid in ('low_sit_cross', 'semi_reclined_low_sit_cross'):
            return 'low-surface'
        if oid in ('leg_hook_cross', 'semi_reclined_leg_hook_cross'):
            return 'raised-surface'
        if oid in ('under_thigh_cross', 'raised_thigh_cross', 'semi_reclined_raised_thigh_cross'):
            return 'elevated'
        return 'pose:knee_cross' if oid == 'standard_cross' else 'pose:hip_cock'
    if node_id == 'sitting_crossed_knee_gap':
        if oid == 'open_knee_gap':
            return 'tier-normal'
        if oid == 'high_thigh_cross':
            return 'pose:knee_cross'
        if oid == 'high_thigh_open_knee_gap':
            return 'tier-strong'
        return 'elevated'
    if node_id == 'sitting_crossed_thigh_pitch':
        return 'tier-mild' if 'slight' in oid else 'tier-normal' if 'moderate' in oid else 'tier-strong'
    if node_id == 'sitting_crossed_under_leg':
        if oid == 'under_resting_surface':
            return 'raised-surface'
        return 'tier-normal' if oid == 'under_toes' else 'elevated'
    if node_id in ('sitting_crossed_under_shin', 'sitting_crossed_over_shin'):
        if oid == 'hooked_ankle':
            return 'pose:knee_cross'
        if 'fwd_side' in oid:
            return 'front-oblique'
        if 'fwd' in oid:
            return 'front'
        if 'bwd' in oid:
            return 'pitch-backward'
        if 'side' in oid:
            return 'side'
    if node_id == 'sitting_crossed_over_foot':
        if oid == 'over_foot_resting_surface':
            return 'raised-surface'
        if oid == 'over_foot_resting_higher':
            return 'elevated'
        return 'tier-strong'
    if node_id in ('sitting_recline', 'sitting_crossed_recline'):
        if oid == 'recline_full':
            return 'horizontal'
        return 'pitch-backward' if oid == 'recline_yes' else 'upright'
    if node_id == 'sitting_rear_braced_module':
        return 'pose:knee_pop' if oid == 'rear_braced_knee_pop' else 'neutral'
    if node_id == 'sitting_lift_count':
        return {'lift_both': 'both-sides', 'lift_single': 'tier-normal', 'lift_single_side_hip': 'side'}.get(oid, 'neutral')
    if node_id == 'sitting_knee_rotation':
        if 'both_inward' in oid:
            return 'front-oblique'
        if 'both_outward' in oid:
            return 'leg-width:wide'
        if 'inward_unspecified' in oid:
            return 'tier-mild'
        if 'outward_unspecified' in oid:
            return 'tier-strong'
        return 'front-oblique'
    if node_id == 'sitting_knee_rotation_tier':
        return {'knee_rot_tier_slight': 'tier-mild', 'knee_rot_tier_sharp': 'tier-strong'}.get(oid, 'tier-normal')
    if node_id == 'sitting_splay_mode':
        return 'pose:splay_sit' if oid == 'splay_asymmetrical' else 'neutral'
    if node_id == 'sitting_m_spread_width':
        return {'m_width_apart': 'leg-width:apart', 'm_width_full': 'leg-width:wide'}.get(oid, 'neutral')
    if node_id == 'sitting_tilted_v_width':
        return {'tilted_v_width_apart': 'leg-width:apart', 'tilted_v_width_full': 'leg-width:wide'}.get(oid, 'neutral')
    if node_id == 'sitting_tilted_v_feet':
        return {'tilted_v_feet_close': 'leg-width:hip', 'tilted_v_feet_touching': 'leg-width:together', 'tilted_v_feet_wide': 'leg-width:wide'}.get(oid, 'neutral')
    if node_id == 'sitting_foot_stance':
        return {
            'sit_feet_together': 'leg-width:together',
            'sit_feet_touching': 'leg-width:together',
            'sit_feet_in_a_line': 'tier-normal',
            'sit_feet_close': 'leg-width:hip',
            'sit_feet_hip': 'leg-width:hip',
            'sit_feet_wide': 'leg-width:wide',
            'sit_feet_stagger_slight': 'tier-mild',
            'sit_feet_stagger': 'tier-normal',
            'sit_feet_stagger_wide': 'tier-strong',
            'sit_feet_crossed_shins': 'pose:knee_cross',
            'sit_feet_crossed_ankles': 'pose:sit_crossed',
        }.get(oid, 'neutral')
    if node_id in ('sitting_thigh_lift_detail', 'sitting_leg_lift_detail', 'sitting_knee_pop_detail', 'sitting_spread_detail', 'sitting_splay_detail', 'sitting_m_spread_detail', 'sitting_hip_sit_detail', 'sitting_perch_sit_detail', 'sitting_tilted_v_detail'):
        if 'full' in oid or 'wide' in oid:
            return 'leg-width:wide'
        if 'spread' in oid or 'outward' in oid or 'splayed' in oid:
            return 'leg-width:apart'
        if 'hip' in oid:
            return 'leg-width:hip'
        if 'drawn' in oid or 'high' in oid or 'sharp' in oid:
            return 'tier-strong'
        if 'fwd' in oid or 'level' in oid or 'soft' in oid:
            return 'tier-mild'
        if 'dangling' in oid or 'downward' in oid:
            return 'low'
        return 'elevated'
    if node_id == 'camera_longitudinal_side':
        return 'front' if 'anterior' in oid else 'rear' if 'posterior' in oid else 'level'
    if node_id == 'pelvis_leg_regime':
        return 'side' if 'side_stacked' in oid else 'upright'
    if node_id.startswith('camera_azimuth'):
        if 'nadir' in oid or 'bottom_up' in oid:
            return 'nadir'
        if 'zenith' in oid or 'top_down' in oid:
            return 'zenith'
        if 'head_end' in oid:
            return 'head-end'
        if 'bottom_end' in oid:
            return 'bottom-end'
        if 'broadside' in oid:
            return 'side'
        if 'rear' in oid and ('three_quarter' in oid or 'angled' in oid):
            return 'rear-oblique'
        if 'front' in oid and ('three_quarter' in oid or 'angled' in oid):
            return 'front-oblique'
        if 'rear' in oid:
            return 'rear'
        if 'front' in oid:
            return 'front'
        if 'side' in oid:
            return 'side'
    if node_id == 'camera_elevation_group':
        return 'low' if 'low' in oid else 'elevated' if 'elevated' in oid else 'level'
    if node_id == 'camera_elevation_tier':
        for term in ('eye', 'chest', 'torso', 'waist', 'hip', 'knee', 'ground'):
            if oid.startswith(term + '_'):
                return 'level-' + term
        return 'level' if 'level' in oid else node_id + ':' + oid
    if node_id.endswith('_leg_details') or node_id.startswith('seated_leg_tier__'):
        seated_palette = {
            'Straight / extended': 'upright',
            'Slightly bent': 'tier-mild',
            'Gently bent': 'tier-mild',
            'Moderately bent': 'tier-normal',
            'Bent': 'tier-normal',
            'Sharply bent': 'tier-strong',
            'Tightly folded': 'pitch-backward',
            'Folded / tucked': 'pitch-backward',
            'Half squat': 'tier-mild',
            'Parallel squat': 'tier-normal',
            'Deep squat': 'tier-strong',
            'Squat on the heels': 'low',
            'Partial overlap': 'tier-mild',
            'Moderate overlap': 'tier-normal',
            'Full overlap': 'tier-strong',
            'Level along ground': 'low',
            'Raised in the air': 'elevated',
            'Raised vertically': 'zenith',
            'Drawn up toward the chest': 'pitch-backward',
            'Drawn toward the chest': 'pitch-backward',
            'Angled upward': 'elevated',
            'Angled slightly upward': 'tier-mild',
            'Perpendicular to the torso': 'level',
            'Level': 'level',
            'Angled mildly downwards': 'tier-mild',
            'Angled downwards': 'low',
            'Angled downwards towards the ground': 'pitch-down',
            'No outward angle': 'upright',
            'Angled slightly outward': 'tier-mild',
            'Angled moderately outward': 'tier-normal',
            'Angled outward': 'tier-normal',
            'Angled wide outward': 'tier-strong',
            'Angled sharply outward': 'leg-width:wide',
            'Shins vertical': 'upright',
            'Shin vertical': 'upright',
            'Shins angled forward': 'pitch-forward',
            'Shin angled forward': 'pitch-forward',
            'Shins angled backward': 'pitch-backward',
            'Shin angled backward': 'pitch-backward',
            'Shins angled to the side': 'pitch-side',
            'Shin angled to the side': 'pitch-side',
            'Shins angled forward and to the side': 'tier-normal',
            'Shin angled forward and to the side': 'tier-normal',
            'Shins splayed slightly outward': 'tier-mild',
            'Shin splayed slightly outward': 'tier-mild',
            'Shins angled forward and splayed slightly outward': 'tier-normal',
            'Shin angled forward and splayed slightly outward': 'tier-normal',
            'Vertical-forward': 'pitch-forward',
            'Vertical-back': 'pitch-backward',
            'Forward-back': 'tier-strong',
        }
        candidate_label = option.get('display_label') or label
        if (oid.startswith('seated_group__') or option.get('display_label')) and candidate_label in seated_palette:
            return seated_palette[candidate_label]
        # Many generated options explicitly name their opening regime before a
        # colon. Group its tiers and side variants, not their trailing clauses.
        if ':' in label:
            heading = label.split(':', 1)[0].lower()
            heading = re.sub(r'\s*\([^)]*\)', '', heading).strip()
            return 'leg-regime:' + heading
        # Standard same-mode choices are grouped by their opening stance.
        for term in ('held_together', 'at_hip_width', 'spread_apart', 'spread_wide', 'stagger', 'cross', 'single'):
            if term in oid:
                return 'leg-opening:' + term
    if node_id.endswith('_archetype') or node_id in ('entry_profile', 'standing_leg_details', 'sitting_ledge_menu'):
        # Strip side, intensity and support modifiers; the pose family stays
        # the same color across its variants, even on a different image.
        for term in ('power_stance', 'semi_crouch', 'hip_dip_straddle', 'knee_cross', 'cross_step',
                     'thigh_squeeze', 'side_step', 'side_sway', 'front_step', 'front_brace', 'knee_pop',
                     'leg_lift', 'high_cross', 'sit_crossed', 'sit_spread', 'splay_sit', 'm_spread', 'hip_sit', 'perch_sit', 'tilted_v', 'half_butterfly', 'butterfly', 'half_tuck', 'l_tuck',
                     'glute_crest', 'glute_arch', 'frog_squat', 'heel_squat', 'frog', 'w_spread',
                     'hip_thrust', 'rear_braced', 'propped_surface', 'ledge_sit', 'straddle', 'glute_shelf'):
            if term in oid:
                return 'pose:' + term
    # Unknown/future choices are still colored. Normalize away mirrored side
    # and intensity tiers so variants keep the same visual family.
    group = re.sub(r'(^|_)(left|right|near|far|upper|lower)(?=_|$)', r'\1side', oid)
    group = re.sub(r'_(mild|normal|strong|slight|sharp|wide|full)(?=_|$)', '', group)
    return node_id + ':' + group


def _leg_width_family(option):
    """Width is a property of the leg configuration, not the named pose."""
    sway_width = {'sway_width_hip': 'leg-width:hip', 'sway_width_moderate': 'leg-width:apart',
                  'sway_width_wide': 'leg-width:wide'}
    if option.get('id') in sway_width:
        return sway_width[option['id']]
    label = option.get('label', '').lower().strip()
    if str(option.get('id', '')).startswith('seated_group__'):
        direct_group = {
            'held together': 'leg-width:together',
            'loosely held together': 'leg-width:together',
            'hip width': 'leg-width:hip',
            'at hip width': 'leg-width:hip',
            'spread apart': 'leg-width:apart',
            'spread moderately apart': 'leg-width:apart',
            'spread wide apart': 'leg-width:wide',
        }.get(label)
        if direct_group:
            return direct_group
    # Only read an explicit bilateral width; e.g. a wide outward step is
    # not necessarily a wide leg stance.
    match = re.search(r'\b(?:the )?(?:legs|thighs) are (held together|loosely held together|at hip width|spread apart|spread moderately apart|spread wide apart)\b', label)
    if not match:
        return None
    return {'held together': 'leg-width:together', 'loosely held together': 'leg-width:together', 'at hip width': 'leg-width:hip',
            'spread apart': 'leg-width:apart', 'spread moderately apart': 'leg-width:apart', 'spread wide apart': 'leg-width:wide'}[match.group(1)]


def decorate_node(node_id, node):
    """Annotate rendered buckets, respecting existing specialized palettes."""
    is_leg_details = (node_id.endswith('_leg_details') or node_id.startswith('seated_leg_tier__')) and not node_id.startswith('leg_side__')
    # Display the same semantic width colors in every posture. A named pose
    # color is useful on the archetype page, but not when all the detail
    # choices on that page are the same pose.
    rendered = node.get('ui_buckets', node.get('buckets', []))
    widths = {_leg_width_family(bucket) for bucket in rendered} if is_leg_details else set()
    widths.discard(None)
    if len(widths) > 1:
        node['prompt'] = node.get('prompt', '') + ' Colors group the leg-width choices.'
    for collection in ('buckets', 'ui_buckets'):
        for bucket in node.get(collection, []):
            width = _leg_width_family(bucket) if len(widths) > 1 else None
            if width and not bucket.get('leg_side'):
                bucket['color_family'] = width
                bucket['color_slot'] = _color_for_family(width)
                continue
            # Named standing-pose, distal-direction, arm-bracing and side
            # palettes already encode intentional user-visible distinctions.
            if (bucket.get('direction_class') or bucket.get('brace_class') or bucket.get('leg_side')
                    or bucket.get('pose_class') not in (None, 'general')):
                continue
            family = visual_family(node_id, bucket)
            bucket['color_family'] = family
            bucket['color_slot'] = _color_for_family(family)
    return node
