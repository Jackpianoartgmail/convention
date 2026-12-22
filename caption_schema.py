"""Caption field names and the training-label parser shared by the suggester.

The prediction vocabulary may also contain older or external field names. Those
are retained during training; only known or unambiguous matches are routed into
CaptionX's template.
"""
import difflib
import re
import suggestion_tiers

SINGLE_FIELDS = ('POSE DESCRIPTION', 'ACTION', 'LEG CONFIGURATION', 'TORSO ORIENTATION',
                 'PELVIS ORIENTATION', 'CAMERA DETAILS', 'COMPOSITION')
GROUP_FIELDS = ('POSE DESCRIPTION', 'SPATIAL ARRANGEMENT', 'INTERACTION',
                'CAMERA DETAILS', 'COMPOSITION')
EXTRA_FIELDS = ('RACE / PHENOTYPE', 'BEAUTY / APPEARANCE', 'LOWER ANATOMY DETAIL', 'CLOTHING', 'PHOTO HARDWARE', 'SHOOT TYPE')
CAPTION_FIELDS = tuple(dict.fromkeys(SINGLE_FIELDS + GROUP_FIELDS + EXTRA_FIELDS))
LEGACY_FIELDS = ('FRAMING', 'ARM POSITION', 'HAND POSITION', 'HEAD ORIENTATION',
                 'GAZE', 'EXPRESSION')
# Explicit legacy aliases are safe for the caption-template field, not a claim
# that an arbitrary predicted phrase is an existing structured workflow choice.
ALIASES = {'FRAMING': 'COMPOSITION', 'ARM POSITION': 'POSE DESCRIPTION',
           'HAND POSITION': 'POSE DESCRIPTION', 'HEAD ORIENTATION': 'POSE DESCRIPTION'}
PARSER_VERSION = 3
POSE_FIELDS = frozenset(('POSE DESCRIPTION', 'ACTION', 'LEG CONFIGURATION', 'TORSO ORIENTATION', 'PELVIS ORIENTATION'))


def fields_for_state(state):
    return (GROUP_FIELDS if state.get('group_mode') else SINGLE_FIELDS) + EXTRA_FIELDS


def normalize_value(value):
    return re.sub(r'\s+', ' ', value.strip().lower().rstrip('.'))


def _normalized_name(value):
    return re.sub(r'[^A-Z0-9]+', ' ', value.upper()).strip()


def match_field(name, fields=CAPTION_FIELDS):
    """Map recognized names and conservative spelling variants, never values."""
    if not isinstance(name, str):
        return None
    normalized = _normalized_name(name)
    options = {_normalized_name(key): key for key in fields}
    for alias, target in ALIASES.items():
        if target in fields:
            options[_normalized_name(alias)] = target
    if normalized in options:
        return options[normalized]
    # A close typo must also be unambiguous. Don't route unrelated headers to a
    # field simply because they share one generic word.
    scores = sorted(((difflib.SequenceMatcher(None, normalized, key).ratio(), target)
                     for key, target in options.items()), reverse=True)
    if not scores or scores[0][0] < 0.88:
        return None
    best = scores[0][1]
    if any(score >= scores[0][0] - 0.04 and target != best for score, target in scores[1:]):
        return None
    return best


# Known headers can occur on the same line in older files. Additional unknown
# ALL-CAPS headers are recognized at line starts so they don't get swallowed
# into a preceding module. Do not treat ordinary colon-bearing prose as headers.
_known = sorted(CAPTION_FIELDS + LEGACY_FIELDS, key=len, reverse=True)
# Give only known names case-insensitive matching; unknown header detection stays
# uppercase, avoiding incidental prose such as "Note: ...".
MODULE_RE = re.compile(r'(?<![A-Za-z0-9_/])(?P<known>(?i:' + '|'.join(re.escape(x) for x in _known) + r'))[ \t]*:[ \t]*'
                       r'|(?m:^[ \t]*(?P<unknown>[A-Z][A-Z0-9 /_-]{1,60}):[ \t]*)')


def parse_tags(raw):
    tags = set()
    matches = list(MODULE_RE.finditer(raw))
    if matches:
        for i, match in enumerate(matches):
            module = (match.group('known') or match.group('unknown')).upper().strip()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(raw)
            value = normalize_value(raw[match.end():end])
            if value:
                for clause in re.split(r'[;|]|(?<=\.)\s+', value):
                    clause = normalize_value(clause)
                    if clause:
                        tags.add(f'{module}: {clause}')
    else:
        for part in (raw.split(',') if ',' in raw else raw.splitlines()):
            part = part.strip().lower()
            if part:
                tags.add(part)
    return sorted(tags)


def read_tags(txt_path):
    with open(txt_path, encoding='utf-8', errors='ignore') as file:
        return parse_tags(file.read())


def route_predictions(results, is_group=False):
    """Route ranked tags without fusing scores; discard unreliable pose fields."""
    fields = fields_for_state({'group_mode': is_group})
    routed = {field: [] for field in fields}
    for source, pairs in (results or {}).items():
        if source not in ('pose', 'dino', 'siglip') or not isinstance(pairs, list):
            continue
        for pair in pairs:
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                continue
            tag, score = pair
            if not isinstance(tag, str) or ':' not in tag or isinstance(score, bool) or not isinstance(score, (float, int)):
                continue
            name, value = tag.split(':', 1)
            field = match_field(name, fields)
            value = value.strip()
            if (not field or not value or len(value) > 2000 or any(ord(c) < 32 or ord(c) == 127 for c in value)
                    or not 0 <= score <= 1 or (source == 'pose' and (is_group or field not in POSE_FIELDS))):
                continue
            routed[field].append({'text': value, 'score': float(score), 'source': source, 'tag': tag})
    for entries in routed.values():
        entries.sort(key=lambda item: -item['score'])
    return routed


def exclusive_choices(field, text):
    """Identify only known mutually-exclusive choices in a predicted phrase.

    The value for each key is the choice, not the whole caption field. Unknown
    or ambiguous phrases deliberately have no group; they remain selectable.
    """
    if not isinstance(text, str):
        return {}
    value = normalize_value(text)
    found = {}
    if field == 'BEAUTY / APPEARANCE':
        import appearance
        # Match complete caption clauses, not incidental words ("young" in
        # "young woman" or "unattractive" in "unattractive breasts").
        clauses = [part.strip(' .') for part in re.split(r'[,;|]', value)]
        for group in appearance.GROUPS:
            if not group.get('single'):
                continue
            hits = set()
            for option in group['options']:
                term = normalize_value(option)
                if any(clause == term or clause.startswith(term + ' with ') for clause in clauses):
                    hits.add(term)
            if group['id'] == 'bust':
                # "Nice medium bust" still states a size.
                hits.update(clause.removeprefix('nice ') for clause in clauses
                            if clause.startswith('nice ') and clause.removeprefix('nice ') in
                            {normalize_value(option) for option in group['options']})
            if group['id'] == 'breasts':
                # The compiler joins size, quality, shape and modifiers into
                # e.g. "full teardrop-shaped upturned breasts". Restrict the
                # grammar to the app's own adjectives, not arbitrary prose.
                adjectives = ('perfect', 'nice', 'below-average', 'unattractive',
                              'small', 'medium', 'full', 'large', 'big', 'round',
                              'perky', 'teardrop-shaped', 'conical', 'saggy',
                              'upturned', 'close-set', 'side-set', 'fake')
                words = '|'.join(map(re.escape, adjectives))
                for clause in clauses:
                    match = re.match(r'^((?:(?:' + words + r')\s+)+)breasts(?:$| with )', clause)
                    if match:
                        sizes = [word for word in match.group(1).split() if word in ('small', 'medium', 'full', 'large', 'big')]
                        hits.update(('large' if word == 'big' else word) + ' breasts' for word in sizes)
            if len(hits) == 1:
                found['beauty:' + group['id']] = next(iter(hits))
    elif field == 'RACE / PHENOTYPE':
        import appearance
        for race in appearance.RACES:
            term = normalize_value(race)
            if value == term or value.startswith(term + ' with '):
                found['race:phenotype'] = term
                break
    elif field in ('PHOTO HARDWARE', 'SHOOT TYPE'):
        import production
        node = production.HARDWARE if field == 'PHOTO HARDWARE' else production.SHOOT
        for option in production.NODES[node]['options']:
            if value in (normalize_value(option['label']), normalize_value(option.get('caption', option['label']))):
                found['production:' + node] = option['id']
                break
    elif field == 'PELVIS ORIENTATION':
        # These are complete choices from the single-choice pelvis node.
        sagittal = (r'neutral|upright|rolled forward|tilted forward|tilted backward|'
                    r'pitched forward|pitched backward|pitched downward|sharply pitched downward|'
                    r'horizontal, facing upward|horizontal, facing downward|'
                    r'horizontal, fully on its side|horizontal, slightly rotated to the side')
        suffix = r'(?: and cocked|, hiked to the side|, (?:(?:slightly|moderately|sharply|mildly|strongly) )?tilted to the side)?'
        if re.fullmatch(r'(?:' + sagittal + r')' + suffix, value):
            found['pelvis:orientation'] = value
    elif field == 'COMPOSITION':
        # These are separate workflow choices even when compiled together.
        framing = re.match(r'^(full-body|ankle-up|knee-up|thigh-up|hip-up|waist-up|chest-up|foreshortened|ankle-cropped|knee-cropped|thigh-cropped|hip-cropped|waist-cropped|chest-cropped) framing(?:$| with | at )', value)
        if framing:
            found['composition:framing'] = framing.group(1)
        placement = re.search(r'\b(?:(?:the )?model (?:is )?)(centered|off-center to the (?:top-left|top-right|bottom-left|bottom-right|left|right|top|bottom))\b', value)
        if placement:
            found['composition:placement'] = placement.group(1)
        tilt = re.search(r'\b(?:(mild|strong) )?dutch angle (counterclockwise|clockwise)\b', value)
        if tilt:
            found['composition:tilt-direction'] = tilt.group(2)
            found['composition:tilt-strength'] = tilt.group(1) or 'normal'
    elif field == 'LEG CONFIGURATION':
        knee = re.search(r'\b(?:the (?:left|right|near|far|upper|lower) leg|one leg) is bent at the knee, with the thigh angled forward and inward across the midline and the knee (partially|moderately|fully) overlapping the other knee\b', value)
        if knee and not re.search(r'\b(?:no|not|without)\b', value):
            found['legs:knee-cross-overlap'] = knee.group(0)
        widths = set()
        for match in re.finditer(r'\blegs\s+(?:(?:are|were)\s+)?(?:(held|kept)\s+)?(together|at hip width|spread (?:slightly|moderately|wide) apart|(?:slightly|moderately|wide) apart)\b', value):
            before = value[max(0, match.start() - 20):match.start()]
            if re.search(r'\b(?:no|not|without)\s+$', before):
                continue
            desc = match.group(2)
            widths.add('together' if desc == 'together' else 'hip' if desc == 'at hip width' else
                       'slight' if 'slightly' in desc else 'moderate' if 'moderately' in desc else 'wide')
        if len(widths) == 1:
            found['legs:width'] = next(iter(widths))
        shifts = {}
        for match in re.finditer(r'\b(left|right|near|far)\s+(leg|thigh)\s+(?:is\s+)?shifted\s+(?:(slightly|moderately|wide)\s+)?outward\b', value):
            before = value[max(0, match.start() - 20):match.start()]
            if re.search(r'\b(?:no|not|without)\s+$', before):
                continue
            key = 'shift:' + match.group(1) + ':' + match.group(2)
            shifts.setdefault(key, set()).add(match.group(3) or 'outward')
        found.update({key: next(iter(values)) for key, values in shifts.items() if len(values) == 1})
    return found


def overlapping_suggestion_phrases(first, second):
    """Detect exact whole-phrase extensions, not paraphrases or shared themes.

    These are redundant full caption suggestions rather than mutually exclusive
    properties. Callers must still confirm before replacing an entire phrase.
    Short fragments are excluded because they commonly combine with other tags.
    """
    if not isinstance(first, str) or not isinstance(second, str):
        return False
    first, second = normalize_value(first), normalize_value(second)
    shorter, longer = sorted((first, second), key=len)
    if len(shorter) < 12 or len(shorter.split()) < 3 or not longer.startswith(shorter):
        return False
    suffix = longer[len(shorter):]
    return bool(suffix and suffix[0] in ' ,;:' and suffix.strip(' ,;:'))


def suggestions_conflict(field, first, second):
    if overlapping_suggestion_phrases(first, second) or suggestion_tiers.conflict(field, first, second) or suggestion_tiers.recorded_conflict(first, second):
        return True
    chosen, other = exclusive_choices(field, first), exclusive_choices(field, second)
    return any(key in other and other[key] != value for key, value in chosen.items())


_SIDE_SWAP = {'left': 'right', 'right': 'left', 'near': 'far', 'far': 'near', 'upper': 'lower', 'lower': 'upper'}
_SIDE_AXIS = {'left': 'left_right', 'right': 'left_right', 'near': 'near_far', 'far': 'near_far',
              'upper': 'upper_lower', 'lower': 'upper_lower'}
_SIDE_FAMILY = {
    **dict.fromkeys(('leg', 'thigh', 'knee', 'foot', 'ankle', 'shin', 'calf', 'hip'), 'leg'),
    **dict.fromkeys(('arm', 'hand', 'wrist', 'elbow', 'shoulder'), 'arm'),
    **dict.fromkeys(('breast', 'nipple'), 'chest'),
}
_SIDED_PART = re.compile(r'\b(left|right|near|far|upper|lower)(\s+)(leg|thigh|knee|foot|ankle|shin|calf|hip|arm|hand|wrist|elbow|shoulder|breast|nipple)(?![\w-])', re.I)


def flip_sided_phrase(text, state=None):
    """Flip explicit body-side references within a single unambiguous phrase.

    Return None for prose we cannot safely flip. Never translate between camera
    axes or alter unrelated spatial directions. For upper/lower leg wording,
    require a position/action: e.g. 'upper thigh shifted', not an anatomical
    region like 'upper thigh has a tattoo'.
    """
    if not isinstance(text, str):
        return None
    matches = list(_SIDED_PART.finditer(text))
    if not matches:
        return None
    # In group captions, multiple sided references can belong to different
    # people. Do not silently mirror several subjects as if they were one.
    if state is not None and state.get('group_mode') and len(matches) > 1:
        return None
    axes = {_SIDE_AXIS[m.group(1).lower()] for m in matches}
    families = {_SIDE_FAMILY[m.group(3).lower()] for m in matches}
    if len(axes) != 1 or len(families) != 1:
        return None
    axis = next(iter(axes))
    if state is not None and any(m.group(3).lower() == 'nipple' for m in matches):
        # Nipple positions follow the same camera-derived pair used by the
        # actual appearance controls; never invent or reinterpret an axis.
        import trees
        allowed = set(trees.get_leg_pair_labels(state)) if state.get('camera_azimuth') else set()
        pair = {'left_right': {'left', 'right'}, 'near_far': {'near', 'far'}, 'upper_lower': {'upper', 'lower'}}[axis]
        if allowed != pair:
            return None
    # A bare side word may describe a direction or a different entity. Do not
    # turn a mixed or ambiguous phrase into a contradictory caption.
    axis_words = {'left_right': r'left|right', 'near_far': r'near|far', 'upper_lower': r'upper|lower'}[axis]
    recognized = {m.span(1) for m in matches}
    if any(m.span() not in recognized for m in re.finditer(r'\b(?:' + axis_words + r')\b', text, re.I)):
        return None
    if axis == 'upper_lower':
        for match in matches:
            part = match.group(3).lower()
            if part == 'nipple':
                continue  # upper/lower nipple is an explicit paired choice
            if part not in ('leg', 'thigh', 'knee', 'foot'):
                return None
            suffix = text[match.end():]
            if not re.match(r'\s+(?:is\s+)?(?:shifted|bent|angled|lifted|raised|extended|straight|vertical|crossed|stepped|propped|squeezed|positioned)\b', suffix, re.I):
                return None
    def replace(match):
        original = match.group(1)
        opposite = _SIDE_SWAP[original.lower()]
        if original.isupper(): opposite = opposite.upper()
        elif original[0].isupper(): opposite = opposite.capitalize()
        return opposite + match.group(2) + match.group(3)
    return _SIDED_PART.sub(replace, text)
