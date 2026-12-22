/* Full-page suggestion workspace. Predictions are saved separately from locks. */
const HS_MODES = ['pose', 'dino', 'siglip', 'all'];
let hsCentralModel = '';
const HS_COLORS = ['#375c89', '#684c80', '#326c65', '#815c36', '#3f6682', '#705279', '#835447', '#496d48', '#4e6187', '#6d6040'];
let hsImage = '', hsCaption = null, hsMode = 0, hsFolder = '', hsGeneration = 0, hsBusy = false;
let hsProgressToken = '', hsProgressTimer = null, hsGridSignature = '', hsImageToken = '';
let hsStopRequested = false, hsSelectionInitialized = false;
let hsActive = null, hsActiveQueue = [], hsActiveProcessing = false;
let hsLibraryWindow = null, hsLibraryDrag = null, hsLibraryLexicalSignature = '';
let hsCaptions = new Map(), hsMarqueeEnded = false, hsFlipDrag = null;
let hsLegWorkflow = null;
let hsLexical = null, hsLexicalSignature = '', hsLexicalGeneration = 0, hsLexicalTimer = null, hsLexicalPointerDown = false;
const hsLexicalChoices = new Map(), hsLexicalCache = new Map(), hsTierChoices = new Map(), hsDeferredRanks = new Set(), hsDeferredOrders = new Map();
let hsRestoreKey='', hsRestoreGeneration=0, hsRestoreRunning=false, hsPreloadRunning=false;
let hsPreloadGeneration=0, hsLexicalQueueRunning=false;
const hsPreloadSeen=new Map(), hsLexicalQueue=[], hsLexicalPending=new Map();
const hsFeedback = new Map();
const hsPredictions = new Map(), hsDismissals = new Map(), hsExpandedSuggestions = new Set();
function hs(id) { return document.getElementById(id); }
function hsKey(image = hsImage, model = hs('hs-model').value.trim(), folder = state.folder) { return JSON.stringify([folder, image, model]); }
async function hsApi(url, data) {
  const response = await fetch(url, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)});
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}
function hsStatus(text) { hs('hs-status').textContent = text; }
function hsCardFeedback(image, text, error = false) {
  hsFeedback.set(image, {text, error}); hsStatus(`${image}: ${text}`); hsRenderGrid();
}
function hsStartDrag(e, drag) {
  if (hsBusy) { e.preventDefault(); return; }
  hsFlipDrag = {...drag, folder:state.folder, selection:JSON.stringify(hsSelected())};
  e.dataTransfer.effectAllowed = 'copy'; e.dataTransfer.setData('text/plain', drag.text);
  hsStatus(drag.kind === 'flip' ? 'Drop on a highlighted image to flip its side.' : 'Drop on a highlighted image to apply this suggestion to it only.');
  hs('hs-grid').classList.add('hs-dragging');
}
function hsEndDrag() {
  hsFlipDrag = null; hs('hs-grid').classList.remove('hs-dragging');
  document.querySelectorAll('.hs-flip-over').forEach(card => card.classList.remove('hs-flip-over'));
}
function hsOpenLibrary() {
  if (hsLibraryWindow && !hsLibraryWindow.closed) { hsLibraryWindow.focus(); return; }
  hsLibraryWindow = window.open('/node-library', 'convention-node-library', 'popup,width=680,height=900');
  if (!hsLibraryWindow) hsStatus('Allow pop-ups to open the node library.');
}
window.addEventListener('message', event => {
  if (event.origin !== location.origin || event.source !== hsLibraryWindow) return;
  if (event.data?.type === 'convention-library-ready') hsPublishLexical(true);
  else if (event.data?.type === 'convention-lexical-apply') hsApplyLexicalFromLibrary(event.data);
  else if (event.data?.type === 'convention-node-drag-start' && (event.data.id === 'pelvis_side_sway' || /^dutch:(mild|normal|strong):(clockwise|counterclockwise)$/.test(event.data.id))) {
    hsLibraryDrag = {id:event.data.id, folder:state.folder, cacheToken:imageCacheToken};
    if (state.tab === 'headstart') hsStatus('Drop this choice on an image.');
  } else if (event.data?.type === 'convention-node-drag-end') hsLibraryDrag = null;
});
function hsPublishLexical(force=false) {
  if (!hsLibraryWindow || hsLibraryWindow.closed) return;
  const images=state.tab==='headstart'?hsSelected():[], image=images.length===1?images[0]:'';
  const mode=HS_MODES[hsMode];
  const groups=image && hsLexical?.image===image && hsLexical?.folder===state.folder
    ? hsVisibleLexicalGroups(image).map(group=>{
        const {allOptions, options, ...metadata}=group;
        return {...metadata,choices:hsLexicalSets(group,mode==='all'?hsFieldRankingSource(images,group.field,mode):mode)};
      }).sort((a,b)=>{
        const best=g=>Math.max(0,...g.choices.flatMap(set=>set.options.filter(o=>!o.derived).map(o=>o.count/g.total)));
        return best(b)-best(a);
      }) : [];
  const payload={type:'convention-lexical-context',image,count:images.length,groups,allLocked:!!image && !!hsLexical?.groups?.length && !groups.length,loading:!!hsLexical?.loading,warning:hsLexical?.updateError || hsLexical?.ranking_warning || '',mode};
  const signature=JSON.stringify(payload);if(!force && signature===hsLibraryLexicalSignature)return;
  hsLibraryLexicalSignature=signature;hsLibraryWindow.postMessage(payload,location.origin);
}
function hsApplyLexicalFromLibrary(data) {
  const images=hsSelected();
  if (hsBusy || state.tab!=='headstart' || images.length!==1 || images[0]!==data.image || !hsLexical || hsLexical.image!==data.image || hsLexical.folder!==state.folder || !hsCaptions.has(data.image)) {
    hsLibraryResult('The selection changed; choose the image again.'); hsPublishLexical(true); return;
  }
  const group=hsVisibleLexicalGroups(data.image).find(g=>g.id===data.group && g.field===data.field);
  const option=group?.options.find(o=>o.text===data.text);
  if(!option){hsLibraryResult('This lexical suggestion is no longer available.');return;}
  if(!group.triggerValid){hsLibraryResult('This suggestion is based on a changed choice. Wait for the lexical update.');return;}
  const locks=hsCaptions.get(data.image).locks || {};
  const entry={...option,source:'lexical',lexical_group:group.id,expected_trigger:{field:group.trigger_field,triggers:(hsLexical.triggers?.[group.trigger_field] || []).map(e=>({text:e.text,source:e.source}))}};
  const competing=(locks[data.field] || []).filter(lock=>hsSuggestionsConflict(entry,lock,data.field));
  if(competing.length && !confirm(`Replace these locked phrases with “${entry.text}”?\n\n${competing.map(lock=>`${data.image}: ${lock.text}`).join('\n')}\n\nEach listed phrase will be removed in full. You can undo.`))return;
  hsLock(data.field,entry,false,images,new Map([[data.image,{replace:competing.map(lock=>lock.text)}]]));
}
function hsLibraryResult(message) {
  if (hsLibraryWindow && !hsLibraryWindow.closed) hsLibraryWindow.postMessage({type:'convention-node-result',message}, location.origin);
}
async function hsApplyLibraryNode(image, drag) {
  if (hsBusy || state.folder !== drag.folder || imageCacheToken !== drag.cacheToken || !state.items[image]) {
    hsCardFeedback(image, 'The folder or image changed, or another operation is running. Try again.', true); return;
  }
  hsSetBusy(true);
  try {
    const caption = await hsApi('/api/suggestion_caption', {image});
    if (caption.folder !== drag.folder || state.folder !== drag.folder || imageCacheToken !== drag.cacheToken) throw new Error('The folder changed. Try again.');
    const isDutch=drag.id.startsWith('dutch:');
    const locks = caption.locks?.[isDutch ? 'COMPOSITION' : 'POSE DESCRIPTION'] || [];
    const result = await hsApi(isDutch ? '/api/node_library_dutch_angle' : '/api/node_library_side_sway', {folder:drag.folder, image, node:drag.id, expected_locks:locks.map(l=>({text:l.text, source:l.source}))});
    if (state.folder === drag.folder && imageCacheToken === drag.cacheToken) {
      syncState(result.state);
      const detail = result.after || 'Side-sway added to the structured pose';
      const note = result.structured ? '' : ' (caption only; workflow unchanged)';
      const message = result.changed ? `Applied: ${detail}${note}. Undo restores the previous state.` : 'Side-sway was already applied.';
      hsCardFeedback(image, message); hsLibraryResult(`${image}: ${message}`);
    }
  } catch (error) { if (state.folder === drag.folder) { hsCardFeedback(image, `Not changed: ${error.message}`, true); hsLibraryResult(`${image}: ${error.message}`); } }
  finally { hsSetBusy(false); }
}
function hsShowProgress(percent, stage) {
  const value = Math.max(0, Math.min(100, Math.floor(Number(percent) || 0)));
  hs('hs-progress').hidden = false;
  hs('hs-progress').setAttribute('aria-valuenow', String(value));
  hs('hs-progress').setAttribute('aria-valuetext', `${stage} — ${value}%`);
  hs('hs-progress-fill').style.width = `${value}%`;
  hs('hs-progress-label').textContent = `${stage} — ${value}%`;
}
function hsStartProgress() {
  clearInterval(hsProgressTimer);
  const token = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  hsProgressToken = token;
  hsShowProgress(0, 'Checking captions and starting');
  const poll = async () => {
    try {
      const progress = await hsApi('/api/learning_progress', {progress_id:token});
      if (hsProgressToken === token && progress.status !== 'pending') hsShowProgress(progress.percent, progress.stage);
    } catch (_) { /* The main request reports errors; retry progress on the next tick. */ }
  };
  hsProgressTimer = setInterval(poll, 500);
  poll();
  return token;
}
function hsFinishProgress(success) {
  clearInterval(hsProgressTimer); hsProgressTimer = null; hsProgressToken = '';
  if (success) hsShowProgress(100, 'Complete');
  else hsShowProgress(hs('hs-progress').getAttribute('aria-valuenow'), 'Stopped — see message above');
}
function hsSetBusy(busy) {
  hsBusy = busy;
  hs('hs-predict').disabled = busy || !state.images.length;
  hs('hs-model').disabled = busy;
  hs('hs-train').disabled = busy;
  hs('hs-add-folder').disabled = busy;
  hs('hs-generate-vectors').disabled = busy;
  hs('hs-import-cache').disabled = busy;
  if (state.tab === 'headstart') { hsRenderFields(); if (!busy) { hsMaybeRestorePredictions(); hsRunLexicalQueue(); hsMaybeLoadLexical(); hsStartLexicalPreload(); } }
}
function initHeadstart() {
  hsApi('/api/learning_status', {}).then(info => {
    hsCentralModel = info.model;
    // Always default to the central model, not a path saved by an earlier version.
    if (!hs('hs-model').value.trim()) hs('hs-model').value = hsCentralModel;
    if(state.tab==='headstart'){ hsMaybeRestorePredictions(); hsMaybeLoadLexical(); hsStartLexicalPreload(); }
    else if(['pose','camera','beauty','race','pose-actions'].includes(state.tab)) renderBuckets();
  }).catch(error => hsStatus('Could not open the learning pool: ' + error.message));
  hs('hs-model').addEventListener('change', () => {
    hsRestoreKey=''; hsRestoreGeneration++; hsRestoreRunning=false; hsPreloadGeneration++; hsPreloadSeen.clear();
    hsRenderGrid(); hsRenderFields(); hsMaybeRestorePredictions(); hsMaybeLoadLexical(); hsStartLexicalPreload();
    if(['pose','camera','beauty','race','pose-actions'].includes(state.tab)) renderBuckets();
  });
  hs('hs-prev-mode').onclick = () => { hsMode = (hsMode + HS_MODES.length - 1) % HS_MODES.length; hsRenderFields(); };
  hs('hs-next-mode').onclick = () => { hsMode = (hsMode + 1) % HS_MODES.length; hsRenderFields(); };
  hs('hs-predict').onclick = hsPredict;
  hs('hs-open-library').onclick = hsOpenLibrary;
  hs('hs-lexical-retry').onclick = () => { hsLexicalSignature=''; hsMaybeLoadLexical(); };
  const fields=hs('hs-fields');
  const flushLexical=()=>{if(fields._hsPendingLexical)hsRefreshLexicalRows();};
  fields.addEventListener('pointerdown',e=>{if(e.target.closest('.hs-plate'))hsLexicalPointerDown=true;});
  for(const event of ['pointermove','pointerleave','focusout'])fields.addEventListener(event,()=>setTimeout(flushLexical,0));
  for(const event of ['pointerup','pointercancel'])window.addEventListener(event,()=>{hsLexicalPointerDown=false;setTimeout(flushLexical,0);});
  hs('hs-stop').onclick = () => { hsStopRequested = true; hs('hs-stop').disabled = true; hsStatus('Stopping after the current batch…'); };
  hs('hs-train').onclick = hsTrain;
  hs('hs-add-folder').onclick = hsAddFolder;
  hs('hs-generate-vectors').onclick = hsGenerateVectors;
  hs('hs-import-cache').onclick = hsImportCache;
  hs('hs-restore').onclick = () => { hsDismissals.delete(hsContextKey(hsSelected())); hsRenderFields(); };
  hs('hs-deactivate').onclick = () => { hsActive = null; hsRenderFields(); };
  hsSetupMarquee();
}
function hsSelected() { return state.images.filter(image => state.selected.has(image) && state.items[image]); }
function hsContextKey(images) {
  return images.length === 1 ? hsKey(images[0]) : JSON.stringify([state.folder, 'batch', hs('hs-model').value.trim(), ...[...images].sort()]);
}
function hsSelectionChanged() {
  hsSelectionInitialized = true; hsFlipDrag = null;
  hsCaptions.clear(); hsCaption = null; hsGeneration++;
  const selected = hsSelected(); hsImage = selected.includes(hsImage) ? hsImage : (selected[0] || '');
  renderHeadstart();
}
function hsSelectImage(image, event = {}) {
  if (!state.items[image]) return;
  if (event.shiftKey || event.ctrlKey || event.metaKey) {
    if (state.selected.has(image)) state.selected.delete(image); else state.selected.add(image);
  } else { state.selected = new Set([image]); }
  hsImage = state.selected.has(image) ? image : '';
  hsSelectionChanged();
}
function hsSetupMarquee() {
  const grid = hs('hs-grid'); let drag = null;
  grid.addEventListener('mousedown', e => {
    if (e.button !== 0 || e.target.closest('button')) return;
    drag = {x:e.clientX, y:e.clientY, base:new Set(state.selected), additive:e.ctrlKey || e.metaKey || e.shiftKey, moved:false};
    if (!e.target.closest('.card')) e.preventDefault();
  });
  window.addEventListener('mousemove', e => {
    if (!drag) return;
    if (Math.abs(e.clientX-drag.x) < 4 && Math.abs(e.clientY-drag.y) < 4 && !drag.moved) return;
    drag.moved = true;
    const x1=Math.min(drag.x,e.clientX), x2=Math.max(drag.x,e.clientX), y1=Math.min(drag.y,e.clientY), y2=Math.max(drag.y,e.clientY);
    const box=hs('marquee'); Object.assign(box.style,{display:'block',left:x1+'px',top:y1+'px',width:(x2-x1)+'px',height:(y2-y1)+'px'});
    state.selected = drag.additive ? new Set(drag.base) : new Set();
    for (const card of grid.children) {
      const r=card.getBoundingClientRect(); if (!(r.right<x1 || r.left>x2 || r.bottom<y1 || r.top>y2)) state.selected.add(card.dataset.img);
      card.classList.toggle('selected', state.selected.has(card.dataset.img));
    }
  });
  window.addEventListener('mouseup', () => {
    if (!drag) return;
    const moved=drag.moved; drag=null; hs('marquee').style.display='none';
    if (moved) { hsMarqueeEnded = true; setTimeout(() => { hsMarqueeEnded = false; }, 0); hsSelectionChanged(); }
  });
}
function hsPrediction(image) {
  const prediction = hsPredictions.get(hsKey(image));
  return prediction && (prediction.group_mode === undefined || prediction.group_mode === !!state.items[image]?.state?.group_mode) ? prediction : null;
}
// Image-local search combines the same searchable tags as the other tabs with
// the node library. Workflow-only results remain explicitly browse-only until
// their context-specific application has been implemented.
let hsCatalogPromise=null, hsCatalogKey='';
function hsGetSearchCatalog() {
  const key=JSON.stringify([state.folder,state.groupCustomModules]);
  if(!hsCatalogPromise || key!==hsCatalogKey) {
    hsCatalogKey=key;
    hsCatalogPromise=hsApi('/api/node_library_catalog',{}).catch(error=>{hsCatalogPromise=null;throw error;});
  }
  return hsCatalogPromise;
}
async function hsSearchArchetype(image,node,optionId,folder,token) {
  const request={folder,image,node,option_id:optionId};
  try {
    const preview=await hsApi('/api/headstart_search_archetype',{...request,preview:true});
    if(state.folder!==folder || imageCacheToken!==token || !state.items[image])throw new Error('The folder or image changed.');
    if(preview.confirm) {
      const changes=preview.changes.map(c=>`${c.field}:\n  Before: ${c.before || '(empty)'}\n  After: ${c.after || '(empty)'}`).join('\n\n');
      const locks=preview.replaced_locks.length ? `\n\nThe entire existing POSE DESCRIPTION lock will be replaced:\n${preview.replaced_locks.join('\n')}` : '';
      const review=preview.review_required ? '\n\nThe Pose workflow will require a review of affected later choices.' : '';
      if(!confirm(`Apply ${preview.pose} to ${image}?\n\n${changes || 'The pose workflow choice will be updated.'}${locks}${review}\n\nUndo restores the previous annotations.`))return;
    }
    const data=await hsApi('/api/headstart_search_archetype',{...request,expected:preview});
    if(state.folder===folder && imageCacheToken===token){syncState(data);hsCardFeedback(image,`Applied: ${preview.pose}.${preview.review_required ? ' Review affected Pose workflow choices.' : ''} Undo restores the previous state.`);}
  } catch(error) {if(state.folder===folder)hsCardFeedback(image,`Not changed: ${error.message}`,true);}
}
async function hsSearchComposition(image,node,optionId,folder,token) {
  const request={folder,image,node,option_id:optionId};
  try {
    const preview=await hsApi('/api/headstart_search_composition',{...request,preview:true});
    if(state.folder!==folder || imageCacheToken!==token || !state.items[image])throw new Error('The folder or image changed.');
    const data=await hsApi('/api/headstart_search_composition',{...request,expected:preview});
    if(state.folder===folder && imageCacheToken===token){syncState(data);hsCardFeedback(image,`Applied: ${preview.after} (caption only; workflow unchanged). Undo restores the previous caption.`);}
  } catch(error) {if(state.folder===folder)hsCardFeedback(image,`Not changed: ${error.message}`,true);}
}
async function hsSearchProduction(image,node,optionId,folder,token) {
  const request={folder,image,node,option_id:optionId};
  try {
    const preview=await hsApi('/api/headstart_search_production',{...request,preview:true});
    if(state.folder!==folder || imageCacheToken!==token || !state.items[image])throw new Error('The folder or image changed.');
    if(preview.conflicts.length && !confirm(`Replace these locked phrases with "${preview.text}"?\n\n${preview.conflicts.join('\n')}\n\nEach listed phrase is replaced in full. You can undo.`))return;
    const data=await hsApi('/api/headstart_search_production',{...request,expected:{locks:preview.locks,text:preview.text,replace:preview.conflicts}});
    if(state.folder===folder && imageCacheToken===token){syncState(data);hsCardFeedback(image,`Applied: ${preview.text}. Undo restores the previous caption.`);}
  } catch(error) {if(state.folder===folder)hsCardFeedback(image,`Not changed: ${error.message}`,true);}
}
async function hsSearchSubject(image,group,label,tab,folder,token) {
  const request={tab,group,label,images:[image],remove:false};
  try {
    const preview=await hsApi('/api/subject_label',{...request,search_preview:true});
    if(state.folder!==folder || imageCacheToken!==token || !state.items[image])throw new Error('The folder or image changed.');
    if(preview.conflicts.length && !confirm(`Replace these locked phrases with "${preview.text}"?\n\n${preview.conflicts.join('\n')}\n\nEach listed phrase is replaced in full. You can undo.`))return false;
    request.search_expected={folder,field:preview.field,text:preview.text,locks:preview.locks,replace:preview.conflicts};
    const data=await hsApi('/api/subject_label',request);
    if(state.folder===folder && imageCacheToken===token){syncState(data);hsCardFeedback(image,`Applied: ${preview.text}. Undo restores the previous caption.`);}
  } catch(error) {if(state.folder===folder)hsCardFeedback(image,`Not changed: ${error.message}`,true);return false;}
}
function hsImageSearch(image) {
  const wrap=document.createElement('div');wrap.className='beauty-search hs-image-search';
  for(const type of ['mousedown','mouseup','click','dblclick','keydown'])wrap.addEventListener(type,e=>e.stopPropagation());
  const input=document.createElement('input');input.type='search';input.autocomplete='off';input.maxLength=120;input.placeholder='Search all choices…';
  input.setAttribute('aria-label',`Search choices for ${image}`);
  const results=document.createElement('div');results.className='beauty-search-results';results.setAttribute('aria-live','polite');
  wrap.append(input,results);let generation=0,timer;
  const stack=searchStack(wrap,input);
  async function update() {
    const query=input.value.trim(), folder=state.folder, token=imageCacheToken, gen=++generation;
    results.replaceChildren();if(!query)return;
    const note=document.createElement('div');note.className='beauty-search-empty';note.textContent='Searching…';results.appendChild(note);
    let library;
    try {library=await hsGetSearchCatalog();} catch(error) {if(gen===generation)note.textContent='Could not load choices. Try again.';return;}
    if(gen!==generation || folder!==state.folder || token!==imageCacheToken || !state.items[image])return;
    const item=state.items[image].state || {}, race=item.subject_race;
    const excluded=state.appearanceSchema.skin_tone_restrictions[race] || [];
    const appearances=beautySearchCatalog(true).filter(e=>!(e.group==='skin_tone' && excluded.includes(e.title)) &&
      !(!item.group_mode && ['pubic_hair_shape','pubic_hair_distribution'].includes(e.group) && item.beauty_tags?.pubic_hair_amount?.includes('Shaved / hairless')));
    const actions=soloActionSearchCatalog();
    const nodes=library.sections.flatMap(section=>section.items.filter(e=>e.kind!=='appearance' && !(section.id==='custom_singleton_action')).map(e=>({
      title:e.label, section:`${section.tab} — ${section.title}`, words:`${e.label} ${e.description || ''} ${section.title} ${section.tab}`,
      nodeId:e.id, nodeSection:section.id, applyNode:e.apply_node || section.id, applyId:e.apply_id || e.id, kind:(['pose_action','custom_pose_action'].includes(section.id) && !['none','continue_actions'].includes(e.id)) ? 'pose_workflow' : e.kind
    })));
    const matches=searchBeautyOptions([...actions,...appearances,...nodes],query,Infinity);
    results.replaceChildren();
    if(!matches.length){note.textContent='No matching choices.';results.appendChild(note);return;}
    for(const match of matches.slice(0,60)){
      const row=document.createElement('div');row.className='beauty-search-row';
      const button=document.createElement('button');button.type='button';button.className='beauty-search-result';
      button.dataset.label=match.title;if(match.group)button.dataset.group=match.group;
      if(match.nodeId)button.dataset.nodeId=match.nodeId;
      button.append(document.createTextNode(match.title));const section=document.createElement('small');section.textContent=match.section;button.appendChild(section);
      let select=null;
      if(match.plate){
        select=document.createElement('select');select.className='beauty-search-select';select.setAttribute('aria-label',`${match.title} choice for ${image}`);
        for(const choice of piercingChoices(match.plate,[image])){const option=document.createElement('option');option.value=choice.label;option.textContent=choice.title;select.appendChild(option);}
        const mentioned=mentionedChoice([...select.options].map(o=>({title:o.textContent,value:o.value})),query,match.plate.title);
        if(mentioned)select.value=mentioned.value;
        else if(match.plate.title==='Ponytail')select.value=[...select.options].find(o=>o.textContent==='Back')?.value || select.value;
        else if(match.plate.title==='Pierced')select.value=[...select.options].find(o=>o.textContent==='Both')?.value || select.value;
      }
      const supported=match.actionId || match.group || ['dutch_angle','side_sway','pose_workflow','production','composition_choice','pose_archetype'].includes(match.kind);
      if(!supported || ((match.actionId || match.kind==='pose_workflow') && item.group_mode)){
        button.setAttribute('aria-disabled','true');button.title=(match.actionId || match.kind==='pose_workflow')?'Pose actions here are for single images.':'Browse only — apply this context-dependent choice in its original workflow.';
        section.textContent+=' · browse only';
      } else {
        button.title='Apply to this image';
        const apply=async value=>{
          if(hsBusy){hsCardFeedback(image,'Wait for the current operation to finish, then try again.',true);return false;}
          if(state.folder!==folder || imageCacheToken!==token || !state.items[image])return false;
          if(match.kind==='pose_archetype'){await hsSearchArchetype(image,match.applyNode,match.applyId,folder,token);return;}
          if(match.kind==='composition_choice'){await hsSearchComposition(image,match.nodeSection,match.nodeId,folder,token);return;}
          if(match.kind==='production'){await hsSearchProduction(image,match.nodeSection,match.nodeId,folder,token);return;}
          if(match.kind==='pose_workflow'){await setPoseActionTags([image],match.nodeId,'add',false,true);return;}
          if(match.nodeId){await hsApplyLibraryNode(image,{id:match.nodeId,folder,cacheToken:token});return;}
          if(match.actionId){await setPoseActionTags([image],match.actionId,'add',true,true);return;}
          if(state.items[image]?.state?.group_mode) {
            const locks=hsItemLocks(image);
            const field=match.group==='race' || ['skin_tone','skin_undertone'].includes(match.group) || (match.group==='skin_details' && value!=='Fine body hair') ? 'RACE / PHENOTYPE' : match.group==='clothing' ? 'CLOTHING' : 'BEAUTY / APPEARANCE';
            if((locks[field] || []).length) {
              hsCardFeedback(image,`This group has locked ${field} text. Unlock that field before using the group person picker; its structured edits would otherwise be hidden.`,true);return;
            }
            chooseGroupSearchTarget(image,match.group,value,match.tab || 'beauty');
          } else return await hsSearchSubject(image,match.group,value,match.tab || 'beauty',folder,token);
        };
        stack(button,match.nodeId || match.actionId || `${match.group}|${match.title}`,()=>{
          const value=select?select.value:match.title;
          return {name:select?value:match.title, single:!match.nodeId && !match.actionId && !!state.items[image]?.state?.group_mode, run:()=>apply(value)};
        });
      }
      row.appendChild(button);if(select)row.appendChild(select);results.appendChild(row);
    }
    if(matches.length>60){const more=document.createElement('div');more.className='beauty-search-empty';more.textContent=`Showing 60 of ${matches.length} matches. Refine your search.`;results.appendChild(more);}
  }
  input.addEventListener('input',()=>{generation++;results.replaceChildren();clearTimeout(timer);timer=setTimeout(update,120);});
  input.addEventListener('focus',()=>{if(input.value.trim() && !results.childElementCount)update();});
  input.addEventListener('keydown',e=>{if(e.key==='Escape'){input.value='';generation++;results.replaceChildren();e.preventDefault();}else if(e.key==='ArrowDown'){results.querySelector('button:not([aria-disabled="true"])')?.focus();e.preventDefault();}});
  wrap.addEventListener('focusout',()=>setTimeout(()=>{if(!wrap.contains(document.activeElement)){generation++;results.replaceChildren();}},0));
  return wrap;
}
// Show both workflow tags and caption locks: locks override the corresponding
// generated field, but must not make the underlying saved choices disappear.
function hsRenderImageTags(stickers, image) {
  const item=state.items[image] || {}, data=item.state || {}, locks=hsItemLocks(image);
  const fieldFor=(group,label)=>group==='race' || ['skin_tone','skin_undertone'].includes(group) || (group==='skin_details' && label!=='Fine body hair') ? 'RACE / PHENOTYPE' : group==='clothing' ? 'CLOTHING' : group==='lower_anatomy' && !data.group_mode ? 'LOWER ANATOMY DETAIL' : 'BEAUTY / APPEARANCE';
  const tags=[];
  const add=(label, title, remove, options={})=>tags.push({label,title,remove,...options});
  const subject=(group,label,prefix='',remove=null,mismatch=false)=>{
    if(typeof label!=='string' || !label)return;
    const field=fieldFor(group,label), masked=!!locks[field]?.length;
    const title=(group==='race'?'Race / Phenotype':state.appearanceSchema.groups.find(g=>g.id===group)?.title || group);
    add(prefix+label, `${title}${mismatch ? ' — saved group count differs, not exported' : masked ? ` — caption controlled by the ${field} lock` : ''}`, remove || (()=>hsRemoveSubject(image,group,label)), {group,masked:masked || mismatch, mismatch});
  };
  if(data.subject_race) subject('race',data.subject_race,data.group_mode?'Image-wide: ':'');
  for(const [group,labels] of Object.entries(data.beauty_tags || {})) if(Array.isArray(labels))
    for(const label of labels) subject(group,label,data.group_mode?'Image-wide: ':'');
  if(item.pose_archetype_choice) {
    const masked=!!locks['POSE DESCRIPTION']?.length && !item.pose_archetype_lock;
    add(item.pose_archetype_choice.split(' (')[0], `Pose workflow choice${masked ? ' — caption controlled by the POSE DESCRIPTION lock' : ''}`,
        ()=>hsRemoveArchetype(image,data.pose_archetype), {poseArchetype:data.pose_archetype,masked});
  }
  for(const action of item.pose_actions || []) {
    const label=action.label || action.caption;if(!label)continue;
    add(label, `Action${locks.ACTION?.length ? ' — caption controlled by the ACTION lock' : ''}`, ()=>hsRemoveAction(image,action.id), {masked:!!locks.ACTION?.length,actionId:action.id});
  }
  if(data.pelvis_side_sway || item.side_sway_lock_removable) add('Side-sway', 'Remove side-sway without removing the rest of the pose', ()=>hsRemoveTagRequest(image,'/api/headstart_remove_side_sway',{folder:state.folder,image,expected_locks:(locks['POSE DESCRIPTION'] || []).map(({text,source})=>({text,source}))}), {masked:!!locks['POSE DESCRIPTION']?.length && !item.side_sway_lock_removable});
  if(data.group_mode && data.group_race_skin) {
    const group=data.group_race_skin, mismatch=group.count!==data.group_macro?.count;
    const names={left_right:{first:'Left',middle:'Middle',last:'Right'},front_back:{first:'Near',middle:'Middle',last:'Far'},upper_lower:{first:'Upper',middle:'Middle',last:'Lower'}}[group.axis] || {};
    const person=(values,prefix,operation,extra)=>{
      for(const field of ['race','skin_tone','skin_undertone']) for(const label of (Array.isArray(values?.[field])?values[field]:values?.[field]?[values[field]]:[]))
        subject(field,label,prefix,()=>hsRemoveGroupTag(image,operation,{...extra,field,label,expected_count:group.count}),mismatch);
      for(const [field,labels] of Object.entries(values?.beauty_tags || {})) if(Array.isArray(labels)) for(const label of labels)
        subject(field,label,prefix,()=>hsRemoveGroupTag(image,operation,{...extra,field,label,expected_count:group.count}),mismatch);
    };
    for(const [slot,values] of Object.entries(group.slots || {})) person(values,`${names[slot] || slot}: `,'remove',{slot});
    person(group.man_labels,'Man: ','man_remove',{});
    for(const category of ['counts','beauty_counts']) for(const [field,values] of Object.entries(group[category] || {})) for(const [label,n] of Object.entries(values || {}))
      subject(field,label,`${n} models: `,()=>hsRemoveGroupTag(image,'count',{field,label,amount:0,expected_count:group.count}),mismatch);
    if(mismatch) add('Group count changed — assignments not exported','Review group assignments on the Group page',null,{masked:true});
  }
  for(const [field,entries] of Object.entries(locks)) for(const entry of Array.isArray(entries)?entries:[]) {
    if(!entry || typeof entry.text!=='string')continue;
    if(field==='POSE DESCRIPTION' && item.pose_archetype_lock)continue;
    add(`${field}: ${entry.text}`,`Locked ${field}: ${entry.text}`,()=>hsRemoveLock(image,field,entry),{locked:true});
  }
  for(const tag of tags){
    const sticker=document.createElement('span');sticker.className='subject-sticker hs-card-sticker';
    sticker.classList.toggle('hs-structured-sticker',!tag.locked);sticker.classList.toggle('hs-masked-sticker',!!tag.masked);
    if(tag.group){sticker.dataset.group=tag.group;sticker.dataset.subjectColor=state.appearanceSchema.colors[tag.group] || '';}
    if(tag.actionId)sticker.dataset.actionId=tag.actionId;
    if(tag.poseArchetype)sticker.dataset.poseArchetype=tag.poseArchetype;
    sticker.title=tag.title;sticker.append(document.createTextNode(tag.label));
    if(tag.masked){const hint=document.createElement('small');hint.textContent=tag.mismatch?' · not exported':' · locked field';sticker.appendChild(hint);}
    if(tag.remove){const remove=document.createElement('button');remove.type='button';remove.textContent='×';remove.setAttribute('aria-label',`Remove ${tag.label} from ${image}`);remove.title=`Remove ${tag.label}`;
      for(const type of ['mousedown','mouseup','click','keydown'])remove.addEventListener(type,e=>e.stopPropagation());
      remove.onclick=()=>tag.remove();sticker.appendChild(remove);}
    stickers.appendChild(sticker);
  }
  stickers.hidden=!tags.length;
}
async function hsRemoveArchetype(image,archetype) {
  const folder=state.folder,token=imageCacheToken;
  if(hsBusy){hsCardFeedback(image,'Wait for the current operation to finish.',true);return;}
  hsSetBusy(true);
  try {
    const request={folder,image,archetype};
    const preview=await hsApi('/api/headstart_remove_archetype',{...request,preview:true});
    if(state.folder!==folder || imageCacheToken!==token || !state.items[image])throw new Error('The folder or image changed.');
    if(preview.review_required || preview.lock_has_modifier || preview.changes.some(c=>c.field!=='POSE DESCRIPTION')) {
      const changes=preview.changes.map(c=>`${c.field}:\n  Before: ${c.before || '(empty)'}\n  After: ${c.after || '(empty)'}`).join('\n\n');
      const lockNote=preview.lock_has_modifier ? `\n\nThis also removes the matching pose lock, including its modifier:\n${preview.removed_lock}` : '';
      if(!confirm(`Remove this pose choice from ${image}?\n\n${changes}${lockNote}\n\nLater Pose choices are kept, but may need review when choosing a new pose. Undo restores the previous state.`))return;
    }
    const result=await hsApi('/api/headstart_remove_archetype',{...request,expected:preview});
    if(state.folder===folder && imageCacheToken===token){syncState(result);hsCardFeedback(image,'Pose choice removed. Undo restores it.');}
  } catch(error){if(state.folder===folder)hsCardFeedback(image,`Not changed: ${error.message}`,true);}
  finally {hsSetBusy(false);}
}
async function hsRemoveTagRequest(image,url,body) {
  const folder=state.folder,token=imageCacheToken;
  if(hsBusy){hsCardFeedback(image,'Wait for the current operation to finish.',true);return;}
  hsSetBusy(true);
  try {const result=await hsApi(url,body);if(state.folder===folder && imageCacheToken===token){syncState(result);hsCardFeedback(image,'Tag removed. Undo restores it.');}}
  catch(error){if(state.folder===folder)hsCardFeedback(image,`Not changed: ${error.message}`,true);}
  finally {hsSetBusy(false);}
}
function hsRemoveSubject(image,group,label) {
  return hsRemoveTagRequest(image,'/api/subject_label',{tab:group==='race' || (state.appearanceSchema.race_skin_groups || []).includes(group)?'race':'beauty',group,label,images:[image],remove:true});
}
function hsRemoveAction(image,id) {return hsRemoveTagRequest(image,'/api/pose_action_tag',{images:[image],option_id:id,operation:'remove'});}
function hsRemoveGroupTag(image,operation,options){return hsRemoveTagRequest(image,'/api/group_race_skin',{image,operation,...options});}
function hsRemoveLock(image,field,entry) {
  return hsRemoveTagRequest(image,'/api/suggestion_lock',{folder:state.folder,image,field,text:entry.text,source:entry.source,remove:true,
    expected_locks:(hsItemLocks(image)[field] || []).map(({text,source})=>({text,source}))});
}
function hsRenderGrid() {
  const grid = hs('hs-grid');
  const signature = JSON.stringify([state.folder, state.images, imageCacheToken]);
  if (signature !== hsGridSignature) {
    hsGridSignature = signature; grid.replaceChildren();
    for (const image of state.images) {
      const card = document.createElement('div'); card.className = 'card'; card.dataset.img = image;
      card.tabIndex = 0; card.setAttribute('role', 'button'); card.setAttribute('aria-label', image);
      const thumb = document.createElement('img'); thumb.loading = 'lazy'; thumb.alt = '';
      thumb.src = `/api/image?name=${encodeURIComponent(image)}&folder=${encodeURIComponent(state.folder)}&v=${imageCacheToken}`;
      const footer = document.createElement('div'); footer.className = 'card-footer'; footer.textContent = image;
      const status = document.createElement('div'); status.className = 'hs-card-status';
      const feedback = document.createElement('div'); feedback.className = 'hs-card-feedback'; feedback.setAttribute('aria-live', 'polite');
      const stickers = document.createElement('div'); stickers.className = 'subject-stickers hs-card-stickers';
      card.append(hsImageSearch(image), thumb, footer, status, feedback, stickers);
      card.onclick = e => { if (hsMarqueeEnded) return;
        showClickedImageInViewer(image);
        if (hsActive && e.shiftKey && !e.ctrlKey && !e.metaKey && !e.altKey) { e.preventDefault(); hsQueueActiveImage(image); return; }
        hsSelectImage(image, e); };
      card.ondragover = e => {
        const types = Array.from(e.dataTransfer?.types || []);
        const libraryPayload = types.includes('application/x-convention-node') || (hsLibraryDrag && types.includes('text/plain'));
        if (libraryPayload && !hsBusy) { e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; card.classList.add('hs-flip-over'); return; }
        if (!hsFlipDrag || hsBusy) return;
        e.preventDefault(); const selected = state.selected.has(image);
        e.dataTransfer.dropEffect = selected ? 'copy' : 'none'; card.classList.toggle('hs-flip-over', selected);
        if (!selected && hsFeedback.get(image)?.text !== 'Select this image before dropping a suggestion.') {
          hsCardFeedback(image, 'Select this image before dropping a suggestion.', true);
        } };
      card.ondragleave = e => { if (!card.contains(e.relatedTarget)) card.classList.remove('hs-flip-over'); };
      card.ondrop = e => {
        const transfer = e.dataTransfer, node = transfer?.getData('application/x-convention-node');
        const fallback = hsLibraryDrag && ['Convention node: '+hsLibraryDrag.id, 'Convention node: Side-sway'].includes(transfer?.getData('text/plain'));
        if (node === 'pelvis_side_sway' || /^dutch:(mild|normal|strong):(clockwise|counterclockwise)$/.test(node || '') || fallback) {
          e.preventDefault(); e.stopPropagation(); const drag=hsLibraryDrag || {id:node,folder:state.folder,cacheToken:imageCacheToken}; hsLibraryDrag=null;
          card.classList.remove('hs-flip-over'); hsApplyLibraryNode(image, drag); return; }
        if (!hsFlipDrag) return; e.preventDefault(); e.stopPropagation();
        const drag = hsFlipDrag; hsEndDrag();
        if (!state.selected.has(image)) { hsCardFeedback(image, 'Select this image before dropping a suggestion.', true); return; }
        if (drag.kind === 'flip') hsFlipOnImage(image, drag); else hsApplyOnImage(image, drag); };
      card.onkeydown = e => { if (e.target !== card) return; if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); showClickedImageInViewer(image); if (hsActive && e.shiftKey && !e.ctrlKey && !e.metaKey && !e.altKey) hsQueueActiveImage(image); else hsSelectImage(image, e); } };
      grid.appendChild(card);
    }
  }
  for (const card of grid.children) {
    const selected = state.selected.has(card.dataset.img);
    card.classList.toggle('selected', selected); card.setAttribute('aria-pressed', String(selected));
    const prediction = hsPrediction(card.dataset.img);
    const status = card.querySelector('.hs-card-status');
    status.textContent = prediction ? (prediction.warnings?.length ? 'Suggestions with warnings' : 'Suggestions ready') : 'Not predicted yet';
    status.classList.toggle('warning', !!prediction?.warnings?.length);
    const feedback = hsFeedback.get(card.dataset.img), feedbackEl = card.querySelector('.hs-card-feedback');
    feedbackEl.textContent = feedback?.text || ''; feedbackEl.classList.toggle('error', !!feedback?.error); feedbackEl.hidden = !feedback;
    const stickers = card.querySelector('.hs-card-stickers'); stickers.replaceChildren();
    hsRenderImageTags(stickers,card.dataset.img);
  }
}
async function renderHeadstart() {
  if (state.tab !== 'headstart') return;
  if (hsFolder !== state.folder || (hsImageToken && hsImageToken !== imageCacheToken)) {
    const changedFolder = hsFolder !== state.folder;
    hsFolder = state.folder; if (changedFolder) { hsImage = ''; hsSelectionInitialized = false; }
    hsCaption = null; hsCaptions.clear(); hsActive = null; hsActiveQueue = []; hsLibraryDrag = null; hsGeneration++;
    hsPredictions.clear(); hsDismissals.clear(); hsExpandedSuggestions.clear(); hsFeedback.clear(); hsGridSignature = '';
    hsRestoreKey=''; hsRestoreGeneration++; hsRestoreRunning=false; hsPreloadGeneration++; hsPreloadSeen.clear(); hsLexicalCache.clear(); hsDeferredRanks.clear(); hsDeferredOrders.clear();
    // Do not show the previous folder's fields while the new captions load.
    hs('hs-fields').replaceChildren();
  }
  hsImageToken = imageCacheToken;
  state.selected = new Set([...state.selected].filter(i => state.items[i]));
  // Default to the first image only when entering an empty workspace selection.
  if (!state.selected.size && state.images.length && !hsSelectionInitialized) { hsImage = state.images[0]; state.selected.add(hsImage); }
  hsSelectionInitialized = true;
  const images = hsSelected();
  if (!images.includes(hsImage)) hsImage = images[0] || '';
  hsCaption = null; hsCaptions.clear(); if (!hsActiveProcessing) hsFeedback.clear();
  hsRenderGrid();
  hs('hs-image-name').textContent = images.length > 1 ? `${images.length} images selected — suggestions apply to the batch` : (hsImage || 'Select an image.');
  hsSetBusy(hsBusy); hsRenderFields();
  if (!images.length) return;
  const folder = state.folder, gen = ++hsGeneration, signature = JSON.stringify(images);
  try {
    const data = images.length === 1 ? {items:[await hsApi('/api/suggestion_caption', {image:images[0]})]} : await hsApi('/api/suggestion_captions', {images, folder});
    if (state.tab !== 'headstart' || gen !== hsGeneration || state.folder !== folder || JSON.stringify(hsSelected()) !== signature) return;
    hsCaptions = new Map(data.items.map(item => [item.image, item])); hsCaption = hsCaptions.get(hsImage) || null; hsRenderFields(); hsMaybeLoadLexical();
  } catch (error) { if (gen === hsGeneration) { hsStatus(error.message); hs('hs-image-warning').textContent = 'Could not load captions. Change selection to retry.'; } }
}
async function hsPredict() {
  if (!state.images.length || hsBusy) return;
  const folder = state.folder, model = hs('hs-model').value.trim(), token = imageCacheToken;
  const images = [...state.images], jobId = `hs-${Date.now()}-${Math.random().toString(36).slice(2)}`;
  if (!model) { hsStatus('Enter a trusted trained-model path.'); return; }
  hsRestoreGeneration++; hsRestoreRunning=false; hsRestoreKey=JSON.stringify([folder,token,model]);
  hsPreloadGeneration++; hsPreloadSeen.clear(); hsLexicalCache.clear(); hsLexicalSignature=''; hsLexicalGeneration++;
  for (const image of images) hsPredictions.delete(hsKey(image, model, folder));
  if (state.tab === 'headstart') { hsRenderGrid(); hsRenderFields(); }
  hsSetBusy(true); hsStopRequested = false; hs('hs-stop').hidden = false; hs('hs-stop').disabled = false;
  hsShowProgress(0, 'Checking the model');
  hsStatus('Preparing vectors with one extractor at a time, in batches of up to four. On Windows the worker stops if system RAM reaches 92% when monitoring is available; rapid spikes can still occur.');
  let complete = 0, steps = 0, warnings = 0, modelVersion, lastRender = 0, saveWarning = '';
  const vectors = {}, preparationWarnings = new Map();
  const checkFolder = () => {
    if (state.folder !== folder || imageCacheToken !== token) throw new Error('The folder changed; remaining images were not processed.');
  };
  try {
    const info = await hsApi('/api/headstart_check_model', {model_path:model, job_id:jobId});
    modelVersion = JSON.stringify(info.model_version); checkFolder();
    for (const source of ['pose', 'dino', 'siglip']) {
      if (hsStopRequested) break;
      vectors[source] = {cached:0, added:0};
      for (let index = 0; index < images.length && !hsStopRequested; index += 4) {
        checkFolder();
        const chunk = images.slice(index, index + 4);
        hsShowProgress(100 * steps / (4 * images.length), `Preparing ${source.toUpperCase()}: images ${index + 1}–${index + chunk.length}/${images.length}`);
        const data = await hsApi('/api/headstart_prepare_vectors', {images:chunk, source, folder, model_path:model, job_id:jobId});
        checkFolder();
        vectors[source].cached += data.vector_stats?.cached || 0;
        vectors[source].added += data.vector_stats?.added || 0;
        for (const item of data.items) if (item.warnings?.length) {
          preparationWarnings.set(item.image, [...(preparationWarnings.get(item.image) || []), ...item.warnings]);
        }
        steps += chunk.length;
        hsShowProgress(100 * steps / (4 * images.length), `Preparing ${source.toUpperCase()}: ${index + chunk.length}/${images.length} images`);
      }
    }
    if (!hsStopRequested) {
      for (let start = 0; start < images.length && !hsStopRequested; start += 4) {
        checkFolder();
        const chunk = images.slice(start, start + 4);
        hsShowProgress(100 * steps / (4 * images.length), `Predicting: images ${start + 1}–${start + chunk.length}/${images.length}`);
        const data = await hsApi('/api/suggestion_predict_batch', {images:chunk, folder, model_path:model, job_id:jobId});
        checkFolder();
        if (data.folder !== folder || JSON.stringify(data.model_version) !== modelVersion)
          throw new Error('The model or folder changed during prediction. Run the batch again.');
        if (data.save_warning) { saveWarning=data.save_warning; hsCacheStatus(saveWarning); }
        for (const item of data.items) {
          item.model_version = data.model_version;
          item.warnings = [...(preparationWarnings.get(item.image) || []), ...(item.warnings || [])];
          hsPredictions.set(hsKey(item.image, model, folder), item);
          if (item.warnings.length) warnings++;
        }
        complete += chunk.length; steps += chunk.length;
        hsShowProgress(100 * steps / (4 * images.length), `Predictions: ${complete}/${images.length} images`);
        if (state.tab === 'headstart' && (complete === images.length || Date.now() - lastRender >= 300)) {
          lastRender = Date.now(); hsRenderGrid(); hsRenderFields();
        }
      }
    }
    const vectorInfo = Object.entries(vectors).map(([name, v]) => `${name.toUpperCase()}: ${v.cached} cached, ${v.added} new`).join(' | ');
    hsStatus(`${hsStopRequested ? 'Stopped; saved vectors are kept. Predictions ready for' : 'Suggestions ready for'} ${complete} images. ${warnings ? `${warnings} image(s) have warnings; select one for details.` : 'Select an image to review its suggestions.'} ${vectorInfo}. No captions or model were changed.${saveWarning ? ` ${saveWarning}` : ''}`);
  } catch (error) { hsStatus(`Stopped; saved vectors are kept. Predictions ready for ${complete}/${images.length} images: ${error.message}`); }
  finally {
    try { await hsApi('/api/headstart_release_worker', {job_id:jobId}); } catch (_) { /* It may already have exited. */ }
    hs('hs-stop').hidden = true; hsSetBusy(false);
    if (state.tab === 'headstart') hsRenderGrid();
  }
}
async function hsAddFolder() {
  if (hsBusy) return;
  if (!state.folder) { hsStatus('Load an image folder first.'); return; }
  hsSetBusy(true); hsStatus('Adding the loaded folder’s image and .txt caption pairs to the central pool…');
  try {
    const result = await hsApi('/api/learning_add_folder', {});
    hsLexicalSignature = ''; hsLexicalCache.clear(); hsPreloadGeneration++; hsPreloadSeen.clear();
    hsStatus(`Added or updated ${result.added} examples. Pool: ${result.examples} examples, ${result.vectors} cached vectors. Generate folder vectors or retrain when ready.`);
  } catch (error) { hsStatus(error.message); }
  finally { hsSetBusy(false); }
}
async function hsGenerateVectors() {
  if (hsBusy) return;
  if (!state.folder) { hsStatus('Load an image folder first.'); return; }
  hsSetBusy(true);
  hsStatus('Running Pose, DINO and SigLIP on the loaded folder. Cached vectors are reused; the classifier will not be retrained. This may take a while…');
  const progressId = hsStartProgress();
  try {
    const result = await hsApi('/api/learning_generate_vectors', {progress_id:progressId});
    hsLexicalSignature = ''; hsLexicalCache.clear(); hsPreloadGeneration++; hsPreloadSeen.clear();
    hsFinishProgress(true);
    const parts = ['pose', 'dino', 'siglip'].map(name => {
      const item = result.results[name];
      return item.error ? `${name}: FAILED (${item.error})` : `${name}: ${item.added} new, ${item.cached} cached, ${item.missing} unavailable`;
    });
    hs('hs-training-log').textContent = (result.messages || []).join('\n');
    const captions = result.captioned_in_folder
      ? `${result.captioned_in_folder} captioned images added or updated in the pool`
      : 'No matching non-empty .txt captions found beside these images; vectors were still processed';
    hsStatus(`Folder: ${result.folder} — ${result.images} images; ${captions}. ${parts.join(' | ')}. Classifier unchanged; see Training log for details.`);
  } catch (error) { hsFinishProgress(false); hsStatus(error.message); }
  finally { hsSetBusy(false); }
}
async function hsImportCache() {
  if (hsBusy) return;
  if (!state.folder) { hsStatus('Load the original image folder first.'); return; }
  if (!confirm('Only continue if the copied _cache_pose, _cache_dino and _cache_siglip files were generated from THIS exact image folder and the matching images have not changed since extraction. Old caches contain filenames, not image hashes, so the app cannot verify this. Wrong matches would teach the model incorrect data. Import matching captioned images and vectors? The original files will not be changed.')) return;
  hsSetBusy(true); hsStatus('Importing confirmed legacy cache matches…');
  try {
    const result = await hsApi('/api/learning_import_cache', {confirmed:true});
    hsLexicalSignature = ''; hsLexicalCache.clear(); hsPreloadGeneration++; hsPreloadSeen.clear();
    hs('hs-training-log').textContent = (result.messages || []).join('\n');
    hsStatus(`Imported ${result.imported} matching vectors. Pool: ${result.examples} examples. See Training log for details; retrain when ready.`);
  } catch (error) { hsStatus(error.message); }
  finally { hsSetBusy(false); }
}
async function hsTrain() {
  if (hsBusy) return;
  const minimum = Number(hs('hs-min-count').value);
  if (!hsCentralModel) { hsStatus('The central learning pool is not available.'); return; }
  if (!Number.isInteger(minimum) || minimum < 2 || minimum > 100) { hsStatus('Minimum examples must be between 2 and 100.'); return; }
  if (!confirm('Retrain the central model from available pooled images with non-empty .txt captions? Missing images, missing or empty captions and changed images are skipped and reported; their records and vectors are kept. Current captions from other registered folders are read too. Matching .txt captions in the currently loaded image folder will also be added or updated automatically. Only saved vectors are used; no feature models are run. Images without Pose vectors are skipped for the Pose head and reported. If DINO or SigLIP vectors are missing, training stops and tells you which folders to process first. The previous central model is backed up.')) return;
  hsSetBusy(true); hsStatus('Retraining the central model on saved vectors using the CPU; no feature models are run. Keep the app open.');
  const progressId = hsStartProgress();
  try {
    const result = await hsApi('/api/suggestion_train', {model_path:hsCentralModel, min_count:minimum, progress_id:progressId});
    hsFinishProgress(true);
    hs('hs-model').value = hsCentralModel;
    hsPredictions.clear(); hsLexicalSignature = ''; hsLexicalCache.clear(); hsRestoreKey=''; hsPreloadGeneration++; hsPreloadSeen.clear();
    if (state.tab === 'headstart') hsRenderGrid();
    hs('hs-training-log').textContent = (result.messages || []).join('\n');
    const checked = result.checked_folder ? ` Loaded folder: ${result.checked_folder}; ${result.captioned_in_folder} captioned images added or updated.` : '';
    const warnings = (result.warnings || []).join(' ');
    hsStatus(`Retraining finished from ${result.trained_examples ?? result.examples} eligible examples (${result.examples} registered).${checked} ${warnings || 'Select an image and request new suggestions.'}`); hsRenderFields();
  } catch (error) { hsFinishProgress(false); hsStatus(error.message); }
  finally { hsSetBusy(false); }
}
// Match the backend's conservative whole-phrase extension rule. This is
// redundancy, not a claim that two independently described details conflict.
function hsOverlappingPhrases(first, second) {
  const normalize = text => typeof text === 'string' ? text.trim().toLowerCase().replace(/\.+$/, '').replace(/\s+/g, ' ') : '';
  let a = normalize(first), b = normalize(second);
  if ([...a].length > [...b].length) [a, b] = [b, a];
  if ([...a].length < 12 || a.split(/\s+/).length < 3 || !b.startsWith(a)) return false;
  const suffix = b.slice(a.length);
  return !!suffix && /^[ ,;:]/.test(suffix) && !!suffix.replace(/^[ ,;:]+|[ ,;:]+$/g, '');
}
// Tier controls change only workflow-recognized choices. Unrecognized or
// ambiguous phrases remain untouched; a manually chosen tier is not a model score.
function hsTierChoicesFor(rule,images) {
  if(rule.id==='composition-placement' && images.some(image=>state.items[image]?.state?.secondary_figure_mode==='rule_b'))
    return rule.choices.filter(value=>value!=='centered');
  return rule.choices;
}
function hsPlacementBlocked(field,text,images) {
  return field==='COMPOSITION' && images.some(image=>state.items[image]?.state?.secondary_figure_mode==='rule_b') &&
    hsTierMatches(field,text).some(match=>match.rule.id==='composition-placement' && match.value==='centered');
}
function hsTierMatches(field,text) {
  if(typeof text!=='string' || /\b(?:no|not|without)\b/i.test(text)) return [];
  return HS_TIER_RULES.filter(rule=>rule.fields.includes(field)).flatMap(rule=>{
    const matches=[...text.matchAll(new RegExp(rule.pattern,'gi'))];
    return matches.map((match,slot)=>{
      const value=match[1], start=match.index+match[0].indexOf(value), end=start+value.length;
      const skeleton=hsNormalizeLexicalText(text.slice(0,start)+'{tier}'+text.slice(end));
      return {rule,slot,value:value.toLocaleLowerCase(),start,end,skeleton,multiple:matches.length>1};
    });
  });
}
function hsTierSignature(field,text) {
  const matches=hsTierMatches(field,text).sort((a,b)=>a.start-b.start);
  if(!matches.length || matches.some((match,index)=>index && matches[index-1].end>match.start))return null;
  let masked=text;
  for(const match of [...matches].reverse())masked=masked.slice(0,match.start)+'{tier}'+masked.slice(match.end);
  return {skeleton:hsNormalizeLexicalText(masked),matches};
}
function hsTierConflict(field,a,b) {
  const first=hsTierSignature(field,a),second=hsTierSignature(field,b);
  if(!first || !second || first.skeleton!==second.skeleton || first.matches.length!==second.matches.length)return false;
  if(first.matches.some((x,i)=>x.rule.id!==second.matches[i].rule.id || x.slot!==second.matches[i].slot))return false;
  return first.matches.some((x,i)=>x.value!==second.matches[i].value);
}

function hsTierReplace(entry, match, value) {
  const before=entry.text.slice(match.start,match.end);
  const word=before===before.toUpperCase()?value.toUpperCase():before[0]===before[0].toUpperCase()?value[0].toUpperCase()+value.slice(1):value;
  const text=entry.text.slice(0,match.start)+word+entry.text.slice(match.end);
  const exclusive={...(entry.exclusive || {})};
  for(const [key,current] of Object.entries(exclusive)) {
    if(typeof current==='string') {
      const part=hsTierMatches(match.rule.fields[0],current).find(x=>x.rule.id===match.rule.id && x.slot===match.slot);
      if(part) exclusive[key]=current.slice(0,part.start)+value+current.slice(part.end);
    }
  }
  if(match.rule.id==='composition-placement' && exclusive['composition:placement'])exclusive['composition:placement']=value;
  if(match.rule.id==='leg-width' && exclusive['legs:width'])exclusive['legs:width']=value==='slightly'?'slight':value;
  if(match.rule.id==='shift-outward')for(const key of Object.keys(exclusive))if(key.startsWith('shift:'))exclusive[key]=value==='slightly'?'slight':value;
  return {...entry,text,exclusive,derived:true};
}
function hsRecordedTierConflict(a,b) {
  if(typeof a!=='string' || typeof b!=='string' || /\b(?:no|not|without)\b/i.test(a) || /\b(?:no|not|without)\b/i.test(b))return false;
  const regex=/\b(?:partial(?:ly)?|moderate(?:ly)?|full(?:y)?|slight(?:ly)?|mild(?:ly)?|strong(?:ly)?|sharp(?:ly)?|wide(?:ly)?|deep(?:ly)?)\b/gi;
  const variants=text=>[...text.matchAll(regex)].map(m=>({word:m[0].toLocaleLowerCase(),skeleton:hsNormalizeLexicalText(text.slice(0,m.index)+'{tier}'+text.slice(m.index+m[0].length))}));
  const left=variants(a),right=variants(b);
  return left.some(x=>right.some(y=>x.word!==y.word && x.skeleton===y.skeleton));
}
function hsSuggestionsConflict(entry, lock, field) {
  return hsOverlappingPhrases(entry.text, lock.text) || hsTierConflict(field,entry.text,lock.text) || hsRecordedTierConflict(entry.text,lock.text) ||
    Object.entries(entry.exclusive || {}).some(([group,value]) => lock.exclusive?.[group] && lock.exclusive[group] !== value);
}

async function hsFlipOnImage(image, drag) {
  if (hsBusy || state.folder !== drag.folder || JSON.stringify(hsSelected()) !== drag.selection || !state.selected.has(image)) {
    hsCardFeedback(image, 'The selection or folder changed; start the drag again.', true); return;
  }
  const locks = hsCaptions.get(image)?.locks?.[drag.field] || [];
  const lock = locks.find(item => item.text.toLocaleLowerCase() === drag.text.toLocaleLowerCase());
  if (!lock) { hsCardFeedback(image, `That suggestion is not locked on ${image}; nothing was changed.`, true); return; }
  if (!lock.side_flip) { hsCardFeedback(image, 'The side in this phrase is ambiguous or cannot safely be flipped.', true); return; }
  const folder = state.folder;
  const request = {folder, image, field:drag.field, text:lock.text,
    expected_locks:locks.map(item => ({text:item.text, source:item.source}))};
  hsSetBusy(true);
  try {
    const result = await hsApi('/api/suggestion_flip_side', request);
    if (state.folder === folder) { syncState(result.state); hsCardFeedback(image, `Flipped: ${result.after}`); }
  } catch (error) { if (state.folder === folder) { renderHeadstart(); hsCardFeedback(image, `Not changed: ${error.message}`, true); } }
  finally { hsSetBusy(false); }
}

function hsActivationButton(field, entry) {
  const button = document.createElement('button'); button.type = 'button'; button.className = 'hs-activate';
  const active = !!hsActive && hsActive.field === field && hsActive.text.toLocaleLowerCase() === entry.text.toLocaleLowerCase();
  button.textContent = active ? '●' : '○'; button.disabled = hsBusy;
  button.setAttribute('aria-pressed', String(active)); button.setAttribute('aria-label', `Activate ${entry.text} for Shift-click in ${field}`);
  button.title = active ? 'Deactivate this plate' : 'Activate; then Shift-click images to apply';
  button.ondragstart = e => { e.preventDefault(); e.stopPropagation(); };
  button.onclick = e => {
    e.stopPropagation(); hsActive = active ? null : {field, text:entry.text, source:entry.source, exclusive:entry.exclusive || {}};
    hsStatus(hsActive ? `Active: ${entry.text}. Shift-click images to apply; click the circle again to stop.` : 'Plate deactivated; Shift-click toggles selection.');
    hsRenderFields();
  };
  return button;
}
async function hsWriteOnImage(image, drag, caption) {
  if (state.folder !== drag.folder || (drag.cacheToken && imageCacheToken !== drag.cacheToken) || !state.items[image] || !caption || caption.folder !== drag.folder) {
    if (state.folder === drag.folder) hsCardFeedback(image, 'The folder or image changed; nothing was applied.', true);
    return;
  }
  if (!caption.fields.includes(drag.field) || (drag.source === 'pose' && caption.group_mode)) {
    hsCardFeedback(image, 'This suggestion is not available for this image.', true); return;
  }
  const locks = caption.locks?.[drag.field] || [];
  const competing = locks.filter(lock => hsSuggestionsConflict(drag, lock,drag.field));
  const request = {folder:drag.folder, image, field:drag.field, text:drag.text, source:drag.source, remove:false,
    replace:competing.map(lock => lock.text), expected_locks:locks.map(lock => ({text:lock.text, source:lock.source}))};
  try {
    const result = await hsApi('/api/suggestion_lock', request);
    if (state.folder === drag.folder && (!drag.cacheToken || imageCacheToken === drag.cacheToken)) {
      syncState(result);
      const replaced = competing.length ? ` Replaced: ${competing.map(lock => lock.text).join(' | ')}. Undo restores the full phrases.` : '';
      hsCardFeedback(image, `Applied: ${drag.text}.${replaced}`);
    }
  } catch (error) {
    if (state.folder === drag.folder) { renderHeadstart(); hsCardFeedback(image, `Not changed: ${error.message}`, true); }
  }
}
async function hsApplyOnImage(image, drag) {
  if (hsBusy || state.folder !== drag.folder || JSON.stringify(hsSelected()) !== drag.selection || !state.selected.has(image)) {
    hsCardFeedback(image, 'The selection or folder changed; start the drag again.', true); return;
  }
  hsSetBusy(true);
  try { await hsWriteOnImage(image, drag, hsCaptions.get(image)); }
  finally { hsSetBusy(false); }
}
function hsQueueActiveImage(image) {
  if (!hsActive || !state.items[image]) return;
  if (hsBusy && !hsActiveProcessing) { hsCardFeedback(image, 'Wait for the current operation to finish.', true); return; }
  hsActiveQueue.push({image, drag:{...hsActive, folder:state.folder, cacheToken:imageCacheToken}});
  if (!hsActiveProcessing) hsProcessActiveQueue();
}
async function hsProcessActiveQueue() {
  hsActiveProcessing = true; hsSetBusy(true);
  try {
    while (hsActiveQueue.length) {
      const {image, drag} = hsActiveQueue.shift();
      if (state.folder !== drag.folder || !state.items[image]) continue;
      try {
        // Read every target afresh, including unselected images. The subsequent
        // write validates this snapshot so concurrent edits cannot be overwritten.
        const caption = await hsApi('/api/suggestion_caption', {image});
        await hsWriteOnImage(image, drag, caption);
      } catch (error) { if (state.folder === drag.folder) hsCardFeedback(image, `Not changed: ${error.message}`, true); }
    }
  } finally { hsActiveProcessing = false; hsSetBusy(false); }
}

function hsCacheStatus(text) { const el=hs('hs-cache-status'); if(el)el.textContent=text; }
function hsItemLocks(image) {
  const item=state.items[image]?.state || {};
  return (item.group_mode ? item.group_suggestion_locks : item.suggestion_locks) || {};
}
function hsMaybeRestorePredictions() {
  if(state.tab!=='headstart' || hsBusy || !state.folder || !state.images.length) return;
  const folder=state.folder, token=imageCacheToken, model=hs('hs-model').value.trim();
  if(!model)return;
  const key=JSON.stringify([folder,token,model]);
  if(key===hsRestoreKey)return;
  hsRestoreKey=key; const generation=++hsRestoreGeneration; hsRestoreRunning=true;
  const images=[...state.images];
  (async()=>{
    let restored=0;
    try {
      for(let offset=0;offset<images.length;offset+=32){
        if(generation!==hsRestoreGeneration || hsBusy || state.folder!==folder || imageCacheToken!==token || hs('hs-model').value.trim()!==model) return;
        const data=await hsApi('/api/headstart_saved_predictions',{folder,model_path:model,images:images.slice(offset,offset+32)});
        if(generation!==hsRestoreGeneration || hsBusy || state.folder!==folder || imageCacheToken!==token || hs('hs-model').value.trim()!==model)return;
        for(const item of data.items || []) if(state.items[item.image] && !hsPredictions.has(hsKey(item.image,model,folder))){hsPredictions.set(hsKey(item.image,model,folder),item);restored++;}
        if(data.warning){hsCacheStatus(data.warning);break;}
      }
      if(restored)hsCacheStatus(`Restored saved suggestions for ${restored} image${restored===1?'':'s'}.`);
    } catch(error){if(generation===hsRestoreGeneration)hsCacheStatus('Could not restore saved suggestions: '+error.message);}
    finally {
      if(generation===hsRestoreGeneration){hsRestoreRunning=false;if(hsBusy)hsRestoreKey='';if(state.tab==='headstart'){hsRenderGrid();hsRenderFields();hsRunLexicalQueue();hsMaybeLoadLexical();hsStartLexicalPreload();}}
    }
  })();
}
function hsEnqueueLexical(image,key,folder,token,model,version,priority=false) {
  if(hsLexicalCache.has(key))return Promise.resolve(hsLexicalCache.get(key));
  const pending=hsLexicalPending.get(key);
  if(pending && pending.generation===hsPreloadGeneration){
    const existing=hsLexicalQueue.findIndex(task=>task.key===key && task.generation===hsPreloadGeneration);
    if(priority && existing>0)hsLexicalQueue.unshift(...hsLexicalQueue.splice(existing,1));
    return pending.promise;
  }
  let resolve, reject; const promise=new Promise((yes,no)=>{resolve=yes;reject=no;});
  hsLexicalPending.set(key,{promise,generation:hsPreloadGeneration});
  const task={image,key,folder,token,model,version,generation:hsPreloadGeneration,resolve,reject};
  if(priority)hsLexicalQueue.unshift(task);else hsLexicalQueue.push(task);
  hsRunLexicalQueue();return promise;
}
async function hsRunLexicalQueue() {
  if(hsLexicalQueueRunning || hsBusy || hsRestoreRunning || state.tab!=='headstart')return;
  hsLexicalQueueRunning=true;
  try {
    while(hsLexicalQueue.length && !hsBusy && !hsRestoreRunning && state.tab==='headstart'){
      const task=hsLexicalQueue.shift();
      try {
        if(task.generation!==hsPreloadGeneration || state.folder!==task.folder || imageCacheToken!==task.token || !state.items[task.image] || hsLexicalKey(task.folder,task.image)!==task.key){task.resolve(null);continue;}
        const result=await hsApi('/api/lexical_suggestions',{folder:task.folder,image:task.image,model_path:task.version?task.model:null,model_version:task.version});
        if(task.generation!==hsPreloadGeneration || state.folder!==task.folder || imageCacheToken!==task.token || !state.items[task.image] || hsLexicalKey(task.folder,task.image)!==task.key){task.resolve(null);continue;}
        result._hsGroupMode=!!state.items[task.image]?.state?.group_mode;hsRememberLexical(task.key,result);if(result.cache_warning)hsCacheStatus(result.cache_warning);task.resolve(result);
      } catch(error){task.reject(error);}
      finally {if(hsLexicalPending.get(task.key)?.generation===task.generation)hsLexicalPending.delete(task.key);}
    }
  } finally {hsLexicalQueueRunning=false;}
}
function hsStartLexicalPreload() {
  if(hsPreloadRunning || hsRestoreRunning || hsBusy || state.tab!=='headstart' || !state.folder)return;
  const folder=state.folder, token=imageCacheToken, model=hs('hs-model').value.trim(), generation=hsPreloadGeneration, images=[...state.images];
  hsPreloadRunning=true;
  (async()=>{
    let done=0, skipped=0, failures=0, saveWarnings=[];
    try {
      for(const image of images){
        if(generation!==hsPreloadGeneration || state.folder!==folder || imageCacheToken!==token || hsBusy || state.tab!=='headstart')return;
        if(!state.items[image])continue;
        const locks=hsItemLexicalTriggers(image), plain=hsPlainLexicalLocks(locks);
        if(!Object.values(plain).some(entries=>entries.length)){skipped++;continue;}
        const key=hsLexicalKey(folder,image);
        if(hsPreloadSeen.get(image)===key){done++;continue;}
        hsPreloadSeen.set(image,key);
        const version=hsPrediction(image)?.model_version || null;
        hsCacheStatus(`Preparing lexical suggestions: ${done+1} (one image at a time)…`);
        try { const result=await hsEnqueueLexical(image,key,folder,token,model,version); if(result){done++;if(result.cache_warning)saveWarnings.push(result.cache_warning);} else if(hsPreloadSeen.get(image)===key)hsPreloadSeen.delete(image); }
        catch(_){failures++;}
      }
      hsCacheStatus(`Lexical preparation: ${done} image${done===1?'':'s'} ready${skipped?`; ${skipped} without explicit choices`:''}${failures?`; ${failures} failed`:''}.${saveWarnings.length?' '+saveWarnings[0]:''}`);
    } finally {
      hsPreloadRunning=false;
      const changed=state.images.some(image=>state.items[image] && Object.values(hsPlainLexicalLocks(hsItemLexicalTriggers(image))).some(entries=>entries.length) && hsPreloadSeen.get(image)!==hsLexicalKey(state.folder,image));
      if((generation!==hsPreloadGeneration || changed) && !hsBusy && state.tab==='headstart')hsStartLexicalPreload();
    }
  })();
}
function hsItemLexicalTriggers(image) { return state.items[image]?.lexical_triggers || {}; }
function hsPlainLexicalLocks(locks) {
  return Object.fromEntries(Object.entries(locks || {}).sort(([a],[b])=>a.localeCompare(b)).map(([field,entries])=>
    [field,Array.isArray(entries)?entries.map(e=>({text:e.text,source:e.source})):[]]));
}
function hsLexicalKey(folder,image) {
  const prediction=hsPrediction(image), model=hs('hs-model').value.trim();
  return JSON.stringify([folder,image,imageCacheToken,!!state.items[image]?.state?.group_mode,hsPlainLexicalLocks(hsItemLexicalTriggers(image)),model,prediction?.model_version || null]);
}
function hsRememberLexical(key,value) {
  hsLexicalCache.delete(key); hsLexicalCache.set(key,value);
}
function hsNormalizeLexicalText(text) {
  return String(text||'').trim().toLocaleLowerCase().replace(/\.+$/, '').replace(/\s+/g,' ');
}
function hsExpandLexicalOptions(group,images=[]) {
  const original=group.options, matches=original.map(option=>hsTierMatches(group.field,option.text));
  // A single phrase can contain independent known tiers (for example step
  // distance and knee bend). Offer the bounded product without changing any
  // other detail or assigning model scores to the constructed choices.
  if(original.length===1 && matches[0].length>1 && matches[0].length<=3) {
    let variants=[original[0]];
    for(const dimension of matches[0]) {
      const next=[];
      for(const variant of variants) {
        const current=hsTierMatches(group.field,variant.text).find(m=>m.rule.id===dimension.rule.id && m.slot===dimension.slot);
        if(!current)return original;
        for(const value of hsTierChoicesFor(dimension.rule,images))next.push(value===current.value?variant:hsTierReplace(variant,current,value));
      }
      variants=next;
    }
    const all=[original[0]], seen=new Set([hsNormalizeLexicalText(original[0].text),...(group.excluded_texts || []).map(hsNormalizeLexicalText)]);
    for(const candidate of variants) {
      const key=hsNormalizeLexicalText(candidate.text);if(seen.has(key))continue;seen.add(key);
      candidate.count=0;candidate.scores={};candidate.tier=null;all.push(candidate);
    }
    return all;
  }
  // Otherwise extend only a single unambiguous workflow scale.
  if(!original.length || matches.some(found=>found.length!==1) || matches.some(found=>found[0].rule.id!==matches[0][0].rule.id))return original;
  const all=[...original], seen=new Set([...original.map(option=>hsNormalizeLexicalText(option.text)),...(group.excluded_texts || []).map(hsNormalizeLexicalText)]);
  for(let i=0;i<original.length;i++) for(const value of hsTierChoicesFor(matches[i][0].rule,images)){
    const candidate=hsTierReplace(original[i],matches[i][0],value), key=hsNormalizeLexicalText(candidate.text);
    if(seen.has(key))continue;seen.add(key);
    candidate.count=0;candidate.scores={};candidate.tier_order=matches[i][0].rule.choices.indexOf(value);candidate.tier=({partially:'partial',moderately:'moderate',fully:'full',slightly:'slight',sharply:'sharp'})[value] || value;
    all.push(candidate);
  }
  return all;
}
function hsLexicalTriggerCurrent(group,image) {
  const current=hsItemLexicalTriggers(image)?.[group.trigger_field] || [];
  const original=hsLexical?.triggers?.[group.trigger_field] || [];
  const plain=entries=>entries.map(e=>({text:e.text,source:e.source}));
  return JSON.stringify(plain(current))===JSON.stringify(plain(original));
}
function hsVisibleLexicalGroups(image) {
  if (!hsLexical || hsLexical.image!==image || hsLexical.folder!==state.folder) return [];
  const item=state.items[image]?.state || {};
  const locks=(item.group_mode ? item.group_suggestion_locks : item.suggestion_locks) || {};
  return hsLexical.groups.map(group=>{
    const locked=new Set((locks[group.field] || []).filter(e=>typeof e?.text==='string').map(e=>hsNormalizeLexicalText(e.text)));
    const options=hsExpandLexicalOptions(group,[image]);
    return {...group,triggerValid:hsLexicalTriggerCurrent(group,image),allOptions:options,options:options.filter(option=>!locked.has(hsNormalizeLexicalText(option.text)) && !hsPlacementBlocked(group.field,option.text,[image]))};
  }).filter(group=>group.options.length);
}
// The lexical layer is per image: do not combine triggers across a selection.
// Old asynchronous responses are ignored whenever selection, triggers or model change.
function hsMaybeLoadLexical() {
  if (state.tab !== 'headstart' || hsBusy || hsRestoreRunning) return;
  const images=hsSelected();
  if (images.length !== 1 || !hsCaptions.has(images[0])) {
    // Keep the current suggestions while the same image's captions reload.
    if (images.length===1 && hsLexical?.image===images[0] && hsLexical.folder===state.folder) return;
    clearTimeout(hsLexicalTimer); hsLexical=null; hsLexicalSignature=''; hsLexicalGeneration++; hsLexicalStatus(); hsPublishLexical(); return;
  }
  const image=images[0], folder=state.folder;
  const prediction=hsPrediction(image);
  const plain=hsPlainLexicalLocks(hsItemLexicalTriggers(image));
  const hasTriggers=Object.values(plain).some(entries=>entries.length);
  const model=hs('hs-model').value.trim(), version=prediction?.model_version || null;
  const signature=hsLexicalKey(folder,image);
  if (signature===hsLexicalSignature) return;
  hsLexicalSignature=signature; const generation=++hsLexicalGeneration; clearTimeout(hsLexicalTimer);
  if (hsLexicalCache.has(signature)) {
    hsLexical=hsLexicalCache.get(signature); hsLexicalStatus(); hsRefreshLexicalRows(); hsPublishLexical(); return;
  }
  if (!hasTriggers) {
    hsLexical=null; hsLexicalChoices.clear(); hsLexicalStatus(); hsRefreshLexicalRows(); hsPublishLexical(); return;
  }
  // Keep the previous snapshot visible while the new trigger set is calculated.
  // It remains marked as old until the response for this exact trigger set arrives.
  const groupMode=!!state.items[image]?.state?.group_mode;
  const previous=hsLexical?.image===image && hsLexical.folder===folder && hsLexical._hsGroupMode===groupMode ? hsLexical : null;
  if(!previous)hsLexicalChoices.clear();
  hsLexical=previous ? {...previous,loading:true,updateError:''} : {folder,image,groups:[],loading:true,_hsGroupMode:groupMode};
  hsLexicalStatus(); hsPublishLexical();
  hsLexicalTimer=setTimeout(()=>{
    hsEnqueueLexical(image,signature,folder,imageCacheToken,model,version,true).then(result=>{
      if (!result) { if(generation===hsLexicalGeneration && signature===hsLexicalSignature){hsLexicalSignature='';hsMaybeLoadLexical();} return; }
      if (generation!==hsLexicalGeneration || signature!==hsLexicalSignature || state.folder!==folder || hsSelected().length!==1 || hsSelected()[0]!==image) return;
      hsLexical={...result,_hsGroupMode:groupMode}; hsLexicalStatus(); hsRefreshLexicalRows(); hsPublishLexical();
    }).catch(error=>{
      if (generation!==hsLexicalGeneration) return;
      hsLexical={...hsLexical,image,folder,loading:false,updateError:'Could not update lexical suggestions: '+error.message}; hsLexicalStatus(); hsPublishLexical();
    });
  },200);
}
function hsLexicalStatus() {
  const status=hs('hs-lexical-status'), images=hsSelected();
  const current=images.length===1 && hsLexical?.image===images[0] && hsLexical?.folder===state.folder ? hsLexical : null;
  const oldCards=current?.groups?.length ? ' Current cards are from the previous choices.' : '';
  const pending=!!hs('hs-fields')._hsPendingLexical;
  status.textContent=current?.loading ? 'Updating lexical suggestions…'+oldCards : current?.updateError ? current.updateError+oldCards : pending ? 'Lexical update ready; finish using the current card to see it.' : '';
  hs('hs-lexical-notice').hidden=!status.textContent;
  hs('hs-lexical-retry').hidden=!current?.updateError;
}
// Background results update only their own rows. Replacing the whole field
// would destroy a prediction button during a pointer click or keyboard focus.
function hsRefreshLexicalRows() {
  if(state.tab!=='headstart')return;
  const root=hs('hs-fields'), images=hsSelected();
  if(root.inert || images.some(image=>!hsCaptions.has(image))) { hsRenderFields(); return; }
  // A refresh in an earlier field can shift a card in a later field. Buffer the
  // entire update while a card is hovered, focused by keyboard, or pressed.
  if(hsLexicalPointerDown || root.querySelector('.hs-plate:hover, .hs-plate :focus-visible')) {
    root._hsPendingLexical=true;hsLexicalStatus();return;
  }
  root._hsPendingLexical=false;
  for(const section of root.querySelectorAll('.hs-field')) section._hsRefreshLexical?.();
  hsLexicalStatus();
  if(images.length===1)hs('hs-image-warning').textContent=[...(hsPrediction(images[0])?.warnings || []),
    ...((hsLexical?.image===images[0] && hsLexical.ranking_warning && !hsLexical.groups.length)?[hsLexical.ranking_warning]:[])].join(' | ');
}
function hsLexicalPercent(count, total) {
  return (100 * count / total).toLocaleString(undefined, {maximumFractionDigits:2}) + '%';
}
function hsLexicalOptions(group, mode) {
  const sources=mode==='all' ? ['dino','siglip','pose'] : [mode];
  // Compare scores only within one source. All mode picks the source with
  // the most scored alternatives; different heads are not calibrated alike.
  const source=sources.reduce((best, current)=>
    group.options.filter(o=>typeof o.scores?.[current]==='number').length >
    group.options.filter(o=>typeof o.scores?.[best]==='number').length ? current : best, sources[0]);
  const score=option=>typeof option.scores?.[source]==='number' ? option.scores[source] : null;
  return [...group.options].sort((a,b)=>{
    if(a.count!==b.count)return b.count-a.count;
    const x=score(a), y=score(b);
    if(x!==null && y!==null && x!==y) return y-x;
    if(x!==null && y===null) return -1;
    if(x===null && y!==null) return 1;
    return b.count-a.count || (a.tier_order??0)-(b.tier_order??0) || a.text.localeCompare(b.text);
  }).map(option=>({...option, imageScore:score(option),rankSource:score(option)===null ? null : source}));
}
// All mode uses one image-model source per field for model cards.
// Lexical cards use the observed caption co-occurrence fraction instead.
function hsFieldRankingSource(images,field,mode) {
  if(mode!=='all')return mode;
  const sources=['dino','siglip','pose'];
  const groups=images.length===1 && hsLexical?.image===images[0] ? hsLexical.groups.filter(group=>group.field===field) : [];
  const predictions=images.flatMap(image=>hsPrediction(image)?.fields?.[field] || []);
  const coverage=source=>{
    const texts=new Set(predictions.filter(entry=>entry.source===source).map(entry=>hsNormalizeLexicalText(entry.text)));
    // Prediction coverage is stable while lexical locks are applied. Only use
    // lexical coverage as a tie-breaker so a removed option cannot reshuffle.
    const lexical=groups.filter(group=>group.options.some(option=>typeof option.scores?.[source]==='number')).length;
    return [texts.size,lexical];
  };
  return sources.reduce((best,source)=>{
    const [a,b]=coverage(source),[x,y]=coverage(best);
    return a>x || (a===x && b>y) ? source : best;
  },sources[0]);
}
function hsModelRankScore(images,field,base,source) {
  let total=0,found=false;
  for(const image of images){
    const entry=(hsPrediction(image)?.fields?.[field] || []).find(candidate=>candidate.source===source && hsNormalizeLexicalText(candidate.text)===hsNormalizeLexicalText(base.text));
    if(entry && typeof entry.score==='number' && Number.isFinite(entry.score)){total+=entry.score;found=true;}
  }
  return found?total/images.length:null;
}
function hsLexicalRankScore(group,option) {
  if(!(group.total>0))return null;
  if(!option.derived && typeof option.count==='number')return option.count/group.total;
  // An unrecorded manual tier has no correlation score of its own.
  const counts=(group.allOptions || group.options).filter(item=>!item.derived && typeof item.count==='number').map(item=>item.count);
  return counts.length?Math.max(...counts)/group.total:null;
}
// Fold explicitly named degree alternatives into tiers while keeping each
// actual side/wording independently selectable; never synthesize a caption.
function hsLexicalSets(group, mode) {
  // Rank the original snapshot, then remove locked choices. This retains the
  // order of every remaining option instead of reranking on each click.
  const all=hsLexicalOptions({...group,options:group.allOptions || group.options},mode);
  const visible=new Set(group.options.map(o=>o.text.toLocaleLowerCase()));
  const tiers=new Set(all.map(o=>o.tier));
  let sets;
  if(all.every(o=>o.tier) && tiers.size>1) {
    sets=[]; for(const option of all){let set=sets.find(x=>x.key===option.tier);
      if(!set){set={key:option.tier,options:[]};sets.push(set);}set.options.push(option);}
  } else sets=all.map(option=>({key:option.text.toLocaleLowerCase(),options:[option]}));
  return sets.map(set=>({...set,options:set.options.filter(o=>visible.has(o.text.toLocaleLowerCase()))})).filter(set=>set.options.length);
}
function hsAdvanceLexicalSelection(image, field, entry) {
  const group=hsVisibleLexicalGroups(image).find(g=>g.id===entry.lexical_group && g.field===field);
  if(!group) return;
  const mode=HS_MODES[hsMode], key=group.id+'\u0000'+mode, sets=hsLexicalSets(group,mode==='all'?hsFieldRankingSource(hsSelected(),field,mode):mode);
  const index=Math.min(hsLexicalChoices.get(key)||0,sets.length-1), set=sets[index];
  if(!set) return;
  const variantKey=key+'\u0000'+set.key, variant=Math.min(hsLexicalChoices.get(variantKey)||0,set.options.length-1);
  // If the last wording was chosen, move to the next tier rather than back to
  // an earlier wording. If the tier disappears, it shifts up automatically.
  if(set.options[variant]?.text===entry.text && variant===set.options.length-1 && variant>0 && index+1<sets.length)
    hsLexicalChoices.set(key,index+1);
}
// For other wording, fold actually predicted siblings that differ in exactly
// one degree word. Never invent values or collapse different sides/details.
function hsObservedTierFamilies(field,entries) {
  const degree=/\b(?:partial(?:ly)?|moderate(?:ly)?|full(?:y)?|slight(?:ly)?|mild(?:ly)?|strong(?:ly)?|sharp(?:ly)?|wide(?:ly)?|deep(?:ly)?)\b/gi;
  const groups=new Map();
  entries.forEach((entry,index)=>{
    if(hsTierMatches(field,entry.text).length || /\b(?:no|not|without)\b/i.test(entry.text))return;
    for(const match of entry.text.matchAll(degree)){
      const skeleton=hsNormalizeLexicalText(entry.text.slice(0,match.index)+'{tier}'+entry.text.slice(match.index+match[0].length));
      const key=JSON.stringify([entry.source,skeleton]);
      if(!groups.has(key))groups.set(key,[]);
      groups.get(key).push(index);
    }
  });
  const candidates=[...groups.entries()].filter(([,indexes])=>new Set(indexes).size>1);
  const membership=new Map();
  for(const [,indexes] of candidates)for(const index of new Set(indexes))membership.set(index,(membership.get(index)||0)+1);
  const assigned=new Map();
  for(const [key,indexes] of candidates) {
    const unique=[...new Set(indexes)];
    if(unique.some(index=>membership.get(index)!==1))continue;
    const options=unique.map(index=>entries[index]);for(const index of unique)assigned.set(index,{key,options,first:unique[0]});
  }
  return entries.flatMap((entry,index)=>{
    const family=assigned.get(index);
    return !family ? [{base:entry}] : family.first===index ? [{base:entry,observed:family}] : [];
  });
}
// Rank a text/source by the sum of its per-image scores divided by the
// selection size. Missing predictions contribute zero, not invented scores.
// Counts mean "listed in retained suggestions", not a claim of visual truth.
function hsRankEntries(images, field, mode) {
  const ranked = new Map(), dismissed = hsDismissals.get(hsContextKey(images)) || new Set();
  const hasGroup = mode === 'all' && images.some(image => hsCaptions.get(image)?.group_mode);
  for (const image of images) {
    const seen = new Set();
    for (const entry of hsPrediction(image)?.fields?.[field] || []) {
      const textKey = entry.text.toLocaleLowerCase();
      if ((mode !== 'all' && entry.source !== mode) || (hasGroup && entry.source === 'pose') || dismissed.has(field + '\u0000' + textKey)) continue;
      const key = JSON.stringify([entry.source, textKey]);
      if (seen.has(key)) continue; seen.add(key);
      let item = ranked.get(key);
      if (!item) { item = {...entry, sum:0, count:0}; ranked.set(key, item); }
      item.sum += entry.score; item.count++;
    }
  }
  const sorted = [...ranked.values()].map(item => ({...item, score:item.sum / images.length})).sort((a,b) => b.score-a.score || b.count-a.count);
  const seenText = new Set();
  return sorted.filter(item => { const key=item.text.toLocaleLowerCase(); if (seenText.has(key)) return false; seenText.add(key); return true; });
}
async function hsLock(field, entry, remove, images, byImage) {
  if (!images.length || hsBusy) return;
  const folder = state.folder;
  const updates = images.map(image => {
    const caption = hsCaptions.get(image), locks = caption?.locks?.[field] || [];
    const info = byImage.get(image) || {};
    return {image, field, text:info.text || entry.text, source:info.source || entry.source, remove,
            replace:info.replace || [], expected_locks:locks.map(lock => ({text:lock.text, source:lock.source}))};
  });
  hsSetBusy(true);
  try {
    const data = updates.length === 1
      ? await hsApi('/api/suggestion_lock', {...updates[0], folder, expected_trigger:entry.expected_trigger || null})
      : await hsApi('/api/suggestion_lock_batch', {folder, updates});
    if (state.folder === folder) {
      if (!remove && entry.source==='lexical' && entry.lexical_group && images.length===1) hsAdvanceLexicalSelection(images[0],field,entry);
      syncState(data); hsStatus(`${remove ? 'Unlocked' : 'Applied'} “${entry.text}” ${remove ? 'from' : 'to'} ${images.length} image${images.length === 1 ? '' : 's'}.`);
    }
  } catch (error) { hsStatus(error.message); if (state.folder === folder) renderHeadstart(); }
  finally { hsSetBusy(false); }
}
// Keep the visible field anchored while its contents are rebuilt. Capturing at
// each render (rather than before an async request) respects scrolling the user
// does while captions are loading.
function hsCaptureViewport() {
  const panel = document.querySelector('.hs-template'), root = hs('hs-fields');
  const top = panel.getBoundingClientRect().top;
  const field = [...root.children].find(node => node.dataset?.field && node.getBoundingClientRect().bottom > top);
  return {panel, scrollTop:panel.scrollTop, field:field?.dataset.field, offset:field?.getBoundingClientRect().top};
}
function hsRestoreViewport(snapshot) {
  const {panel, field, offset, scrollTop} = snapshot;
  const anchor = field && [...hs('hs-fields').children].find(node => node.dataset?.field === field);
  if (anchor) panel.scrollTop += anchor.getBoundingClientRect().top - offset;
  else panel.scrollTop = scrollTop;
}
// Prioritize fields that still need an explicit choice on a selected image.
// Race and appearance remain available for additional tags afterward.
function hsFieldPriority(field,captions) {
  if(['RACE / PHENOTYPE','BEAUTY / APPEARANCE','LOWER ANATOMY DETAIL','CLOTHING'].includes(field))return 1;
  const complete=captions.every(caption=>{
    if(!caption.fields.includes(field))return false;
    const locked=Array.isArray(caption.locks?.[field]) && caption.locks[field].some(lock=>typeof lock?.text==='string' && lock.text.trim());
    // These fields have no automatic non-empty defaults.
    const explicit=['ACTION','PHOTO HARDWARE','SHOOT TYPE'].includes(field) && typeof caption.caption?.[field]==='string' && !!caption.caption[field].trim();
    const explicitPose=field==='POSE DESCRIPTION' && !caption.group_mode && !!state.items[caption.image]?.state?.pose_archetype;
    return locked || explicit || explicitPose;
  });
  return complete?2:0;
}
function hsOrderFields(fields,captions) {
  const extras=['PHOTO HARDWARE','SHOOT TYPE','RACE / PHENOTYPE','BEAUTY / APPEARANCE','LOWER ANATOMY DETAIL','CLOTHING'];
  const ordered=[...fields.filter(field=>!extras.includes(field)),...extras.filter(field=>fields.includes(field))];
  return ordered.map((field,index)=>({field,index,priority:hsFieldPriority(field,captions)}))
    .sort((a,b)=>a.priority-b.priority || a.index-b.index).map(item=>item.field);
}
// This is the ordinary leg workflow in scratch state, never a model prediction.
async function hsLegLoad(workflow, steps) {
  if(hsLegWorkflow!==workflow || workflow.loading)return;
  workflow.loading=true;workflow.error='';hsRenderFields();
  try {
    const data=await hsApi('/api/headstart_leg_workflow',{folder:workflow.folder,image:workflow.image,steps,signature:workflow.data?.signature || null});
    if(hsLegWorkflow!==workflow || state.folder!==workflow.folder || imageCacheToken!==workflow.token)return;
    workflow.steps=steps;workflow.data=data;
  } catch(error){if(hsLegWorkflow===workflow)workflow.error=error.message;}
  finally {if(hsLegWorkflow===workflow){workflow.loading=false;hsRenderFields();}}
}
async function hsLegApply(workflow) {
  if(hsLegWorkflow!==workflow || workflow.loading || !workflow.data?.chosen || !workflow.data.complete || !workflow.data.caption)return;
  const locks=workflow.data.locks || [];
  if(locks.length && !confirm(`Replace the locked LEG CONFIGURATION with the workflow choice?\n\nExisting:\n${locks.map(x=>x.text).join('\n')}\n\nNew:\n${workflow.data.caption}\n\nUndo restores the previous text.`))return;
  workflow.loading=true;hsSetBusy(true);
  try {
    const data=await hsApi('/api/headstart_leg_workflow',{folder:workflow.folder,image:workflow.image,steps:workflow.steps,signature:workflow.data.signature,apply:true});
    if(hsLegWorkflow===workflow && state.folder===workflow.folder && imageCacheToken===workflow.token){
      hsLegWorkflow=null;syncState(data);hsCardFeedback(workflow.image,'Leg workflow choice applied. Undo restores the previous caption.');
    }
  } catch(error){if(hsLegWorkflow===workflow)workflow.error=error.message;}
  finally {if(hsLegWorkflow===workflow)workflow.loading=false;hsSetBusy(false);}
}
function hsRenderLegWorkflow(section,workflow) {
  const panel=document.createElement('div');panel.className='hs-leg-workflow';
  const note=document.createElement('p');note.className='hs-leg-note';note.textContent='Pose workflow choices — manual, not predictions. Complete the steps to preview and apply only the leg caption; other pose fields are unchanged.';panel.appendChild(note);
  if(workflow.error){
    const error=document.createElement('p');error.className='hs-leg-error';error.textContent=workflow.error;panel.appendChild(error);
    const retry=document.createElement('button');retry.type='button';retry.textContent='Restart leg workflow';retry.disabled=workflow.loading;
    retry.onclick=()=>{workflow.data=null;workflow.steps=[];workflow.context=JSON.stringify(state.items[workflow.image]?.state);hsLegLoad(workflow,[]);};panel.appendChild(retry);
  } else if(!workflow.data) {
    const progress=document.createElement('p');progress.textContent='Loading pose workflow choices…';panel.appendChild(progress);
  } else {
    const data=workflow.data;
    const context=document.createElement('p');context.className='hs-leg-context';context.textContent=`Pose: ${data.pose}`;panel.appendChild(context);
    if(data.chosen){const preview=document.createElement('p');preview.className='hs-leg-preview';preview.textContent=`Leg caption preview: ${data.caption || '(empty)'}`;panel.appendChild(preview);}
    if(data.node){
      const label=document.createElement('h4');label.textContent=data.node.display_title || data.node.title;panel.appendChild(label);
      const prompt=document.createElement('p');prompt.className='hs-leg-prompt';prompt.textContent=(data.node.display_prompt ?? data.node.prompt) || '';panel.appendChild(prompt);
      for(const control of data.node.controls || []){
        const label=document.createElement('label');label.textContent=control.label+' ';
        const select=document.createElement('select');select.setAttribute('aria-label',control.label);select.disabled=workflow.loading || hsBusy;
        for(const choice of control.choices){const opt=document.createElement('option');opt.value=choice.id;opt.textContent=choice.label;select.appendChild(opt);}
        select.value=control.value || '';select.onchange=()=>hsLegLoad(workflow,[...workflow.steps,{node:data.node.id,control:control.key,value:select.value}]);
        label.appendChild(select);panel.appendChild(label);
      }
      let surface=null;
      if(data.node.options.some(option=>option.id==='custom_surface')) {
        const label=document.createElement('label');label.textContent='Custom surface (begin with a or an) ';
        surface=document.createElement('input');surface.type='text';surface.placeholder='a reclining chair';surface.setAttribute('aria-label','Custom surface');surface.disabled=workflow.loading || hsBusy;label.appendChild(surface);panel.appendChild(label);
      }
      const row=document.createElement('div');row.className='hs-leg-options';
      for(const option of data.node.options){
        const button=document.createElement('button');button.type='button';button.className='bucket bucket-target';button.dataset.optId=option.id;
        if(option.pose_class)button.dataset.poseClass=option.pose_class;
        button.textContent=option.display_label || option.label;button.title=option.hover_detail || option.description || option.label;button.disabled=workflow.loading || hsBusy;
        button.onclick=()=>{const step={node:data.node.id,option:option.id};if(option.id==='custom_surface')step.surface=surface?.value || '';hsLegLoad(workflow,[...workflow.steps,step]);};row.appendChild(button);
      }
      if(!data.node.options.length){const empty=document.createElement('p');empty.textContent='No leg choices are available for this pose and visibility.';row.appendChild(empty);}
      panel.appendChild(row);
    } else {const done=document.createElement('p');done.textContent=data.chosen ? 'Leg workflow complete.' : 'No leg workflow is available for this pose and visibility.';panel.appendChild(done);}
    const actions=document.createElement('div');actions.className='hs-leg-actions';
    if(workflow.steps.length){const back=document.createElement('button');back.type='button';back.textContent='Back';back.disabled=workflow.loading || hsBusy;
      back.onclick=()=>hsLegLoad(workflow,workflow.steps.slice(0,-1));actions.appendChild(back);}
    const apply=document.createElement('button');apply.type='button';apply.textContent='Apply leg configuration';apply.disabled=workflow.loading || hsBusy || !data.chosen || !data.complete || !data.caption;
    apply.onclick=()=>hsLegApply(workflow);actions.appendChild(apply);panel.appendChild(actions);
  }
  if(workflow.loading && workflow.data){const status=document.createElement('p');status.textContent='Updating workflow choices…';status.setAttribute('role','status');panel.appendChild(status);}
  section.appendChild(panel);
}
function hsRenderFields() {
  if (state.tab !== 'headstart') return;
  const viewport = hsCaptureViewport();
  hs('hs-active').hidden = !hsActive;
  hs('hs-active-label').textContent = hsActive ? `Active: ${hsActive.field} — ${hsActive.text}. Shift-click images to apply.` : '';
  hs('hs-deactivate').disabled = hsBusy;
  const mode = HS_MODES[hsMode]; hs('hs-mode').textContent = mode === 'all' ? 'All' : ({pose:'Pose', dino:'DINO', siglip:'SigLIP'})[mode];
  hsLexicalStatus(); hsPublishLexical();
  const root = hs('hs-fields');
  const batch = hsSelected();
  if(hsLegWorkflow && (batch.length!==1 || batch[0]!==hsLegWorkflow.image || state.folder!==hsLegWorkflow.folder || imageCacheToken!==hsLegWorkflow.token))hsLegWorkflow=null;
  if(hsLegWorkflow?.data && JSON.stringify(state.items[hsLegWorkflow.image]?.state)!==hsLegWorkflow.context)hsLegWorkflow.error='The image changed. Restart the leg workflow.';
  if (!batch.length) {
    root.inert = false; root.removeAttribute('aria-busy'); root.classList.remove('hs-fields-loading');
    root.textContent = 'Select one or more images.';
    hs('hs-image-warning').textContent = ''; hs('hs-completion').hidden = true;
    hsRestoreViewport(viewport); return;
  }
  if (batch.some(image => !hsCaptions.has(image))) {
    // Keep the old layout while loading, but make its stale actions inert.
    // Removing it here collapses the scroll height and jumps the panel to top.
    if (!root.children.length) root.textContent = 'Loading captions…';
    root.inert = true; root.setAttribute('aria-busy', 'true'); root.classList.add('hs-fields-loading');
    hs('hs-image-warning').textContent = 'Updating suggestions…';
    hsRestoreViewport(viewport); return;
  }
  const contents = document.createDocumentFragment();
  hs('hs-image-warning').textContent = ''; hs('hs-completion').hidden = true;
  if (batch.length === 1) {
    const progress = hsCaptions.get(batch[0]).workflow_progress || [];
    if (progress.length) {
      const done = progress.filter(part => part.complete).length, percent = Math.floor(100 * done / progress.length);
      hs('hs-completion').hidden = false;
      hs('hs-completion-label').textContent = `Required workflows: ${percent}% (${done}/${progress.length})`;
      hs('hs-completion-bar').setAttribute('aria-valuenow', String(percent));
      hs('hs-completion-bar').setAttribute('aria-valuetext', `${done} of ${progress.length} required workflows complete`);
      hs('hs-completion-fill').style.width = `${percent}%`;
      hs('hs-completion-detail').textContent = progress.map(part => `${part.name}: ${part.complete ? 'complete' : 'pending'}`).join(' · ') + '. Optional appearance is not required. Suggestion locks do not complete workflow steps.';
    }
  }
  const predicted = batch.filter(image => hsPrediction(image));
  const warningCount = predicted.filter(image => hsPrediction(image)?.warnings?.length).length;
  if (batch.length === 1) hs('hs-image-warning').textContent = [...(hsPrediction(batch[0])?.warnings || []),
    ...((hsLexical?.image === batch[0] && hsLexical.ranking_warning && !hsLexical.groups.length) ? [hsLexical.ranking_warning] : [])].join(' | ');
  else hs('hs-image-warning').textContent = `${predicted.length}/${batch.length} selected images have predictions${warningCount ? `; ${warningCount} have warnings` : ''}. Missing predictions contribute no score. Prediction counts show how many images listed a suggestion; lock counts show how many have it applied.`;
  const baseFields = [...new Set(batch.flatMap(image => hsCaptions.get(image).fields))];
  const captions = batch.map(image=>hsCaptions.get(image));
  const fields = hsOrderFields(baseFields, captions);
  const oldSections=[...root.querySelectorAll(':scope > .hs-field')];
  const oldOrder=oldSections.map(section=>section.dataset.field);
  const reordered=oldOrder.length===fields.length && oldOrder.some((field,i)=>field!==fields[i]);
  const oldAnchor=oldSections.find(section=>section.dataset.field===viewport.field);
  // A completed field moves to the bottom. Do not keep that field as the
  // scroll anchor: that follows it down the feed instead of showing what is next.
  const anchorCompleted=reordered && oldAnchor?.dataset.priority==='0' && hsFieldPriority(viewport.field,captions)===2;
  for (const field of fields) {
    const images = batch, captions = images.map(image => hsCaptions.get(image));
    const section = document.createElement('section'); section.className = 'hs-field'; section.dataset.field = field;
    section.dataset.priority = String(hsFieldPriority(field, captions));
    section.style.setProperty('--hs-color', HS_COLORS[baseFields.indexOf(field) % HS_COLORS.length]);
    const heading = document.createElement('div'); heading.className = 'hs-field-heading';
    const title = document.createElement('h3'); title.textContent = field; heading.appendChild(title);
    if(field==='LEG CONFIGURATION') {
      const single=images.length===1 && !captions[0].group_mode;
      const isOpen=single && hsLegWorkflow?.image===images[0] && hsLegWorkflow?.folder===state.folder;
      const toggle=document.createElement('button');toggle.type='button';toggle.className='hs-leg-toggle';toggle.textContent='Pose workflow';
      toggle.setAttribute('aria-label','Toggle pose workflow leg choices');toggle.setAttribute('aria-pressed',String(isOpen));
      toggle.disabled=hsBusy || !single;toggle.title=single?'Show manual leg choices for the current pose':'Select one single-person image';
      toggle.onclick=()=>{
        if(isOpen){hsLegWorkflow=null;hsRenderFields();return;}
        const workflow={image:images[0],folder:state.folder,token:imageCacheToken,context:JSON.stringify(state.items[images[0]]?.state),steps:[],data:null,error:'',loading:false};
        hsLegWorkflow=workflow;hsLegLoad(workflow,[]);
      };heading.appendChild(toggle);
    }
    section.appendChild(heading);
    const available = captions.every(caption => caption.fields.includes(field));
    const caption = document.createElement('p'); caption.className = 'hs-current';
    const values = captions.map(item => item.caption?.[field] || 'Not set');
    caption.textContent = values.every(value => value === values[0]) ? values[0] : `Mixed captions across ${images.length} images`;
    section.appendChild(caption);
    if (!available) { const hint=document.createElement('p'); hint.className='hs-empty'; hint.textContent='This field is not available for every selected image. Select a compatible image or activate a plate and Shift-click it.'; section.appendChild(hint); }
    const lockMap = new Map();
    for (const image of images) for (const lock of hsCaptions.get(image).locks?.[field] || []) {
      const key=lock.text.toLocaleLowerCase(); if (!lockMap.has(key)) lockMap.set(key, {lock, images:new Map()});
      lockMap.get(key).images.set(image, lock);
    }
    const conflicts = (entry, targets = images) => {
      const result = new Map();
      for (const image of targets) {
        const competing = (hsCaptions.get(image).locks?.[field] || []).filter(lock => hsSuggestionsConflict(entry, lock,field));
        if (competing.length) result.set(image, competing);
      }
      return result;
    };
    const apply = (entry, targets) => {
      const competing = conflicts(entry, targets);
      const details = [...competing].flatMap(([image, locks]) => locks.map(lock => `${image}: ${lock.text}`));
      if (details.length && !confirm(`Replace these locked phrases with “${entry.text}”?\n\n${details.join('\n')}\n\nEach listed phrase will be removed in full, including any other details in it. You can undo.`)) return;
      const byImage = new Map([...competing].map(([image, locks]) => [image, {replace:locks.map(lock => lock.text)}]));
      hsLock(field, entry, false, targets, byImage);
    };
    if (lockMap.size) {
      caption.classList.add('hs-current-locked');
      const label = document.createElement('span'); label.className = 'hs-lock-hint'; label.textContent = 'Locked — click to apply to the rest; × unlocks. Locked text replaces generated text for this field.'; section.appendChild(label);
      const row = document.createElement('div'); row.className = 'hs-plates';
      for (const {lock, images:locked} of lockMap.values()) {
        const plate = document.createElement('span'); plate.className = 'hs-locked';
        const targets = images.filter(image => !locked.has(image));
        // Prefer a non-Pose source if the same phrase is locked from more than
        // one source: Pose cannot be applied to group-mode images.
        const applyLock = [...locked.values()].find(item => item.source !== 'pose') || lock;
        const blocked = targets.some(image => !hsCaptions.get(image).fields.includes(field) || (applyLock.source === 'pose' && hsCaptions.get(image).group_mode));
        const applyButton = document.createElement('button'); applyButton.type = 'button'; applyButton.className = 'hs-lock-apply';
        applyButton.textContent = lock.text + (images.length > 1 ? ` (locked ${locked.size}/${images.length})` : '');
        applyButton.disabled = hsBusy;
        applyButton.title = !targets.length ? 'Already locked on every image in this field’s current scope' : blocked ? 'This field or source is unavailable for part of this selection' : `Apply to the ${targets.length} remaining image${targets.length === 1 ? '' : 's'} in this field’s current scope`;
        applyButton.setAttribute('aria-label', `Apply ${lock.text} to remaining images in ${field}`);
        applyButton.onclick = () => {
          if (!targets.length) { hsStatus(`“${lock.text}” is already locked on every image in this field’s current scope.`); return; }
          if (blocked) { hsStatus('This field or source is unavailable for part of this selection. Select a compatible image or use another model.'); return; }
          apply(applyLock, targets);
        };
        plate.appendChild(applyButton);
        const flippable = [...locked.values()].find(item => item.side_flip);
        if (flippable && !hsBusy) {
          plate.draggable = true; plate.classList.add('hs-flippable');
          plate.title = `Drag onto a selected image to flip its side: ${lock.text} → ${flippable.side_flip}`;
          plate.setAttribute('aria-label', `Drag ${lock.text} onto a selected image to flip its side`);
          const grip = document.createElement('span'); grip.className = 'hs-flip-grip'; grip.textContent = '↔'; grip.setAttribute('aria-hidden', 'true'); plate.append(' ', grip);
          plate.ondragstart = e => hsStartDrag(e, {kind:'flip', field, text:lock.text});
          plate.ondragend = hsEndDrag;
        } else if (!hsBusy) {
          plate.draggable = true; plate.classList.add('hs-assignable');
          plate.title = 'Drag onto a selected image to apply this suggestion to that image only';
          plate.ondragstart = e => hsStartDrag(e, {kind:'assign', field, text:lock.text, source:lock.source, exclusive:lock.exclusive});
          plate.ondragend = hsEndDrag;
        }
        const button = document.createElement('button'); button.type = 'button'; button.textContent = '×'; button.disabled = hsBusy; button.setAttribute('aria-label', `Unlock ${lock.text} from ${field}`);
        button.title = images.length > 1 ? `Unlock from the ${locked.size} selected images that have it` : 'Unlock';
        button.ondragstart = e => e.preventDefault();
        button.onclick = () => hsLock(field, lock, true, [...locked.keys()], new Map([...locked].map(([image, item]) => [image, {text:item.text, source:item.source}])));
        plate.append(hsActivationButton(field, applyLock), button); row.appendChild(plate);
      }
      section.appendChild(row);
    }
    const plateRow = document.createElement('div'); plateRow.className = 'hs-plates hs-suggestions'; section.appendChild(plateRow);
    if(field==='LEG CONFIGURATION' && hsLegWorkflow?.image===images[0] && images.length===1 && hsLegWorkflow.folder===state.folder) {
      hsRenderLegWorkflow(section,hsLegWorkflow);contents.appendChild(section);continue;
    }
    const rankKey=JSON.stringify([hsContextKey(images),field,mode]), modelCards=[], lexicalCards=[];
    let empty=null;
    const rankCards=()=>{
      const source=hsFieldRankingSource(images,field,mode), hasLexical=lexicalCards.length>0;
      const hasSnapshot=images.length===1 && hsLexical?.image===images[0] && hsLexical.groups.some(group=>group.field===field);
      const model=modelCards.map(plate=>{
        const scores=plate._hsRankEntries.map(entry=>hsModelRankScore(images,field,entry,source)).filter(score=>score!==null);
        return {plate,score:hasLexical || hasSnapshot ? (scores.length ? Math.max(...scores) : null) : plate._hsRankBase.score};
      });
      const lexical=lexicalCards.map(plate=>{
        const option=plate._hsRankOption, tie=option.scores?.[source];
        return {plate,score:hsLexicalRankScore(plate._hsRankGroup,option),tie:typeof tie==='number' && Number.isFinite(tie)?tie:null,lexical:true};
      });
      const combined=[...model,...lexical];
      if(hsDeferredRanks.has(rankKey) && hsDeferredOrders.has(rankKey)){
        const order=hsDeferredOrders.get(rankKey);
        combined.sort((a,b)=>{
          const ai=order.indexOf(a.plate._hsRankIdentity),bi=order.indexOf(b.plate._hsRankIdentity);
          return (ai<0?Infinity:ai)-(bi<0?Infinity:bi);
        });
      } else if(!hsDeferredRanks.has(rankKey))combined.sort((a,b)=>{
        if(a.score===null)return b.score===null?0:1;
        if(b.score===null)return -1;
        if(a.score!==b.score)return b.score-a.score;
        if(!!a.lexical!==!!b.lexical)return a.lexical?-1:1;
        return a.lexical ? (b.tie ?? -1)-(a.tie ?? -1) : 0;
      });
      // Only move nodes whose position changed. Never destroy an active model card.
      combined.forEach(({plate,score,lexical},index)=>{
        const current=plateRow.children[index];if(current!==plate)plateRow.insertBefore(plate,current || null);
        plate.dataset.rankSource=lexical?'caption':source;
        if(score===null)delete plate.dataset.rankScore;else plate.dataset.rankScore=String(score);
        const choose=plate.querySelector('.hs-choose');
        if(choose && plate._hsOriginalTitle){
          let ranking;
          if(lexical) ranking=plate._hsRankOption.derived
            ? ` This manual tier has no recorded score; its card retains a recorded group score (${hsLexicalPercent(score,1)}). Caption and image scores are different measures.`
            : ` Card order uses this wording’s co-occurrence (${hsLexicalPercent(score,1)}). Caption and image scores are different measures.`;
          else ranking=score===null ? ` No comparable ${source.toUpperCase()} image score for ordering.`
            : ` Card order uses the highest original ${source.toUpperCase()} image score for this card (${score.toFixed(3)}); a manually chosen tier may not itself be scored.`;
          choose.title=plate._hsOriginalTitle+ranking;
        }
      });
    };
    const releaseRank=()=>{
      if(hsDeferredRanks.has(rankKey) && section.isConnected && !section.matches(':hover') && !section.querySelector(':focus-visible')){
        hsDeferredRanks.delete(rankKey);hsDeferredOrders.delete(rankKey);rankCards();
      }
    };
    const freezeOrder=()=>{
      hsDeferredOrders.set(rankKey,[...plateRow.querySelectorAll(':scope > .hs-plate')].map(card=>card._hsRankIdentity));
      hsDeferredRanks.add(rankKey);
    };
    section.addEventListener('pointerleave',()=>setTimeout(releaseRank,0));
    section.addEventListener('focusout',()=>setTimeout(releaseRank,0));
    const refreshLexical=()=>{
      const lexicalGroups = images.length===1 ? hsVisibleLexicalGroups(images[0]).filter(group=>group.field===field) : [];
      for(const card of lexicalCards)card.remove();lexicalCards.length=0;
      // A late result must not move an arrow while it is being used. Once the
      // user leaves this field, insert the new cards into their ranked places.
      if(empty) {
        empty.hidden=!!lexicalGroups.length;
        empty.textContent = images.length===1 && hsLexical?.groups?.some(group=>group.field===field) ? 'All lexical options in this field are locked.' : !images.some(hsPrediction) ? 'Run suggestions to see matches.' : images.every(image => hsCaptions.get(image).group_mode) && mode === 'pose' ? 'Pose is not used for group images.' : 'No available matches in this view.';
      }
      for (const group of lexicalGroups) {
        const sets=hsLexicalSets(group,mode==='all'?hsFieldRankingSource(images,field,mode):mode); if(!sets.length) continue;
        const choiceKey=group.id+'\u0000'+mode;
        const choiceIndex=Math.min(hsLexicalChoices.get(choiceKey)||0, sets.length-1), set=sets[choiceIndex];
        const variantKey=choiceKey+'\u0000'+set.key, variantIndex=Math.min(hsLexicalChoices.get(variantKey)||0,set.options.length-1), option=set.options[variantIndex];
        const triggerSnapshot=(hsLexical.triggers?.[group.trigger_field] || []).map(e=>({text:e.text,source:e.source}));
        const entry={...option, source:'lexical', lexical_group:group.id, expected_trigger:{field:group.trigger_field,triggers:triggerSnapshot}}, plate=document.createElement('div');
        const isAlternative=conflicts(entry).size>0;
        plate.className='hs-plate hs-lexical' + (isAlternative ? ' hs-alternative' : '');
        plate.dataset.lexicalTriggerField=group.trigger_field;
        if(isAlternative){const warning=document.createElement('span');warning.className='hs-lexical-conflict';warning.textContent='Alternative — replaces locked text';plate.appendChild(warning);}
        const choose=document.createElement('button'); choose.type='button'; choose.className='hs-choose'; choose.textContent=entry.text;
        choose.disabled=hsBusy || !available || !group.triggerValid || lockMap.has(entry.text.toLocaleLowerCase());
        const basis=group.match_basis==='main_pose'
          ? `Matched main pose: “${group.matched_trigger}”. Attached details are ignored for this leg correlation.`
          : `Closest recorded phrase: “${group.matched_trigger}” (${hsLexicalPercent(group.match_score,1)} text similarity).`;
        choose.title=`Source: “${group.trigger}”. ${basis} This option appears in ${option.count}/${group.total} captions with that ${group.match_basis==='main_pose'?'main pose':'phrase'}; its alternative group appears in ${group.support}/${group.total}. These are co-occurrences, not probabilities for this image. ${option.imageScore===null ? 'No matching image-model score.' : `${option.rankSource.toUpperCase()} image-model score: ${option.imageScore.toFixed(3)}; not a calibrated probability.`} Lexical options are ordered by co-occurrence; image scores break ties. Caption snapshots may be stale; add folders again to refresh.`;
        if(option.derived)choose.title=`Source: “${group.trigger}”. ${basis} Manually selected workflow tier; this exact wording was not a recorded lexical option or image prediction. Click to apply.`;
        if(!group.triggerValid)choose.title='The source choice changed. Wait for the lexical update before applying this suggestion. '+choose.title;
        choose.onclick=()=>apply(entry,images); plate.appendChild(choose);
        const controls=document.createElement('div'); controls.className='hs-lexical-controls';
        const multiTiers=hsTierMatches(field,option.text);
        const independent=multiTiers.length>1 && group.allOptions?.some(o=>o.derived);
        if(independent)for(const dimension of multiTiers) {
          for(const [direction,label] of [[-1,'Previous'],[1,'Next']]) {
            const button=document.createElement('button');button.type='button';button.textContent=direction<0?'◀':'▶';button.disabled=hsBusy;
            const name=dimension.rule.label+(dimension.multiple?` ${dimension.slot+1}`:'');
            button.setAttribute('aria-label',`${label} ${name} for ${field}`);button.title=`${label} ${name} (manual choice)`;
            button.ondragstart=e=>e.preventDefault();
            button.onclick=()=>{
              const choices=hsTierChoicesFor(dimension.rule,images), i=choices.indexOf(dimension.value);
              for(let step=1;step<choices.length;step++){
                const value=choices[(i+direction*step+choices.length*step)%choices.length];
                const text=hsNormalizeLexicalText(hsTierReplace(option,dimension,value).text);
                const found=sets.findIndex(item=>item.options.some(candidate=>hsNormalizeLexicalText(candidate.text)===text));
                if(found<0)continue;
                const target=sets[found], v=target.options.findIndex(candidate=>hsNormalizeLexicalText(candidate.text)===text);
                hsLexicalChoices.set(choiceKey,found);hsLexicalChoices.set(choiceKey+'\u0000'+target.key,v);freezeOrder();hsRenderFields();break;
              }
            };controls.appendChild(button);
          }
        }
        if(sets.length>1 && !independent){for(const [direction,label] of [[-1,'Previous'],[1,'Next']]){const button=document.createElement('button');button.type='button';button.className='hs-lexical-arrow';button.textContent=direction<0?'◀':'▶';
          button.setAttribute('aria-label',`${label} lexical alternative for ${field}`);button.disabled=hsBusy;button.ondragstart=e=>e.preventDefault();
          button.onclick=()=>{hsLexicalChoices.set(choiceKey,(choiceIndex+direction+sets.length)%sets.length);freezeOrder();hsRenderFields();};controls.appendChild(button);}}
        if(set.options.length>1){for(const [direction,label] of [[-1,'Previous'],[1,'Next']]){const button=document.createElement('button');button.type='button';button.textContent=direction<0?'‹':'›';button.setAttribute('aria-label',`${label} lexical side or wording for ${field}`);button.disabled=hsBusy;button.onclick=()=>{hsLexicalChoices.set(variantKey,(variantIndex+direction+set.options.length)%set.options.length);freezeOrder();hsRenderFields();};controls.appendChild(button);}}
        if(controls.childElementCount)plate.appendChild(controls);
        plate._hsRankGroup=group;plate._hsRankOption=option;plate._hsRankIdentity=JSON.stringify(['lexical',group.id]);plate._hsOriginalTitle=choose.title;lexicalCards.push(plate);plateRow.appendChild(plate);
      }
      rankCards();
    };
    section._hsRefreshLexical=refreshLexical;
    // Lexical evidence never removes a model prediction, even for identical
    // wording: they remain independently navigable and carry different evidence.
    const entries = hsRankEntries(images, field, mode).filter(entry => (lockMap.get(entry.text.toLocaleLowerCase())?.images.size || 0) < images.length || hsTierMatches(field,entry.text).length);
    const allFamilies=hsObservedTierFamilies(field,entries);
    const expanded=hsExpandedSuggestions.has(rankKey);
    const families=expanded ? allFamilies : allFamilies.slice(0,10);
    const ordered = families.map(({base,observed}) => {
      let entry=base; const controls=[];
      if(observed) {
        const key=JSON.stringify([hsContextKey(images),field,mode,'observed',observed.key]);
        const choice=hsTierChoices.get(key) || base.text;
        entry=observed.options.find(option=>option.text===choice) || base;
        controls.push({key,observed:observed.options,choice:entry.text,label:'recorded tier'});
      }
      for(const original of hsTierMatches(field,base.text)) {
        const key=JSON.stringify([hsContextKey(images),field,mode,base.source,base.text,original.rule.id,original.slot]);
        const choice=hsTierChoices.get(key) || original.value;
        const current=hsTierMatches(field,entry.text).find(x=>x.rule.id===original.rule.id && x.slot===original.slot);
        if(current && choice!==current.value) entry=hsTierReplace(entry,current,choice);
        controls.push({key,rule:original.rule,choice,label:original.rule.label+(original.multiple?` ${original.slot+1}`:'')});
      }
      return {base,entry,controls,observed,conflicts:conflicts(entry)};
    });
    for (const {base,entry,controls,observed,conflicts:competing} of ordered) {
      const isAlternative = competing.size > 0;
      const plate = document.createElement('div'); plate.className = 'hs-plate' + (isAlternative ? ' hs-alternative' : '');
      plate.draggable = !hsBusy && !hsPlacementBlocked(field,entry.text,images);
      plate.classList.add('hs-assignable');
      plate.ondragstart = e => hsStartDrag(e, {kind:'assign', field, text:entry.text, source:entry.source, exclusive:entry.exclusive});
      plate.ondragend = hsEndDrag;
      const choose = document.createElement('button'); choose.type = 'button'; choose.className = 'hs-choose';
      choose.textContent = entry.text;
      const poseBlocked = entry.source === 'pose' && images.some(image => hsCaptions.get(image).group_mode);
      const alreadyLocked=images.every(image=>(hsCaptions.get(image).locks?.[field] || []).some(lock=>lock.text.toLocaleLowerCase()===entry.text.toLocaleLowerCase()));
      const placementBlocked=hsPlacementBlocked(field,entry.text,images);
      choose.disabled = hsBusy || !available || poseBlocked || alreadyLocked || placementBlocked;
      choose.title = placementBlocked ? 'Secondary figure rule B requires off-center placement; use the arrows to choose one.' : alreadyLocked ? 'Already locked; use the arrows to choose another tier.' : poseBlocked ? 'Pose suggestions cannot be applied to group images; select a compatible image or use another model.' : !available ? 'This field is unavailable for part of the batch.' :
        entry.derived ? 'Manually selected tier; this wording is not an image-model prediction. Click to apply or drag to one image.' :
        `${entry.source.toUpperCase()} — listed for ${entry.count}/${images.length}; mean score including missing as zero ${entry.score.toFixed(3)}${isAlternative ? ' — alternative to a lock' : ''} — click for the batch; drag to one highlighted image`;
      choose.onclick = () => apply(entry, images);
      if (images.length > 1 && !entry.derived) { const count=document.createElement('span'); count.className='hs-match-count'; count.textContent=`predicted ${entry.count}/${images.length}`; count.title='Images listing this prediction, not images it is locked on'; choose.append(' ', count); }
      const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'hs-dismiss'; remove.textContent = '×';
      remove.setAttribute('aria-label', `Dismiss ${entry.text} from ${field}`);
      remove.onclick = () => { const key=hsContextKey(images); if (!hsDismissals.has(key)) hsDismissals.set(key,new Set());
        hsDismissals.get(key).add(field + '\u0000' + (observed?entry.text:base.text).toLocaleLowerCase()); hsRenderFields(); };
      plate.appendChild(choose);
      for(const control of controls) {
        const row=document.createElement('span');row.className='hs-tier-controls';
        for(const [delta,label] of [[-1,'Previous'],[1,'Next']]) {
          const button=document.createElement('button');button.type='button';button.textContent=delta<0?'◀':'▶';button.disabled=hsBusy;
          button.setAttribute('aria-label',`${label} ${control.label} for ${field}`);
          button.title=control.observed ? `${label} recorded tier` : `${label} ${control.label} (manual choice)`;button.ondragstart=e=>e.preventDefault();
          button.onclick=()=>{const options=control.observed ? control.observed.map(item=>item.text) : hsTierChoicesFor(control.rule,images),i=options.indexOf(control.choice);hsTierChoices.set(control.key,options[i<0 ? (delta>0?0:options.length-1) : (i+delta+options.length)%options.length]);hsRenderFields();};row.appendChild(button);
        }
        plate.appendChild(row);
      }
      plate.append(hsActivationButton(field, entry), remove);plate._hsRankBase=base;plate._hsRankEntries=observed?.options || [base];plate._hsRankIdentity=JSON.stringify(['model',base.source,base.text]);plate._hsOriginalTitle=choose.title;modelCards.push(plate);plateRow.appendChild(plate);
    }
    if(allFamilies.length>10) {
      const more=document.createElement('button');more.type='button';more.className='hs-more-suggestions';
      more.textContent=expanded ? 'Show fewer model suggestions' : `Show ${allFamilies.length-10} more model suggestions`;
      more.setAttribute('aria-label',`${expanded?'Show fewer':'Show more'} model suggestions for ${field}`);
      more.onclick=()=>{if(expanded)hsExpandedSuggestions.delete(rankKey);else hsExpandedSuggestions.add(rankKey);hsRenderFields();};
      section.appendChild(more);
    }
    if (!families.length) {
      empty = document.createElement('span'); empty.className = 'hs-empty';
      plateRow.appendChild(empty);
    }
    refreshLexical();
    contents.appendChild(section);
    if(hsDeferredRanks.has(rankKey))requestAnimationFrame(releaseRank);
  }
  root.replaceChildren(contents); root._hsPendingLexical=false; root.inert = false; root.removeAttribute('aria-busy'); root.classList.remove('hs-fields-loading');
  hsLexicalStatus();
  // At the top, keep the next unfinished field in view. Away from the top,
  // preserve the user's field anchor even when other sections change order.
  if (reordered && (viewport.scrollTop<=1 || (anchorCompleted && viewport.field===oldOrder[0]))) viewport.panel.scrollTop=0;
  else if (anchorCompleted) viewport.panel.scrollTop=viewport.scrollTop;
  else hsRestoreViewport(viewport);
}
