"""Known workflow alternatives for user-adjustable suggestion text.

These are explicit alternatives, not classifier predictions. Only change the
recognized choice and preserve the remainder of the phrase verbatim.
"""
import re

RULES = [
    {'id': 'composition-placement', 'label': 'canvas placement', 'fields': ['COMPOSITION'],
     'pattern': r'\b(?:the\s+)?model\s+(?:is\s+)?(centered|off-center to the (?:top-left|top-right|bottom-left|bottom-right|left|right|top|bottom))\b',
     'choices': ['centered', 'off-center to the left', 'off-center to the right', 'off-center to the top', 'off-center to the bottom', 'off-center to the top-left', 'off-center to the top-right', 'off-center to the bottom-left', 'off-center to the bottom-right']},
    {'id': 'cross', 'label': 'crossing tier', 'fields': ['POSE DESCRIPTION'],
     'pattern': r'\b(partial|moderate|deep)(?=\s+(?:thigh[ -]cross|cross[ -]step)\b)',
     'choices': ['partial', 'moderate', 'deep']},
    {'id': 'knee-overlap', 'label': 'knee overlap', 'fields': ['LEG CONFIGURATION'],
     'pattern': r'\b(partially|moderately|fully)(?=\s+overlapping the other knee\b)',
     'choices': ['partially', 'moderately', 'fully']},
    {'id': 'knee-bend', 'label': 'bend', 'fields': ['LEG CONFIGURATION'],
     'pattern': r'(?:(?:\b(?:knee|leg)\s+(?:is\s+)?)|(?:\b(?:knees|legs)\s+(?:are\s+)?(?:[^,.;]+?\s+and\s+)?)|\b(?=(?:slightly|moderately|sharply)\s+bent\s+at the knees?\b))(slightly|moderately|sharply)(?=\s+bent\b)',
     'choices': ['slightly', 'moderately', 'sharply']},
    {'id': 'step-forward', 'label': 'forward step', 'fields': ['LEG CONFIGURATION'],
     'pattern': r'\bstepped\s+(slightly|moderately|far)(?=\s+forward\b)',
     'choices': ['slightly', 'moderately', 'far']},
    {'id': 'step-outward', 'label': 'outward step', 'fields': ['LEG CONFIGURATION'],
     'pattern': r'\bstepped\s+(slightly|moderately|wide)(?=\s+outward\b)',
     'choices': ['slightly', 'moderately', 'wide']},
    {'id': 'angle', 'label': 'angle', 'fields': ['LEG CONFIGURATION'],
     'pattern': r'\bangled\s+(slightly|moderately|sharply)(?=\s+(?:inward|outward)\b)',
     'choices': ['slightly', 'moderately', 'sharply']},
    {'id': 'leg-width', 'label': 'leg width', 'fields': ['LEG CONFIGURATION'],
     'pattern': r'\bspread\s+(slightly|moderately|wide)(?=\s+apart\b)',
     'choices': ['slightly', 'moderately', 'wide']},
    {'id': 'shift-outward', 'label': 'outward shift', 'fields': ['LEG CONFIGURATION'],
     'pattern': r'\bshifted\s+(slightly|moderately|wide)(?=\s+outward\b)',
     'choices': ['slightly', 'moderately', 'wide']},
    {'id': 'lift', 'label': 'lift', 'fields': ['LEG CONFIGURATION'],
     'pattern': r'\b(foot raised slightly|shin raised moderately|shin raised sharply)(?=\s+off the ground\b)',
     'choices': ['foot raised slightly', 'shin raised moderately', 'shin raised sharply']},
    {'id': 'stagger', 'label': 'stagger', 'fields': ['LEG CONFIGURATION'],
     'pattern': r'\b(slight|moderate|very long|long)(?=\s+stagger\b)',
     'choices': ['slight', 'moderate', 'long', 'very long']},
    {'id': 'split-height', 'label': 'side split height', 'fields': ['LEG CONFIGURATION'],
     'pattern': r'\braised to the side\s+(below|at|above)(?=\s+hip level\b)',
     'choices': ['below', 'at', 'above']},
    {'id': 'split-raise', 'label': 'split height', 'fields': ['LEG CONFIGURATION'],
     'pattern': r'\bleg is\s+(raised vertically|raised past vertical|drawn towards the chest)\b',
     'choices': ['raised vertically', 'raised past vertical', 'drawn towards the chest']},
    {'id': 'pelvis-tilt', 'label': 'pelvis tilt', 'fields': ['PELVIS ORIENTATION'],
     'pattern': r'\b(slightly|moderately|sharply)(?=\s+tilted to the side\b)',
     'choices': ['slightly', 'moderately', 'sharply']},
]


def _normalized(text):
    return re.sub(r'\s+', ' ', text.strip().lower().rstrip('.'))


def matches(field, text):
    if not isinstance(text, str) or re.search(r'\b(?:no|not|without)\b', text, re.I):
        return []
    output = []
    for rule in RULES:
        if field not in rule['fields']:
            continue
        found = list(re.finditer(rule['pattern'], text, re.I))
        for slot, m in enumerate(found):
            start, end = m.span(1)
            skeleton = _normalized(text[:start] + '{tier}' + text[end:])
            output.append((rule['id'], slot, m.group(1).lower(), skeleton))
    return output


def _signature(field, text):
    if not isinstance(text, str) or re.search(r'\b(?:no|not|without)\b', text, re.I): return None
    parts=[]
    for rule in RULES:
        if field not in rule['fields']: continue
        for slot, match in enumerate(re.finditer(rule['pattern'], text, re.I)):
            start, end = match.span(1)
            parts.append((start, end, rule['id'], slot, match.group(1).lower()))
    parts.sort()
    if not parts or any(parts[i][1] > parts[i+1][0] for i in range(len(parts)-1)): return None
    masked=text
    for start,end,_,_,_ in reversed(parts): masked=masked[:start]+'{tier}'+masked[end:]
    return _normalized(masked), [(rule, slot, value) for _,_,rule,slot,value in parts]


def conflict(field, first, second):
    a, b = _signature(field, first), _signature(field, second)
    if not a or not b or a[0] != b[0] or len(a[1]) != len(b[1]): return False
    if any((x[0],x[1]) != (y[0],y[1]) for x,y in zip(a[1],b[1])): return False
    return any(x[2] != y[2] for x,y in zip(a[1],b[1]))


_DEGREE = re.compile(r'\b(?:partial(?:ly)?|moderate(?:ly)?|full(?:y)?|slight(?:ly)?|mild(?:ly)?|strong(?:ly)?|sharp(?:ly)?|wide(?:ly)?|deep(?:ly)?)\b', re.I)

def recorded_conflict(first, second):
    """Compare existing phrases differing only in one explicit degree word."""
    if not isinstance(first, str) or not isinstance(second, str): return False
    if re.search(r'\b(?:no|not|without)\b', first, re.I) or re.search(r'\b(?:no|not|without)\b', second, re.I): return False
    def variants(text):
        return [(m.group().lower(), _normalized(text[:m.start()] + '{tier}' + text[m.end():]))
                for m in _DEGREE.finditer(text)]
    return any(a != b and x == y for a, x in variants(first) for b, y in variants(second))
