"""Count-neutral plates for otherwise identical unilateral/bilateral actions.

Original options remain available for replay. A selected plate snapshots both
variants, so a later edit to a custom target cannot alter a pending choice.
"""
import copy
import json
import re

COUNT_PREFIX = 'limb_count__'
KEY_PREFIX = '_limb_count_choice_'

# Only syntactically explicit limb subjects are grouped. This deliberately
# excludes poses whose bilateral mechanics (crossed arms, etc.) are different.
SUBJECT = re.compile(r'\b(?:(one|both|the) (hand|hands|arm|arms|elbow|elbows|forearm|forearms))\b', re.I)
PLURAL = {'hand': 'hands', 'arm': 'arms', 'elbow': 'elbows', 'forearm': 'forearms', 'thigh': 'thighs'}
SINGULAR = {v: k for k, v in PLURAL.items()}
TARGETS = {'hips': 'hip', 'thighs': 'thigh', 'knees': 'knee', 'shins': 'shin',
           'ankles': 'ankle', 'feet': 'foot', 'legs': 'leg'}


def key(node_id):
    return KEY_PREFIX + node_id


def _subject(updates):
    matches = []
    for value in updates.values():
        if not isinstance(value, str):
            continue
        matches += list(SUBJECT.finditer(value))
    if len(matches) != 1:
        return None
    m = matches[0]
    unit = SINGULAR.get(m.group(2).lower(), m.group(2).lower())
    if m.group(1).lower() == 'one' and m.group(2).lower() == unit:
        return unit, 'one'
    if m.group(1).lower() in ('the', 'both') and m.group(2).lower() == PLURAL[unit]:
        return unit, 'both'
    return None


def _normalize(s):
    s = SUBJECT.sub(lambda m: '{' + SINGULAR.get(m.group(2).lower(), m.group(2).lower()) + '}', s)
    for plural, singular in TARGETS.items():
        s = re.sub(r'\bthe ' + plural + r'\b', 'the ' + singular, s, flags=re.I)
    return s


def _signature(opt):
    # Missing and false unseen_support are equivalent in old arm plates.
    updates = dict(opt.get('updates', {}))
    if updates.get('unseen_support') is False:
        updates.pop('unseen_support')
    # Source IDs track the actual original option for the surface editor,
    # but do not describe a different action.
    updates = {k: v for k, v in updates.items() if not k.startswith('_surface_source_')}
    return json.dumps({k: _normalize(v) if isinstance(v, str) else v for k, v in updates.items()},
                      sort_keys=True, ensure_ascii=False)


def _make_missing_arm_variants(node_id, options):
    """Make generic brace/prop variants available in both counts.

    Do not infer a one-arm version of inherently bilateral actions like arms
    crossed or pushing breasts together.
    """
    if node_id not in ('arm_configuration', 'arm_limb_holding', 'sitting_rear_brace', 'lying_on_side_archetype', 'lying_on_stomach_archetype',
                       'kneeling_archetype', 'crouching_archetype'):
        return options
    result = list(options)
    existing = {(_signature(o), _subject(o.get('updates', {}))) for o in result}
    for opt in options:
        if opt['id'] in ('custom_grab_one_hand', 'custom_grab_both_hands'):
            continue
        subject = _subject(opt.get('updates', {}))
        if not subject:
            continue
        unit, count = subject
        values = ' '.join(v for v in opt.get('updates', {}).values() if isinstance(v, str))
        # Two different limb actions are not a count variant of either action.
        if re.search(r'\b(?:the other|other) (?:hand|arm|elbow|forearm)\b', values, re.I):
            continue
        allowed = r'\b(braced|propped up|leaning forward on)\b'
        if node_id in ('arm_configuration', 'arm_limb_holding'):
            allowed = r'\b(braced|propped up|leaning forward on|resting on|holding|wrapped around|extended toward|raised overhead|behind the head)\b'
        if not re.search(allowed, values):
            continue
        opposite = 'both' if count == 'one' else 'one'
        if (_signature(opt), (unit, opposite)) in existing:
            continue
        old = re.compile(r'\b(?:one|both|the) ' + (unit if count == 'one' else PLURAL[unit]) + r'\b', re.I)
        replacement = 'one ' + unit if opposite == 'one' else 'the ' + PLURAL[unit]
        made = copy.deepcopy(opt)
        made['id'] = 'count_generated_' + opposite + '__' + opt['id']
        made['label'] = old.sub(replacement, made['label'], count=1)
        made['updates'] = {k: old.sub(replacement, v, count=1) if isinstance(v, str) else v
                           for k, v in made.get('updates', {}).items()}
        # One hand braced on a body part uses the singular target.
        if opposite == 'one':
            for plural, singular in TARGETS.items():
                pattern = r'\bthe ' + plural + r'\b'
                made['label'] = re.sub(pattern, 'the ' + singular, made['label'], flags=re.I)
                made['updates'] = {k: re.sub(pattern, 'the ' + singular, v, flags=re.I)
                                   if isinstance(v, str) else v for k, v in made['updates'].items()}
        result.append(made)
        existing.add((_signature(made), (unit, opposite)))
    return result


def groups(node_id, options):
    options = _make_missing_arm_variants(node_id, options)
    indexed = {}
    for opt in options:
        # Free-text grabbing targets may themselves contain limb names; they
        # are opaque text, not a second count-bearing subject.
        if opt['id'] in ('custom_grab_one_hand', 'custom_grab_both_hands'):
            continue
        subject = _subject(opt.get('updates', {}))
        if subject:
            unit, count = subject
            indexed.setdefault((unit, _signature(opt)), {}).setdefault(count, opt)
    pairs = []
    for (unit, _), variants in indexed.items():
        if set(variants) == {'one', 'both'}:
            one, both = variants['one'], variants['both']
            label = both['label']
            label = SUBJECT.sub(lambda m: unit + ' / ' + PLURAL[unit], label, count=1)
            # If the corresponding target changes number, keep the plate
            # count-neutral there as well (e.g. knee / knees).
            for plural, singular in TARGETS.items():
                if re.search(r'\bthe ' + singular + r'\b', one['label'], re.I):
                    label = re.sub(r'\bthe ' + plural + r'\b', 'the ' + singular + ' / ' + plural, label, flags=re.I)
            pairs.append({'id': 'limb_count_group__' + both['id'], 'unit': unit, 'label': label,
                          'one': one, 'both': both})
    if node_id == 'arm_limb_holding':
        by_id = {o['id']: o for o in options}
        one, both = by_id.get('custom_grab_one_hand'), by_id.get('custom_grab_both_hands')
        if one and both:
            label = both['label'].replace('both hands', 'hand / hands', 1)
            pairs.append({'id': 'limb_count_group__custom_grab_both_hands', 'unit': 'hand',
                          'label': label, 'one': one, 'both': both})
    if node_id == 'standing_generic_detail':
        indexed_ids = {o['id']: o for o in options}
        one = indexed_ids.get('generic_detail_forward')
        both = indexed_ids.get('generic_detail_both_forward')
        if one and both:
            pairs.append({'id': 'limb_count_group__generic_detail_both_forward', 'unit': 'thigh',
                          'label': 'Thigh / thighs angled forward (knee bend unspecified)',
                          'one': one, 'both': both})
    return options, pairs
