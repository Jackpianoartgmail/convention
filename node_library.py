"""Read-only node-library index and conservative caption modifier helpers.

Node builders are state-dependent. This index samples common contexts to make
branches discoverable; application is always checked against the target image.
"""
import copy
import functools
import re

import appearance
import group
import production
import trees

# Posture-specific archetype nodes identify their own prerequisite.  Do not
# infer missing camera angles, surfaces, limb sides, or other workflow answers.
ARCHETYPE_ROOTS = {
    'standing_archetype':'standing', 'bending_over_archetype':'bending_over',
    'nadir_undershot_archetype':'pelvic_undershot', 'crouching_archetype':'crouching',
    'kneeling_archetype':'kneeling', 'sitting_archetype':'sitting', 'sitting_ledge_menu':'sitting', 'sitting_overhang_archetype':'sitting',
    'straddling_archetype':'sitting', 'lying_on_back_archetype':'lying_on_back',
    'lying_on_side_archetype':'lying_on_side', 'lying_on_stomach_archetype':'lying_on_stomach',
}

CAMERA_NODES = frozenset(('primary_framing', 'hip_up_leg_visibility', 'foreshortened_extent', 'secondary_crop',
                          'camera_azimuth_bracket', 'camera_vertical_facing', 'camera_azimuth_detail', 'camera_elevation_group',
                          'camera_elevation_tier', 'camera_perspective', 'camera_tilt_direction',
                          'camera_tilt_strength', 'composition_placement'))
TABS = ('Camera', 'Pose', 'Pose Actions', 'Group', 'Beauty', 'Race & Skin', 'Photo & Shoot')


@functools.lru_cache(maxsize=1)
def _base_catalog():
    sections = []
    profiles = trees.get_entry_profiles()
    sections.append({'tab':'Pose', 'id':'entry_profile', 'title':'Primary Posture Family',
                     'items':[{'id':p['id'], 'label':p['label'], 'description':p.get('description', ''), 'kind':'workflow'} for p in profiles]})
    contexts = [{'root_posture':p['id'], 'primary_framing':'Full-body framing', 'camera_azimuth':'Front view'} for p in profiles]
    contexts += [{'root_posture':'standing', 'primary_framing':framing, 'camera_azimuth':angle}
                 for framing in ('Full-body framing','Thigh-up framing','Hip-up framing')
                 for angle in ('Front view','Three-quarter front view','Side view')]
    contexts += [{'root_posture':'standing', 'primary_framing':'Full-body framing', 'camera_tilt_direction':direction} for direction in ('clockwise','counterclockwise')]
    for node_id in trees.NODE_BUILDERS:
        tab = 'Camera' if node_id in CAMERA_NODES else 'Pose Actions' if node_id == 'pose_action' else 'Pose'
        seen, items, title = set(), [], node_id.replace('_', ' ').title()
        for state in contexts:
            try:
                node = trees.get_node(node_id, copy.deepcopy(state))
            except (ValueError, KeyError, TypeError, IndexError):
                continue
            title = node.get('title', title)
            for option in node.get('options', []):
                ident, label = option.get('id'), option.get('label')
                if not isinstance(ident, str) or not isinstance(label, str) or ident in ('__silent_default__','continue_actions'):
                    continue
                key=(ident,label)
                if key not in seen:
                    seen.add(key)
                    updates=option.get('updates', {})
                    direction, strength = updates.get('camera_tilt_direction'), updates.get('camera_tilt_strength')
                    if node_id == 'camera_tilt_strength': direction = state.get('camera_tilt_direction', 'clockwise')
                    if node_id in ('camera_tilt_direction','camera_tilt_strength') and direction in ('clockwise','counterclockwise') and strength in ('mild','normal','strong'):
                        items.append({'id':f'dutch:{strength}:{direction}', 'label':label, 'description':option.get('description',''), 'kind':'dutch_angle'})
                    else:
                        kind=('composition_choice' if node_id in ('primary_framing','composition_placement') else
                              'pose_archetype' if node_id in ARCHETYPE_ROOTS and ident != 'sit_straddling' else 'workflow')
                        item={'id':ident, 'label':label, 'description':option.get('description',''), 'kind':kind}
                        # The same standing archetype is also offered as a
                        # module inside the later leg-details node.
                        if node_id == 'standing_leg_details' and ident.startswith('choose_module_'):
                            item.update({'kind':'pose_archetype','apply_node':'standing_archetype',
                                         'apply_id':ident.removeprefix('choose_module_')})
                        items.append(item)
        if node_id == 'pelvis_orientation':
            items.insert(0, {'id':'pelvis_side_sway', 'label':'Side-sway', 'description':'Independent side-sway pose modifier', 'kind':'side_sway'})
        sections.append({'tab':tab, 'id':node_id, 'title':title, 'items':items})
    # Explicit complete choices avoid guessing the strength node's context.
    sections.append({'tab':'Camera', 'id':'dutch_angle', 'title':'Dutch angle',
                     'items':[{'id':f'dutch:{strength}:{direction}',
                               'label':f'{"" if strength == "normal" else strength.capitalize()+" "}Dutch angle {direction}',
                               'description':'Apply to the composition caption', 'kind':'dutch_angle'}
                              for direction in ('clockwise','counterclockwise')
                              for strength in ('mild','normal','strong')]})
    for spec in appearance.GROUPS:
        tab = 'Race & Skin' if spec['id'] in appearance.RACE_SKIN_GROUPS else 'Beauty'
        sections.append({'tab':tab, 'id':spec['id'], 'title':spec['title'],
                         'items':[{'id':label,'label':label,'description':spec.get('descriptions',{}).get(label,''),'kind':'appearance'} for label in spec['options']]})
    sections.append({'tab':'Race & Skin','id':'race','title':'Race / Phenotype',
                     'items':[{'id':label,'label':label,'description':'','kind':'appearance'} for label in appearance.RACES]})
    for nid in production.ORDER:
        node = production.node(nid)
        sections.append({'tab':'Photo & Shoot', 'id':nid, 'title':node['title'],
                         'items':[{'id':o['id'],'label':o['label'],'description':o.get('description',''),'kind':'production'} for o in node['options'] if o['id'] != '__silent_default__']})
    for stage, entries in group.MACRO_OPTIONS.items():
        sections.append({'tab':'Group', 'id':stage, 'title':stage.replace('_',' ').title(),
                         'items':[{'id':o['id'],'label':o['label'],'description':o.get('description',''),'kind':'group'} for o in entries]})
    return sections


def catalog(custom_modules):
    sections=copy.deepcopy(_base_catalog())
    if isinstance(custom_modules, dict):
        for stage, tab in [('pose_action','Pose Actions'), ('singleton_action','Pose Actions'),
                           ('cohesion','Group'), ('macro_interaction','Group'), ('action_detail','Group')]:
            entries=custom_modules.get(stage, [])
            if not isinstance(entries, list): continue
            items=[{'id':o['id'],'label':o['label'],'description':o.get('caption',''), 'kind':'custom'}
                   for o in entries if isinstance(o, dict) and isinstance(o.get('id'),str) and isinstance(o.get('label'),str)]
            if items: sections.append({'tab':tab,'id':'custom_'+stage,'title':'Custom '+stage.replace('_',' ').title(), 'items':items})
    return {'tabs':TABS, 'sections':sections}


def add_side_sway_to_lock(text):
    """Modify one clearly identifiable pose phrase, preserving its other text."""
    if not isinstance(text, str) or not re.match(r'^\s*(standing|sitting|kneeling|crouching|lying|reclining)\b', text, re.I):
        return None
    head=text.split(',',1)[0]
    if not re.search(r'\bpose\b', head, re.I) or re.search(r'\b(?:no|not|without)\b', text, re.I):
        return None
    if re.search(r'\bside[- ]sway\b', text, re.I):
        return text
    return trees._add_pelvis_side_sway(text, {'pelvis_side_sway':True})


def remove_side_sway_from_lock(text):
    """Remove a separable side-sway modifier, preserving the remaining lock."""
    if not isinstance(text, str): return None
    head, sep, tail = text.partition(',')
    matches = list(re.finditer(r'\bside[- ]sway\s+', head, re.I))
    if len(matches) != 1: return None
    match = matches[0]
    candidate = head[:match.start()] + head[match.end():] + sep + tail
    return candidate if add_side_sway_to_lock(candidate) == text else None


_DUTCH = re.compile(r"^(?:dutch):(mild|normal|strong):(clockwise|counterclockwise)$")
_TILT_END = re.compile(r"(?:,?\s+(?:at a|with the camera tilted at a)\s+(?:(?:mild|strong)\s+)?dutch angle (?:counterclockwise|clockwise))\s*[.]?$", re.I)
_TILT_ANY = re.compile(r"\bdutch angle\b", re.I)

def dutch_angle_caption(text, node):
    """Replace only a known trailing tilt; never discard other composition text."""
    match=_DUTCH.fullmatch(node) if isinstance(node,str) else None
    if not match: raise ValueError('Invalid Dutch angle choice')
    strength,direction=match.groups()
    tilt=('' if strength=='normal' else strength+' ')+'dutch angle '+direction
    text=text.strip() if isinstance(text,str) else ''
    if re.fullmatch(r'The camera is tilted at a (?:(?:mild|strong)\s+)?dutch angle (?:counterclockwise|clockwise)\s*[.]?', text, re.I):
        text=''
    elif _TILT_ANY.search(text):
        if not _TILT_END.search(text): raise ValueError('The existing tilt is not a recognizable trailing clause; review the composition first.')
        text=_TILT_END.sub('',text).rstrip(' ,.')
    else: text=text.rstrip(' .')
    if not text: return 'The camera is tilted at a '+tilt
    return text+', at a '+tilt


_FRAMING = re.compile(r'^(?:full-body|ankle-up|knee-up|thigh-up|hip-up|waist-up|chest-up|foreshortened|ankle-cropped|knee-cropped|thigh-cropped|hip-cropped|waist-cropped|chest-cropped) framing\b', re.I)
_PLACEMENT = re.compile(r'\b(?:the\s+)?model\s+(?:is\s+)?(centered|off-center to the (?:top-left|top-right|bottom-left|bottom-right|left|right|top|bottom))\b', re.I)

def composition_choice_caption(text, node, option):
    """Change one unambiguous composition component and preserve the rest."""
    if not isinstance(text, str) or re.search(r'\b(?:no|not|without)\b', text, re.I):
        raise ValueError('This composition needs review before changing it from search.')
    if node == 'primary_framing':
        value=option.get('updates',{}).get('primary_framing')
        match=_FRAMING.search(text)
        if not value or not match: raise ValueError('Could not identify the framing in this composition; review it first.')
        return (value + text[match.end():]).rstrip(' .')
    if node == 'composition_placement':
        slot=option.get('updates',{}).get('off_center_slot')
        matches=list(_PLACEMENT.finditer(text))
        if not isinstance(slot, str) or len(matches)!=1: raise ValueError('Could not identify exactly one model placement; review the composition first.')
        match=matches[0]; value='centered' if not slot else 'off-center to the '+slot
        return (text[:match.start(1)]+value+text[match.end(1):]).rstrip(' .')
    raise ValueError('Invalid composition choice')
