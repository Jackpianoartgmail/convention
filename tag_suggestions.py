"""Match predicted caption text to real, currently applicable subject/action plates."""
import re
from itertools import product
import group
import trees
import appearance
import pose_suggestions


def candidates(tab, node_id, state, actions, piercing_sides):
    if state.get('group_mode'):
        return []  # A caption about one model is not evidence about every model.
    if tab == 'pose-actions':
        return [{'id':a['id'], 'label':a['label'], 'group':'singleton_action', 'action':a}
                for a in actions if not a.get('hidden') and a['id'] not in
                {x.get('id') for x in trees.pose_action_entries(state)}]
    if tab == 'beauty':
        page = next((x for x in appearance.TABS if x['id'] == node_id), None)
        if not page: raise ValueError('Unknown Beauty page')
        groups = [appearance.BY_ID[g] for g in page['groups']]
    elif tab == 'race':
        if node_id == 'race-unassigned':
            if state.get('subject_race'): return []
            return [{'id':'race\x1f'+label,'group':'race','label':label} for label in appearance.RACES]
        if not node_id.startswith('race:') or node_id[5:] not in appearance.RACES:
            raise ValueError('Unknown Race & Skin page')
        if state.get('subject_race') != node_id[5:]: return []
        groups = [appearance.BY_ID[g] for g in appearance.RACE_SKIN_GROUPS]
    else: raise ValueError('Unknown tag workflow')
    result=[]
    tags=state.get('beauty_tags') or {}
    for group in groups:
        for label in group['options']:
            if label in group.get('hidden_options', []) or label in tags.get(group['id'], []): continue
            if group['id'] == 'skin_tone' and label in appearance.SKIN_TONE_RESTRICTIONS.get(state.get('subject_race'), ()): continue
            if label in appearance.PIERCING_SIDE_LABELS and label not in piercing_sides: continue
            if group['id'] in ('pubic_hair_shape','pubic_hair_distribution') and 'Shaved / hairless' in tags.get('pubic_hair_amount', []): continue
            result.append({'id':group['id']+'\x1f'+label,'group':group['id'],'label':label})
    return result


_PAIR_TEXT = re.compile(r"\b(?:each other|one another|other (?:model|person|woman|man|girl|subject)|another (?:model|person|woman|man|girl|subject)|(?:both|two|three|four|several|multiple) (?:models|people|persons|women|men|girls|subjects|performers)|the models|their partner|her partner|his partner|kissing|embracing each other)\b", re.I)


def _action_variants(text, clothing):
    """Expand only actual plate alternatives. Applying still asks the user."""
    if not text: return []
    def combinations(groups):
        count=1
        for g in groups: count*=len(g['options'])
        if count > 64: return []
        return product(*(range(len(g['options'])) for g in groups))
    result=[]
    quoted=group.quoted_variant_groups([text])
    for choices in combinations(quoted):
        lookup={(tuple(g['options']),g['occurrence']):n for g,n in zip(quoted,choices)}
        phrase=group.resolve_quoted_variants(text,lookup)
        words=group.slash_variant_groups([phrase])
        for indexes in combinations(words):
            lookup={(tuple(g['options']),g['occurrence']):n for g,n in zip(words,indexes)}
            resolved=group.resolve_slash_variants(phrase,lookup)
            variants=[re.sub(r'(?<![\w-])X(?![\w-])',lambda _: item,resolved) for item in clothing[:64]] if re.search(r'(?<![\w-])X(?![\w-])',resolved) else [resolved]
            result.extend(x for x in variants if not _PAIR_TEXT.search(x))
            if len(result)>64: return []
    return result


def signatures(item):
    group, label = item['group'], item['label']
    if group == 'singleton_action':
        action=item['action']; texts=[]
        if not action.get('silent_name'): texts.append(action['label'])
        for mode in action['modes']:
            texts.extend(_action_variants(mode.get('text',''), action.get('clothing_items', [])))
        return [('ACTION',text) for text in texts if text.strip()]
    sample={'subject_race':label} if group == 'race' else {'beauty_tags':{group:[label]}}
    result = [(field, text) for field,text in appearance.caption_fields(sample) if text]
    if group == 'skin_undertone': result.append(('RACE / PHENOTYPE', label))
    if group == 'pubic_hair_distribution': result.append(('BEAUTY / APPEARANCE', 'dense in the centre with sparser edges'))
    if group == 'hair_style' and label in ('Side ponytail', 'Top ponytail'):
        result.append(('BEAUTY / APPEARANCE', 'high side ponytail'))
    return result


def _matches(text, phrase, group):
    text, phrase = pose_suggestions._text(text), pose_suggestions._text(phrase)
    if not phrase: return False
    # "No makeup" is an affirmative choice. Other negation is ambiguous.
    clean = re.sub(r'\bno makeup\b', 'bare makeup', text)
    needle = 'bare makeup' if phrase == 'no makeup' else phrase
    if re.search(r'\b(?:no|not|without)\b', clean): return False
    if group == 'race':
        return bool(re.match(r'^'+re.escape(needle)+r'(?!\w)(?!\s+(?:skin|hair|nipple|eyes))', clean))
    return bool(re.search(r'(?<!\w)'+re.escape(needle)+r'(?!\w)',clean))


def _matches_item(text, phrase, item):
    if _matches(text, phrase, item['group']): return True
    clean=pose_suggestions._text(text)
    if re.search(r'\b(?:no|not|without)\b',re.sub(r'\bno makeup\b','bare makeup',clean)): return False
    group,label=item['group'],item['label']
    if group == 'skin_undertone':
        word=pose_suggestions._text(label.removesuffix(' undertone'))
        words=[pose_suggestions._text(x.removesuffix(' undertone')) for x in appearance.BY_ID['skin_undertone']['options']]
        tail='(?:'+'|'.join(re.escape(x) for x in sorted(words,key=len,reverse=True))+r'|and)'
        if re.search(r'(?<!\w)'+re.escape(word)+r'(?:\s+'+tail+r'){0,10}\s+undertones?\b',clean): return True
    if group in ('skin_tone','skin_details'):
        adjective = (appearance.SKIN_TONE_ADJECTIVES if group == 'skin_tone' else appearance.SKIN_ADJECTIVES).get(label)
        if adjective:
            adjective=pose_suggestions._text(adjective)
            # Compiler joins multiple skin adjectives before the word skin.
            skin_words={pose_suggestions._text(v) for v in list(appearance.SKIN_TONE_ADJECTIVES.values())+list(appearance.SKIN_ADJECTIVES.values())}
            tail='(?:'+ '|'.join(re.escape(x) for x in sorted(skin_words,key=len,reverse=True))+r'|and)'
            return bool(re.search(r'(?<!\w)'+re.escape(adjective)+r'(?:\s+'+tail+r'){0,8}\s+skin\b',clean))
    if group in ('breasts','breast_quality','breast_shape','breast_modifiers') and label.endswith(' breasts'):
        adjective=label.removesuffix(' breasts').lower()
        adjective={'teardrop':'teardrop-shaped'}.get(adjective,adjective)
        adjectives=[o.removesuffix(' breasts').lower() for g in ('breasts','breast_quality','breast_shape','breast_modifiers') for o in appearance.BY_ID[g]['options'] if o.endswith(' breasts')]
        adjectives.append('teardrop-shaped')
        tail='(?:'+'|'.join(re.escape(pose_suggestions._text(x)) for x in sorted(adjectives,key=len,reverse=True))+')'
        return bool(re.search(r'(?<!\w)'+re.escape(pose_suggestions._text(adjective))+r'(?:\s+'+tail+r'){0,8}\s+breasts\b',clean))
    return False


def rank(items, predictions, groups, limit=1000):
    fields=('ACTION','BEAUTY / APPEARANCE','RACE / PHENOTYPE')
    sources={}
    for field in fields:
        fg=[g for g in groups if g.get('field')==field]
        if fg:
            def coverage(source):
                texts={pose_suggestions._text(p.get('text','')) for p in predictions.get(field,[]) if p.get('source')==source}
                lexical=sum(any(isinstance(o.get('scores',{}).get(source),(int,float)) for o in g.get('options',[])) for g in fg)
                return len(texts),lexical
            sources[field]=max(('dino','siglip','pose'),key=coverage)
    ranked=[]
    for item in items:
        evidence=[]
        for field, phrase in signatures(item):
            for pred in predictions.get(field,[]):
                score=pred.get('score')
                if field in sources and pred.get('source') != sources[field]: continue
                if isinstance(score,(int,float)) and not isinstance(score,bool) and 0<=score<=1 and _matches_item(pred.get('text',''),phrase,item):
                    evidence.append((score,pred.get('source','model'),pred['text'],phrase))
            for g in groups:
                if g.get('field') != field or not g.get('total'): continue
                for o in g.get('options',[]):
                    if not o.get('derived') and isinstance(o.get('count'),int) and _matches_item(o.get('text',''),phrase,item):
                        evidence.append((o['count']/g['total'],'lexical',o['text'],phrase))
        if evidence:
            score,source,text,phrase=max(evidence,key=lambda x:(x[0],x[1]=='lexical'))
            ranked.append({k:item[k] for k in ('id','label','group')} | {'score':score,'source':source,'evidence':text,'_phrase':phrase})
    # Avoid matching a generic tag inside a more specific tag in the same
    # predicted caption (e.g. Blonde in Golden blonde, or Bun in Top bun).
    # Identical text from different groups is ambiguous, not two choices.
    filtered=[]
    for item in ranked:
        phrase=pose_suggestions._text(item['_phrase'])
        if any(other is not item and other['evidence']==item['evidence'] and (
               (other['group'] != item['group'] and phrase == pose_suggestions._text(other['_phrase'])) or
               (phrase != pose_suggestions._text(other['_phrase']) and
                re.search(r'(?<!\w)'+re.escape(phrase)+r'(?!\w)',pose_suggestions._text(other['_phrase'])))) for other in ranked): continue
        filtered.append({k:v for k,v in item.items() if k != '_phrase'})
    return sorted(filtered,key=lambda x:-x['score'])[:limit]
