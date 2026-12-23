"""Conservative matching of Head Start suggestions to current Pose choices.

Suggestions are advisory only: returned IDs are existing displayed workflow
options. Never turn a prediction into an invented workflow selection.
"""
import json
import re
import threading
from collections import OrderedDict
from itertools import product
import seated_leg_tiers
import trees

POSE_FIELDS = ('POSE DESCRIPTION', 'LEG CONFIGURATION', 'TORSO ORIENTATION', 'PELVIS ORIENTATION', 'ACTION')
CAMERA_FIELDS = ('CAMERA DETAILS', 'COMPOSITION')

_SIG_CACHE_LOCK = threading.RLock()
_SIG_CACHE: OrderedDict[tuple, list] = OrderedDict()
_SIG_CACHE_MAX = 8192


def _text(value):
    return re.sub(r'[^a-z0-9]+', ' ', (value or '').lower()).strip()


def _contains(text, phrase):
    text, phrase = _text(text), _text(phrase)
    if re.search(r'\b(?:no|not|without)\b', text): return False
    return bool(phrase and re.search(r'(?<!\w)' + re.escape(phrase) + r'(?!\w)', text))


def _signatures(node_id, option, state, compile_fields, _precomputed=None, _base_sig=None):
    ident = option.get('id', '')
    if ident.startswith(('__', 'omit_', 'choose_', 'custom_')): return []
    updates = option.get('updates') or {}
    cache_key = None
    if compile_fields is trees.compile_all_fields and _base_sig is not None:
        try:
            cache_key = (
                node_id,
                ident,
                option.get('label', '') if node_id == 'pose_action' else '',
                _base_sig,
                json.dumps(updates, sort_keys=True, ensure_ascii=False),
            )
        except (TypeError, ValueError):
            cache_key = None
        if cache_key is not None:
            with _SIG_CACHE_LOCK:
                cached = _SIG_CACHE.get(cache_key)
                if cached is not None:
                    _SIG_CACHE.move_to_end(cache_key)
                    return list(cached)
    signatures = []
    if node_id == 'pose_action':
        if ident in ('none', 'continue_actions'): return []
        for text in (option.get('label'), updates.get('pose_action_text')):
            if isinstance(text, str) and _text(text): signatures.append(('ACTION', text))
    elif node_id == 'entry_profile':
        root = updates.get('root_posture')
        if root: signatures.append(('POSE DESCRIPTION', root.replace('_', ' ')))
    elif node_id.endswith('_archetype') or node_id == 'sitting_ledge_menu':
        if ident == 'sit_straddling':
            return [('POSE DESCRIPTION', 'straddling')]
        scratch = dict(state); scratch.pop('suggestion_locks', None); scratch.update(updates)
        pose = compile_fields(scratch).get('POSE DESCRIPTION')
        if pose: signatures.append(('POSE DESCRIPTION', pose))
        if ident == 'sit_splay_sit':
            asym_pose = compile_fields({**scratch, 'sitting_splay_mode': 'asymmetrical'}).get('POSE DESCRIPTION')
            if asym_pose: signatures.append(('POSE DESCRIPTION', asym_pose))
        if node_id == 'sitting_archetype':
            arch = updates.get('pose_archetype')
            if arch in trees._SITTING_NAMED_RECLINE_MODULES and updates.get('sitting_recline_flow'):
                for rec in ('semi-reclined', 'fully reclined'):
                    rec_pose = compile_fields({**scratch, 'sitting_recline_level': rec, 'sitting_semi_reclined': rec == 'semi-reclined'}).get('POSE DESCRIPTION')
                    if rec_pose: signatures.append(('POSE DESCRIPTION', rec_pose))
                    if ident == 'sit_splay_sit':
                        asym_rec = compile_fields({**scratch, 'sitting_splay_mode': 'asymmetrical', 'sitting_recline_level': rec, 'sitting_semi_reclined': rec == 'semi-reclined'}).get('POSE DESCRIPTION')
                        if asym_rec: signatures.append(('POSE DESCRIPTION', asym_rec))
            elif ident == 'sit_crossed':
                for mod in trees._SITTING_CROSSED_ALL_CORE_MODULES:
                    for rec in ('', 'semi-reclined', 'fully reclined'):
                        mod_pose = compile_fields({
                            **scratch,
                            'sitting_crossed_module': mod,
                            'sitting_recline_level': rec,
                            'sitting_semi_reclined': rec == 'semi-reclined',
                        }).get('POSE DESCRIPTION')
                        if mod_pose: signatures.append(('POSE DESCRIPTION', mod_pose))
    else:
        # Caption-bearing clauses are a stronger signal than descriptions or
        # short labels: the latter often mix entirely different leg dimensions.
        for key, value in updates.items():
            if not isinstance(value, str) or len(_text(value).split()) < 3: continue
            if key in ('standing_leg_clause', 'standing_trailing_leg_clause', 'standing_foot_stance_clause'):
                if key == 'standing_leg_clause' and updates.get('standing_leg_degree_v2') and 'spread apart' in value:
                    value = value.replace('spread apart', 'spread moderately apart')
                if key == 'standing_foot_stance_clause': value = re.sub(r'^[,\s]*(?:with|and)\s+(?:the\s+)?', '', value, flags=re.I)
                signatures.append(('LEG CONFIGURATION', value))
        if node_id in ('standing_side_sway_shift', 'standing_generic_shift'):
            degree = {'sway_shift_slight':'slightly', 'sway_shift_moderate':'', 'sway_shift_wide':'wide',
                      'generic_shift_slight':'slightly', 'generic_shift_moderate':'', 'generic_shift_wide':'wide'}.get(ident)
            if degree is not None:
                # Include the anatomical action, not merely "wide outward".
                part = 'thigh' if trees.compute_visibility_flags(state)['legs_visible'] == 'thighs_only' else 'leg'
                signatures.append(('LEG CONFIGURATION', part + ' shifted ' + (degree + ' ' if degree else '') + 'outward'))
                if not degree: signatures.append(('LEG CONFIGURATION', part + ' shifted moderately outward'))
        if node_id in ('standing_side_sway_side', 'standing_generic_side'):
            side = updates.get('standing_side_sway_shift_side') or updates.get('standing_generic_side')
            if side in ('left', 'right', 'near', 'far', 'upper', 'lower'):
                part = 'thigh' if trees.compute_visibility_flags(state)['legs_visible'] == 'thighs_only' else 'leg'
                degree = state.get('standing_side_sway_shift_tier') if node_id == 'standing_side_sway_side' else {'slight':'slightly outward', 'moderate':'outward', 'wide':'wide outward'}.get(state.get('standing_generic_shift_degree'))
                if degree in ('slightly outward', 'outward', 'wide outward'):
                    signatures.append(('LEG CONFIGURATION', side + ' ' + part + ' shifted ' + degree))
                    if degree == 'outward': signatures.append(('LEG CONFIGURATION', side + ' ' + part + ' shifted moderately outward'))
        # Other Pose pages can affect torso, pelvis, and leg captions. Match
        # only a changed compiled field, never an inherited default.
        if _precomputed is not None:
            base, before = _precomputed
        else:
            base = dict(state); base.pop('suggestion_locks', None); base.pop('group_suggestion_locks', None)
            before = compile_fields(base)
        changed = dict(base); changed.update(updates)
        after = compile_fields(changed)
        for field in POSE_FIELDS:
            value = after.get(field)
            if value and value != before.get(field):
                signatures.append((field, value))
                if field == 'LEG CONFIGURATION' and 'moderately bent' in value and state.get('root_posture') == 'sitting':
                    signatures.append((field, value.replace('moderately bent', 'bent')))
        if node_id == 'sitting_recline' and ident in ('recline_yes', 'recline_full') and state.get('pose_archetype') == 'sitting_splay_sit':
            asym_recline = compile_fields({**changed, 'sitting_splay_mode': 'asymmetrical'}).get('POSE DESCRIPTION')
            if asym_recline: signatures.append(('POSE DESCRIPTION', asym_recline))
        if node_id == 'sitting_crossed_module' and updates.get('sitting_crossed_recline_flow'):
            under_thigh_variants = (False, True) if updates.get('sitting_crossed_module') in trees._SITTING_CROSSED_COMBINABLE_MODULES else (False,)
            for ut in under_thigh_variants:
                for rec in (('', 'semi-reclined', 'fully reclined') if ut else ('semi-reclined', 'fully reclined')):
                    rec_pose = compile_fields({
                        **changed,
                        'sitting_crossed_under_thigh': ut,
                        'sitting_recline_level': rec,
                        'sitting_semi_reclined': rec == 'semi-reclined',
                    }).get('POSE DESCRIPTION')
                    if rec_pose: signatures.append(('POSE DESCRIPTION', rec_pose))
    if cache_key is not None:
        with _SIG_CACHE_LOCK:
            _SIG_CACHE[cache_key] = list(signatures)
            _SIG_CACHE.move_to_end(cache_key)
            while len(_SIG_CACHE) > _SIG_CACHE_MAX:
                _SIG_CACHE.popitem(last=False)
    return signatures


def _camera_contains(text, phrase, strict_tilt=False):
    # A broad azimuth is not evidence for an overlapping, more specific view.
    # Distinguish direct/front/three-quarter, and a flush side from its biases.
    text, phrase = _text(text), _text(phrase)
    if re.search(r'\b(?:no|not|without)\b', text): return False
    for match in re.finditer(r'(?<!\w)' + re.escape(phrase) + r'(?!\w)', text):
        before, after = text[:match.start()].rstrip(), text[match.end():].lstrip()
        if phrase in ('front view', 'rear view', 'head end view', 'bottom end view') and re.search(r'\b(?:direct|off axis|three quarter)\s*$', before): continue
        if phrase in ('head end view', 'bottom end view') and re.match(r'with (?:an|a) (?:anterior|posterior) bias\b', after): continue
        if phrase == 'side view' and re.match(r'with (?:a )?(?:front|rear) bias\b', after): continue
        if phrase == 'broadside view' and re.match(r'(?:on the (?:anterior|posterior) side\s+)?with (?:a )?(?:head end|bottom end) bias\b', after): continue
        if phrase.startswith('off center to the ') and re.match(r'(?:left|right)\b', after): continue
        if strict_tilt and phrase.startswith('dutch angle ') and re.search(r'\b(?:mild|strong)\s*$', before): continue
        return True
    return False


def _camera_signatures(node_id, option, state, node_loader, advance):
    ident = option.get('id', '')
    if ident.startswith(('__', 'omit_', 'choose_', 'custom_')): return []
    updates = option.get('updates') or {}
    if updates.get('camera_shot_phrase'): return [('CAMERA DETAILS', updates['camera_shot_phrase'])]
    signatures = []
    if updates.get('camera_azimuth') and updates.get('camera_elevation'):
        signatures.append(('CAMERA DETAILS', updates['camera_azimuth'] + ', ' + updates['camera_elevation']))
        camera_fields = ()
    else:
        camera_fields = (('camera_azimuth', 'CAMERA DETAILS'), ('camera_elevation', 'CAMERA DETAILS'))
    for key, field in (('primary_framing', 'COMPOSITION'), *camera_fields,
                       ('camera_perspective_suffix', 'CAMERA DETAILS'),
                       ('camera_tilt_clause', 'COMPOSITION'), ('camera_shot_phrase', 'CAMERA DETAILS')):
        value = updates.get(key)
        if isinstance(value, str) and value.strip():
            signatures.append((field, value.strip(' ,')))
            if key == 'camera_azimuth' and value.startswith('Broadside view, with a '):
                for side in ('on the anterior side', 'on the posterior side'):
                    signatures.append((field, trees._apply_longitudinal_side_qualifier(value, side)))
    secondary = trees._secondary_node_id(node_id)
    if node_id == 'secondary_crop' or secondary:
        stage, index = secondary or ('region', 0)
        if stage != 'more':
            scratch = dict(state); scratch.update(updates)
            region = scratch.get(trees._secondary_key(index, 'region'))
            if region == 'background': signatures.append(('COMPOSITION', 'the lower body in the background'))
            elif region in trees._SECONDARY_VISIBLE: signatures.append(('COMPOSITION', trees._SECONDARY_VISIBLE[region]))
            elif region in trees._SECONDARY_REGIONS:
                count = scratch.get(trees._secondary_key(index, 'count'))
                level = scratch.get(trees._secondary_key(index, 'level'))
                source = scratch.get(trees._secondary_key(index, 'source'))
                counts = [count] if count else (['one','left','right','near','far','both'] if region in ('legs','knees','feet','arms','hands') else [''])
                levels = [level] if level else [key for key, _ in trees._secondary_levels(region)]
                sources = [source] if source else list(trees._SECONDARY_SOURCES)
                for c, l, source_key in product(counts, levels, sources):
                    if source_key in trees._SECONDARY_SOURCES:
                        signatures.append(('COMPOSITION', trees._secondary_clause(region, c, l, source_key)))
    if node_id == 'composition_placement':
        slot = updates.get('off_center_slot')
        if slot: signatures.append(('COMPOSITION', 'off center to the ' + slot))
        elif ident == 'centered': signatures.extend([('COMPOSITION', 'model centered'), ('COMPOSITION', 'model is centered')])
    # The bracket pages intentionally do not choose an exact angle. Derive
    # signatures from the actual next page, not from a guessed label.
    if node_id in ('camera_azimuth_bracket', 'camera_elevation_group') and node_loader and advance:
        scratch = dict(state); scratch.update(updates)
        next_id = advance('camera', node_id, scratch)
        if next_id in ('camera_azimuth_detail', 'camera_elevation_tier'):
            child = node_loader('camera', next_id, scratch)
            for child_option in child.get('options', []):
                if not child_option.get('id', '').startswith('__'):
                    for key in ('camera_azimuth', 'camera_elevation'):
                        value = child_option.get('updates', {}).get(key)
                        if isinstance(value, str) and value.strip():
                            signatures.append(('CAMERA DETAILS', value))
                            if key == 'camera_azimuth' and value.startswith('Broadside view, with a '):
                                for side in ('on the anterior side', 'on the posterior side'):
                                    signatures.append(('CAMERA DETAILS', trees._apply_longitudinal_side_qualifier(value, side)))
    return signatures


def rank(node_id, node, state, predictions, groups, compile_fields, limit=4, tab="pose", node_loader=None, advance=None):
    """Rank only unambiguously matching visible choices, using All-mode scores."""
    relevant_fields = CAMERA_FIELDS if tab == "camera" else POSE_FIELDS
    has_pred = isinstance(predictions, dict) and any(
        isinstance(p.get('score'), (int, float)) and not isinstance(p.get('score'), bool) and 0 <= p.get('score') <= 1
        for f in relevant_fields for p in predictions.get(f, []) if isinstance(p, dict)
    )
    has_lex = bool(groups) and any(
        isinstance(g, dict) and g.get('field') in relevant_fields and g.get('total')
        and any(isinstance(e, dict) and not e.get('derived') and isinstance(e.get('count'), int) for e in g.get('options', []))
        for g in groups
    )
    if not has_pred and not has_lex:
        return []
    contains = (lambda text, phrase: _camera_contains(text, phrase, node_id == 'camera_tilt_strength')) if tab == 'camera' else _contains
    displayed = node.get('ui_buckets', node.get('buckets', node.get('options', [])))
    valid = {o.get('id'):o for o in node.get('options', []) + node.get('category_options', [])}
    precomputed = None
    base_sig = None
    if tab != "camera":
        base_state = dict(state); base_state.pop('suggestion_locks', None); base_state.pop('group_suggestion_locks', None)
        precomputed = (base_state, compile_fields(base_state))
        if compile_fields is trees.compile_all_fields:
            try:
                base_sig = json.dumps(base_state, sort_keys=True, ensure_ascii=False)
            except (TypeError, ValueError):
                base_sig = None
    # As in Head Start's All view, when lexical cards coexist with model
    # cards compare a single image head per field (heads are not calibrated).
    ranking_sources = {}
    for field in relevant_fields:
        sources = ('dino', 'siglip', 'pose')
        field_groups = [g for g in groups if g.get('field') == field]
        if field_groups:
            def coverage(source):
                texts = {_text(p.get('text', '')) for p in predictions.get(field, []) if p.get('source') == source}
                lexical = sum(any(isinstance(o.get('scores', {}).get(source), (int, float)) for o in g.get('options', [])) for g in field_groups)
                return len(texts), lexical
            ranking_sources[field] = max(sources, key=coverage)
    items = []
    seated_group_leaves = {}
    seated_origin = node_id
    if tab == 'pose' and any(str(s.get('id', '')).startswith('seated_group__') for s in displayed):
        parsed = seated_leg_tiers.parse(node_id)
        if parsed or node_id in seated_leg_tiers.ORIGINS:
            seated_origin, depth = parsed if parsed else (node_id, 0)
            base = (node_loader('pose', seated_origin, {**state, '_seated_leg_bypass': True})
                    if node_loader else trees.get_node(seated_origin, state))
            base_raw = {o.get('id'): o for o in base.get('options', [])}
            raw_buckets = base.get('ui_buckets', base.get('buckets')) or trees.build_leg_pair_buckets(base.get('options', []))
            buckets = [b for b in raw_buckets if b.get('id') != '__silent_default__']
            path = [state.get(seated_leg_tiers.key(seated_origin, i)) for i in range(depth)]
            if all(path):
                try:
                    rem, used, _ = seated_leg_tiers.descend(buckets, seated_origin, path)
                    div = seated_leg_tiers.groups(rem, seated_origin, used)
                    if div:
                        seated_group_leaves = {
                            'seated_group__' + ident: [base_raw[v['id']] for b in entries for v in b.get('variants', [b]) if v.get('id') in base_raw]
                            for ident, _, entries in div[2]
                        }
                except ValueError:
                    seated_group_leaves = {}
    for shown in displayed:
        option = valid.get(shown.get('id'))
        if not option: continue
        if shown.get('id') in seated_group_leaves:
            signatures = [sig for raw in seated_group_leaves[shown['id']]
                          for sig in _signatures(seated_origin, raw, state, compile_fields, precomputed, base_sig)]
        else:
            signatures = (_camera_signatures(node_id, option, state, node_loader, advance) if tab == "camera"
                          else _signatures(node_id, option, state, compile_fields, precomputed, base_sig))
        # A category leads to a real side page. Match its actual side variants,
        # not its shortened display label, and leave the side choice to the user.
        if tab == 'pose' and shown.get('leg_split'):
            signatures = []
            for variant in shown.get('variants', []):
                raw = valid.get(variant.get('id'))
                if raw: signatures.extend(_signatures(node_id, raw, state, compile_fields, precomputed, base_sig))
        if not signatures: continue
        evidence = []
        for field, phrase in signatures:
            plen = len(_text(phrase))
            for pred in predictions.get(field, []):
                score = pred.get('score')
                if field in ranking_sources and pred.get('source') != ranking_sources[field]: continue
                if isinstance(score, (int, float)) and not isinstance(score, bool) and 0 <= score <= 1 and contains(pred.get('text', ''), phrase):
                    evidence.append((float(score), pred.get('source', 'model'), pred['text'], plen))
            for group in groups:
                if group.get('field') != field or not group.get('total'): continue
                for entry in group.get('options', []):
                    if entry.get('derived') or not isinstance(entry.get('count'), int): continue
                    if contains(entry.get('text', ''), phrase):
                        evidence.append((entry['count'] / group['total'], 'lexical', entry['text'], plen))
        if evidence:
            score, source, text, plen = max(evidence, key=lambda e: (e[0], e[1] == 'lexical', e[3]))
            items.append({'id':shown['id'], 'score':score, 'source':source, 'evidence':text, '_plen':plen})
    ranked = sorted(items, key=lambda x: (-x['score'], -x['_plen']))[:limit]
    for item in ranked:
        item.pop('_plen', None)
    return ranked
