"""Explicit, independently editable group annotations and caption composition.

Camera and composition remain the existing shared workflow. No individual
anatomy, identity, contact, gaze or pose is inferred from another selection.
"""
import copy
import re

# Additional middle slots are available as group size grows. A slot is one
# horizontal token, not a combination of separate "middle" and "left" axes.
MIDDLE_ORDINALS = ('second', 'third', 'fourth', 'fifth', 'sixth', 'seventh', 'eighth', 'ninth')


def horizontal_positions(count):
    if not isinstance(count, int) or isinstance(count, bool) or not 2 <= count <= 12:
        raise ValueError('Choose between 2 and 12 models')
    ordinals = MIDDLE_ORDINALS[:max(0, count - 4)]
    left = ['middle ' + ordinal + ' left' for ordinal in reversed(ordinals)]
    right = ['middle ' + ordinal + ' right' for ordinal in ordinals]
    if count > 3:
        left.append('middle left')
        right.insert(0, 'middle right')
    return ('left', *left, 'middle', *right, 'right')


HORIZONTAL_POSITIONS = horizontal_positions(12)
POSITIONS = (*HORIZONTAL_POSITIONS, 'front', 'back', 'upper', 'lower')
GENDERS = ('', 'female', 'male')
POSTURES = ('', 'standing', 'kneeling', 'sitting', 'straddling', 'bending over',
            'crouching', 'lying on back', 'lying on side', 'lying on stomach')
PROXIMITY = ('', 'pressed together', 'close together', 'slightly separated', 'spaced apart')
PLACEMENT = ('', 'side by side', 'one in front of the other', 'one behind the other',
             'staggered in depth', 'stacked vertically', 'sitting on lap')
ORIENTATION = ('', 'facing each other', 'facing the same direction',
               'with their bodies angled toward each other', 'with their bodies angled away from each other',
               'back-to-back', 'perpendicular to each other')
CONTACT = ('', 'No physical contact', 'Embracing each other', 'Holding hands',
           'With their shoulders touching', 'With their hips touching', 'With their glutes touching',
           'With their backs touching', 'With their thighs touching', 'custom')
GAZE = ('', 'while looking at each other', 'while both look at the camera',
        'while looking away from each other', 'custom')


def _text(value, label, limit=250):
    if not isinstance(value, str) or len(value) > limit or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError(f'{label} must be a single line of at most {limit} characters')
    return value.strip()


def _choice(value, allowed, label):
    if value not in allowed:
        raise ValueError(f'Invalid {label}')
    return value


def validate(data):
    if not isinstance(data, dict):
        raise ValueError('Invalid group details')
    subjects = data.get('subjects')
    if not isinstance(subjects, list) or not 2 <= len(subjects) <= 12:
        raise ValueError('Choose between 2 and 12 models')
    result = {'subjects': []}
    for item in subjects:
        if not isinstance(item, dict):
            raise ValueError('Invalid model details')
        pos = item.get('positions', [])
        if not isinstance(pos, list) or any(v not in POSITIONS for v in pos) or len(set(pos)) != len(pos):
            raise ValueError('Invalid model position')
        if (sum(p in HORIZONTAL_POSITIONS for p in pos) > 1 or
                any(a in pos and b in pos for a, b in (('front', 'back'), ('upper', 'lower')))):
            raise ValueError('Choose only one position per axis for each model')
        heels = item.get('heels', False)
        if not isinstance(heels, bool):
            raise ValueError('Invalid footwear selection')
        result['subjects'].append({'positions': [v for v in POSITIONS if v in pos],
            'gender': _choice(item.get('gender', ''), GENDERS, 'gender'),
            'posture': _choice(item.get('posture', ''), POSTURES, 'posture'),
            'archetype': _text(item.get('archetype', ''), 'Pose type'),
            'surface': _text(item.get('surface', ''), 'Surface'), 'heels': heels,
            'support_model': _choice(item.get('support_model', ''), ('', *map(str, range(len(subjects)))), 'support model')})
    for idx, item in enumerate(result['subjects']):
        if item['support_model'] == str(idx):
            raise ValueError('A model cannot support themselves')
    for key, allowed in (('proximity', PROXIMITY), ('placement', PLACEMENT), ('orientation', ORIENTATION),
                         ('contact', CONTACT), ('gaze', GAZE)):
        result[key] = _choice(data.get(key, ''), allowed, key)
    for key in ('placement_detail', 'contact_detail', 'gaze_detail'):
        result[key] = _text(data.get(key, ''), key.replace('_', ' '), 500)
    actions = data.get('actions', [])
    if not isinstance(actions, list) or len(actions) > 12:
        raise ValueError('Invalid contact actions')
    result['actions'] = []
    for action in actions:
        if not isinstance(action, dict):
            raise ValueError('Invalid contact action')
        values = {}
        for key in ('actor', 'target'):
            values[key] = _choice(action.get(key, ''), ('', *map(str, range(len(subjects)))), key)
        values['verb'] = _choice(action.get('verb', ''), ('', 'resting', 'bracing', 'wrapping'), 'contact action')
        values['limb'] = _choice(action.get('limb', ''), ('', 'one hand', 'both hands', 'one arm', 'both arms'), 'contact limb')
        values['part'] = _choice(action.get('part', ''), ('', 'waist', 'hips', 'glutes', 'chest', 'shoulders', 'neck', 'thigh', 'back'), 'contact location')
        if values['actor'] and values['actor'] == values['target']:
            raise ValueError('Contact must be between different models')
        result['actions'].append(values)
    gazes = data.get('individual_gazes', [])
    if not isinstance(gazes, list) or len(gazes) > len(subjects):
        raise ValueError('Invalid individual gaze')
    result['individual_gazes'] = []
    for gaze in gazes:
        if not isinstance(gaze, dict):
            raise ValueError('Invalid individual gaze')
        actor = _choice(gaze.get('actor', ''), ('', *map(str, range(len(subjects)))), 'gaze model')
        target = _choice(gaze.get('target', ''), ('', 'camera', *('model:' + str(i) for i in range(len(subjects))),
                                                   *('down:' + str(i) for i in range(len(subjects)))), 'gaze target')
        if actor and target in ('model:' + actor, 'down:' + actor):
            raise ValueError('A model cannot look at themselves')
        result['individual_gazes'].append({'actor': actor, 'target': target})
    if result['contact'] == 'No physical contact' and any(all(a[k] for k in ('actor', 'target', 'verb', 'limb', 'part')) for a in result['actions']):
        raise ValueError('No physical contact conflicts with a directional contact action')
    if result['gaze'] and any(g['target'] for g in result['individual_gazes']):
        raise ValueError('Choose a shared gaze or individual gazes, not both')
    return result


def _join(parts):
    if len(parts) < 2:
        return parts[0] if parts else ''
    return ' and '.join(parts) if len(parts) == 2 else ', '.join(parts[:-1]) + ', and ' + parts[-1]


def caption_fields(data):
    if not data or not isinstance(data, dict) or not isinstance(data.get('subjects'), list):
        return (None, None, None)
    subjects = data['subjects']
    known = {s.get('gender') for s in subjects if s.get('gender')}
    mixed = len(known) > 1
    positions = [' '.join(s.get('positions', [])) for s in subjects]
    def name(i):
        p = positions[i]
        # Unassigned/ambiguous spatial slots are identified by explicit model
        # number instead of claiming a position that the user did not choose.
        if not p or positions.count(p) > 1:
            return f'model {i + 1}'
        gender = (' ' + subjects[i]['gender']) if mixed and subjects[i].get('gender') else ''
        return 'the ' + p + gender + ' model'
    def pose(i, pronoun='their'):
        s = subjects[i]
        root = s.get('posture', '')
        if not root:
            return ''
        if root.startswith('lying on '):
            root = root.replace('lying on back', f'lying on {pronoun} back').replace('lying on side', f'lying on {pronoun} side').replace('lying on stomach', f'lying on {pronoun} stomach')
        support = s.get('support_model', '')
        if root == 'straddling' and support.isdigit() and int(support) < len(subjects):
            root += ' ' + name(int(support))
        if s.get('surface'):
            root += (' ' if root == 'straddling' else ' on ') + s['surface']
        if s.get('archetype'):
            arch = s['archetype'].strip()
            root += ' in a ' + arch.removesuffix(' pose') + ' pose'
        if s.get('heels'):
            root += ' in high heels'
        return root
    poses = [pose(i) for i in range(len(subjects))]
    present = [(i, p) for i, p in enumerate(poses) if p]
    if len(present) == len(subjects) and len(set(poses)) == 1 and len(subjects) == 2 and not mixed:
        description = 'Both models are ' + poses[0]
    elif len(present) == len(subjects) and len(set(poses)) == 1 and len(subjects) == 2 and mixed:
        description = _join([name(i).capitalize() if i == 0 else name(i) for i in range(2)]) + ' are both ' + poses[0]
    elif present:
        sentences = []
        for n, (i, p) in enumerate(present):
            pronoun = {'male': 'his', 'female': 'her'}.get(subjects[i].get('gender'), 'their')
            p = pose(i, pronoun)
            sentences.append((name(i).capitalize() if n == 0 else name(i)) + ' is ' + p)
        description = ', while '.join(sentences) if len(sentences) == 2 else '; '.join(sentences)
    else:
        description = None
    proximity, placement, orientation = (data.get(k, '') for k in ('proximity', 'placement', 'orientation'))
    detail = data.get('placement_detail', '')
    if placement == 'sitting on lap':
        placement = 'with ' + (detail if detail else "one model sitting on another model's lap")
    elif placement == 'stacked vertically' and detail:
        placement += ', with ' + detail
    spatial = ' '.join(x for x in ('Positioned', proximity, placement) if x) if proximity or placement else ''
    if orientation:
        spatial = (spatial + ', ' if spatial else '') + orientation
    if spatial and not spatial.startswith('Positioned'):
        spatial = spatial[0].upper() + spatial[1:]
    contact = data.get('contact', '')
    gaze = data.get('gaze', '')
    if contact == 'custom':
        contact = data.get('contact_detail', '')
    if gaze == 'custom':
        gaze = data.get('gaze_detail', '')
    actions = []
    for a in data.get('actions', []):
        actor, target = a.get('actor', ''), a.get('target', '')
        if not (actor.isdigit() and target.isdigit() and int(actor) < len(subjects) and int(target) < len(subjects)
                and a.get('verb') and a.get('limb') and a.get('part')):
            continue
        prep = 'around' if a['verb'] == 'wrapping' else 'on'
        actions.append(f"{name(int(actor))} {a['verb']} {a['limb']} {prep} {name(int(target))}'s {a['part']}")
    if actions:
        action_text = 'with ' + _join(actions)
        contact = contact + ' ' + action_text if contact else action_text
    looks = []
    for item in data.get('individual_gazes', []):
        actor, target = item.get('actor', ''), item.get('target', '')
        if not actor.isdigit() or int(actor) >= len(subjects) or not target:
            continue
        if target == 'camera':
            gaze_description = 'looks at the camera'
        elif ':' in target and target.split(':')[1].isdigit() and int(target.split(':')[1]) < len(subjects):
            kind, target_index = target.split(':')
            gaze_description = ('looks down at ' if kind == 'down' else 'looks at ') + name(int(target_index))
        else:
            continue
        looks.append(name(int(actor)) + ' ' + gaze_description)
    if looks:
        gaze = 'while ' + _join(looks) if not gaze else gaze + ' and ' + _join(looks)
    interaction = ', '.join(x for x in (contact, gaze) if x) or None
    if interaction:
        interaction = interaction[0].upper() + interaction[1:]
    return description, spatial or None, interaction


def apply_caption(state, result):
    if not state.get('group_mode'):
        return result
    result = copy.deepcopy(result)
    if isinstance(state.get('group_macro'), dict):
        pose, interaction = macro_caption(pair_macro_for_state(state))
        spatial = None  # The formation is already part of the macro pose.
    else:
        # Keep old individual annotations and output until explicitly replaced.
        pose, spatial, interaction = caption_fields(state.get('group_caption'))
    result.update({'POSE DESCRIPTION': pose, 'SPATIAL ARRANGEMENT': spatial, 'INTERACTION': interaction,
                   'LEG CONFIGURATION': None, 'TORSO ORIENTATION': None, 'PELVIS ORIENTATION': None})
    result.pop('SUGGESTED POSE CATEGORY', None)
    keys = ('POSE DESCRIPTION', 'SPATIAL ARRANGEMENT', 'INTERACTION', 'CAMERA DETAILS', 'COMPOSITION')
    lines = [f'{key}: {result[key]}' for key in keys if result.get(key)]
    # Preserve the existing optional appearance and production fields as-is.
    import appearance, production
    for key, value in appearance.caption_fields(state) + production.caption_fields(state):
        if value:
            lines.append(f'{key}: {value}')
    result['formatted_text'] = '\n'.join(lines)
    return result

# Each plate is a group-level choice, never an individual anatomy or identity.
STEPS = ('count', 'male_position', 'root', 'formation', 'cohesion', 'macro_interaction', 'action_detail', 'density', 'done')
MACRO_OPTIONS = {
    'formation': [
        {'id': 'lineup', 'label': 'Side by side', 'description': 'Models positioned alongside one another; contact is separate.', 'caption': 'lineup'},
        {'id': 'single_file', 'label': 'Single file', 'description': 'Models arranged one behind another, independent of the camera angle.', 'caption': 'single file'},
        {'id': 'tandem', 'label': 'Aligned in camera depth', 'description': 'One directly behind the other relative to the camera, regardless of their facing.', 'caption': 'tandem formation', 'counts': [2]},
        {'id': 'diagonal', 'label': 'Diagonal line', 'description': 'A line offset in depth.', 'caption': 'diagonal line'},
        {'id': 'flanked_trio', 'label': 'Flanked trio', 'description': 'A central model with two side flanks.', 'caption': 'flanked trio', 'counts': [3]},
        {'id': 'v', 'label': 'V-formation / center lead', 'description': 'Center forward, outer models behind.', 'caption': 'V-formation', 'min_count': 3},
        {'id': 'inverted_v', 'label': 'Inverted-V / center back', 'description': 'Center recessed, outer models forward.', 'caption': 'inverted-V formation', 'min_count': 3},
        {'id': 'surrounded', 'label': 'Surrounded', 'description': 'One model is surrounded by the other models; facing and contact are separate.', 'caption': 'surrounded', 'min_count': 4},
        {'id': 'surrounded_man', 'label': 'Surrounded — man by women', 'description': 'A man surrounded by women; facing and contact are separate.', 'caption': 'surrounded', 'min_count': 4},
        {'id': 'surrounded_woman', 'label': 'Surrounded — woman by men', 'description': 'A woman surrounded by men; facing and contact are separate.', 'caption': 'surrounded', 'min_count': 4},
        {'id': 'cluster', 'label': 'Cluster', 'description': 'An unstructured grouping.', 'caption': 'cluster'},
        {'id': 'stacked', 'label': 'Vertically stacked', 'description': 'Models overlap vertically, one over another.', 'caption': 'vertically stacked formation'},
    ],
    'cohesion': [
        {'id': 'front_facing', 'label': 'Front-facing', 'description': 'All face the camera.', 'caption': 'front-facing'},
        {'id': 'same_facing', 'label': 'Same-facing', 'description': 'All face the same direction.', 'caption': 'same-facing'},
        {'id': 'inward_facing', 'label': 'Inward-facing', 'description': 'Models face inward toward one another or the center.', 'caption': 'inward-facing'},
        {'id': 'open_inward', 'label': 'Open inward', 'description': 'Angled toward each other, with torsos open toward the camera.', 'caption': 'open inward', 'counts': [2]},
        {'id': 'open_outward', 'label': 'Open outward', 'description': 'Angled away from each other, with torsos open toward the camera.', 'caption': 'open outward', 'counts': [2]},
        {'id': 'face_to_face', 'label': 'Face to face', 'description': 'Bodies directly facing each other.', 'caption': 'face-to-face', 'counts': [2]},
        {'id': 'back_to_back', 'label': 'Back to back', 'description': 'Backs oriented toward each other; contact is separate.', 'caption': 'back-to-back', 'counts': [2]},
        {'id': 'perpendicular', 'label': 'At right angles', 'description': 'Body directions roughly at right angles.', 'caption': 'perpendicular', 'counts': [2]},
        {'id': 'opposite', 'label': 'Facing opposite directions', 'description': 'Facing opposite ways without necessarily being back-to-back.', 'caption': 'opposite-facing', 'counts': [2]},
        {'id': 'tandem_same_facing', 'label': 'Front-to-back / same-facing', 'description': 'One behind the other relative to their shared facing; independent of camera depth and floor plan.', 'caption': 'same-facing', 'counts': [2]},
        {'id': 'mixed_angle', 'label': 'Mixed-angle', 'description': 'Models face different directions.', 'caption': 'mixed-angle'},
        {'id': 'trio_flankers_facing_middle', 'label': 'Flankers facing the middle',
         'description': 'The two outer models face the middle model.', 'caption': 'The outer models face the middle model',
         'counts': [3], 'requires_formations': ['flanked_trio', 'lineup'], 'standalone': True},
        {'id': 'trio_flankers_back_to_middle', 'label': 'Flankers with backs to the middle',
         'description': 'The two outer models have their backs to the middle model.', 'caption': 'The outer models have their backs to the middle model',
         'counts': [3], 'requires_formations': ['flanked_trio', 'lineup'], 'standalone': True},
    ],
    'density': [
        {'id': 'tight', 'label': 'Tight', 'description': 'Silhouettes tightly grouped or overlapping.', 'caption': 'tight'},
        {'id': 'close', 'label': 'Close', 'description': 'Close together, such as shoulder-to-shoulder.', 'caption': 'close'},
        {'id': 'loose', 'label': 'Loose', 'description': 'Visible gaps between models.', 'caption': 'loose'},
    ],
    'root': [
        {'id': 'standing', 'label': 'Standing', 'description': 'Everyone is standing.', 'caption': 'Standing'},
        {'id': 'kneel_front_toward', 'label': 'Standing + kneeling in front / facing them', 'description': 'One kneels in front of the standing model, facing that model; front is relative to the standing model, not the camera.', 'caption': 'Kneeling in front of a standing model, facing them', 'counts': [2]},
        {'id': 'kneel_front_away', 'label': 'Standing + kneeling in front / facing away', 'description': 'One kneels in front of the standing model, facing away from that model; front is relative to the standing model, not the camera.', 'caption': 'Kneeling in front of a standing model, facing away', 'counts': [2]},
        {'id': 'kneeling', 'label': 'Kneeling', 'description': 'Everyone is kneeling.', 'caption': 'Kneeling'},
        {'id': 'sitting', 'label': 'Sitting', 'description': 'Everyone is seated.', 'caption': 'Sitting'},
        {'id': 'reclining', 'label': 'Reclining', 'description': 'Everyone is lying down.', 'caption': 'Reclining'},
        {'id': 'mixed_level', 'label': 'Mixed-level', 'description': 'Models occupy different postures or levels.', 'caption': 'Mixed-level group'},
    ],
    'action_detail': [
        {'id': 'none', 'label': 'None (Base interaction only)', 'caption': ''},
        {'id': 'bodies_touching', 'label': 'Bodies touching', 'caption': 'with bodies touching', 'physical': True},
        {'id': 'trio_low_wrap_detail', 'label': 'Trio: Center wrap low', 'caption': 'Choose hips or glutes', 'counts': [3], 'physical': True, 'variant_only': True},
        {'id': 'trio_low_wrap_hips_detail', 'label': 'Around the hips', 'caption': "with the center model wrapping both arms low around the outer models' hips", 'counts': [3], 'physical': True, 'parent_id': 'trio_low_wrap_detail', 'exclusive_variants': True},
        {'id': 'trio_low_wrap_glutes_detail', 'label': 'Around the glutes', 'caption': "with the center model wrapping both arms low around the outer models' glutes", 'counts': [3], 'physical': True, 'parent_id': 'trio_low_wrap_detail', 'exclusive_variants': True},
        {'id': 'head_on_shoulder', 'label': 'Head resting on shoulder', 'caption': "with one model resting the head on the other model's shoulder", 'physical': True},
        {'id': 'hand_around_neck', 'label': 'Hand around neck', 'caption': "with one hand around the other model's neck", 'physical': True},
        {'id': 'hand_on_face', 'label': 'Hand on face or chin', 'caption': "with a hand resting on the other model's face or chin", 'physical': True},
        {'id': 'foreheads_touching', 'label': 'Foreheads touching', 'caption': 'with foreheads pressed together', 'counts': [2], 'physical': True},
        {'id': 'hands_waist_hips', 'label': 'Hands on waist or hips', 'caption': 'with hands resting on the waist and hips', 'physical': True},
        {'id': 'hands_shoulders_chest', 'label': 'Hands on shoulders or chest', 'caption': 'with hands resting on the shoulders and chest', 'physical': True},
        {'id': 'looking_at_each_other', 'label': 'Looking at each other', 'caption': 'while looking at each other', 'physical': False},
        {'id': 'lifting_arm', 'label': 'Lifting an arm', 'caption': 'while lifting an arm', 'counts': [2, 3, 4], 'physical': False,
         'model_specific': True, 'singular': 'lifting {possessive} arm', 'plural': 'each lifting an arm'},
    ],
    'macro_interaction': [
        {'id': 'embracing', 'label': 'Embracing', 'caption': 'Embracing each other'},
        {'id': 'holding_hands', 'label': 'Holding hands', 'caption': 'Holding hands'},
        {'id': 'touching', 'label': 'Bodies touching', 'caption': 'Bodies touching'},
        {'id': 'embracing_from_behind', 'label': 'Embracing from behind', 'caption': 'Embracing from behind', 'counts': [2]},
        {'id': 'hands_on_shoulders', 'label': 'Hands on shoulders', 'caption': "One model with hands on the other model's shoulders", 'counts': [2]},
        {'id': 'backs_touching', 'label': 'Backs touching', 'caption': 'With backs touching', 'counts': [2]},
        {'id': 'no_contact', 'label': 'No physical contact', 'caption': 'No physical contact'},
    ],
}



# Explicit one/two-hand captions; the historic captions remain untouched for
# existing snapshots and older single-detail records. Never infer receiver count.
ACTION_NUMBER_FORMS = {
    'lifting_arm': {'one': {'label': 'Lifting an arm', 'caption': 'while lifting an arm', 'singular': 'lifting {possessive} arm', 'plural': 'each lifting an arm'},
                    'two': {'label': 'Lifting both arms', 'caption': 'while lifting both arms', 'singular': 'lifting both arms', 'plural': 'each lifting both arms'}},
    'hand_around_neck': {'one': {'label':'Hand around neck', 'caption': "with one hand around the other model's neck"}, 'two': {'label':'Hands around neck', 'caption': "with both hands around the other model's neck"}},
    'hand_on_face': {'one': {'label':'Hand on face or chin', 'caption': "with one hand resting on the other model's face or chin"}, 'two': {'label':'Hands on face or chin', 'caption': "with both hands resting on the other model's face or chin"}},
    'hands_waist_hips': {'one': {'label':'Hand on waist or hips', 'caption': 'with one hand resting on the waist or hips'}, 'two': {'label':'Hands on waist or hips', 'caption': 'with both hands resting on the waist or hips'}},
    'hands_shoulders_chest': {'one': {'label':'Hand on shoulder or chest', 'caption': 'with one hand resting on the shoulder or chest'}, 'two': {'label':'Hands on shoulders or chest', 'caption': 'with both hands resting on the shoulders or chest'}},
}
for _action in MACRO_OPTIONS['action_detail']:
    if _action['id'] in ACTION_NUMBER_FORMS:
        _action['number_forms'] = ACTION_NUMBER_FORMS[_action['id']]

# Inserted before option filtering. Structural plates contain a complete pose,
# whereas legacy camera-relative floor plans keep their existing caption logic.
STRUCTURAL_PLATES = [
 ('kneel_all_fours_high', 'Tandem all-fours + high kneel', 'kneeling', 'Two models kneeling one behind the other, with the front model in an all-fours pose and the back model kneeling upright behind the hips'),
 ('recline_side_by_side', 'Side-by-side reclining', 'reclining', 'Two models lying side by side'),
 ('recline_spoon', 'Side-lying tandem (spooning)', 'reclining', 'Two models lying on their sides nested front-to-back'),
 ('recline_prone_stack', 'Prone chest-to-back stack', 'reclining', "Two models lying face-down stacked horizontally, with the upper model aligned along the lower model's back and hips"),
 ('recline_supine_stack', 'Supine chest-to-chest stack', 'reclining', 'Two models lying stacked horizontally face-to-face, with the upper model on top of the lower model'),
 ('recline_interlocked_v', 'Interlocked V-spread', 'reclining', 'Two models reclining with their legs spread wide and interlocked at the hips'),
 ('mixed_seated_lap', 'Seated lap straddle', 'mixed_level', "The lower model is sitting while the upper model straddles the lower model's lap"),
 ('mixed_kneeling_straddle', 'Kneeling straddle over reclining model', 'mixed_level', "The lower model is lying on the back while the upper model kneels straddling the lower model's hips"),
 ('mixed_squat_straddle', 'Squat straddle over reclining model', 'mixed_level', "The lower model is lying on the back while the upper model squats straddling the lower model's hips"),
 ('mixed_upper_straddle', 'Upper-body straddle over reclining model', 'mixed_level', "The lower model is lying on the back while the upper model straddles the lower model's chest and head"),
 ('mixed_between_legs', "Kneeling between reclining model's legs", 'mixed_level', "The lower model is lying on the back with legs spread while the upper model kneels between the lower model's legs"),
 ('mixed_standing_kneel', 'Standing + kneeling in front', 'mixed_level', "One model is standing while the lower model kneels directly in front of the standing model's hips"),
 ('mixed_sitting_kneel', 'Sitting + kneeling in front', 'mixed_level', "One model is sitting while the lower model kneels directly in front of the seated model's hips"),
 ('mixed_standing_bent', 'Standing + standing bent-over (tandem)', 'mixed_level', "The front model is bending over at the waist while the back model stands directly behind the front model's hips"),
]
for _id, _label, _context, _plate_text in STRUCTURAL_PLATES:
    MACRO_OPTIONS['formation'].append({'id': _id, 'label': _label, 'caption': '', 'pose_text': _plate_text,
                                        'counts': [2], 'contexts': [_context]})

RELATIVE_ORIENTATIONS = [
 ('upper_toward', 'Facing the lower model (Face-to-face)', 'The upper model faces toward the lower model'),
 ('upper_away', 'Facing away from the lower model (Reverse)', 'The upper model faces away from the lower model'),
 ('kneeling_hips', 'Facing the hips / torso', "The kneeling model faces toward the other model's hips"),
]
for _id, _label, _plate_text in RELATIVE_ORIENTATIONS:
    MACRO_OPTIONS['cohesion'].append({'id': _id, 'label': _label, 'caption': _plate_text,
                                       'counts': [2], 'contexts': ['mixed_level'], 'relative': True})

# Standing + kneeling is also discoverable from Standing: 'in front' refers
# to the standing model, never an implicit camera-depth relationship.
next(o for o in MACRO_OPTIONS['formation'] if o['id'] == 'mixed_standing_kneel')['contexts'].append('standing')
next(o for o in MACRO_OPTIONS['cohesion'] if o['id'] == 'kneeling_hips')['contexts'].append('standing')

# Context metadata controls suggestions, not whether an image can be annotated
# through Other / Show All. Count restrictions remain enforced on the server.
INTERACTION_PLATES = [
 ('trio_wrap_low', 'Trio: Center wrap low (hips/glutes)', [3], ['standing', 'kneeling'], "The center model wraps both arms low around the outer models' hips and glutes"),
 ('trio_wrap_high', 'Trio: Center wrap high/mid (shoulders/waist)', [3], ['standing', 'sitting', 'kneeling'], "The center model wraps both arms around the outer models' shoulders and waists"),
 ('trio_chain', 'Trio: Side-by-side chain hug', [3], ['standing', 'sitting', 'kneeling'], 'Hugging across the lineup with arms wrapped around adjacent shoulders and waists'),
 ('trio_outer_center', 'Trio: Outer models touching center', [3], ['standing', 'sitting', 'kneeling', 'reclining'], "The outer models press inward against the center model with hands resting on the center model's body"),
 ('trio_tandem_wrap', 'Trio: Tandem front-to-back wrap', [3], ['standing', 'sitting', 'kneeling', 'reclining'], 'Pressed together one behind the other with arms wrapped around the model in front'),
 ('trio_two_hugging', 'Trio: Two hugging, one separate', [3], [], 'Two adjacent models hug while the third model poses without physical contact'),
 ('pair_hug_high_low', 'High-low hug', [2], ['standing', 'kneeling'], "Hugging with one model's arms wrapped high around the neck or shoulders and the other's wrapped low around the waist or hips"),
 ('pair_hug_waist', 'Waist and hip hug', [2], ['standing', 'sitting', 'kneeling'], 'Hugging closely with arms wrapped around the waist and hips'),
 ('pair_hug_shoulders', 'Shoulder hug', [2], ['standing', 'sitting', 'kneeling'], 'Hugging with arms wrapped around the shoulders and upper back'),
 ('pair_one_way_wrap', 'One-way arm wrap', [2], ['standing', 'sitting', 'kneeling', 'reclining'], "One model wraps an arm around the other model's shoulders or waist"),
 ('pair_from_behind', 'From-behind wrap', [2], ['standing', 'sitting', 'kneeling', 'reclining', 'mixed_level'], "Pressed flush together from behind with the back model's arms wrapped around the front model's waist or torso"),
 ('pair_straddle_hips', 'Hip-to-hip straddle contact', [2], ['mixed_level', 'sitting'], 'Pressed together hip-to-hip with hands resting on the hips, thighs, or torso'),
 ('pair_hip_glute', 'Tandem hip-to-glute contact', [2], ['kneeling', 'reclining', 'mixed_level'], 'Pressed flush together hip-to-glute from behind with hands gripping the hips or waist'),
 ('pair_between_legs', 'Between-the-legs hip contact', [2], ['mixed_level', 'reclining'], "Pressed together at the hips with the upper model positioned between the lower model's legs"),
 ('pair_head_hip', 'Head-to-hip close contact', [2], ['mixed_level', 'reclining', 'kneeling'], "With one model's head positioned directly at the other model's hips while hands rest on the thighs or head"),
 ('hands_rest_body', 'Hands resting on body', [], [], "With hands resting on each other's shoulders, waist, or thighs"),
 ('bodies_light_touch', 'Bodies touching', [], [], 'With bodies pressed lightly together'),
]
for _id, _label, _counts, _contexts, _plate_text in INTERACTION_PLATES:
    MACRO_OPTIONS['macro_interaction'].append({'id': _id, 'label': _label, 'counts': _counts,
                                                'contexts': _contexts, 'caption': _plate_text})
# Keep the historic combined caption readable without guessing which part was
# intended. New choices use an explicit, mutually exclusive dropdown.
next(o for o in MACRO_OPTIONS['macro_interaction'] if o['id'] == 'trio_wrap_low')['variant_only'] = True
for _id, _label, _part in [('trio_wrap_low_hips', 'Around the hips', 'hips'),
                           ('trio_wrap_low_glutes', 'Around the glutes', 'glutes')]:
    MACRO_OPTIONS['macro_interaction'].append({'id': _id, 'label': _label, 'counts': [3],
        'contexts': ['standing', 'kneeling'], 'parent_id': 'trio_wrap_low',
        'caption': "The center model wraps both arms low around the outer models' " + _part})

# The existing saved ID stays intact; it is now also offered for groups of 3+.
next(o for o in MACRO_OPTIONS['macro_interaction'] if o['id'] == 'backs_touching').pop('counts', None)
next(o for o in MACRO_OPTIONS['macro_interaction'] if o['id'] == 'touching')['label'] = 'Bodies touching (legacy)'
next(o for o in MACRO_OPTIONS['root'] if o['id'] == 'mixed_level')['label'] = 'Mixed / Stacked'
for _o in MACRO_OPTIONS['root']:
    if _o['id'] in ('kneel_front_toward', 'kneel_front_away'): _o['legacy_only'] = True


# GC archetypes are explicitly worded pose-only snapshots.
# Standing/kneeling and sitting/reclining are separate context-specific plates,
# so neither the anatomy nor the posture is guessed from another image.
GROUP_ARCHETYPES = [
    ('gc_glamour_hip_cock', 'Glamour hip-cock lineup', 'standing', 'in a glamour hip-cock lineup', 'Classic model weight-shift lineup.'),
    ('gc_casual_mirror', 'Casual mirror-pose cluster', 'standing', 'in a casual mirror-pose cluster', 'Relaxed mirror-selfie group pose.'),
    ('gc_playful_stage', 'Playful stage / party pose', 'standing', 'in a playful stage pose', 'High-energy celebratory group pose.'),
    ('gc_lookback_standing', 'Look-back glute-arch lineup', 'standing', 'in a look-back glute-arch lineup', 'A rear or three-quarter group showcase looking back.'),
    ('gc_lookback_kneeling', 'Look-back glute-arch lineup', 'kneeling', 'in a look-back glute-arch lineup', 'A kneeling rear or three-quarter group showcase looking back.'),
    ('gc_power_stance', 'Fierce power-stance lineup', 'standing', 'in a fierce power-stance lineup', 'A bold editorial group stance.'),
    ('gc_close_huddle', 'Close huddle pose', 'standing', 'in a close huddle pose', 'The group leans in with heads close together.'),
    ('gc_wall_lean', 'Wall-lean lineup', 'standing', 'in a wall-lean lineup', 'A group lined up leaning against a wall.'),
    ('gc_forward_braced', 'Forward-leaning braced lineup', 'standing', 'in a forward-leaning braced lineup', 'A group leaning over a surface.'),
    ('gc_runway_walk', 'Runway-walk lineup', 'standing', 'in a runway-walk lineup', 'The group captured mid-stride together.'),
    ('gc_draped_sitting', 'Draped lounge cluster', 'sitting', 'in a draped lounge cluster', 'A casually draped seated group.'),
    ('gc_sprawled_reclining', 'Sprawled lounge cluster', 'reclining', 'in a sprawled lounge cluster', 'A casually sprawled reclining group.'),
]
for _id, _label, _context, _fragment, _description in GROUP_ARCHETYPES:
    MACRO_OPTIONS['action_detail'].append({'id': _id, 'label': _label, 'description': _description,
        'caption': _context + ' ' + _fragment, 'contexts': [_context], 'physical': False,
        'pose_module': True, 'pose_text': _fragment, 'pose_only': True})
# Broad alternatives are new IDs: old snapshots and legacy single-choice
# records keep their original wording and remain readable.
SIMPLE_GC_PLATES = (
    ('simple_trio_center_wrap_low', 'Trio: Center wrap low', 'with the center model embracing the outer models at a low level'),
    ('simple_trio_center_wrap_high', 'Trio: Center wrap high/mid', 'with the center model embracing the outer models at mid or upper-body level'),
    ('simple_trio_chain_hug', 'Trio: Side-by-side chain hug', 'in a side-by-side chain hug'),
)
for _id, _label, _fragment in SIMPLE_GC_PLATES:
    MACRO_OPTIONS['action_detail'].append({'id': _id, 'label': _label, 'caption': _fragment,
        'counts': [3], 'physical': True, 'pose_module': True, 'pose_text': _fragment, 'pose_only': True})
for _id, _label, _fragment in (
    ('simple_hands_shoulders', 'Hands on shoulders', 'with hands on shoulders'),
    ('simple_hands_waist', 'Hands on waist', 'with hands on waist'),
    ('simple_hands_hips', 'Hands on hips', 'with hands on hips'),
):
    MACRO_OPTIONS['action_detail'].append({'id': _id, 'label': _label, 'caption': _fragment,
        'physical': True, 'pose_module': True, 'pose_text': _fragment, 'pose_only': True})
# Only the new workflow uses these shorter geometry phrases; legacy IDs and
# captions remain intact for existing annotations and the detailed workflow.
SIMPLE_INTERACTION_CAPTIONS = {
    'pair_straddle_hips': 'Pressed together hip-to-hip',
    'pair_hip_glute': 'Pressed together hip-to-glute from behind',
    'pair_between_legs': "Pressed together at the hips with one model between the other's legs",
    'pair_head_hip': "With one model's head at the other model's hips",
}
SIMPLIFIED_HIDDEN_OPTIONS = {
    'action_detail': {'trio_low_wrap_detail', 'trio_low_wrap_hips_detail', 'trio_low_wrap_glutes_detail',
        'hand_around_neck', 'hand_on_face', 'hands_waist_hips', 'hands_shoulders_chest', 'lifting_arm'},
    'macro_interaction': {'trio_wrap_low', 'trio_wrap_low_hips', 'trio_wrap_low_glutes', 'trio_wrap_high',
        'trio_chain', 'trio_outer_center', 'trio_tandem_wrap', 'trio_two_hugging',
        'pair_hug_high_low', 'pair_hug_waist', 'pair_hug_shoulders', 'pair_one_way_wrap', 'pair_from_behind',
        'hands_on_shoulders', 'hands_rest_body'},
}
for _stage, _ids in SIMPLIFIED_HIDDEN_OPTIONS.items():
    for _o in MACRO_OPTIONS[_stage]:
        if _o['id'] in _ids: _o['simple_hidden'] = True

GROUP_CONFIGURATION_ACTION_IDS = {'trio_low_wrap_detail'} | {item[0] for item in GROUP_ARCHETYPES} | {item[0] for item in SIMPLE_GC_PLATES}
# The trio parent is a non-selectable dropdown; its custom variations must
# supply their own pose fragment rather than inheriting either body part.
next(o for o in MACRO_OPTIONS['action_detail'] if o['id'] == 'trio_low_wrap_detail').update(pose_module=True, pose_only=True, pose_text='')
# These built-in IDs also cover older image snapshots, without rewriting their
# saved wording. A user-assigned tab alone never changes a plate's meaning.
GC_POSE_ONLY_IDS = {item[0] for item in GROUP_ARCHETYPES} | {item[0] for item in SIMPLE_GC_PLATES} | {'trio_low_wrap_hips_detail', 'trio_low_wrap_glutes_detail'}
for _o in MACRO_OPTIONS['action_detail']:
    if _o['id'] in GC_POSE_ONLY_IDS and not _o.get('pose_module'):
        _o.update(pose_module=True, pose_text=_o['caption'], pose_only=True)


def custom_pose_module_label(detail):
    """Read the per-image name, never a later library edit or interaction text."""
    if not detail.get('pose_module') or not str(detail.get('id', '')).startswith('custom_'):
        return ''
    label = detail.get('pose_module_name')
    if not isinstance(label, str) or not label.strip():
        # Older number-form snapshots may have a form label, but explicitly
        # name-derived pose text retained the original plate name.
        named_text = detail.get('pose_text')
        form = detail.get('number_forms', {}).get(detail.get('number_mode'), {}) if isinstance(detail.get('number_forms'), dict) else {}
        if (detail.get('pose_text_from_label') and isinstance(named_text, str)
                and named_text != detail.get('caption') and isinstance(form, dict)
                and form.get('label') == detail.get('label') and form.get('label')):
            label = named_text
        else:
            label = detail.get('label')
    return label.strip() if isinstance(label, str) else ''


def action_detail_pose_only(detail):
    # Explicitly authored old pose-only snapshots without an identifiable name
    # remain readable. Named custom modules use their name plus interaction.
    return detail.get('id') in GC_POSE_ONLY_IDS or (detail.get('pose_only') is True and not custom_pose_module_label(detail))


def pose_module_name_fragment(label):
    """Join a named pose naturally without guessing mechanics or editing it."""
    name = label.strip()
    if re.match(r'^(?:in|with|on|at|while|facing)\b', name, re.I):
        return name[0].lower() + name[1:], ' '
    if re.search(r'\b(?:stance|pose|position|formation|lineup|arrangement)\s*$', name, re.I):
        name = (name[0].lower() + name[1:]) if len(name) > 1 and name[1].islower() else name
        if re.match(r'^(?:a|an|the)\s', name, re.I):
            return 'in ' + name, ' '
        return ('in an ' if re.match(r'[aeiou]', name, re.I) else 'in a ') + name, ' '
    return name, ', '


def macro_options(stage, count):
    if stage not in MACRO_OPTIONS or not isinstance(count, int) or isinstance(count, bool) or not 2 <= count <= 12:
        raise ValueError('Invalid Group step or model count')
    options = [copy.deepcopy(o) for o in MACRO_OPTIONS[stage]
               if count >= o.get('min_count', 2) and (not o.get('counts') or count in o['counts'])]
    if stage != 'action_detail':
        options.append({'id': 'unspecified', 'label': 'Unspecified / other — skip', 'caption': ''})
    return options


# These conflicts concern only what the selected pair postures actually state.
# Choosing a contradictory description requires confirmation before clearing it.
PAIR_POSTURE_CONFLICTS = {
    'kneel_front_toward': ['front_facing', 'same_facing', 'tandem_same_facing', 'back_to_back', 'open_outward'],
    'kneel_front_away': ['face_to_face', 'inward_facing', 'open_inward', 'back_to_back'],
}


def pair_posture_conflicts(root, cohesion):
    return cohesion in PAIR_POSTURE_CONFLICTS.get(root, ())


# Suggestions reorder plates only; no action is prohibited by orientation.
PAIR_ACTION_SUGGESTIONS = {
    'front_facing': ['holding_hands', 'no_contact'],
    'same_facing': ['embracing_from_behind', 'hands_on_shoulders', 'no_contact'],
    'tandem_same_facing': ['pair_from_behind', 'embracing_from_behind', 'hands_on_shoulders', 'no_contact'],
    'open_inward': ['holding_hands', 'embracing', 'no_contact'],
    'face_to_face': ['pair_hug_high_low', 'pair_hug_waist', 'pair_hug_shoulders', 'embracing', 'holding_hands', 'no_contact'],
    'inward_facing': ['embracing', 'holding_hands', 'no_contact'],
    'open_outward': ['holding_hands', 'no_contact'],
    'back_to_back': ['backs_touching', 'no_contact'],
    'perpendicular': ['holding_hands', 'no_contact'],
    'opposite': ['no_contact'],
    'upper_toward': ['pair_straddle_hips', 'pair_between_legs', 'no_contact'],
    'upper_away': ['pair_from_behind', 'pair_straddle_hips', 'no_contact'],
    'kneeling_hips': ['pair_head_hip', 'no_contact'],
}


# A mixed structural plate has role-specific orientation controls; it must not
# inherit a global 3-D same-facing/face-to-face assumption.
MIXED_RELATIVE_FORMATIONS = {'mixed_seated_lap', 'mixed_kneeling_straddle', 'mixed_squat_straddle',
                             'mixed_upper_straddle', 'mixed_between_legs'}
KNEELING_HIPS_FORMATIONS = {'mixed_kneeling_straddle', 'mixed_between_legs',
                            'mixed_standing_kneel', 'mixed_sitting_kneel'}
for _o in MACRO_OPTIONS['cohesion']:
    if _o['id'] in ('upper_toward', 'upper_away'):
        _o['requires_formations'] = sorted(MIXED_RELATIVE_FORMATIONS)
    if _o['id'] == 'kneeling_hips':
        _o['requires_formations'] = sorted(KNEELING_HIPS_FORMATIONS)
    if _o['id'] in ('same_facing', 'face_to_face', 'tandem_same_facing', 'opposite'):
        _o['exclude_formations'] = sorted(MIXED_RELATIVE_FORMATIONS)
    if _o['id'] in ('back_to_back', 'open_outward', 'opposite', 'same_facing', 'tandem_same_facing'):
        _o.setdefault('exclude_formations', []).append('recline_supine_stack')
MACRO_OPTIONS['cohesion'].append({'id': 'kneeling_away', 'label': 'Kneeling model faces away',
    'caption': 'The kneeling model faces away from the other model', 'counts': [2],
    'contexts': ['mixed_level', 'standing'], 'relative': True, 'requires_formations': sorted(KNEELING_HIPS_FORMATIONS)})


def context_for(macro):
    root = macro.get('root', '')
    return 'mixed_level' if root in ('kneel_front_toward', 'kneel_front_away') else root


def option_fits(stage, option, macro):
    context = context_for(macro)
    if stage in ('formation', 'cohesion'):
        if option.get('contexts') and context not in option['contexts']:
            return False
    if stage == 'cohesion':
        formation = macro.get('structure') or macro.get('formation')
        if option.get('requires_formations') and formation not in option['requires_formations']:
            return False
        if formation in option.get('exclude_formations', []):
            return False
    return True


def configuration_option_fits(stage, option, macro):
    # The two flanker configurations are complete choices even before a
    # floor plan is chosen. An existing incompatible plan still filters them.
    if (stage == 'cohesion' and option.get('id') in
            ('trio_flankers_facing_middle', 'trio_flankers_back_to_middle')
            and not (macro.get('structure') or macro.get('formation'))):
        candidate = dict(option)
        candidate.pop('requires_formations', None)
        return option_fits(stage, candidate, macro)
    return option_fits(stage, option, macro)


SURROUNDED_FORMATIONS = frozenset(('surrounded', 'surrounded_man', 'surrounded_woman'))


def configuration_base(macro, stage, option):
    """Replace the previous configuration, retaining a required base only.

    Some role-specific choices need a structural base, and the flanker
    choices refine a compatible trio/lineup. Those form one combined choice.
    """
    result = copy.deepcopy(macro)
    # Refining an existing surrounded formation does not replace its other
    # independently saved configuration details.
    if stage == 'formation' and option.get('id') in SURROUNDED_FORMATIONS and result.get('formation') in SURROUNDED_FORMATIONS:
        return result
    required = option.get('requires_formations', []) if stage == 'cohesion' else []
    base_field = next((key for key in ('structure', 'formation') if result.get(key) in required), None)
    for key in ('formation', 'structure', 'cohesion', 'cohesion_custom'):
        if key != base_field:
            result.pop(key, None)
    return result

def option_for(stage, count, value):
    return next((o for o in macro_options(stage, count) if o['id'] == value), None)


def options_for(stage, macro):
    return [o for o in macro_options(stage, macro.get('count')) if option_fits(stage, o, macro)]


def choice_invalidations(stage, value, macro):
    """Return saved downstream choices that conflict with an explicit change."""
    candidate = copy.deepcopy(macro)
    option = option_for(stage, macro.get('count'), value) if stage in MACRO_OPTIONS else None
    field = 'structure' if stage == 'formation' and option and option.get('pose_text') else stage
    if stage == 'formation' and value == 'clear_structure':
        candidate.pop('structure', None)
    else:
        candidate[field] = value
    invalid = []
    count = macro.get('count')
    if stage == 'root':
        option = option_for('formation', count, candidate.get('structure'))
        if option and not option_fits('formation', option, candidate):
            invalid.append('structure')
            candidate.pop('structure', None)
    if stage in ('root', 'formation'):
        option = option_for('cohesion', count, candidate.get('cohesion')) or custom_snapshot(candidate, 'cohesion')
        if option and not option_fits('cohesion', option, candidate):
            invalid.append('cohesion')
    if stage in ('root', 'cohesion') and pair_posture_conflicts(candidate.get('root'), candidate.get('cohesion')):
        conflict = 'cohesion' if stage == 'root' else 'root'
        if conflict not in invalid: invalid.append(conflict)
    return invalid


def all_choice_invalidations(macro):
    if not isinstance(macro, dict) or not isinstance(macro.get('count'), int) or not 2 <= macro['count'] <= 12:
        return {}
    result = {}
    for stage in ('root', 'formation', 'cohesion'):
        values = [o['id'] for o in macro_options(stage, macro['count'])]
        if stage == 'formation': values.append('clear_structure')
        choices = {v: choice_invalidations(stage, v, macro) for v in values}
        result[stage] = {v: fields for v, fields in choices.items() if fields}
    return result


def next_step(stage, macro):
    # Density remains available via Reopen for older annotations, but is not
    # an additional compulsory pass in the context-first route.
    if stage == 'density':
        return 'done' if 'macro_interaction' in macro else 'macro_interaction'
    if stage == 'count':
        return 'male_position' if 2 <= macro.get('count', 0) <= 4 else 'root'
    return {'male_position': 'root', 'root': 'formation', 'formation': 'cohesion',
            'cohesion': 'macro_interaction', 'macro_interaction': 'action_detail', 'action_detail': 'done'}[stage]


def custom_snapshot(macro, stage):
    """A saved custom module travels with the image, independent of the library."""
    if stage not in ('cohesion', 'macro_interaction', 'action_detail'):
        return None
    data = macro.get(stage + '_custom')
    if not isinstance(data, dict) or data.get('id') != macro.get(stage):
        return None
    if not isinstance(data.get('id'), str) or not data['id'].startswith('custom_'):
        return None
    if not isinstance(data.get('caption'), str) or (not data['caption'].strip() and not custom_pose_module_label(data)):
        return None
    return data


def custom_count_fits(module, count):
    counts = module.get('counts')
    return count in counts if counts else (not module.get('pair_only', False) or count == 2)


def custom_context_fits(module, macro):
    contexts = module.get('contexts') or []
    return not contexts or context_for(macro) in contexts


def action_detail_entries(macro):
    """Return saved modifier snapshots, preserving older single-detail records."""
    entries = macro.get('action_details')
    if isinstance(entries, list):
        return [entry for entry in entries if isinstance(entry, dict) and isinstance(entry.get('id'), str)
                and isinstance(entry.get('caption'), str) and (entry['caption'].strip() or custom_pose_module_label(entry))]
    value = macro.get('action_detail')
    custom = custom_snapshot(macro, 'action_detail')
    if custom:
        entry = {'id': value, 'label': custom.get('label') or custom['caption'], 'caption': custom['caption'],
                 'counts': copy.deepcopy(custom.get('counts', [])), 'pair_only': bool(custom.get('pair_only')),
                 'physical': macro.get('action_detail_physical')}
        if isinstance(custom.get('pose_text'), str):
            entry['pose_text'] = custom['pose_text']
            if custom.get('pose_text_from_label'): entry['pose_text_from_label'] = True
            if custom.get('pose_text_from_caption'): entry['pose_text_from_caption'] = True
        if custom.get('pose_module') and isinstance(custom.get('pose_text'), str):
            entry['pose_module'] = True
            if custom.get('pose_only'): entry['pose_only'] = True
        if isinstance(custom.get('_slash_templates'), dict): entry['_slash_templates'] = copy.deepcopy(custom['_slash_templates'])
        if custom.get('model_specific'):
            entry.update(model_specific=True, singular=custom.get('singular'), plural=custom.get('plural'), performers={'mode': 'all'})
        return [entry]
    count = macro.get('count')
    if not isinstance(count, int) or isinstance(count, bool) or not 2 <= count <= 12:
        return []
    option = option_for('action_detail', count, value)
    if not option or not option.get('caption'):
        return []
    entry = {'id': option['id'], 'label': option['label'], 'caption': option['caption'],
             'counts': copy.deepcopy(option.get('counts', [])), 'physical': option.get('physical', True)}
    if option.get('pose_module'):
        entry.update(pose_module=True, pose_text=option['pose_text'])
        if option.get('pose_only'): entry['pose_only'] = True
    if option.get('model_specific'):
        entry.update(model_specific=True, singular=option['singular'], plural=option['plural'], performers={'mode': 'all'})
    return [entry]


def action_detail_count_fits(entry, count):
    if not custom_count_fits(entry, count):
        return False
    if entry.get('schemaVersion') == 2 and entry.get('v2_template', {}).get('actorScope') == 'per_model' and entry.get('v2_count') != count:
        # The compiled actor phrase is a snapshot tied to the original group
        # size. Require confirmation rather than silently leaving e.g. a trio
        # position in a four-model caption.
        return False
    if entry.get('model_specific'):
        scope = entry.get('performers', {'mode': 'all'})
        if not isinstance(scope, dict): return False
        return 2 <= count <= 4 and (scope.get('mode') != 'positions' or isinstance(scope.get('positions'), list) and len(scope['positions']) <= count)
    return True


def saved_macro_choice_valid(macro, stage, count):
    value = macro.get(stage)
    if not value:
        return True
    custom = custom_snapshot(macro, stage)
    if custom:
        return action_detail_count_fits(custom, count) if stage == 'action_detail' else custom_count_fits(custom, count)
    return any(o['id'] == value for o in macro_options(stage, count))


def macro_count(state):
    macro = state.get('group_macro')
    if isinstance(macro, dict) and isinstance(macro.get('count'), int):
        return macro['count']
    return len(state.get('group_caption', {}).get('subjects', []))


def step(state):
    value = state.get('group_step')
    if value in STEPS:
        if value not in ('count', 'male_position', 'root', 'done') and isinstance(state.get('group_macro'), dict) and not state['group_macro'].get('root'):
            return 'root'
        return value
    # Old individual-annotation steps remain recoverable in the saved state,
    # but start a new macro route rather than presenting per-model controls.
    if value in ('identity', 'spatial', 'interaction', 'poses'):
        return 'count'
    return 'done' if state.get('group_caption', {}).get('subjects') else 'count'


# Male positions are camera-relative and independent of body-relative pose choices.
MALE_POSITION_AXES = {
    'left_right': ('left', 'middle', 'right'),
    'front_back': ('front', 'middle', 'back'),
    'upper_lower': ('upper', 'middle', 'lower'),
}
MALE_POSITION_SENTENCES = {
    'left': 'The model on the left is male', 'right': 'The model on the right is male',
    'middle': 'The model in the middle is male',
    'front': 'The model closest to the camera is male', 'back': 'The model farthest from the camera is male',
    'upper': 'The upper model is male', 'lower': 'The lower model is male',
}


def male_positions(macro):
    data = macro.get('male_positions')
    count = macro.get('count')
    if not isinstance(data, dict) or not isinstance(count, int) or isinstance(count, bool) or not 2 <= count <= 4:
        return {'axis': '', 'positions': []}
    axis = data.get('axis')
    positions = data.get('positions')
    if not isinstance(axis, str) or axis not in MALE_POSITION_AXES or not isinstance(positions, list):
        return {'axis': '', 'positions': []}
    if any(p not in MALE_POSITION_AXES[axis] for p in positions) or len(set(positions)) != len(positions) or len(positions) > count:
        return {'axis': '', 'positions': []}
    return {'axis': axis, 'positions': list(positions)}



def mixed_pair(macro):
    """For a pair, one designated man identifies the other model as female."""
    if not isinstance(macro, dict) or macro.get('count') != 2 or macro.get('_pair_conflict'):
        return None
    male = male_positions(macro)
    positions = MALE_POSITION_AXES.get(male['axis'], ())
    if len(male['positions']) != 1 or not positions or male['positions'][0] not in (positions[0], positions[-1]):
        return None
    man = male['positions'][0]
    return {'axis': male['axis'], 'man': man, 'woman': positions[-1] if man == positions[0] else positions[0]}



def pair_macro_for_state(state):
    """Resolve the man's explicit position without modifying saved annotations."""
    macro = state.get('group_macro') if isinstance(state, dict) else None
    if not isinstance(macro, dict) or macro.get('count') != 2: return macro
    data = state.get('group_race_skin')
    if not isinstance(data, dict) or data.get('count') != 2 or data.get('axis') not in MALE_POSITION_AXES:
        return macro
    saved_man = data.get('man')
    if saved_man not in ('first', 'last'): return macro
    axis = data['axis']; sides = MALE_POSITION_AXES[axis]
    position = sides[0] if saved_man == 'first' else sides[-1]
    male = male_positions(macro)
    if len(male['positions']) > 1: return macro
    if len(male['positions']) == 1:
        # Contradictory explicit assignments on the same axis are not guessed.
        if male['axis'] == axis and male['positions'][0] != position:
            return {**macro, '_pair_conflict': True}
        return macro
    return {**macro, 'male_positions': {'axis': axis, 'positions': [position]}}

def pair_subject(macro, axis, position):
    pair = mixed_pair(macro)
    if pair and pair['axis'] == axis:
        if position == pair['man']: return 'the man'
        if position == pair['woman']: return 'the woman'
    return None


def pair_position_sentence(macro):
    pair = mixed_pair(macro)
    if not pair: return ''
    names = {'left': 'the model on the left', 'right': 'the model on the right',
             'front': 'the model closest to the camera', 'back': 'the model farthest from the camera',
             'upper': 'the upper model', 'lower': 'the lower model'}
    positions = MALE_POSITION_AXES[pair['axis']]
    first, last = positions[0], positions[-1]
    genders = {pair['man']: 'male', pair['woman']: 'female'}
    return f"{names[first].capitalize()} is {genders[first]} and {names[last]} is {genders[last]}"


def pair_pose_names(text, macro):
    """Replace only known position nouns in generated pose descriptions."""
    pair = mixed_pair(macro)
    if not pair or not isinstance(text, str): return text
    synonyms = {'left': ['the model on the left', 'the left model'], 'right': ['the model on the right', 'the right model'],
                'front': ['the model closest to the camera', 'the front model'], 'back': ['the model farthest from the camera', 'the back model'],
                'upper': ['the upper model'], 'lower': ['the lower model']}
    replacements = {phrase: ('the man' if position == pair['man'] else 'the woman')
                    for position in (pair['man'], pair['woman']) for phrase in synonyms[position]}
    pattern = re.compile(r'\b(?:' + '|'.join(map(re.escape, sorted(replacements, key=len, reverse=True))) + r')\b', re.I)
    def replace(match):
        value = replacements[match.group().lower()]
        return value.capitalize() if match.group()[0].isupper() else value
    return pattern.sub(replace, text)

def validate_action_performers(scope, count):
    if not isinstance(count, int) or isinstance(count, bool) or not 2 <= count <= 4:
        raise ValueError('Model-specific actions require 2–4 models')
    if scope is None:
        return {'mode': 'all'}
    if not isinstance(scope, dict):
        raise ValueError('Choose who performs the action')
    mode = scope.get('mode')
    if mode == 'all':
        return {'mode': 'all'}
    axis, positions = scope.get('axis'), scope.get('positions')
    if (mode != 'positions' or not isinstance(axis, str) or axis not in MALE_POSITION_AXES
            or not isinstance(positions, list) or not positions or len(positions) > count
            or any(not isinstance(p, str) or p not in MALE_POSITION_AXES[axis] for p in positions)
            or len(set(positions)) != len(positions)):
        raise ValueError('Choose valid camera-relative performers for every selected image')
    return {'mode': 'positions', 'axis': axis, 'positions': [p for p in MALE_POSITION_AXES[axis] if p in positions]}


def action_detail_classification_key(detail):
    key = detail['id'] + '\n' + detail['caption']
    if detail.get('model_specific'):
        key += '\n' + detail['singular'] + '\n' + detail['plural']
    return key


def incomplete_model_action_phrase(value, singular=False):
    """Catch incomplete possessive fragments without guessing user wording."""
    if not isinstance(value, str):
        return True
    text = value.strip()
    if not text:
        return True
    # A lone pronoun or a possessive placeholder without its noun cannot
    # describe an action after "with the model ...".
    return bool(re.fullmatch(r"(?:her|his|their|hers|theirs|\{possessive\})[.!?]*", text, re.I)
                or re.search(r"\{possessive\}\s*[.!?]*$", text, re.I)
                or singular and re.match(r"^(?:her|his|their|\{possessive\})(?:\s|$)", text, re.I))


def model_action_caption(detail, macro):
    scope = detail.get('performers', {'mode': 'all'})
    try:
        scope = validate_action_performers(scope, macro.get('count'))
    except ValueError:
        return ''
    singular, plural = detail.get('singular'), detail.get('plural')
    selected_phrase = plural if scope['mode'] == 'all' else singular
    if incomplete_model_action_phrase(selected_phrase, singular=scope['mode'] != 'all'):
        # Older snapshots can contain a bare pronoun. Show their original
        # group-level caption instead of emitting a misleading broken clause;
        # the saved fields themselves remain untouched and can be repaired.
        fallback = detail.get('caption', '')
        return fallback.strip() if not incomplete_model_action_phrase(fallback) else ''
    if scope['mode'] == 'all':
        subjects = {2: 'both models', 3: 'all three models', 4: 'all four models'}[macro['count']]
        return 'with ' + subjects + ' ' + plural
    names = {'left': 'the model on the left', 'right': 'the model on the right', 'middle': 'the model in the middle',
             'front': 'the model closest to the camera', 'back': 'the model farthest from the camera',
             'upper': 'the upper model', 'lower': 'the lower model'}
    male = male_positions(macro)
    clauses = []
    for pos in scope['positions']:
        if pos == 'middle' and 'middle' in male['positions']:
            possessive = 'his'
        elif not male['positions'] or male['axis'] == scope['axis']:
            possessive = 'his' if pos in male['positions'] else 'her'
        else:
            # Cross-axis identities cannot be inferred from the available data.
            possessive = 'their'
        clauses.append((pair_subject(macro, scope['axis'], pos) or names[pos]) + ' ' + singular.replace('{possessive}', possessive))
    return 'with ' + _join(clauses)


def macro_caption(macro):
    count = macro.get('count')
    if not isinstance(count, int) or isinstance(count, bool) or not 2 <= count <= 12:
        return None, None
    def caption(stage):
        value = macro.get(stage, '')
        custom = custom_snapshot(macro, stage)
        if custom:
            # Orientation text is a standalone clause, appended after the pose.
            return '' if stage == 'cohesion' else custom['caption']
        return next((o['caption'] for o in macro_options(stage, count) if o['id'] == value and not o.get('standalone')), '')
    def interaction_caption():
        simple = macro.get('caption_style') == 'pose_only_v1'
        # User-authored plates retain their explicitly configured destinations.
        base = caption('macro_interaction') if not simple or custom_snapshot(macro, 'macro_interaction') else ''
        details = [d for d in action_detail_entries(macro) if d['caption'].strip() and not action_detail_pose_only(d)
                   and (not simple or d['id'].startswith('custom_'))]
        if not details:
            return base or None
        # An unclassified custom detail defaults to contact until specified.
        if macro.get('macro_interaction') == 'no_contact' and any(d.get('physical') is not False for d in details):
            base = ''
        phrases = [model_action_caption(d, macro) if d.get('model_specific') else d['caption'] for d in details]
        # Multiple independent saved plates can contribute the same complete
        # interaction. Keep the first wording without changing any snapshots;
        # do not split or deduplicate parts of an authored action.
        unique, seen = [], set()
        for phrase in ([base] if base else []) + [p for p in phrases if p]:
            key = re.sub(r'\s+', ' ', phrase.strip()).rstrip(' .!?').casefold()
            if key and key not in seen:
                unique.append(phrase)
                seen.add(key)
        return ', '.join(unique) or None
    def with_custom_orientation(pose):
        if not any(custom_snapshot(macro, stage) for stage in ('root', 'formation')):
            pose = pair_pose_names(pose, macro)
        # Module contributions are explicit image snapshots, not inferred
        # from the plate name. Leading punctuation joins without an extra space.
        details = action_detail_entries(macro)
        simple = macro.get('caption_style') == 'pose_only_v1'
        if simple:
            base = '' if custom_snapshot(macro, 'macro_interaction') else (SIMPLE_INTERACTION_CAPTIONS.get(macro.get('macro_interaction')) or caption('macro_interaction'))
            if macro.get('macro_interaction') == 'no_contact' and any(d.get('physical') is not False for d in details):
                base = ''
            if base:
                if macro.get('macro_interaction') == 'no_contact':
                    base = 'with no physical contact'
                else:
                    base = base[0].lower() + base[1:]
                pose = pose.rstrip() + ', ' + base
        named_module_count = 0
        for detail in details:
            named_module = custom_pose_module_label(detail)
            suffix = detail.get('pose_text') if detail.get('pose_module') and not named_module else None
            if named_module:
                fragment, joiner = pose_module_name_fragment(named_module)
                pose = pose.rstrip(' .,') + (', ' if named_module_count else joiner) + fragment
                named_module_count += 1
            # Older trio snapshots predate pose-module metadata; use their
            # stored text verbatim, never the current library wording.
            if not suffix and detail.get('id') in {'trio_low_wrap_hips_detail', 'trio_low_wrap_glutes_detail'}:
                suffix = detail.get('caption')
            if isinstance(suffix, str):
                suffix = suffix.strip()
                if suffix:
                    # Broad physical fragments join as a phrase; authored
                    # punctuation remains untouched.
                    if detail.get('pose_text_from_label'):
                        pose = pose.rstrip() + ', ' + suffix
                    elif detail.get('pose_text_from_caption') and suffix[0] not in ',.;:!?':
                        # A custom plate can contain either a phrase or a complete
                        # sentence; join it naturally without altering its snapshot.
                        if re.match(r'^(?:The|One|Both|Two|Three|Four|A|An)\s+(?:models?|people|women|men)\b', suffix):
                            pose = pose.rstrip() + ('' if pose.rstrip().endswith(('.', '!', '?')) else '.') + ' ' + suffix
                        else:
                            pose = pose.rstrip() + ', ' + suffix[0].lower() + suffix[1:]
                    elif simple and suffix.startswith('with ') and pose and pose[-1] not in ',;:':
                        pose = pose.rstrip() + ', ' + suffix
                    else:
                        pose = pose.rstrip() + ('' if suffix[0] in ',.;:!?' else ' ') + suffix
            if simple and not action_detail_pose_only(detail) and not detail['id'].startswith('custom_'):
                phrase = model_action_caption(detail, macro) if detail.get('model_specific') else detail['caption']
                if phrase:
                    pose = pose.rstrip() + ('' if phrase[0] in ',.;:!?' else ', ') + phrase
        custom = custom_snapshot(macro, 'cohesion')
        standalone = next((o for o in macro_options('cohesion', count) if o['id'] == macro.get('cohesion') and o.get('standalone')), None)
        if custom:
            pose += '. ' + custom['caption']
        elif standalone:
            pose += '. ' + standalone['caption']
        pair_sentence = pair_position_sentence(macro)
        if pair_sentence:
            pose = pose.rstrip() + (' ' if pose.rstrip().endswith(('.', '!', '?')) else '. ') + pair_sentence
        else:
            for position in male_positions(macro)['positions']:
                pose = pose.rstrip()
                pose += (' ' if pose.endswith(('.', '!', '?')) else '. ') + MALE_POSITION_SENTENCES[position]
        return pose
    plan, cohesion, density, root = (caption(k) for k in ('formation', 'cohesion', 'density', 'root'))
    structure = next((o for o in MACRO_OPTIONS['formation'] if o['id'] == (macro.get('structure') or macro.get('formation')) and o.get('pose_text')), None)
    # Use natural model-first wording for common arrangements. An explicit
    # relative facing can replace a redundant horizontal-line description;
    # camera-depth and other distinct floor plans remain independent.
    arrangement_id, facing_id = macro.get('formation'), macro.get('cohesion')
    words = ('two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten', 'eleven', 'twelve')
    posture = {'standing': 'standing', 'kneeling': 'kneeling', 'sitting': 'sitting', 'reclining': 'lying down'}.get(macro.get('root'), '')
    simple_facing = {'face_to_face': 'face to face', 'back_to_back': 'back to back', 'perpendicular': 'at right angles to each other'}
    if arrangement_id in SURROUNDED_FORMATIONS and count >= 4:
        pose = words[count - 2].capitalize() + ' models'
        if posture:
            pose += ' ' + posture
        elif macro.get('root') == 'mixed_level':
            pose += ' at different levels'
        orientation = {'front_facing': 'facing the camera', 'same_facing': 'facing the same direction',
                       'inward_facing': 'facing inward', 'mixed_angle': 'facing different directions'}.get(facing_id, '')
        if orientation: pose += ', ' + orientation
        # Conflicting legacy male positions cannot safely identify a sole man.
        if arrangement_id == 'surrounded_man' and len(male_positions(macro)['positions']) <= 1:
            pose += ', with a man surrounded by women'
        elif arrangement_id == 'surrounded_woman':
            pose += ', with a woman surrounded by men'
        else:
            pose += ', with one model surrounded by the others'
        spacing = {'tight': 'tightly grouped', 'close': 'close together', 'loose': 'spaced apart'}.get(macro.get('density'), '')
        if spacing: pose += ', ' + spacing
        return with_custom_orientation(pose), interaction_caption()
    if not structure and posture and (arrangement_id in ('lineup', 'single_file') or
                                       (arrangement_id in (None, '', 'unspecified') and facing_id in simple_facing)):
        pose = words[count - 2].capitalize() + ' models ' + posture
        if facing_id in simple_facing and arrangement_id != 'single_file':
            pose += ' ' + simple_facing[facing_id]
        elif arrangement_id == 'lineup':
            pose += ' side by side'
        elif arrangement_id == 'single_file':
            pose += ' in single file'
        orientation = {
            'same_facing': 'facing the same direction', 'inward_facing': 'facing inward',
            'open_inward': 'angled toward each other, with their torsos open toward the camera',
            'open_outward': 'angled away from each other, with their torsos open toward the camera',
            'opposite': 'facing opposite directions', 'tandem_same_facing': 'one behind the other relative to their shared facing, both facing the same direction',
            'mixed_angle': 'facing different directions',
        }.get(facing_id, '')
        if arrangement_id == 'single_file' and facing_id in simple_facing:
            orientation = simple_facing[facing_id]
        if orientation: pose += ', ' + orientation
        spacing = {'tight': 'tightly grouped', 'close': 'close together', 'loose': 'spaced apart'}.get(macro.get('density'), '')
        if spacing: pose += ', ' + spacing
        return with_custom_orientation(pose), interaction_caption()
    if structure and count == 2:
        pose = structure['pose_text']
        arrangement = {'lineup': 'The models are in a horizontal line at the same camera depth',
                       'single_file': 'The models are arranged in single file',
                       'diagonal': 'The models are arranged in a diagonal line',
                       'tandem': 'The models are aligned in camera depth, with one closer to the camera',
                       'cluster': 'The models are arranged in a cluster',
                       'stacked': 'The models are vertically stacked'}.get(macro.get('formation'), '')
        if arrangement: pose += '. ' + arrangement
        if cohesion:
            relative = next((o for o in MACRO_OPTIONS['cohesion'] if o['id'] == macro.get('cohesion') and o.get('relative')), None)
            direction = (relative['caption'] if relative else {
                'front_facing': 'The models face the camera', 'same_facing': 'The models face the same direction',
                'inward_facing': 'The models face inward', 'open_inward': 'The models are angled toward each other, with torsos open toward the camera',
                'open_outward': 'The models are angled away from each other, with torsos open toward the camera',
                'face_to_face': 'The models are face-to-face', 'back_to_back': 'The models are back-to-back',
                'perpendicular': 'The models are oriented perpendicular to each other',
                'opposite': 'The models face opposite directions', 'tandem_same_facing': 'One model is behind the other relative to their shared facing, and both face the same direction',
                'mixed_angle': 'The models face different directions',
            }.get(macro.get('cohesion'), ''))
            if structure['id'] == 'recline_supine_stack' and macro.get('cohesion') == 'face_to_face': direction = ''
            if direction: pose += '. ' + direction
        spacing = {'tight': 'The models are tightly grouped', 'close': 'The models are close together',
                   'loose': 'The models are spaced apart'}.get(macro.get('density'), '')
        if spacing: pose += '. ' + spacing
        return with_custom_orientation(pose), interaction_caption()
    if count == 2 and macro.get('root') in PAIR_POSTURE_CONFLICTS:
        facing = ('facing the standing model' if macro['root'] == 'kneel_front_toward'
                  else 'facing away from the standing model')
        pose = f'A model kneeling in front of a standing model, {facing}'
        arrangement = {
            'lineup': 'the models are in a horizontal line at the same camera depth',
            'single_file': 'the models are arranged in single file',
            'diagonal': 'the models are in a diagonal line',
            'tandem': 'the models are aligned in camera depth, with one closer to the camera',
            'cluster': 'the models are in a cluster',
            'stacked': 'the models are in a vertically stacked formation',
        }.get(macro.get('formation'), '')
        direction = {
            'front_facing': 'both models face the camera',
            'same_facing': 'both models face the same direction',
            'inward_facing': 'the models face inward',
            'open_inward': 'the models angle toward each other, with their torsos open toward the camera',
            'open_outward': 'the models angle away from each other, with their torsos open toward the camera',
            'face_to_face': 'the models are face-to-face',
            'back_to_back': 'the models are back-to-back',
            'perpendicular': 'the models are oriented perpendicular to each other',
            'opposite': 'the models face opposite directions',
            'tandem_same_facing': 'the models face the same direction',
            'mixed_angle': 'the models face different directions',
        }.get(macro.get('cohesion'), '')
        spacing = {'tight': 'the models are tightly grouped', 'close': 'the models are close together',
                   'loose': 'the models are spaced apart'}.get(macro.get('density'), '')
        for detail in (arrangement, direction, spacing):
            if detail:
                pose += '; ' + detail
        return with_custom_orientation(pose), interaction_caption()
    pair_cohesion = {
        'open_inward': 'angled toward each other, with their torsos open toward the camera',
        'open_outward': 'angled away from each other, with their torsos open toward the camera',
        'face_to_face': 'face-to-face', 'back_to_back': 'back-to-back',
        'perpendicular': 'oriented perpendicular to each other',
        'opposite': 'facing opposite directions',
        'tandem_same_facing': 'one behind the other relative to their shared facing, both facing the same direction',
        'front_facing': 'facing the camera', 'same_facing': 'facing the same direction',
        'inward_facing': 'facing inward', 'mixed_angle': 'facing different directions',
    }
    if count == 2 and (macro.get('cohesion') in {'open_inward', 'open_outward', 'face_to_face', 'back_to_back', 'perpendicular', 'opposite', 'tandem_same_facing'} or macro.get('formation') == 'tandem'):
        posture = {'standing': 'standing', 'kneeling': 'kneeling', 'sitting': 'sitting',
                   'reclining': 'reclining', 'mixed_level': 'in a mixed-level group'}.get(macro.get('root'), '')
        placement = {'lineup': 'in a horizontal line', 'single_file': 'in single file', 'diagonal': 'in a diagonal line',
                     'tandem': 'aligned in camera depth, one closer to the camera than the other', 'cluster': 'in a cluster',
                     'stacked': 'in a vertically stacked formation'}.get(macro.get('formation'), '')
        direction = pair_cohesion.get(macro.get('cohesion'), '')
        spacing = {'tight': 'tightly grouped', 'close': 'close together', 'loose': 'spaced apart'}.get(macro.get('density'), '')
        pose = 'Two models' + (' ' + posture if posture else '')
        if placement:
            pose += (', ' if macro.get('formation') == 'tandem' else ' ') + placement
        if direction:
            pose += ', ' + direction
        if spacing:
            pose += ', ' + spacing
        return with_custom_orientation(pose), interaction_caption()
    pieces = [p for p in (density, cohesion, plan) if p]
    words = ('two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten', 'eleven', 'twelve')
    count_text = words[count - 2]
    if plan:
        formation = ' '.join(pieces)
        article = 'an' if formation[0].lower() in 'aeiou' else 'a'
        if root:
            pose = f'{root} in {article} {formation}'
            if plan != 'flanked trio':
                pose += f' of {count_text} models'
        else:
            pose = f'A group of {count_text} models in {article} {formation}'
    else:
        modifiers = ' '.join(p for p in (density, cohesion) if p)
        noun = (modifiers + ' ' if modifiers else '') + 'group'
        if root == 'Mixed-level group':
            pose = f'A mixed-level {noun} of {count_text} models'
        elif root:
            article = 'an' if noun[0].lower() in 'aeiou' else 'a'
            pose = f'{root} as {article} {noun} of {count_text} models'
        else:
            article = 'An' if noun[0].lower() in 'aeiou' else 'A'
            pose = f'{article} {noun} of {count_text} models'
    return with_custom_orientation(pose), interaction_caption()


# Sample phrases are intentionally simple and scoped like their built-in plates.
# Actual example output is compiled by macro_caption so it stays in sync.
CUSTOM_ORIENTATION_EXAMPLES = (
    ('front_facing', 'The models face the camera'),
    ('same_facing', 'The models face the same direction'),
    ('open_inward', 'The models are angled toward each other, with their torsos open toward the camera'),
    ('open_outward', 'The models are angled away from each other, with their torsos open toward the camera'),
    ('face_to_face', 'The models are face-to-face'),
    ('back_to_back', 'The models are back-to-back'),
    ('tandem_same_facing', 'One model is behind the other relative to their shared facing, and both face the same direction'),
)
CUSTOM_INTERACTION_EXAMPLES = ('holding_hands', 'embracing', 'embracing_from_behind', 'backs_touching', 'no_contact')


def custom_module_reference():
    """Plain-text reference users can share; it contains no workspace data."""
    lines = [
        'GROUP CUSTOM MODULE REFERENCE',
        '',
        'Custom orientation and interaction modules have four inputs: plate name (up to 80 characters), caption text (one line, up to 300 characters), model count (2, 3, 4 or all), and contexts (all or a comma-separated list). Custom action details use the first three inputs plus a model-specific yes/no choice. If yes, supply an individual phrase and an all-models phrase.',
        'Model-specific individual phrases may use {possessive}, which becomes her, his, or their. An all-models phrase follows both models or all three/four models, for example: each lifting an arm.',
        'A custom orientation replaces the selected Orientation cohesion choice and is appended as a separate sentence to POSE DESCRIPTION.',
        'A custom interaction replaces the selected Interaction choice and its caption text is written as INTERACTION.',
        'A custom action detail appends to INTERACTION. Designating it as a pose module also adds its plate name to POSE DESCRIPTION. Built-in GC plates are pose-only. For interaction details, contact replaces a No physical contact base; non-contact details are appended.',
        'Configuration and base Interaction choices replace their prior choice; Action Detail plates can stack. Model count 2 means pairs, 3 means trios, and all means 2 to 12 models.',
        'Examples below are semantic equivalents, not necessarily identical wording or formatting. Built-in choices may have special caption logic and conflict checks; custom text does not.',
        'Orientation describes body facing, not gaze. Placement, group posture, camera/framing and interaction remain separate unless explicitly written in the custom text.',
        'For every orientation example, the sample has two models, a horizontal lineup, standing posture and unspecified density; other selections change the rest of the pose caption.',
        '', 'ORIENTATION COHESION EXAMPLES',
    ]
    for option_id, text in CUSTOM_ORIENTATION_EXAMPLES:
        opt = next(o for o in MACRO_OPTIONS['cohesion'] if o['id'] == option_id)
        scope = '2' if opt.get('counts') == [2] else 'all'
        base = {'count': 2, 'formation': 'lineup', 'root': 'standing'}
        built_pose, _ = macro_caption({**base, 'cohesion': option_id})
        custom = {'id': 'custom_reference', 'caption': text}
        custom_pose, _ = macro_caption({**base, 'cohesion': custom['id'], 'cohesion_custom': custom})
        lines.extend(['', f"Built-in plate: {opt['label']}", f'Built-in POSE DESCRIPTION: {built_pose}',
                      f"Custom plate name: {opt['label']}", f'Custom caption text: {text}',
                      f'Model count input: {scope}', 'Contexts input: all', f'Custom POSE DESCRIPTION: {custom_pose}'])
    lines.extend(['', 'INTERACTION EXAMPLES'])
    for option_id in CUSTOM_INTERACTION_EXAMPLES:
        opt = next(o for o in MACRO_OPTIONS['macro_interaction'] if o['id'] == option_id)
        scope = '2' if opt.get('counts') == [2] else 'all'
        _, built_interaction = macro_caption({'count': 2, 'macro_interaction': option_id})
        custom = {'id': 'custom_reference', 'caption': opt['caption']}
        _, custom_interaction = macro_caption({'count': 2, 'macro_interaction': custom['id'], 'macro_interaction_custom': custom})
        lines.extend(['', f"Built-in plate: {opt['label']}", f'Built-in INTERACTION: {built_interaction}',
                      f"Custom plate name: {opt['label']}", f"Custom caption text: {opt['caption']}",
                      f'Model count input: {scope}', 'Contexts input: all', f'Custom INTERACTION: {custom_interaction}'])
    lines.extend(['', 'ACTION DETAIL EXAMPLES'])
    for opt in MACRO_OPTIONS['action_detail']:
        if not opt['caption'] or opt.get('pose_only') or opt.get('variant_only'):
            continue
        scope = '2' if opt.get('counts') == [2] else 'all'
        _, output = macro_caption({'count': 2, 'macro_interaction': 'holding_hands', 'action_detail': opt['id']})
        lines.extend(['', f"Built-in plate: {opt['label']}", f"Custom plate name: {opt['label']}",
                      f"Custom caption text: {opt['caption']}", f'Model count input: {scope}',
                      f'INTERACTION with base Holding hands: {output}'])
    pose, interaction = macro_caption({'count': 2, 'root': 'standing', 'formation': 'lineup',
                                       'macro_interaction': 'holding_hands', 'action_detail': 'gc_glamour_hip_cock'})
    lines.extend(['', 'POSE-ONLY GC EXAMPLE', 'Built-in plate: Glamour hip-cock lineup',
                  f'POSE DESCRIPTION: {pose}', f'INTERACTION: {interaction}',
                  'Custom pose modules use the plate name in POSE DESCRIPTION and the action text in INTERACTION.'])
    return '\n'.join(lines)


def resize(data, count, allow_truncate=False):
    if not isinstance(count, int) or isinstance(count, bool) or not 2 <= count <= 12:
        raise ValueError('Choose between 2 and 12 models')
    data = copy.deepcopy(data or {'subjects': []})
    subjects = data.get('subjects', [])
    if len(subjects) > count and not allow_truncate:
        raise ValueError('Reducing model count removes model details; confirm the change first')
    data['subjects'] = subjects[:count]
    while len(data['subjects']) < count:
        data['subjects'].append({'positions': [], 'gender': '', 'posture': '', 'archetype': '',
                                 'surface': '', 'heels': False, 'support_model': ''})
    if len(subjects) > count:
        for subject in data['subjects']:
            if subject.get('support_model', '').isdigit() and int(subject['support_model']) >= count:
                subject['support_model'] = ''
        for action in data.get('actions', []):
            for key in ('actor', 'target'):
                if action.get(key, '').isdigit() and int(action[key]) >= count:
                    action[key] = ''
        data['individual_gazes'] = data.get('individual_gazes', [])[:count]
        for gaze in data['individual_gazes']:
            actor = gaze.get('actor', '')
            if actor.isdigit() and int(actor) >= count:
                gaze['actor'] = ''
            target = gaze.get('target', '')
            if ':' in target and target.split(':')[1].isdigit() and int(target.split(':')[1]) >= count:
                gaze['target'] = ''
    return validate(data)


def patch(data, scope, index, key, value):
    """Apply one explicit choice without overwriting unrelated batch values."""
    data = validate(copy.deepcopy(data))
    count = len(data['subjects'])
    if scope == 'group':
        if key not in ('proximity', 'placement', 'orientation', 'placement_detail', 'contact', 'contact_detail', 'gaze', 'gaze_detail'):
            raise ValueError('Unknown group detail')
        data[key] = value
    elif scope in ('subject', 'position', 'individual_gaze'):
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < count:
            raise ValueError('Model is not present in every selected image')
        if scope == 'subject':
            if key not in ('gender', 'posture', 'archetype', 'surface', 'heels', 'support_model'):
                raise ValueError('Unknown model detail')
            data['subjects'][index][key] = value
        elif scope == 'position':
            axes = {'horizontal': HORIZONTAL_POSITIONS, 'depth': ('front', 'back'), 'vertical': ('upper', 'lower')}
            if key not in axes or value not in ('', *axes[key]):
                raise ValueError('Invalid position')
            if key == 'horizontal' and value and value not in horizontal_positions(count):
                raise ValueError('This horizontal position is not available for the selected model count')
            positions = [x for x in data['subjects'][index]['positions'] if x not in axes[key]]
            if value:
                positions.append(value)
            data['subjects'][index]['positions'] = positions
        else:
            if key != 'target':
                raise ValueError('Invalid gaze detail')
            while len(data['individual_gazes']) <= index:
                data['individual_gazes'].append({'actor': str(len(data['individual_gazes'])), 'target': ''})
            data['individual_gazes'][index] = {'actor': str(index), 'target': value}
    elif scope == 'action':
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < 2 or key not in ('actor', 'target', 'verb', 'limb', 'part'):
            raise ValueError('Invalid directional contact')
        while len(data['actions']) <= index:
            data['actions'].append({'actor': '', 'target': '', 'verb': '', 'limb': '', 'part': ''})
        data['actions'][index][key] = value
    else:
        raise ValueError('Invalid group detail')
    return validate(data)

# Slash-separated words in authored interaction text are choices, not literal
# combined captions. A backslash protects a literal slash (e.g. w\/o).
_VARIANT_WORD = r"[^\W_]+(?:[-'’][^\W_]+)*"
_VARIANT_RE = re.compile(r"(?<![\w/\\.])(" + _VARIANT_WORD + r"(?:[ \t]*/[ \t]*" + _VARIANT_WORD + r")+)(?![\w/])", re.UNICODE)


def slash_variant_groups(texts):
    """Collect distinct alternative sets, preserving repeated sets in one text.

    The same set at the same occurrence in different fields/snapshots shares a
    choice. This keeps a plate's caption and pose/performer wording consistent.
    """
    groups, seen = [], set()
    for text in texts:
        if not isinstance(text, str):
            continue
        occurrences = {}
        for match in _VARIANT_RE.finditer(text):
            options = tuple(part.strip() for part in match.group().split('/'))
            occurrence = occurrences.get(options, 0)
            occurrences[options] = occurrence + 1
            key = (options, occurrence)
            if key not in seen:
                seen.add(key)
                groups.append({'options': list(options), 'occurrence': occurrence, 'context': text})
    return groups


def resolve_slash_variants(text, choices):
    if not isinstance(text, str):
        return text
    occurrences = {}
    def replace(match):
        options = tuple(part.strip() for part in match.group().split('/'))
        occurrence = occurrences.get(options, 0)
        occurrences[options] = occurrence + 1
        return options[choices[(options, occurrence)]]
    return _VARIANT_RE.sub(replace, text).replace('\\/', '/')


def validate_slash_choices(groups, answers):
    if not groups:
        if answers not in (None, []):
            raise ValueError('Interaction alternatives changed; choose again')
        return {}
    if not isinstance(answers, list) or len(answers) != len(groups):
        raise ValueError('Choose an alternative for every slash-separated interaction')
    result = {}
    for item, answer in zip(groups, answers):
        if (not isinstance(answer, dict) or answer.get('options') != item['options']
                or answer.get('occurrence') != item['occurrence'] or answer.get('context') != item['context']
                or not isinstance(answer.get('choice'), int) or isinstance(answer['choice'], bool)
                or not 0 <= answer['choice'] < len(item['options'])):
            raise ValueError('Interaction alternatives changed; choose again')
        result[(tuple(item['options']), item['occurrence'])] = answer['choice']
    return result

# A comma-separated run of two or more quoted alternatives chooses a whole
# phrase. A lone quotation is ordinary text. Quotes inside alternatives can be
# written with single quotes; straight and typographic double quotes work.
_QUOTED_ITEM = r'(?:"[^"\n]+"|“[^”\n]+”)'
_QUOTED_RUN = re.compile(_QUOTED_ITEM + r'(?:\s*(?:,|;|\bor\b)\s*' + _QUOTED_ITEM + r')+', re.IGNORECASE)
_QUOTED_PART = re.compile(r'"([^"\n]+)"|“([^”\n]+)”')


def quoted_variant_groups(texts):
    groups, seen = [], set()
    for text in texts:
        if not isinstance(text, str):
            continue
        occurrences = {}
        for match in _QUOTED_RUN.finditer(text):
            options = tuple((m.group(1) or m.group(2)).strip() for m in _QUOTED_PART.finditer(match.group()))
            occurrence = occurrences.get(options, 0)
            occurrences[options] = occurrence + 1
            key = (options, occurrence)
            if key not in seen:
                seen.add(key)
                groups.append({'options': list(options), 'occurrence': occurrence, 'context': text, 'kind': 'sentence'})
    return groups


def resolve_quoted_variants(text, choices):
    if not isinstance(text, str):
        return text
    occurrences = {}
    def replace(match):
        options = tuple((m.group(1) or m.group(2)).strip() for m in _QUOTED_PART.finditer(match.group()))
        occurrence = occurrences.get(options, 0)
        occurrences[options] = occurrence + 1
        return options[choices[(options, occurrence)]]
    return _QUOTED_RUN.sub(replace, text)

# Version 2 custom actions are compiled at application time and stored as
# independent text snapshots. The legacy model_action_caption stays untouched.
_PLURAL_NOUNS = set('hands arms legs hips shoulders thighs knees feet ankles wrists elbows fingers eyes lips cheeks ears backs waists teeth'.split())


def _indefinite_article(word):
    word = word.lower()
    if word.startswith(('hour', 'honest', 'honour', 'heir')):
        return 'an'
    if word.startswith(('uni', 'eu', 'one')):
        return 'a'
    return 'an' if word[:1] in 'aeiou' else 'a'


def adapt_v2_each(text):
    text = re.sub(r'\bboth\s+her\s+', 'both ', text, flags=re.I)
    text = re.sub(r'\bher\s+own\s+', 'their own ', text, flags=re.I)
    def adapt(match):
        word = match.group(1)
        plural = word.lower() in _PLURAL_NOUNS or (word.lower().endswith('s') and not word.lower().endswith('ss'))
        return ('their ' if plural else _indefinite_article(word) + ' ') + word
    return re.sub(r'\bher\s+([A-Za-z]+)\b', adapt, text, flags=re.I)


# Conservative common-noun support; unusual or ambiguous phrases can use a
# manually authored multiple-model override instead of relying on guessing.
_POSSESSIVE_NOUNS = {
    'dress':'dresses', 'skirt':'skirts', 'shirt':'shirts', 'blouse':'blouses',
    'shoe':'shoes', 'boot':'boots', 'coat':'coats', 'jacket':'jackets',
    'hat':'hats', 'sock':'socks', 'glove':'gloves', 'sleeve':'sleeves', 'stocking':'stockings',
    'arm':'arms', 'hand':'hands', 'leg':'legs', 'foot':'feet', 'hip':'hips',
    'shoulder':'shoulders', 'thigh':'thighs', 'knee':'knees', 'waist':'waists',
    'ankle':'ankles', 'wrist':'wrists', 'elbow':'elbows', 'finger':'fingers', 'toe':'toes', 'eye':'eyes',
    'ear':'ears', 'cheek':'cheeks', 'lip':'lips', 'back':'backs', 'head':'heads',
    'face':'faces', 'neck':'necks', 'body':'bodies', 'breast':'breasts',
    'bag':'bags', 'scarf':'scarves', 'glass':'glasses', 'box':'boxes',
    'hair':'hair', 'clothing':'clothing', 'skin':'skin', 'makeup':'makeup',
    'clothes':'clothes', 'pants':'pants', 'jeans':'jeans', 'trousers':'trousers',
}
_POSSESSIVE_MODIFIERS = set('own left right near far upper lower front back red blue green black white sheer short long loose tight bare raised open closed'.split())


def adapt_v2_possessive(text):
    """Use their and pluralise recognised nouns without guessing unknown words."""
    modifiers = '|'.join(sorted(_POSSESSIVE_MODIFIERS, key=len, reverse=True))
    pattern = re.compile(r'\b(her|his|their)\s+((?:(?:' + modifiers + r')\s+)*)([A-Za-z]+)\b', re.I)
    def replace(match):
        word = match.group(3)
        plural = _POSSESSIVE_NOUNS.get(word.lower(), word)
        if word[0].isupper(): plural = plural.capitalize()
        pronoun = 'Their' if match.group(1)[0].isupper() else 'their'
        return pronoun + ' ' + match.group(2) + plural
    return pattern.sub(replace, text)


def v2_action_form(template, mode, count, performers):
    """Select the active form before resolving its quoted/word choices."""
    if mode not in ('one', 'two') or (mode == 'two' and not template.get('hasMultiplicity')):
        raise ValueError('Invalid action form')
    text = template.get('actionText2' if mode == 'two' else 'actionText1', '')
    override = template.get('pluralText2' if mode == 'two' else 'pluralText1', '')
    scope = template.get('actorScope')
    if scope == 'per_model' and isinstance(performers, dict):
        selected = performers.get('mode')
        number = count if selected == 'all' else len(performers.get('positions', [])) if selected == 'positions' and isinstance(performers.get('positions'), list) else performers.get('count') if selected == 'count' else None
        if isinstance(number, int) and not isinstance(number, bool) and number > 1 and isinstance(override, str) and override.strip():
            return override.strip(), True
    return text, False


def resolve_v2_variants(text, quoted_answers=None, word_answers=None, sample=False):
    """Inspect and resolve choices, with optional first-option preview defaults."""
    quoted = quoted_variant_groups([text])
    def choices_for(groups, answers):
        if sample and answers is None:
            answers = [0] * len(groups)
        if not isinstance(answers, list) or len(answers) != len(groups):
            raise ValueError('Choose every alternative before applying')
        for item, choice in zip(groups, answers):
            if not isinstance(choice, int) or isinstance(choice, bool) or not 0 <= choice < len(item['options']):
                raise ValueError('Choose a valid alternative')
        return {(tuple(item['options']), item['occurrence']): choice for item, choice in zip(groups, answers)}
    qchoices = choices_for(quoted, quoted_answers)
    selected = resolve_quoted_variants(text, qchoices)
    words = slash_variant_groups([selected])
    wchoices = choices_for(words, word_answers)
    return {'quote_groups': quoted, 'word_groups': words, 'resolved': resolve_slash_variants(selected, wchoices)}


def compile_v2_action(phrase, actor_scope, count, performers=None, target='each_other', possessive=False, verbatim_multiple=False):
    """Compile a resolved action; used by both editor/apply previews and save."""
    if not isinstance(count, int) or isinstance(count, bool) or not 2 <= count <= 12:
        raise ValueError('Invalid group size')
    if actor_scope == 'together':
        return phrase
    if actor_scope == 'per_model' and isinstance(phrase, str) and not phrase.strip():
        return ''
    if actor_scope != 'per_model' or not isinstance(performers, dict):
        raise ValueError('Choose who performs the action')
    mode = performers.get('mode')
    if count >= 4:
        if mode == 'all': number = count
        elif mode == 'count': number = performers.get('count')
        else: raise ValueError('Choose how many models perform the action')
        if not isinstance(number, int) or isinstance(number, bool) or not 1 <= number <= count:
            raise ValueError('Choose a valid number of performers')
        if number == 1: prefix = 'with one of the models'
        elif number == count: prefix = 'with all models each'
        else: prefix = 'with ' + {2:'two', 3:'three', 4:'four', 5:'five', 6:'six', 7:'seven', 8:'eight', 9:'nine', 10:'ten', 11:'eleven'}.get(number, str(number)) + ' of the models each'
    elif mode == 'all':
        number = count
        prefix = 'with both models each' if count == 2 else 'with all three models each'
    elif mode == 'positions':
        axis, positions = performers.get('axis'), performers.get('positions')
        if axis not in MALE_POSITION_AXES or not isinstance(positions, list) or not positions or len(set(positions)) != len(positions):
            raise ValueError('Choose the acting models')
        allowed = MALE_POSITION_AXES[axis] if count == 3 else (MALE_POSITION_AXES[axis][0], MALE_POSITION_AXES[axis][2])
        if any(p not in allowed for p in positions) or len(positions) > count:
            raise ValueError('Choose valid acting positions')
        positions = [p for p in allowed if p in positions]
        number = len(positions)
        if number == count:
            prefix = 'with both models each' if count == 2 else 'with all three models each'
        else:
            descriptions = {'left':'on the left', 'right':'on the right', 'middle':'in the middle',
                            'front':'closest to the camera', 'back':'farthest from the camera', 'upper':'at the top', 'lower':'at the bottom'}
            parts = [descriptions[p] for p in positions]
            if axis == 'left_right' and positions == ['left', 'right']: parts = ['on the left', 'right']
            prefix = 'with the model' + ('s' if number > 1 else '') + ' ' + _join(parts) + (' each' if number > 1 else '')
    else:
        raise ValueError('Choose the acting models')
    if target not in ('each_other', 'left', 'middle', 'right') or count < 3 and target != 'each_other':
        raise ValueError('Choose a valid target model')
    if target != 'each_other':
        target_possessive = {'left':"the left model's", 'middle':"the center model's", 'right':"the right model's"}[target]
        noun = {'left':'the model on the left', 'middle':'the model in the middle', 'right':'the model on the right'}[target]
        phrase = re.sub(r"\bthe other model['’]s\b", lambda _: target_possessive, phrase, flags=re.I)
        phrase = re.sub(r'\bthe other model\b', lambda _: noun, phrase, flags=re.I)
    if number > 1 and not verbatim_multiple:
        phrase = adapt_v2_possessive(phrase) if possessive else adapt_v2_each(phrase)
    return prefix + ' ' + phrase
