"""Conditional caption co-occurrence; no image vectors or automatic locking.

Uses explicitly registered caption snapshots. Each lock is matched to the
nearest recorded phrase in its field; exact matches win. For pose-to-leg
correlations, an unambiguous main pose can match across appended details.
Alternatives are grouped by conservative degree/side substitutions.
"""
from collections import Counter, defaultdict, deque
from difflib import SequenceMatcher
from functools import lru_cache
from fractions import Fraction
import re
import caption_schema
import learning_pool
import suggestion_tiers

# These fields can still be locked or suggested by image models; only lexical
# destination suggestions are suppressed.
LEXICAL_EXCLUDED_DESTINATIONS = frozenset({'RACE / PHENOTYPE'})
MAX_GROUPS_PER_FIELD = 12
MAX_OPTIONS = 30
# Inclusive co-occurrence cutoff: 2/5 == 40%, without floating-point rounding.
MIN_SUPPORT_NUMERATOR = 2
MIN_SUPPORT_DENOMINATOR = 5
MAX_GROUP_KEYS = 20000
MAX_OPTION_KEYS = 100000
_DEGREE = re.compile(r'\b(?:partial(?:ly)?|moderate(?:ly)?|full(?:y)?|slight(?:ly)?|mild(?:ly)?|strong(?:ly)?|sharp(?:ly)?|wide(?:ly)?|deep(?:ly)?)\b', re.I)
_SIDE = re.compile(r'\b(?:left|right|near|far|upper|lower)\b', re.I)


def _group_key(text, field=None):
    value = caption_schema.normalize_value(text)
    if field == 'COMPOSITION':
        placements = [match for match in suggestion_tiers.matches(field, value) if match[0] == 'composition-placement']
        if len(placements) == 1: return placements[0][3]
    # Do not merge captions that vary in multiple independent degrees.
    if len(list(_DEGREE.finditer(value))) != 1:
        return value
    return _SIDE.sub('{side}', _DEGREE.sub('{degree}', value))


def _tier(text, field=None):
    if field == 'COMPOSITION':
        placements = [match for match in suggestion_tiers.matches(field, text) if match[0] == 'composition-placement']
        if len(placements) == 1: return placements[0][2]
    matches = list(_DEGREE.finditer(text))
    if len(matches) != 1: return None
    word = matches[0].group().lower()
    for prefix in ('partial', 'moderate', 'full', 'slight', 'mild', 'strong', 'sharp', 'wide', 'deep'):
        if word.startswith(prefix): return prefix
    return None


def _tags(raw, is_group):
    fields = caption_schema.fields_for_state({'group_mode':is_group})
    result = set()
    for tag in raw:
        if ':' not in tag: continue
        name, text = tag.split(':', 1)
        field = caption_schema.match_field(name, fields)
        text = caption_schema.normalize_value(text)
        if field and text and len(text) <= 2000 and not any(ord(c) < 32 or ord(c) == 127 for c in text):
            result.add((field, text))
    return result


def _match_text(text):
    # Treat hyphen/spacing differences in phrases such as knee-cross as
    # spelling differences, not distinct concepts. Keep all other words.
    return re.sub(r'\s+', ' ', re.sub(r'[-‐‑‒–—]+', ' ', text)).strip()


# A structural boundary, not a list of excluded activities. Only the complete
# "... pose" head with an optional attached "with/while" clause is projected.
# Other punctuation, qualifiers after "pose", negation or multiple pose
# references are ambiguous and retain the existing whole-phrase behaviour.
_MAIN_POSE = re.compile(
    r'^(?P<main>[^,;:.!?()]{3,250}?\bpose)(?P<suffix>(?:(?:\s*,\s*|\s+)(?:with|while)\s+.+)?)$',
    re.I,
)
# Do not discard an adjunct that itself describes leg geometry. This protects
# relevant evidence rather than maintaining a list of irrelevant activities.
_LEG_DETAIL = re.compile(r'\b(?:legs?|thighs?|knees?|shins?|ankles?|feet|foot|hips?|pelvis)\b', re.I)


@lru_cache(maxsize=8192)
def _main_pose(text):
    text = caption_schema.normalize_value(text)
    if re.search(r'\b(?:no|not|without)\b', text, re.I): return None
    match = _MAIN_POSE.fullmatch(text)
    if not match or len(re.findall(r'\bpose\b', text, re.I)) != 1: return None
    if _LEG_DETAIL.search(match.group('suffix')): return None
    return caption_schema.normalize_value(match.group('main'))


def correlate(locks, is_group=False, excluded_path=None, excluded_digest=None):
    """Nearest recorded trigger per lock, then conditional document counts.

    Two passes over one SQLite snapshot avoid retaining all caption text in RAM.
    The full-phrase denominator uses one selected recorded trigger. For
    pose-to-leg groups with a recognizable main pose, the denominator instead
    includes each caption with that exact normalized main pose, once.
    """
    wanted = {(field, caption_schema.normalize_value(e['text']))
              for field, entries in locks.items() if field in caption_schema.fields_for_state({'group_mode':is_group}) and isinstance(entries, list)
              for e in entries if isinstance(e, dict) and isinstance(e.get('text'), str) and e['text'].strip()}
    if not wanted: return {'groups':[], 'examples':0, 'basis':'registered caption snapshots'}
    if len(wanted) > 25: raise ValueError('Too many locked phrases for lexical correlation (maximum 25)')
    by_field = defaultdict(list)
    for field, value in sorted(wanted): by_field[field].append((field, value))
    @lru_cache(maxsize=8192)
    def similarity(a, b):
        a, b = _match_text(a), _match_text(b)
        if a == b: return 1.0
        # Long clauses are bounded to keep fuzzy matching responsive. The
        # unseen suffix cannot be claimed as a 100% text match.
        ratio = SequenceMatcher(None, a[:600], b[:600], autojunk=False).ratio()
        return ratio * min(600, max(len(a), len(b))) / max(len(a), len(b))
    # This additional exact main-pose search applies only to pose → leg; all
    # other destination fields continue to use the original full-phrase match.
    pose_heads = {source: head for source in wanted if not is_group and source[0] == 'POSE DESCRIPTION'
                  for head in [_main_pose(source[1])] if head}
    by_head = defaultdict(list)
    for source, head in pose_heads.items(): by_head[_match_text(head)].append(source)
    best_scores = {source: (-1, -1.0) for source in wanted}
    tied = {source: Counter() for source in wanted}
    totals = Counter(); counts = defaultdict(Counter); group_counts = Counter(); pool_size = 0; option_keys = 0
    conn = learning_pool.connect()
    def documents():
        for path, digest, caption in conn.execute('SELECT path, digest, caption FROM examples'):
            if path == excluded_path or (excluded_digest and digest == excluded_digest): continue
            if not isinstance(caption, str) or not caption.strip(): continue
            raw = caption_schema.parse_tags(caption)
            has_group = any(tag.split(':',1)[0] in ('SPATIAL ARRANGEMENT','INTERACTION') for tag in raw if ':' in tag)
            if has_group == is_group: yield _tags(raw, is_group)
    try:
        conn.execute('BEGIN')
        for tags in documents():
            for field, text in tags:
                for source in by_field.get(field, ()):
                    # Once an exact spelling is present, no different phrase
                    # can outrank it, so avoid expensive fuzzy comparisons.
                    if best_scores[source][0] == 1 and source[1] != text: continue
                    score = (int(source[1] == text), similarity(source[1], text))
                    if score > best_scores[source]:
                        best_scores[source] = score; tied[source].clear()
                    if score == best_scores[source]:
                        if text not in tied[source] and len(tied[source]) >= MAX_GROUP_KEYS:
                            raise ValueError('Lexical matching exceeded its memory limit; reduce the number of locked phrases.')
                        tied[source][text] += 1
        # Ties are resolved by sample size, then text for deterministic results.
        nearest = {source: min(values, key=lambda text:(-values[text], text))
                   for source, values in tied.items() if values}
        for tags in documents():
            full_matches = {source for source, phrase in nearest.items() if (source[0], phrase) in tags}
            main_matches = set()
            if by_head:
                for field, text in tags:
                    if field == 'POSE DESCRIPTION':
                        head = _main_pose(text)
                        if head: main_matches.update(by_head.get(_match_text(head), ()))
            if not full_matches and not main_matches: continue
            pool_size += 1
            for source in full_matches: totals[(source, 'full')] += 1
            for source in main_matches: totals[(source, 'main')] += 1
            for source in full_matches | main_matches:
                seen_groups = set()
                for field, text in tags:
                    if field in LEXICAL_EXCLUDED_DESTINATIONS: continue
                    use_main = field == 'LEG CONFIGURATION' and source in pose_heads
                    if source not in (main_matches if use_main else full_matches): continue
                    if (field, text) == (source[0], nearest.get(source)): continue
                    key = (source, field, _group_key(text, field))
                    if key not in counts and len(counts) >= MAX_GROUP_KEYS:
                        raise ValueError('Lexical search exceeded its memory limit; reduce the number of locked phrases.')
                    if text not in counts[key]:
                        option_keys += 1
                        if option_keys > MAX_OPTION_KEYS:
                            raise ValueError('Lexical search exceeded its memory limit; reduce the number of locked phrases.')
                    counts[key][text] += 1
                    seen_groups.add(key)
                for key in seen_groups: group_counts[key] += 1
    finally:
        conn.close()
    groups = []
    for (source, field, key), support in group_counts.items():
        use_main = field == 'LEG CONFIGURATION' and source in pose_heads
        total = totals[(source, 'main' if use_main else 'full')]
        recorded = counts[(source,field,key)]
        # Apply to each actual wording, not the aggregate group: 2/5 qualifies,
        # while a group with 5/5 support cannot smuggle a 1/5 wording through.
        qualifying = [(text,n) for text,n in recorded.items()
                      if n * MIN_SUPPORT_DENOMINATOR >= total * MIN_SUPPORT_NUMERATOR]
        if not qualifying: continue
        options = [{'text':text,'count':n, 'tier':_tier(text, field), 'exclusive':caption_schema.exclusive_choices(field, text)} for text,n in qualifying]
        options.sort(key=lambda o:(-o['count'],o['text']))
        excluded = sorted(text for text,n in recorded.items()
                          if n * MIN_SUPPORT_DENOMINATOR < total * MIN_SUPPORT_NUMERATOR)
        groups.append({'id':source[0]+'\x1f'+source[1]+'\x1f'+field+'\x1f'+key, 'field':field,
                       'trigger_field':source[0], 'trigger':source[1],
                       'matched_trigger':pose_heads[source] if use_main else nearest[source],
                       'match_basis':'main_pose' if use_main else 'full_phrase',
                       'match_score':1.0 if use_main else best_scores[source][1], 'support':support, 'total':total,
                       'options':options[:MAX_OPTIONS], 'excluded_texts':excluded, 'truncated':len(options)>MAX_OPTIONS})
    # Apply the field cap by the best qualifying wording's co-occurrence,
    # not by trigger text similarity or aggregate group support. At equal
    # scores share the available places between triggers where possible.
    def best_score(group):
        return Fraction(max(o['count'] for o in group['options']), group['total'])
    groups.sort(key=lambda x:(-best_score(x),-x['match_score'],-x['support'],x['field'],x['id']))
    per_field = defaultdict(lambda: defaultdict(lambda: defaultdict(deque)))
    for group in groups:
        per_field[group['field']][best_score(group)][(group['trigger_field'], group['trigger'])].append(group)
    chosen = set()
    for buckets in per_field.values():
        count = 0
        for score in sorted(buckets,reverse=True):
            sources=buckets[score]
            while count < MAX_GROUPS_PER_FIELD and any(sources.values()):
                for queue in sources.values():
                    if queue and count < MAX_GROUPS_PER_FIELD:
                        chosen.add(queue.popleft()['id']); count += 1
            if count >= MAX_GROUPS_PER_FIELD: break
    kept = [group for group in groups if group['id'] in chosen]
    return {'groups':kept, 'examples':pool_size, 'basis':'registered caption snapshots',
            'truncated':len(groups)>len(kept)}
