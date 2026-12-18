"""Two independent, manually assigned photo-production classifications."""

import hashlib

HARDWARE = 'photo_hardware'
SHOOT = 'shoot_type'
ORDER = (HARDWARE, SHOOT)

NODES = {
    HARDWARE: {
        'id': HARDWARE, 'title': '1. Camera / Hardware Tier',
        'prompt': 'Sort images by camera / hardware tier, then choose the shoot type.',
        'options': [
            {'id': 'professional_dslr', 'label': 'Professional DSLR photo', 'description': 'Pro lens compression, optical bokeh and high-end sensor clarity.'},
            {'id': 'smartphone', 'label': 'Smartphone photo', 'description': 'Clean modern phone shot, wide lens and broadly in focus, without optical bokeh.'},
            {'id': 'low_quality_amateur', 'label': 'Low-quality amateur photo', 'description': 'Grainy, compressed or blurry; older camera, disposable or webcam look.'},
            {'id': 'analog_film', 'label': 'Analog film photo', 'description': '35mm or vintage film grain.'},
            {'id': 'ai_reimagined_video', 'label': 'AI-reimagined video frame with a DSLR-style look',
             'description': 'AI-reimagined from a video screenshot to resemble a high-quality DSLR photo.'},
            {'id': 'ai_reimagined_smartphone', 'label': 'AI-reimagined smartphone photo with a DSLR-style look',
             'description': 'AI-reimagined from a low-quality smartphone photo to resemble a high-quality DSLR photo.'},
            {'id': 'ai_upscaled', 'label': 'AI Upscaled',
             'description': 'Professional DSLR photo enlarged with AI upscaling, without AI re-imagining.',
             'caption': 'AI-upscaled professional DSLR photo'},
        ],
    },
    SHOOT: {
        'id': SHOOT, 'title': '2. Shoot Type',
        'prompt': 'Sort images by production context, independently of hardware.',
        'options': [
            {'id': 'studio', 'label': 'Studio photoshoot', 'description': 'Inside a studio: seamless paper, cyclorama or studio set.'},
            {'id': 'on_location', 'label': 'On-location photoshoot', 'description': 'Professional production or equipment taken to a real location.'},
            {'id': 'interior', 'label': 'Interior shoot', 'description': 'A shoot in an indoor location such as a home, room or hotel.'},
            {'id': 'casting', 'label': 'Casting shoot', 'description': 'Plain wall, simple bikini or tank top, minimal styling; casting-call look.'},
            {'id': 'editorial', 'label': 'Editorial shot', 'description': 'A styled image conveying an editorial concept or story.'},
            {'id': 'red_carpet', 'label': 'Red carpet shot', 'description': 'An event photo in a red carpet setting, such as a premiere or awards arrival.'},
            {'id': 'track_and_field', 'label': 'Track and field photography', 'description': 'Photography of athletics such as track races, jumps or throws.'},
            {'id': 'lifestyle', 'label': 'Lifestyle shoot', 'description': 'Top-tier influencer or professional social content: curated, stylish setting and model-like posing.'},
            {'id': 'casual_snapshot', 'label': 'Casual snapshot', 'description': 'Everyday friend-camera or family-album shot, without professional staging.'},
            {'id': 'candid', 'label': 'Candid photo', 'description': 'Unposed and caught in the moment.'},
            {'id': 'self_timer', 'label': 'Self-timer photo', 'description': 'The subject poses after setting a phone or camera on a surface and starting its timer.'},
            {'id': 'mirror_selfie', 'label': 'Mirror selfie', 'description': 'Holding a phone in a mirror.'},
            {'id': 'body_selfie', 'label': 'Body selfie', 'description': 'A handheld self-portrait aimed mainly at the subject’s body; the face may or may not be visible.'},
            {'id': 'selfie', 'label': 'Selfie', 'description': 'Arm’s-length front-camera shot.'},
        ],
    },
}


# Display-only colors: stable per option and unrelated to saved captions.
HARDWARE_COLORS = {
    'professional_dslr': 3, 'smartphone': 4, 'low_quality_amateur': 6,
    'analog_film': 9, 'ai_reimagined_video': 5, 'ai_reimagined_smartphone': 8,
    'ai_upscaled': 2, '__silent_default__': 0,
}


def node(node_id):
    if node_id not in NODES:
        raise ValueError('Unknown photo production step')
    spec = NODES[node_id]
    options = [{**item, 'updates': {node_id: item['label']}} for item in spec['options']]
    options.append({'id': '__silent_default__', 'label': 'Unspecified / skip',
                    'description': 'Leave this detail untagged.', 'updates': {node_id: ''}})
    if node_id == HARDWARE:
        for option in options:
            option['color_slot'] = HARDWARE_COLORS[option['id']]
            option['color_family'] = 'hardware:' + option['id']
    return {**spec, 'options': options, 'buckets': options}


def filter_group(node_id, state):
    """Group the next phase by the preceding manual selection, including skips.

    Groups are derived rather than stored, so old workspaces, edits and undo
    immediately reflect the current selection without changing captions.
    """
    previous = HARDWARE if node_id == SHOOT else SHOOT if node_id == 'DONE' else None
    if previous is None:
        return 'all', 'All'
    value = state.get(previous)
    if not isinstance(value, str) or not value.strip():
        return previous + ':__silent_default__', 'Unspecified / skip'
    option = next((o for o in NODES[previous]['options'] if o['label'] == value), None)
    if option:
        return previous + ':' + option['id'], option['label']
    # Preserve unknown historical labels without conflating them with a skip.
    digest = hashlib.sha256(value.encode('utf-8')).hexdigest()
    return previous + ':legacy:' + digest, value


def caption_fields(state):
    pairs = []
    for node_id, field in ((HARDWARE, 'PHOTO HARDWARE'), (SHOOT, 'SHOOT TYPE')):
        value = state.get(node_id)
        option = next((option for option in NODES[node_id]['options'] if option['label'] == value), None)
        pairs.append((field, option.get('caption', value) if option else None))
    return pairs
