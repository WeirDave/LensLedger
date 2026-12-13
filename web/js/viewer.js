const LL = JSON.parse(document.body.dataset.ll);
const items=LL.items; const personDirectory=LL.personDirectory; const csrf=LL.csrf; const currentLibrary=LL.currentLibrary; const viewedPersonId=LL.viewedPersonId; let selectedId=LL.selectedId; let currentDetail=null;
const $=id=>document.getElementById(id); const stage=$('stage');
let sidebarKnownPeople=[];let sidebarAliasMap=null;let personPicker=null;
async function api(path,payload){const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...payload,csrf})});if(r.status===403){location.reload();return}const data=await r.json();if(!r.ok){const e=new Error(data.error||'Request failed');e.data=data;throw e}return data}
function setStatus(text,error=false){$('status').textContent=text;$('status').className='status '+(error?'status-error':'status-warning')}
function chip(tag,kind){const el=document.createElement('span');el.className='chip '+(kind==='context'?'context':'');el.append(document.createTextNode(tag.name));const b=document.createElement('button');b.textContent='×';b.title='Hide this tag for this photo';b.onclick=()=>{el.remove();removeTag(tag)};if(kind==='context'){b.title='Remove this folder tag';b.onclick=()=>removeContextTag(el,tag)}el.append(b);return el}
function renderSubject(detail){const holder=$('subjectChip');if(!detail.subject){holder.replaceChildren();$('subjectInput').placeholder='Example: Formula 1 race cars';return}const el=document.createElement('span');el.className='chip subject';el.append(document.createTextNode(detail.subject));const b=document.createElement('button');b.textContent='×';b.title='Clear the primary subject';b.onclick=clearSubject;el.append(b);holder.replaceChildren(el);$('subjectInput').placeholder='Replace the current subject'}
// The saved description, shown the way a saved subject is. The box below it is
// for new wording.
function renderDescription(detail,text){const holder=$('descriptionChip');if(!text){holder.replaceChildren();return}const el=document.createElement('span');el.className='chip subject description';const words=document.createElement('span');words.className='description-text';words.textContent=text;el.append(words);const edit=document.createElement('button');edit.type='button';edit.className='chip-edit';edit.textContent='Edit';edit.title='Copy the description into the box to change it';edit.onclick=()=>{const box=$('publishDescription');box.value=text;box.focus()};const remove=document.createElement('button');remove.type='button';remove.textContent='×';remove.title='Remove the description';remove.onclick=()=>removeDescription();el.append(edit,remove);holder.replaceChildren(el)}
function renderChips(detail){renderSubject(detail);$('imageTags').replaceChildren(...detail.image_tags.map(t=>chip(t,'image')));$('contextTags').replaceChildren(...detail.context_tags.map(t=>chip(t,'context')));const hidden=detail.hidden_tags.map(name=>{const e=document.createElement('button');e.className='chip hidden';e.textContent='Restore '+name;e.onclick=()=>restoreTag(name);return e});$('hiddenTags').replaceChildren(...hidden);$('hiddenSection').classList.toggle('viewer-hidden',!hidden.length)}
function renderPeople(detail){const confirmed=detail.confirmed_people.map(person=>{const el=document.createElement('span');el.className='chip person';el.append(document.createTextNode(person.name));const remove=document.createElement('button');remove.textContent='×';remove.title='Remove this person from the photo';remove.onclick=()=>{el.remove();changePerson(person.name,'rejected')};el.append(remove);return el});$('confirmedPeople').replaceChildren(...confirmed);const suggested=detail.suggested_people.map(person=>{const el=document.createElement('span');el.className='chip suggestion';el.append(document.createTextNode(person.name+' '+Math.round(person.confidence*100)+'%'));const accept=document.createElement('button');accept.className='accept-person';accept.textContent='✓';accept.title='Confirm this person';accept.onclick=()=>changePerson(person.name,'confirmed');const reject=document.createElement('button');reject.textContent='×';reject.title='Reject this suggestion';reject.onclick=()=>{el.remove();changePerson(person.name,'rejected')};el.append(accept,reject);return el});$('suggestedPeople').replaceChildren(...suggested);$('suggestionLabel').classList.toggle('viewer-hidden',!suggested.length);sidebarKnownPeople=detail.people_options;sidebarAliasMap=detail.people_alias_map||null}
function renderEmbeddedMetadata(meta){const holder=$('metadataReadout');holder.replaceChildren();let count=0;for(const [key,title] of [['descriptive','Description and ownership'],['capture','Capture details']]){const items=meta?.[key]||[];if(!items.length)continue;count+=items.length;const group=document.createElement('section');group.className='metadata-group';const heading=document.createElement('h3');heading.textContent=title;const list=document.createElement('dl');for(const item of items){const row=document.createElement('div');row.className='metadata-item';const term=document.createElement('dt');term.textContent=item.label;const value=document.createElement('dd');if(item.href){const link=document.createElement('a');link.href=item.href;link.target='_blank';link.rel='noopener';link.title='Open this location on the local photo map';link.textContent=item.value+'  ↗';value.append(link);if(item.osmHref){value.append(' · ');const osmLink=document.createElement('a');osmLink.href=item.osmHref;osmLink.target='_blank';osmLink.rel='noopener';osmLink.title='Open this location on OpenStreetMap';osmLink.textContent='OpenStreetMap ↗';value.append(osmLink)}}else value.textContent=item.value;row.append(term,value);list.append(row)}group.append(heading,list);holder.append(group)}if(!count){const empty=document.createElement('div');empty.className='metadata-empty';empty.textContent='No readable embedded details were found in this file.';holder.append(empty)}}
let zoomScale=1,panX=0,panY=0,zoomMedia=null,zoomResizeObserver=null;
function applyZoomTransform(){
  if(!zoomMedia)return;
  zoomMedia.style.transform=zoomScale===1?'':'scale('+zoomScale+') translate('+panX+'px,'+panY+'px)';
  zoomMedia.classList.toggle('zoomed',zoomScale>1);
  const controls=$('zoomControls');
  controls.classList.toggle('visible',zoomScale>1);
  $('zoomLevel').textContent=Math.round(zoomScale*100)+'%';
}
function clampPan(){
  if(!zoomMedia||zoomScale<=1){panX=0;panY=0;return}
  const stageW=stage.clientWidth,stageH=stage.clientHeight;
  const fitScale=Math.min(zoomMedia.clientWidth/zoomMedia.naturalWidth,zoomMedia.clientHeight/zoomMedia.naturalHeight);
  const imgW=zoomMedia.naturalWidth*fitScale*zoomScale,imgH=zoomMedia.naturalHeight*fitScale*zoomScale;
  const maxPanX=Math.max(0,(imgW-stageW)/(2*zoomScale));
  const maxPanY=Math.max(0,(imgH-stageH)/(2*zoomScale));
  panX=Math.max(-maxPanX,Math.min(maxPanX,panX));
  panY=Math.max(-maxPanY,Math.min(maxPanY,panY));
}
function resetZoom(){zoomScale=1;panX=0;panY=0;applyZoomTransform()}
function initZoom(media){
  zoomMedia=media;zoomScale=1;panX=0;panY=0;
  media.style.transformOrigin='center center';
  applyZoomTransform();
}
stage.addEventListener('wheel',e=>{
  if(!zoomMedia||zoomMedia.tagName==='VIDEO')return;
  e.preventDefault();
  const prev=zoomScale;
  const factor=e.deltaY<0?1.15:1/1.15;
  zoomScale=Math.max(1,Math.min(20,zoomScale*factor));
  if(zoomScale===1){panX=0;panY=0}
  else{
    const rect=zoomMedia.getBoundingClientRect();
    const cx=(e.clientX-rect.left)/rect.width-0.5;
    const cy=(e.clientY-rect.top)/rect.height-0.5;
    panX-=cx*(zoomScale-prev)/zoomScale*zoomMedia.clientWidth/zoomScale;
    panY-=cy*(zoomScale-prev)/zoomScale*zoomMedia.clientHeight/zoomScale;
  }
  clampPan();applyZoomTransform();repositionFaceBox()
},{passive:false});
let panActive=false,panStartX=0,panStartY=0,panStartPanX=0,panStartPanY=0,panPointerId=null;
stage.addEventListener('pointerdown',e=>{
  if(!zoomMedia||zoomScale<=1||e.button!==0||e.target.closest('.stage-nav,.zoom-controls'))return;
  panActive=true;panPointerId=e.pointerId;panStartX=e.clientX;panStartY=e.clientY;panStartPanX=panX;panStartPanY=panY;
  zoomMedia.classList.add('panning');stage.setPointerCapture(e.pointerId);e.preventDefault()
});
stage.addEventListener('pointermove',e=>{
  if(!panActive||e.pointerId!==panPointerId)return;
  panX=panStartPanX+(e.clientX-panStartX)/zoomScale;
  panY=panStartPanY+(e.clientY-panStartY)/zoomScale;
  clampPan();applyZoomTransform();repositionFaceBox()
});
stage.addEventListener('pointerup',e=>{
  if(!panActive||e.pointerId!==panPointerId)return;
  panActive=false;zoomMedia?.classList.remove('panning');
  if(stage.hasPointerCapture(e.pointerId))stage.releasePointerCapture(e.pointerId)
});
stage.addEventListener('pointercancel',()=>{panActive=false;zoomMedia?.classList.remove('panning')});
stage.addEventListener('dblclick',e=>{
  if(!selectedId||e.target.closest('.stage-nav,.zoom-controls'))return;
  api('/api/reveal-file',{id:selectedId});
});
stage.addEventListener('click',e=>{
  if(e.detail>=3&&zoomMedia&&zoomMedia.tagName!=='VIDEO'&&!e.target.closest('.stage-nav,.zoom-controls')){
    if(zoomScale>1){resetZoom();repositionFaceBox();return}
    zoomScale=3;clampPan();applyZoomTransform();repositionFaceBox()
  }
});
$('zoomReset').onclick=()=>{resetZoom();repositionFaceBox()};

let faceBoxMarker=null,faceBoxFace=null,faceBoxMedia=null;
function repositionFaceBox(){
  if(!faceBoxMarker||!faceBoxMedia||!faceBoxFace)return;
  const media=faceBoxMedia,face=faceBoxFace,marker=faceBoxMarker;
  if(!media.naturalWidth||!media.naturalHeight)return;
  const fitScale=Math.min(media.clientWidth/media.naturalWidth,media.clientHeight/media.naturalHeight);
  const shownWidth=media.naturalWidth*fitScale,shownHeight=media.naturalHeight*fitScale;
  const mediaRect=media.getBoundingClientRect(),stageRect=stage.getBoundingClientRect();
  const offsetX=mediaRect.left-stageRect.left+(media.clientWidth-shownWidth)/2;
  const offsetY=mediaRect.top-stageRect.top+(media.clientHeight-shownHeight)/2;
  marker.style.left=(offsetX+face.box_left*shownWidth)+'px';
  marker.style.top=(offsetY+face.box_top*shownHeight)+'px';
  marker.style.width=((face.box_right-face.box_left)*shownWidth)+'px';
  marker.style.height=((face.box_bottom-face.box_top)*shownHeight)+'px';
}
function renderFocusedFace(media,face){
  faceBoxMarker=null;faceBoxFace=null;faceBoxMedia=null;
  if(!media||media.tagName!=='IMG'||!face||![face.box_left,face.box_top,face.box_right,face.box_bottom].every(Number.isFinite))return;
  const marker=document.createElement('div');
  marker.className='focused-face-box';
  marker.textContent='Face for '+face.name;
  faceBoxMarker=marker;faceBoxFace=face;faceBoxMedia=media;
  stage.append(marker);
  media.addEventListener('load',repositionFaceBox,{once:true});
  if(media.complete)repositionFaceBox();
  if(zoomResizeObserver)zoomResizeObserver.disconnect();
  zoomResizeObserver=new ResizeObserver(repositionFaceBox);
  zoomResizeObserver.observe(stage);
}
function renderClickableFaces(media, allFaces) {
  stage.querySelectorAll('.clickable-face-box').forEach(el => el.remove());
  if (!media || media.tagName !== 'IMG' || !allFaces || !allFaces.length) return;
  const boxes = allFaces.filter(f => [f.box_left, f.box_top, f.box_right, f.box_bottom].every(Number.isFinite));
  if (!boxes.length) return;
  const positionAll = () => {
    if (!media.naturalWidth || !media.naturalHeight) return;
    const fitScale = Math.min(media.clientWidth / media.naturalWidth, media.clientHeight / media.naturalHeight);
    const shownW = media.naturalWidth * fitScale, shownH = media.naturalHeight * fitScale;
    const mediaRect = media.getBoundingClientRect(), stageRect = stage.getBoundingClientRect();
    const offX = mediaRect.left - stageRect.left + (media.clientWidth - shownW) / 2;
    const offY = mediaRect.top - stageRect.top + (media.clientHeight - shownH) / 2;
    stage.querySelectorAll('.clickable-face-box').forEach(el => {
      const f = el._faceData;
      el.style.left = (offX + f.box_left * shownW) + 'px';
      el.style.top = (offY + f.box_top * shownH) + 'px';
      el.style.width = ((f.box_right - f.box_left) * shownW) + 'px';
      el.style.height = ((f.box_bottom - f.box_top) * shownH) + 'px';
    });
  };
  boxes.forEach(face => {
    const el = document.createElement('div');
    el.className = 'clickable-face-box';
    el._faceData = face;
    if (face.person_name) {
      const label = document.createElement('span');
      label.textContent = face.person_name;
      el.append(label);
      el.classList.add('named');
      el.onclick = () => openFaceCorrector(face, el);
    } else {
      el.innerHTML = '<span>Click to name</span>';
      el.classList.add('unnamed');
      el.onclick = () => openFaceNamer(face, media);
    }
    stage.append(el);
  });
  media.addEventListener('load', positionAll, { once: true });
  if (media.complete) positionAll();
  if (zoomResizeObserver) zoomResizeObserver.disconnect();
  zoomResizeObserver = new ResizeObserver(positionAll);
  zoomResizeObserver.observe(stage);
}
let faceNamerPopover = null;
function openFaceNamer(face, media) {
  closeFaceNamer();
  const box = stage.querySelector('.clickable-face-box.unnamed');
  if (!box) return;
  faceNamerPopover = document.createElement('div');
  faceNamerPopover.className = 'face-namer-popover';
  const picker = createPersonPicker({
    container: faceNamerPopover,
    getNames: () => sidebarKnownPeople,
    getAliasMap: () => sidebarAliasMap,
    placeholder: 'Who is this?',
    onChoose: async name => {
      closeFaceNamer();
      try {
        await api('/api/faces/name', { face_id: face.face_id, name });
        await selectAsset(selectedId);
        setStatus(name + ' tagged');
      } catch (e) { setStatus(e.message, true); }
    },
  });
  stage.append(faceNamerPopover);
  const boxRect = box.getBoundingClientRect(), stageRect = stage.getBoundingClientRect();
  faceNamerPopover.style.position = 'absolute';
  faceNamerPopover.style.left = (boxRect.left - stageRect.left) + 'px';
  faceNamerPopover.style.top = (boxRect.bottom - stageRect.top + 6) + 'px';
  faceNamerPopover.style.zIndex = '10';
  picker.focus();
}
function closeFaceNamer() {
  if (faceNamerPopover) { faceNamerPopover.remove(); faceNamerPopover = null; }
}
let faceCorrectorPopover = null;
function openFaceCorrector(face, box) {
  closeFaceCorrectorPopover();
  closeFaceNamer();
  faceCorrectorPopover = document.createElement('div');
  faceCorrectorPopover.className = 'face-corrector-popover';
  const removeBtn = document.createElement('button');
  removeBtn.type = 'button';
  removeBtn.className = 'face-corrector-remove';
  removeBtn.textContent = 'Remove ' + face.person_name;
  removeBtn.onclick = async () => {
    closeFaceCorrectorPopover();
    try {
      await api('/api/person/state', { id: selectedId, name: face.person_name, state: 'rejected' });
      await selectAsset(selectedId);
      setStatus(face.person_name + ' removed from this photo');
    } catch (e) { setStatus(e.message, true); }
  };
  const divider = document.createElement('hr');
  const changeLabel = document.createElement('div');
  changeLabel.className = 'face-corrector-label';
  changeLabel.textContent = 'Change to:';
  const pickerContainer = document.createElement('div');
  const picker = createPersonPicker({
    container: pickerContainer,
    getNames: () => sidebarKnownPeople,
    getAliasMap: () => sidebarAliasMap,
    placeholder: 'Choose person',
    onChoose: async name => {
      closeFaceCorrectorPopover();
      try {
        await api('/api/person/state', { id: selectedId, name: face.person_name, state: 'rejected' });
        if (face.face_id) {
          await api('/api/faces/name', { face_id: face.face_id, name });
        } else {
          await api('/api/person/add', { id: selectedId, name });
        }
        await selectAsset(selectedId);
        setStatus('Changed to ' + name);
      } catch (e) { await selectAsset(selectedId); setStatus(e.message, true); }
    },
  });
  faceCorrectorPopover.append(removeBtn, divider, changeLabel, pickerContainer);
  stage.append(faceCorrectorPopover);
  const boxRect = box.getBoundingClientRect(), stageRect = stage.getBoundingClientRect();
  faceCorrectorPopover.style.position = 'absolute';
  faceCorrectorPopover.style.left = (boxRect.left - stageRect.left) + 'px';
  faceCorrectorPopover.style.top = (boxRect.bottom - stageRect.top + 6) + 'px';
  faceCorrectorPopover.style.zIndex = '10';
  const onClickOutside = e => {
    if (!faceCorrectorPopover || faceCorrectorPopover.contains(e.target) || e.target === box) return;
    closeFaceCorrectorPopover();
    document.removeEventListener('click', onClickOutside);
  };
  setTimeout(() => document.addEventListener('click', onClickOutside), 0);
}
function closeFaceCorrectorPopover() {
  if (faceCorrectorPopover) { faceCorrectorPopover.remove(); faceCorrectorPopover = null; }
}
// The panel is redrawn after every subject, tag and person change, so text that
// has not been saved yet is held here until it is.
const DRAFTS_KEY='lensledger.descriptionDrafts';
let draftsInMemory={};
function descriptionDrafts(){try{return JSON.parse(localStorage.getItem(DRAFTS_KEY))||{}}catch(e){return draftsInMemory}}
function draftKey(detail){return JSON.stringify([currentLibrary,detail.id,detail.filename])}
function keepDescriptionDraft(detail,text){const drafts=descriptionDrafts();if(text===null)delete drafts[draftKey(detail)];else drafts[draftKey(detail)]=text;draftsInMemory=drafts;try{localStorage.setItem(DRAFTS_KEY,JSON.stringify(drafts))}catch(e){}}
function sameText(a,b){const plain=text=>text.replace(/\r\n?/g,'\n').trim();return plain(a)===plain(b)}
function savedDescription(detail){return detail.description??detail.embedded_metadata?.description??''}
function showDescriptionNote(detail,unsaved){const waiting=!detail.description_pending?'':!detail.publishable?'Saved in LensLedger. ':detail.auto_write?'Saved. Waiting to be written into the photo.':'Saved in LensLedger. Click Preview & publish to write it into the photo.';$('publishNote').textContent=unsaved?'Not saved yet. Click in the box, then outside it, to save it.':waiting+(detail.publishable?'':'Publishing is available for JPEG, HEIC, PNG, WebP and TIFF photos.')}
function showDescription(detail){const saved=savedDescription(detail);let draft=descriptionDrafts()[draftKey(detail)];if(draft!==undefined&&(!draft.trim()||sameText(draft,saved))){keepDescriptionDraft(detail,null);draft=undefined}const box=$('publishDescription');box.value=draft??'';box.placeholder=saved?'Replace the current description':'Describe what is actually in this photo';renderDescription(detail,saved);showDescriptionNote(detail,draft!==undefined)}
// currentDetail, not selectedId: it is the photo the box is showing while the next one loads.
function descriptionTyped(){if(!currentDetail)return;const text=$('publishDescription').value;const unsaved=!!text.trim()&&!sameText(text,savedDescription(currentDetail));keepDescriptionDraft(currentDetail,unsaved?text:null);showDescriptionNote(currentDetail,unsaved)}
// An empty box keeps the description the photo has; the × on it removes it.
function descriptionToPublish(){const typed=$('publishDescription').value;return typed.trim()?typed:savedDescription(currentDetail)}
async function storeDescription(detail,text){
  const key=draftKey(detail);
  try{
    const result=await api('/api/description',{id:detail.id,description:text});
    if(!result)return;
    if(descriptionDrafts()[key]===text)keepDescriptionDraft(detail,null);
    // The panel may have been redrawn, or moved to another photo, meanwhile.
    if(!currentDetail||draftKey(currentDetail)!==key)return;
    currentDetail.description=result.description;currentDetail.description_pending=result.description_pending;
    const box=$('publishDescription');
    // Still in the box when only the window lost focus, with typing to carry on.
    if(box.value===text&&document.activeElement!==box)box.value='';
    box.placeholder=result.description?'Replace the current description':'Describe what is actually in this photo';
    renderDescription(currentDetail,result.description);
    showDescriptionNote(currentDetail,descriptionDrafts()[key]!==undefined);
    setStatus(result.description?'Description saved':'Description removed');
  }catch(e){setStatus(e.message,true)}
}
async function saveDescription(){if(!currentDetail)return;const text=$('publishDescription').value;if(!text.trim()||sameText(text,savedDescription(currentDetail)))return;keepDescriptionDraft(currentDetail,text);await storeDescription(currentDetail,text)}
async function removeDescription(){const detail=currentDetail;if(!detail)return;const effect=!detail.publishable?'It is removed from LensLedger.':detail.auto_write?'It is also taken out of the photo.':'It stays in the photo until you click Preview & publish.';if(!await askConfirm('Remove the description?',[effect],'Remove'))return;await storeDescription(detail,'')}
async function selectAsset(id){
  selectedId=Number(id);
  document.querySelectorAll('.thumb').forEach(x=>{const isActive=Number(x.dataset.id)===selectedId;x.classList.toggle('active',isActive);if(isActive)x.setAttribute('aria-current','true');else x.removeAttribute('aria-current')});
  const active=document.querySelector('.thumb.active');active?.scrollIntoView({block:'nearest',inline:'center'});
  try{
    const detailUrl='/api/asset?id='+selectedId+(viewedPersonId?'&person_id='+viewedPersonId:'');
    const r=await fetch(detailUrl);if(!r.ok)throw new Error('Could not load photo');
    const d=await r.json();currentDetail=d;
    stage.querySelectorAll('img,video,.empty,.raw-preview,.focused-face-box,.clickable-face-box,.face-namer-popover,.face-corrector-popover').forEach(x=>x.remove());closeFaceNamer();closeFaceCorrectorPopover();
    resetZoom();zoomMedia=null;
    if(d.media_type==='raw'){
      const raw=document.createElement('div');raw.className='raw-preview';raw.innerHTML='<strong>RAW photo</strong>LensLedger indexed this original file.<br>A browser preview is not available yet.';stage.prepend(raw);
    }else{
      const media=document.createElement(d.media_type==='video'?'video':'img');media.src='/media?id='+d.id;if(d.media_type==='video')media.controls=true;else media.alt=d.embedded_metadata?.description||d.filename||'Selected photo';stage.prepend(media);initZoom(media);if(d.all_faces&&d.all_faces.length)renderClickableFaces(media,d.all_faces);else renderFocusedFace(media,d.focused_person_face);
    }
    $('assetDate').textContent=d.capture_date||'Date unknown';$('assetName').textContent=d.filename;$('assetFolder').textContent=d.folder;$('subjectInput').value='';personPicker?.reset();showDescription(d);$('previewPublish').disabled=!d.publishable;$('restorePublish').disabled=!d.can_restore_publish;renderChips(d);renderPeople(d);renderRating(d.rating||0);renderEmbeddedMetadata(d.embedded_metadata);setStatus('');
  }catch(e){setStatus(e.message,true)}
  updateNav();
}
function updateNav(){const i=items.findIndex(x=>Number(x.id)===selectedId);$('previousPhoto').disabled=i<=0;$('nextPhoto').disabled=i<0||i>=items.length-1}
function step(delta){const i=items.findIndex(x=>Number(x.id)===selectedId);const next=items[i+delta];if(next)selectAsset(next.id)}
async function saveSubject(){const value=$('subjectInput').value.trim();if(!value){setStatus('Enter a primary subject first',true);return}try{await api('/api/subject',{id:selectedId,subject:value});await selectAsset(selectedId);setStatus('Primary subject saved')}catch(e){setStatus(e.message,true)}}
async function clearSubject(){try{await api('/api/subject',{id:selectedId,subject:''});await selectAsset(selectedId);setStatus('Primary subject cleared')}catch(e){setStatus(e.message,true)}}
async function addTag(){const value=$('newTag').value.trim();if(!value)return;try{const result=await api('/api/tag/add',{id:selectedId,tag:value});$('newTag').value='';await selectAsset(selectedId);setStatus(result.added===1?'1 photo tag added':result.added+' photo tags added')}catch(e){setStatus(e.message,true)}}
async function addFolderTag(){const value=$('newFolderTag').value.trim();if(!value)return;try{const result=await api('/api/folder-tag/add',{id:selectedId,tag:value});$('newFolderTag').value='';await selectAsset(selectedId);if(result.added===0)setStatus('Those tags are already on this folder');else setStatus(result.added===1?'Folder tag added to '+result.assets+' photos':result.added+' folder tags added to '+result.assets+' photos')}catch(e){setStatus(e.message,true)}}
async function removeContextTag(chipElement,tag){const id=selectedId;const choice=await askChoice('Remove “'+tag.name+'”?',[],[{label:'Only this photo',detail:'Hidden for this photo. It can be brought back under Hidden tags.',value:'photo'},{label:'Every photo in this folder',detail:'Removed from the whole folder, including any copy saved in the photo files.',value:'folder'}]);if(!choice||id!==selectedId)return;try{if(choice==='photo'){await api('/api/tag/remove',{id,tag:tag.name,source:tag.source});await selectAsset(id);setStatus('Tag hidden for this photo')}else{const result=await api('/api/folder-tag/remove',{id,tag:tag.name});await selectAsset(id);setStatus('Folder tag removed from '+result.assets+' photos')}}catch(e){setStatus(e.message,true)}}
$('addFolderTag').onclick=addFolderTag;$('newFolderTag').onkeydown=e=>submitOnEnter(e,addFolderTag);
async function addPerson(name){if(!name)return;try{await api('/api/person/add',{id:selectedId,name});await selectAsset(selectedId);setStatus(name+' confirmed in this photo')}catch(e){setStatus(e.message,true)}}
async function changePerson(name,state){try{await api('/api/person/state',{id:selectedId,name,state});if(state==='confirmed')await selectAsset(selectedId);setStatus(state==='confirmed'?name+' confirmed':name+' removed from this photo')}catch(e){await selectAsset(selectedId);setStatus(e.message,true)}}
async function setCardPhoto(){if(!viewedPersonId||!selectedId)return;const btn=$('setCardPhoto');if(!btn)return;btn.disabled=true;try{await api('/api/person/card-photo',{person_id:viewedPersonId,asset_id:selectedId});setStatus('Card photo updated')}catch(e){setStatus(e.message,true)}finally{btn.disabled=false}}
async function removeTag(tag){try{await api('/api/tag/remove',{id:selectedId,tag:tag.name,source:tag.source});setStatus('Tag hidden for this photo')}catch(e){await selectAsset(selectedId);setStatus(e.message,true)}}
async function restoreTag(name){try{await api('/api/tag/restore',{id:selectedId,tag:name});await selectAsset(selectedId);setStatus('Tag restored')}catch(e){setStatus(e.message,true)}}
async function moveToBin(){if(!currentDetail||Number(currentDetail.id)!==selectedId){setStatus('This photo has not finished loading. Try again in a moment.',true);return}const oldId=selectedId;const name=currentDetail.filename;if(!await askConfirm('Move to Trash?',['Move “'+name+'” to Trash?','It will leave the photo library and disappear from search. You can undo immediately or restore it later from ☰ → Trash & restore.'],'Move to Trash'))return;const i=items.findIndex(x=>Number(x.id)===oldId);if(i>=0)items.splice(i,1);document.querySelector('.thumb[data-id="'+oldId+'"]')?.remove();markSets();if(items.length)selectAsset(items[Math.max(0,Math.min(i,items.length-1))].id);setStatus('Moving '+name+' to Trash…');try{const result=await api('/api/review-bin',{id:oldId});setStatus('');showUndo(result.review_id,name);if(!items.length)location.reload()}catch(e){await askNotice('Could not move to Trash',['Could not move '+name+' to Trash: '+e.message]);location.reload()}}
function showUndo(reviewId,name){const t=$('toast');t.replaceChildren(document.createTextNode('Moved '+name+' to Trash. '));const b=document.createElement('button');b.textContent='Undo';b.onclick=async()=>{try{await api('/api/review-bin/restore',{review_id:reviewId});location.reload()}catch(e){setStatus(e.message,true)}};t.append(b);t.classList.add('visible');setTimeout(()=>t.classList.remove('visible'),12000)}
let undoBatchTimer=null;
async function undoBatchTrash(reviewIds,button){button.disabled=true;try{const r=await api('/api/review-bin/restore-batch',{review_ids:reviewIds});if(r.failed&&r.failed.length){const names=r.failed.slice(0,3).map(f=>f.path).join(', ');await askNotice('Some photos could not be restored',[r.restored+' photo(s) put back. '+r.failed.length+' could not be restored ('+names+(r.failed.length>3?', …':'')+'): '+r.failed[0].error,'They are still in ☰ → Trash & restore.'])}location.reload()}catch(e){button.disabled=false;setStatus(e.message,true)}}
function showBatchUndo(reviewIds){const t=$('toast');t.replaceChildren(document.createTextNode('Moved '+reviewIds.length+' photo(s) to Trash. '));const b=document.createElement('button');b.textContent='Undo';b.onclick=()=>undoBatchTrash(reviewIds,b);t.append(b);t.classList.add('visible');clearTimeout(undoBatchTimer);undoBatchTimer=setTimeout(()=>t.classList.remove('visible'),30000)}
function closeHelp(){document.querySelectorAll('.help-popover.open').forEach(x=>x.classList.remove('open'))}
let _modalTrigger=null;
function openModal(title,content){_modalTrigger=document.activeElement;document.querySelector('.modal').classList.remove('publish-modal');$('modalTitle').textContent=title;$('modalBody').replaceChildren(content);$('modalBackdrop').classList.add('open');const first=$('modalBody').querySelector('input,button,select,textarea,[tabindex]');if(first)setTimeout(()=>first.focus(),50);else $('modalClose').focus()}
function closeModal(){$('modalBackdrop').classList.remove('open');if(duplicatesChanged){duplicatesChanged=false;location.reload();return}if(_modalTrigger&&_modalTrigger.focus){try{_modalTrigger.focus()}catch(e){}_modalTrigger=null}}
function textPanel(paragraphs){const box=document.createElement('div');paragraphs.forEach(text=>{const p=document.createElement('p');p.textContent=text;box.append(p)});return box}
function editAliases(button){const personId=Number(button.dataset.personId);const personName=button.dataset.personName;const aliases=JSON.parse(button.dataset.aliases);const groups=JSON.parse(button.dataset.groups||'[]');const box=document.createElement('div');box.className='alias-editor';const note=document.createElement('p');note.textContent='Change the primary name everywhere in LensLedger. Alternate names and groups are optional.';const primaryLabel=document.createElement('label');primaryLabel.textContent='Primary name';const primary=document.createElement('input');primary.value=personName;primary.placeholder='Full name';primaryLabel.append(primary);const aliasLabel=document.createElement('label');aliasLabel.textContent='Other names for this same person (optional — separate each name with a comma)';const aliasInput=document.createElement('input');aliasInput.value=aliases.join(', ');aliasInput.placeholder='Example: Dave, David, Me';aliasLabel.append(aliasInput);const groupSection=document.createElement('div');groupSection.className='group-tag-section';const groupLabel=document.createElement('label');groupLabel.textContent='Groups (optional)';groupLabel.className='group-tag-label';const groupContainer=document.createElement('div');groupContainer.className='group-tag-container';const groupTagBox=document.createElement('div');groupTagBox.className='group-tag-box';const groupTagInput=document.createElement('input');groupTagInput.type='text';groupTagInput.className='group-tag-input';groupTagInput.placeholder=groups.length?'Add group…':'e.g. Family, Friends, Band';groupTagInput.autocomplete='off';const groupDropdown=document.createElement('div');groupDropdown.className='group-tag-dropdown';groupTagBox.append(groupTagInput);groupContainer.append(groupTagBox,groupDropdown);groupSection.append(groupLabel,groupContainer);const selectedGroups=[...groups];let allKnownGroups=[];let highlightedIndex=-1;let dropdownOpen=false;function renderGroupTags(){groupTagBox.querySelectorAll('.group-tag').forEach(t=>t.remove());selectedGroups.forEach((name,i)=>{const tag=document.createElement('span');tag.className='group-tag';tag.textContent=name;const rm=document.createElement('button');rm.type='button';rm.textContent='×';rm.onclick=e=>{e.stopPropagation();selectedGroups.splice(i,1);renderGroupTags();if(dropdownOpen)renderDropdown()};tag.append(rm);groupTagBox.insertBefore(tag,groupTagInput)})}function filteredOptions(){const q=groupTagInput.value.trim().toLowerCase();return allKnownGroups.filter(g=>!selectedGroups.some(s=>s.toLowerCase()===g.name.toLowerCase())&&(!q||g.name.toLowerCase().includes(q)))}function showDropdown(){dropdownOpen=true;renderDropdown()}function hideDropdown(){dropdownOpen=false;highlightedIndex=-1;groupDropdown.classList.remove('open');groupDropdown.replaceChildren()}function renderDropdown(){if(!dropdownOpen)return;const opts=filteredOptions();const q=groupTagInput.value.trim();groupDropdown.replaceChildren();if(!opts.length&&!q){groupDropdown.classList.remove('open');return}opts.forEach((g,i)=>{const btn=document.createElement('button');btn.type='button';btn.className='group-tag-option';if(i===highlightedIndex)btn.classList.add('highlighted');btn.append(document.createTextNode(g.name+' '));const count=document.createElement('small');count.textContent='('+g.member_count+')';btn.append(count);btn.onmousemove=()=>{if(highlightedIndex!==i){groupDropdown.querySelector('.highlighted')?.classList.remove('highlighted');highlightedIndex=i;btn.classList.add('highlighted')}};btn.onmousedown=e=>e.preventDefault();btn.onclick=e=>{e.stopPropagation();addGroup(g.name)};groupDropdown.append(btn)});if(q&&!opts.some(g=>g.name.toLowerCase()===q.toLowerCase())&&!selectedGroups.some(s=>s.toLowerCase()===q.toLowerCase())){const newBtn=document.createElement('button');newBtn.type='button';newBtn.className='group-tag-option';newBtn.textContent='+ Create "'+q+'"';const idx=opts.length;if(highlightedIndex===idx)newBtn.classList.add('highlighted');newBtn.onmousemove=()=>{if(highlightedIndex!==idx){groupDropdown.querySelector('.highlighted')?.classList.remove('highlighted');highlightedIndex=idx;newBtn.classList.add('highlighted')}};newBtn.onmousedown=e=>e.preventDefault();newBtn.onclick=e=>{e.stopPropagation();addGroup(q)};groupDropdown.append(newBtn)}groupDropdown.classList.add('open');if(highlightedIndex>=groupDropdown.children.length)highlightedIndex=groupDropdown.children.length-1}function addGroup(name){const trimmed=name.trim();if(!trimmed)return;if(!selectedGroups.some(s=>s.toLowerCase()===trimmed.toLowerCase())){selectedGroups.push(trimmed)}groupTagInput.value='';highlightedIndex=-1;renderGroupTags();hideDropdown();groupTagInput.placeholder='Add group…';groupTagInput.focus()}groupTagInput.oninput=()=>{highlightedIndex=0;showDropdown()};groupTagInput.onkeydown=e=>{if(e.key==='ArrowDown'){e.preventDefault();if(!dropdownOpen){highlightedIndex=0;showDropdown()}else{const total=groupDropdown.children.length;highlightedIndex=Math.min(highlightedIndex+1,total-1);renderDropdown()}}else if(e.key==='ArrowUp'){e.preventDefault();highlightedIndex=Math.max(highlightedIndex-1,0);renderDropdown()}else if(e.key==='Enter'){e.preventDefault();if(dropdownOpen&&highlightedIndex>=0&&highlightedIndex<groupDropdown.children.length){groupDropdown.children[highlightedIndex].click()}else{const q=groupTagInput.value.trim();if(q)addGroup(q)}}else if(e.key==='Backspace'&&!groupTagInput.value&&selectedGroups.length){selectedGroups.pop();renderGroupTags();if(dropdownOpen)renderDropdown()}else if(e.key==='Tab'){hideDropdown()}};groupTagBox.addEventListener('click',e=>{if(e.target.closest('.group-tag'))return;groupTagInput.focus();if(!dropdownOpen){highlightedIndex=-1;showDropdown()}});renderGroupTags();groupDropdown.addEventListener('group-dropdown-close',hideDropdown);document.addEventListener('mousedown',e=>{if(!groupContainer.contains(e.target))hideDropdown()});fetch('/api/groups').then(r=>r.json()).then(data=>{allKnownGroups=data.groups||[]}).catch(()=>{});const actions=document.createElement('div');actions.className='publish-actions';const cancel=document.createElement('button');cancel.className='secondary';cancel.textContent='Cancel';cancel.onclick=closeModal;const save=document.createElement('button');save.textContent='Save';save.onclick=async()=>{save.disabled=true;try{await api('/api/person/names',{person_id:personId,name:primary.value,aliases:aliasInput.value.split(',')});await api('/api/person/groups',{person_id:personId,groups:selectedGroups});location.reload()}catch(e){save.disabled=false;note.textContent=e.message;note.classList.add('status-error')}};actions.append(cancel,save);box.append(note,primaryLabel,aliasLabel,groupSection,actions);openModal('Edit '+personName,box);primary.focus();primary.select()}
async function openCardPhotoPicker(button){const personId=Number(button.dataset.personId);const personName=button.dataset.personName;const box=document.createElement('div');box.className='card-photo-picker';const note=document.createElement('p');note.textContent='Choose a photo to use as the card image for '+personName+' on the People Index.';box.append(note);const grid=document.createElement('div');grid.className='card-photo-grid';grid.textContent='Loading photos…';box.append(grid);openModal('Card photo for '+personName,box);try{const r=await fetch('/api/person/photos?person_id='+personId);const data=await r.json();const currentCard=data.card_asset_id;if(!data.photos.length){grid.textContent='No confirmed photos found.';return}grid.replaceChildren(...data.photos.map(photo=>{const img=document.createElement('img');img.src='/thumb?id='+photo.id;img.className='card-photo-option';if(photo.id===currentCard)img.classList.add('current-card');img.onclick=async()=>{grid.querySelectorAll('img').forEach(i=>i.classList.remove('current-card'));img.classList.add('current-card');try{await api('/api/person/card-photo',{person_id:personId,asset_id:photo.id});const cardImg=button.closest('.person-card')?.querySelector('img');if(cardImg)cardImg.src='/thumb?id='+photo.id;closeModal()}catch(e){note.textContent=e.message;note.classList.add('status-error')}};return img}))}catch(e){grid.textContent='Could not load photos.'}}
function openPersonMerge(){if(personDirectory.length<2)return;const box=document.createElement('div');box.className='person-merge';const intro=document.createElement('p');intro.textContent='Choose the one record to keep, then select every duplicate name that belongs to the same person.';const keepLabel=document.createElement('label');keepLabel.textContent='Keep this as the primary name';const primary=document.createElement('select');personDirectory.forEach(person=>{const option=document.createElement('option');option.value=person.id;option.textContent=person.name;primary.append(option)});keepLabel.append(primary);const sourceLabel=document.createElement('label');sourceLabel.textContent='Merge these duplicate names into the primary name';const filter=document.createElement('input');filter.placeholder='Filter names to merge';const choices=document.createElement('div');choices.className='person-merge-options';const note=document.createElement('div');note.className='person-merge-note';note.textContent='The names you merge become alternate searchable names. Photo links are combined, and a confirmed decision wins if the same photo has conflicting decisions. Confirmed photo metadata is updated with a safety backup. This cannot be automatically undone.';const status=document.createElement('p');status.className='status';const actions=document.createElement('div');actions.className='publish-actions';const cancel=document.createElement('button');cancel.className='secondary';cancel.textContent='Cancel';cancel.onclick=closeModal;const merge=document.createElement('button');merge.textContent='Merge selected names';const selectedSourceIds=new Set();function renderChoices(){const primaryId=Number(primary.value);const query=filter.value.trim().toLocaleLowerCase();choices.replaceChildren(...personDirectory.filter(person=>Number(person.id)!==primaryId&&(!query||person.name.toLocaleLowerCase().includes(query))).map(person=>{const label=document.createElement('label');label.className='person-merge-option';const check=document.createElement('input');check.type='checkbox';check.value=person.id;check.checked=selectedSourceIds.has(Number(person.id));check.onchange=()=>{if(check.checked)selectedSourceIds.add(Number(person.id));else selectedSourceIds.delete(Number(person.id))};const details=document.createElement('span');const name=document.createElement('strong');name.textContent=person.name;const count=document.createElement('small');const confirmed=Number(person.confirmed_count)||0;const suggested=Number(person.suggested_count)||0;count.textContent=confirmed+' confirmed · '+suggested+' to review';details.append(name,count);label.append(check,details);return label}));merge.disabled=!choices.querySelector('input')&&!selectedSourceIds.size}primary.onchange=()=>{selectedSourceIds.clear();renderChoices()};filter.oninput=renderChoices;merge.onclick=async()=>{const sourceIds=[...selectedSourceIds];if(!sourceIds.length){status.textContent='Choose at least one duplicate name first.';status.classList.add('status-error');return}const kept=personDirectory.find(person=>Number(person.id)===Number(primary.value));const merged=personDirectory.filter(person=>sourceIds.includes(Number(person.id))).map(person=>person.name);if(!await askConfirm('Merge people?',['Merge '+merged.join(', ')+' into '+kept.name+'?','Those names will become alternate names, their photo links will be combined, and prior review history for the duplicate records will be closed.'],'Merge',false))return;merge.disabled=true;cancel.disabled=true;status.classList.remove('status-error');status.textContent='Merging names and updating confirmed photos…';try{const result=await api('/api/person/merge',{target_person_id:Number(primary.value),source_person_ids:sourceIds});if(result.learning_error){status.textContent='Names merged, but face suggestions need rebuilding: '+result.learning_error;merge.disabled=false;cancel.disabled=false;return}location.href='/?scope=people'}catch(e){status.textContent=e.message;status.classList.add('status-error');merge.disabled=false;cancel.disabled=false}};actions.append(cancel,merge);box.append(intro,keepLabel,sourceLabel,filter,choices,note,status,actions);renderChoices();openModal('Merge people',box);primary.focus()}
let duplicatesChanged=false;
async function openDuplicateFinder(){const box=document.createElement('div');box.className='person-duplicates';const intro=document.createElement('p');intro.textContent='People whose names look alike, or whose learned faces look alike. Keep the right name and the other becomes an alternate name, the same as Merge people.';const status=document.createElement('p');status.className='status';status.textContent='Looking for possible duplicates…';const list=document.createElement('div');list.className='person-duplicate-list';box.append(intro,status,list);openModal('Possible duplicates',box);let pairs=[];try{const r=await fetch('/api/people/duplicates');const data=await r.json();if(!r.ok)throw new Error(data.error||'Could not look for duplicates');pairs=data.pairs}catch(e){status.textContent=e.message;status.classList.add('status-error');return}function personSide(person){const side=document.createElement('div');side.className='person-duplicate-side';const picture=person.representative_id?document.createElement('img'):document.createElement('div');if(person.representative_id){picture.src='/thumb?id='+Number(person.representative_id);picture.alt='';picture.loading='lazy'}else{picture.className='person-duplicate-placeholder';picture.textContent='👤'}const text=document.createElement('span');const name=document.createElement('strong');name.textContent=person.name;const count=document.createElement('small');const confirmed=Number(person.confirmed_count)||0;count.textContent=confirmed+' confirmed photo'+(confirmed===1?'':'s');text.append(name,count);side.append(picture,text);return side}function render(){status.classList.remove('status-error');status.textContent=pairs.length?pairs.length+' possible duplicate'+(pairs.length===1?'':'s')+' found.':'No possible duplicates found.';list.replaceChildren(...pairs.map(pair=>{const[first,second]=pair.people;const row=document.createElement('article');row.className='person-duplicate';const people=document.createElement('div');people.className='person-duplicate-people';people.append(personSide(first),personSide(second));const reasons=document.createElement('p');reasons.className='person-duplicate-reasons';reasons.textContent=pair.reasons.join(' · ');const actions=document.createElement('div');actions.className='person-duplicate-actions';const buttons=[];const setBusy=busy=>buttons.forEach(button=>button.disabled=busy);for(const[keep,drop]of[[first,second],[second,first]]){const button=document.createElement('button');button.type='button';button.textContent='Keep "'+keep.name+'"';button.title='Merge "'+drop.name+'" into "'+keep.name+'"';button.onclick=async()=>{if(!await askConfirm('Merge people?',['Merge '+drop.name+' into '+keep.name+'?','"'+drop.name+'" will become an alternate name, photo links will be combined, and prior review history for that record will be closed.'],'Merge',false))return;setBusy(true);status.classList.remove('status-error');status.textContent='Merging names and updating confirmed photos…';try{const result=await api('/api/person/merge',{target_person_id:Number(keep.id),source_person_ids:[Number(drop.id)]});duplicatesChanged=true;pairs=pairs.filter(p=>!p.people.some(person=>Number(person.id)===Number(drop.id)));render();if(result.learning_error){status.textContent='Names merged, but face suggestions need rebuilding: '+result.learning_error;status.classList.add('status-error')}}catch(e){status.textContent=e.message;status.classList.add('status-error');setBusy(false)}};buttons.push(button)}const dismiss=document.createElement('button');dismiss.type='button';dismiss.className='secondary';dismiss.textContent='Not the same person';dismiss.onclick=async()=>{setBusy(true);try{await api('/api/people/duplicates/dismiss',{person_ids:[Number(first.id),Number(second.id)]});pairs=pairs.filter(p=>p!==pair);render()}catch(e){status.textContent=e.message;status.classList.add('status-error');setBusy(false)}};buttons.push(dismiss);actions.append(...buttons);row.append(people,reasons,actions);return row}))}render()}
async function openLibraryPanelV2(){
 const body=document.createElement('div');body.className='library-panel';
 const intro=document.createElement('p');intro.textContent='Each folder keeps its own independent index. Choose a previous library, a suggested photo location, or another folder.';
 const choices=document.createElement('div');choices.className='library-choices';
 const row=document.createElement('div');row.className='row';const input=document.createElement('input');input.value=currentLibrary;input.placeholder='Choose a folder';
 const browse=document.createElement('button');browse.className='secondary';browse.textContent='Browse…';row.append(input,browse);
 const status=document.createElement('div');status.className='library-status';const metrics=document.createElement('div');metrics.className='scan-metrics';
 const actions=document.createElement('div');actions.className='publish-actions';const cancel=document.createElement('button');cancel.className='danger';cancel.textContent='Pause scan';cancel.hidden=true;const open=document.createElement('button');open.textContent='Open & index library';actions.append(cancel,open);
 function renderMetrics(job){metrics.replaceChildren(...[['Discovered',job.scanned],['Indexed',job.changed],['Cloud-only',job.placeholders],['Unchanged',job.unchanged],['Removed',job.removed],['Errors',job.errors]].map(([label,value])=>{const box=document.createElement('span');const strong=document.createElement('strong');strong.textContent=Number(value||0).toLocaleString();box.append(strong,document.createTextNode(label));return box}))}
 async function poll(){const response=await fetch('/api/library/status');const job=await response.json();status.textContent=job.message||job.state;renderMetrics(job);if(job.state==='complete'){open.disabled=false;open.textContent='Open library';open.onclick=()=>location.href='/?sort=newest';cancel.hidden=true;return}if(job.state==='cancelled'){open.disabled=false;open.textContent='Resume scan';cancel.hidden=true;return}if(job.state==='error'){open.disabled=false;cancel.hidden=true;return}setTimeout(poll,350)}
 browse.onclick=async()=>{browse.disabled=true;try{const result=await api('/api/library/browse',{});if(result.path)input.value=result.path}catch(e){status.textContent=e.message}finally{browse.disabled=false}};
 open.onclick=async()=>{open.disabled=true;cancel.hidden=false;status.textContent='Starting library index…';try{await api('/api/library/open',{path:input.value});poll()}catch(e){status.textContent=e.message;open.disabled=false;cancel.hidden=true}};
 cancel.onclick=async()=>{cancel.disabled=true;try{await api('/api/library/cancel',{})}catch(e){status.textContent=e.message}};
 body.append(intro,choices,row,actions,status,metrics);openModal('Photo libraries',body);
 try{const response=await fetch('/api/library/options');const data=await response.json();const entries=[...(data.known||[]).map(x=>({...x,group:'Previous'})),...(data.suggestions||[]).map(x=>({...x,group:'Suggested'}))];const seen=new Set();for(const item of entries){if(seen.has(item.path.toLowerCase()))continue;seen.add(item.path.toLowerCase());const button=document.createElement('button');button.className='library-choice';const strong=document.createElement('strong');strong.textContent=item.group+' · '+item.label;const small=document.createElement('small');small.textContent=item.path;button.append(strong,small);button.onclick=()=>input.value=item.path;choices.append(button)}}catch(e){status.textContent=e.message}
}
// Release notes for every version newer than this one, shown only while an update is offered. The
// renderer is the shared web/js/release-changelog.js; the server supplies status.changelog.
function renderUpdateChangelog(box,status){
 box.replaceChildren();
 if(status.state!=='available'||status.restart_ready||!window.ReleaseChangelog)return;
 window.ReleaseChangelog.render(box,status.changelog||{releases:[]});
}
async function openUpdatePanel(forceCheck){
 const body=document.createElement('div');body.className='update-panel';const card=document.createElement('section');card.className='update-status-card';const title=document.createElement('strong');title.textContent='Checking for updates…';const message=document.createElement('p');message.textContent='Contacting GitHub for the latest verified release.';card.append(title,message);const location=document.createElement('div');location.className='update-location';const changelog=document.createElement('div');changelog.className='update-changelog';const actions=document.createElement('div');actions.className='update-actions';const check=document.createElement('button');check.className='secondary';check.textContent='Check again';const install=document.createElement('button');install.textContent='Download, install & restart';install.hidden=true;const restart=document.createElement('button');restart.textContent='Restart to apply';restart.hidden=true;actions.append(check,restart,install);body.append(card,location,changelog,actions);openModal('LensLedger updates',body);
 let restartWatching=false;
 function waitForRestart(){if(restartWatching)return;restartWatching=true;const poll=()=>{fetch('/',{cache:'no-store'}).then(response=>{if(response.ok)window.location.reload();else setTimeout(poll,1500)}).catch(()=>setTimeout(poll,1500))};setTimeout(poll,2000)}
 async function refresh(){try{const status=await fetch('/api/update/status').then(response=>response.json());renderUpdateChangelog(changelog,status);if(!status.managed_install){const sourceCheckout=status.is_source_checkout;const canGit=!!status.can_git_update;install.hidden=true;if(sourceCheckout&&status.restart_ready){title.textContent='LensLedger '+status.on_disk_version+' is on disk, not running yet';message.textContent='This process is still running '+status.current_version+'. The code in this folder has already moved on since it started — restart to pick it up.';location.textContent='This copy: '+status.current_install_root;restart.hidden=false;restart.disabled=false;return}restart.hidden=true;if(status.state==='checking'){title.textContent='Checking for updates…';message.textContent='Contacting GitHub for the latest verified release.';location.textContent='This copy: '+status.current_install_root;setTimeout(refresh,500);return}title.textContent=status.state==='available'?'LensLedger '+status.release.version+' is available':'Update check';message.textContent=status.state==='available'?(canGit?"Update now to fetch and check out the newest release in this folder.":(sourceCheckout?"This is a source checkout, so it can't update itself automatically.":"This copy was run directly from an extracted download, so it can't update itself automatically.")):(status.message||status.state);if(canGit&&status.state==='available'){install.hidden=false;install.disabled=false;}location.textContent=sourceCheckout?('This copy: '+status.current_install_root+(canGit?'. Updates check out the newest release tag here.':'. Update it with git pull, or run Install LensLedger.cmd once to create a separate managed copy.')):('This copy: '+status.current_install_root+'. Run Install LensLedger.cmd once from this same folder to move LensLedger into a managed copy that updates itself automatically from then on — your photo library and catalog are unaffected.');return}restart.hidden=true;message.textContent=status.message||status.state;location.textContent='Managed installation: '+status.current_install_root;if(status.state==='checking'){title.textContent='Checking for updates…';install.hidden=true;setTimeout(refresh,500);return}if(status.state==='available'){title.textContent='LensLedger '+status.release.version+' is available';install.hidden=false;install.disabled=false;return}if(status.state==='current'){title.textContent='LensLedger '+status.current_version+' is current';install.hidden=true;return}if(status.state==='restarting'){title.textContent='Installing and restarting…';install.hidden=true;check.disabled=true;waitForRestart();return}title.textContent='Update check needs attention';install.hidden=true}catch(error){title.textContent='Update check needs attention';message.textContent=error.message}}
 check.onclick=async()=>{check.disabled=true;try{await api('/api/update/check',{});title.textContent='Checking for updates…';message.textContent='Contacting GitHub for the latest verified release.';setTimeout(refresh,250)}catch(error){message.textContent=error.message}finally{check.disabled=false}};
 install.onclick=async()=>{if(!await askConfirm('Install the update?',['Install the verified update and restart LensLedger now?','Your photo library and catalog remain separate and will not be replaced.'],'Install and restart',false))return;install.disabled=true;check.disabled=true;try{const result=await postStoppingJobs('/api/update/install');title.textContent='Installing and restarting…';message.textContent=result.message;location.textContent='Keep this tab open — reconnecting automatically once the new version is ready…';waitForRestart()}catch(error){message.textContent=error.message;install.disabled=false;check.disabled=false}};restart.onclick=async()=>{restart.disabled=true;check.disabled=true;try{const result=await postStoppingJobs('/api/update/restart-source');title.textContent='Restarting…';message.textContent=result.message;location.textContent='Keep this tab open — reconnecting automatically once LensLedger is back…';waitForRestart()}catch(error){message.textContent=error.message;restart.disabled=false;check.disabled=false}};refresh();if(forceCheck)check.onclick()
}
async function watchUpdateBadge(){try{const status=await fetch('/api/update/status').then(response=>response.json());if(status.state==='available'){$('updateMenu').querySelector('span').textContent='Update available · v'+status.release.version;$('updateMenu').classList.add('status-success');return}if(status.state==='checking')setTimeout(watchUpdateBadge,700)}catch(error){}}setTimeout(watchUpdateBadge,100);
async function postStoppingJobs(path){try{return await api(path,{})}catch(e){const jobs=e.data&&e.data.running_jobs;if(!(jobs&&jobs.length)||!await askConfirm('LensLedger is busy',['LensLedger is still busy with '+jobs.join(' and ')+'.',...(e.data.warnings||[]),'Stop it at its next safe point and continue?'],'Stop and continue',false))throw e;return await api(path,{stop_running:true})}}
function metadataText(value){if(Array.isArray(value))return value.join(', ');if(value&&typeof value==='object')return JSON.stringify(value);return value==null?'':String(value)}
async function previewPublish(){if(!currentDetail?.publishable)return;const shown=currentDetail;const description=descriptionToPublish();try{const preview=await api('/api/publish/preview',{id:selectedId,description});const box=document.createElement('div');const intro=document.createElement('p');intro.textContent='Review every destination below. Nothing has been written yet.';const table=document.createElement('table');table.className='preview-table';const head=document.createElement('tr');['File field','Before','After'].forEach(label=>{const th=document.createElement('th');th.textContent=label;head.append(th)});table.append(head);const keys=[...new Set([...Object.keys(preview.before),...Object.keys(preview.after)])];keys.forEach(key=>{const row=document.createElement('tr');[key,metadataText(preview.before[key]),metadataText((key in preview.after?preview.after:preview.before)[key])].forEach(value=>{const cell=document.createElement('td');cell.textContent=value||'—';row.append(cell)});table.append(row)});const bar=document.createElement('div');bar.className='confirm-bar';const note=document.createElement('small');note.textContent='A full safety copy is created before writing, and decoded picture pixels must match afterward.';const buttons=document.createElement('div');buttons.className='confirm-buttons';const cancelButton=document.createElement('button');cancelButton.className='secondary';cancelButton.textContent='Cancel';cancelButton.onclick=()=>$('modalBackdrop').classList.remove('open');const confirmButton=document.createElement('button');confirmButton.textContent='Publish this photo';confirmButton.onclick=async()=>{confirmButton.disabled=true;cancelButton.disabled=true;try{const result=await api('/api/publish',{id:selectedId,description,expected_after:preview.after});if(!result)return;keepDescriptionDraft(shown,null);$('modalBackdrop').classList.remove('open');await selectAsset(selectedId);setStatus(result.message)}catch(e){confirmButton.disabled=false;cancelButton.disabled=false;setStatus(e.message,true)}};buttons.append(cancelButton,confirmButton);bar.append(note,buttons);box.append(intro,table,bar);openModal('Publish metadata to '+currentDetail.filename,box);document.querySelector('.modal').classList.add('publish-modal')}catch(e){setStatus(e.message,true)}}
async function restorePublished(){if(!currentDetail?.can_restore_publish||!await askConfirm('Restore from the safety backup?',['Restore “'+currentDetail.filename+'” from the safety backup made before its last publish?'],'Restore',false))return;try{const id=selectedId;let result=await api('/api/publish/restore',{id});if(result.changed){if(!await askConfirm('This photo has changed',[result.message],'Restore anyway'))return;result=await api('/api/publish/restore',{id,confirm_changed:true})}await selectAsset(id);setStatus(result.message)}catch(e){setStatus(e.message,true)}}
async function openTrashPanel(){const body=document.createElement('div');body.className='trash-list';openModal('Trash & restore',body);try{const r=await fetch('/api/trash');const data=await r.json();if(!data.items.length){const empty=document.createElement('div');empty.className='trash-empty';empty.textContent='Trash is empty.';body.append(empty);return}const emptyBar=document.createElement('div');emptyBar.className='trash-empty-bar';const emptyBtn=document.createElement('button');emptyBtn.className='danger';emptyBtn.textContent='Empty trash';emptyBtn.onclick=async()=>{if(!await askConfirm('Empty the trash?',['Permanently delete all '+data.items.length+' trashed items? This cannot be undone.'],'Delete permanently'))return;emptyBtn.disabled=true;try{const emptied=await api('/api/review-bin/empty',{});if(emptied&&emptied.refused){emptyBtn.disabled=false;setStatus(emptied.refused+' item'+(emptied.refused===1?'':'s')+' left alone because the file is not inside the trash folder.',true);return}location.reload()}catch(e){emptyBtn.disabled=false;setStatus(e.message,true)}};emptyBar.append(emptyBtn);body.before(emptyBar);data.items.forEach(item=>{const row=document.createElement('div');row.className='trash-item';const meta=document.createElement('div');meta.className='trash-meta';const strong=document.createElement('strong');strong.textContent=item.name;const small=document.createElement('small');small.textContent=item.path;meta.append(strong,small);const restore=document.createElement('button');restore.textContent='Restore';restore.onclick=async()=>{restore.disabled=true;del.disabled=true;try{await api('/api/review-bin/restore',{review_id:item.id});location.reload()}catch(e){restore.disabled=false;del.disabled=false;small.textContent=item.path+' — could not restore: '+e.message}};const del=document.createElement('button');del.className='danger';del.textContent='Delete';del.onclick=async()=>{if(!await askConfirm('Delete permanently?',['Permanently delete "'+item.name+'"? This cannot be undone.'],'Delete permanently'))return;del.disabled=true;restore.disabled=true;try{await api('/api/review-bin/delete',{review_id:item.id});row.remove();if(!body.querySelector('.trash-item')){const empty=document.createElement('div');empty.className='trash-empty';empty.textContent='Trash is empty.';body.append(empty)}}catch(e){del.disabled=false;restore.disabled=false;setStatus(e.message,true)}};row.append(meta,restore,del);body.append(row)})}catch(e){body.textContent=e.message}}
async function openMenuPanel(name,opts){
  closeMenu();
  if(name==='library')return openLibraryPanelV2();
  if(name==='update')return openUpdatePanel(!!(opts&&opts.check));
  if(name==='guide'){
    const box=document.createElement('div');
    [
      'Use Primary subject for the main thing in one photo, Photo tags for other visible things, People for confirmed identities, and Event / folder tags for context shared by the whole batch. Search uses Everything by default so all four contribute to normal results.',
      'Face matches are suggestions until you confirm them. Open Capture details to see readable EXIF, IPTC, and XMP details already stored in the file.',
      "To identify people: go to People and name a handful of different people (5–10 is plenty). LensLedger uses what you taught it to suggest matches across your entire library. You don't need to name every face by hand — just seed the system and let it do the work."
    ].forEach(t=>{const p=document.createElement('p');p.textContent=t;box.append(p)});
    const kh=document.createElement('h3');
    kh.textContent='Keyboard & mouse shortcuts';
    kh.className='guide-heading';
    box.append(kh);
    const kt=document.createElement('table');
    kt.className='guide-formats';
    kt.innerHTML='<thead><tr><th>Action</th><th>Shortcut</th></tr></thead><tbody>'
      +'<tr><td>Next / previous photo</td><td>← → arrow keys</td></tr>'
      +'<tr><td>Open photo in file explorer</td><td>Double-click the main image</td></tr>'
      +'<tr><td>Toggle 3× zoom</td><td>Triple-click the main image</td></tr>'
      +'<tr><td>Pan while zoomed</td><td>Click and drag</td></tr>'
      +'<tr><td>Select a photo for batch editing</td><td>Ctrl+click (or ⌘+click) a thumbnail</td></tr>'
      +'<tr><td>Select a range of photos</td><td>Shift+click a thumbnail</td></tr>'
      +'<tr><td>Close any panel or dialog</td><td>Escape</td></tr>'
      +'</tbody>';
    box.append(kt);
    const lh=document.createElement('h3');
    lh.textContent='Library management';
    lh.className='guide-heading';
    box.append(lh);
    const lbox=document.createElement('div');
    lbox.className='guide-body';
    [
      '<b>How libraries work</b> — A library is one root folder. Everything inside it (all subfolders, any depth) belongs to that library. Each library has its own separate database — there is no shared master database.',
      '<b>Add a library</b> — Go to Settings and click “Add library.” The database is stored in a hidden .LensLedger folder inside your photo library by default, so the index travels with your photos.',
      '<b>Switch libraries</b> — Click “Switch” next to any library in the Settings list.',
      '<b>Relocate a library</b> — If you moved your photos to a new folder (e.g. from a USB drive to your hard drive), click “Relocate” next to the library in Settings and choose the new location. Your tags, scan results, and index carry over.'
    ].forEach(t=>{const p=document.createElement('p');p.innerHTML=t;lbox.append(p)});
    box.append(lbox);
    const h=document.createElement('h3');
    h.textContent='Supported image formats';
    h.className='guide-heading';
    box.append(h);
    const note=document.createElement('p');
    note.className='guide-note';
    note.textContent="Publishable means LensLedger can write people names and tags back into the file's metadata.";
    box.append(note);
    const tbl=document.createElement('table');
    tbl.className='guide-formats';
    tbl.innerHTML='<thead><tr><th>Format</th><th>Metadata</th><th>Faces</th><th>Viewable</th><th>Publishable</th></tr></thead><tbody>'
      +'<tr><td>JPEG (.jpg, .jpeg)</td><td>✓</td><td>✓</td><td>✓</td><td>✓</td></tr>'
      +'<tr><td>PNG (.png)</td><td>✓</td><td>✓</td><td>✓</td><td>—</td></tr>'
      +'<tr><td>WebP (.webp)</td><td>✓</td><td>✓</td><td>✓</td><td>—</td></tr>'
      +'<tr><td>TIFF (.tif, .tiff)</td><td>✓</td><td>✓</td><td>✓</td><td>—</td></tr>'
      +'<tr><td>GIF (.gif)</td><td>—</td><td>✓</td><td>✓</td><td>—</td></tr>'
      +'<tr><td>BMP (.bmp)</td><td>—</td><td>✓</td><td>✓</td><td>—</td></tr>'
      +'<tr><td>HEIC / HEIF</td><td>—</td><td>✓</td><td>✓ *</td><td>✓</td></tr>'
      +'<tr><td>RAW (.dng, .cr2, .cr3, .nef, .arw, .orf, .rw2, .raf)</td><td>—</td><td>—</td><td>—</td><td>—</td></tr>'
      +'<tr><td>Video (.mp4, .mov, .avi, .wmv, .mpg, .mpeg, .mkv)</td><td>—</td><td>—</td><td>—</td><td>—</td></tr>'
      +'</tbody>';
    box.append(tbl);
    const foot=document.createElement('p');
    foot.className='guide-footer';
    foot.textContent='* HEIC/HEIF files are converted to JPEG on the fly for viewing. RAW and video files are indexed and searchable but not viewable or face-scanned.';
    box.append(foot);
    return openModal('Quick guide',box);
  }
  if(name==='about'){
    const o=document.getElementById('aboutOverlay');
    if(o){
      o.classList.add('open');
      document.getElementById('aboutClose').onclick=
      document.getElementById('aboutOverlay').onclick=function(e){
        if(e.target===this||e.target.id==='aboutClose')
          document.getElementById('aboutOverlay').classList.remove('open');
      };
    }
    return;
  }
  if(name==='trash')return openTrashPanel();
}
const batchSelected=new Set();let lastClickedThumbIndex=null;
// The copies "Keep best copies" is about to move, while it waits to be confirmed.
const keepLeaving=new Set();
function markLeaving(){document.querySelectorAll('.thumb').forEach(t=>t.classList.toggle('leaving',keepLeaving.has(Number(t.dataset.id))))}
function endKeepPreview(){
  if(!keepLeaving.size)return;
  keepLeaving.clear();
  markLeaving();
  $('filmstrip').classList.remove('previewing');
  $('keepBar')?.remove();
  const button=$('keepBest');if(button)button.disabled=false;
}
function updateBatchBar(){
  const count=batchSelected.size;
  // Choosing photos by hand replaces the preview, and its bar would cover this one.
  if(count)endKeepPreview();
  $('batchBar').classList.toggle('visible',count>0);
  $('batchCount').textContent=count+' selected';
}
function toggleBatchSelect(id,thumb){
  if(batchSelected.has(id)){batchSelected.delete(id);thumb.classList.remove('selected')}
  else{batchSelected.add(id);thumb.classList.add('selected')}
  updateBatchBar();
}
let selecting=false;
// While selecting, an ordinary click picks a photo instead of opening it.
function setSelecting(on){
  selecting=on;
  const button=$('selectMode');
  if(button){button.setAttribute('aria-pressed',String(on));button.textContent=on?'Done':'Select'}
  if(!on)clearBatchSelection();
}
function clearBatchSelection(){
  batchSelected.clear();
  document.querySelectorAll('.thumb.selected').forEach(t=>t.classList.remove('selected'));
  updateBatchBar();
}
let batchPeopleLoaded=false;
async function loadBatchPeople(){
  if(batchPeopleLoaded)return;
  batchPeopleLoaded=true;
  try{
    const data=await (await fetch('/api/people/all-with-groups')).json();
    $('batchPeople').replaceChildren(...data.people.map(person=>Object.assign(document.createElement('option'),{value:person.name})));
  }catch(e){batchPeopleLoaded=false}
}
async function batchAddPerson(){
  const name=$('batchPersonInput').value.trim();
  const ids=[...batchSelected];
  if(!ids.length)return;
  if(!name){$('batchPersonInput').focus();return}
  if(!await askConfirm('Add this person?',['Add “'+name+'” to '+ids.length+' selected photo'+(ids.length===1?'':'s')+'?'],'Add person',false))return;
  const button=$('batchAddPerson');button.disabled=true;
  let added=0;
  try{
    for(const id of ids){
      await api('/api/person/add',{id,name});
      added+=1;button.textContent=added+' of '+ids.length+'…';
    }
    $('batchPersonInput').value='';batchPeopleLoaded=false;
    askNotice('Person added',['“'+name+'” was added to '+added+' photo'+(added===1?'':'s')+'.']);
  }catch(e){
    askNotice('Not every photo was changed',['“'+name+'” was added to '+added+' of '+ids.length+' photos before this: '+e.message]);
  }finally{
    button.disabled=false;button.textContent='Add person';
    if(selectedId&&batchSelected.has(selectedId))await selectAsset(selectedId);
  }
}
async function batchAddTags(){
  const tag=$('batchTagInput').value.trim();
  if(!tag){setStatus('Enter tags first',true);return}
  if(!batchSelected.size)return;
  $('batchAddTags').disabled=true;
  try{
    const result=await api('/api/tag/add-batch',{ids:[...batchSelected],tag});
    $('batchTagInput').value='';
    setStatus(result.tags_applied+' tag(s) added to '+result.photos_tagged+' photo(s)');
    if(batchSelected.has(selectedId))await selectAsset(selectedId);
  }catch(e){setStatus(e.message,true)}finally{$('batchAddTags').disabled=false}
}
function renderRating(rating){document.querySelectorAll('#starRating .star').forEach(star=>{const n=Number(star.dataset.rating);star.classList.toggle('on',n<=rating);star.setAttribute('aria-checked',String(n===rating))})}
function previewRating(rating){document.querySelectorAll('#starRating .star').forEach(star=>star.classList.toggle('preview',Number(star.dataset.rating)<=rating))}
function ratingBadgeText(rating){return rating?'★'.repeat(rating):''}
function updateThumbRating(id,rating){
  const item=items.find(x=>Number(x.id)===Number(id));if(item)item.rating=rating;
  const thumb=document.querySelector('.thumb[data-id="'+id+'"]');if(!thumb)return;
  let badge=thumb.querySelector('.rating-badge');
  if(!rating){badge?.remove();return}
  if(!badge){badge=document.createElement('span');badge.className='rating-badge';thumb.append(badge)}
  badge.textContent=ratingBadgeText(rating);badge.setAttribute('aria-label',rating+' star'+(rating>1?'s':''));
}
async function rateAssets(ids,rating){
  if(!ids.length)return;
  try{
    await api('/api/rating',{ids,rating});
    ids.forEach(id=>updateThumbRating(id,rating));
    if(ids.includes(selectedId)){if(currentDetail)currentDetail.rating=rating;previewRating(0);renderRating(rating)}
    const what=ids.length===1?'Photo':ids.length+' photos';
    setStatus(rating?what+' rated '+'★'.repeat(rating):what+' no longer rated');
  }catch(e){setStatus(e.message,true)}
}
function rateSelected(rating){
  if(batchSelected.size)return rateAssets([...batchSelected],rating);
  return rateCurrent(rating);
}
function rateCurrent(rating){
  if(!selectedId)return;
  const current=currentDetail?.rating||0;
  return rateAssets([selectedId],rating===current?0:rating);
}
function openShortcuts(){
  const rows=[[['←','→'],'Previous / next photo'],[['1','2','3','4','5'],'Rate the photo, or every selected photo. Press the same number again to clear it.'],[['0'],'Clear the rating'],[['?'],'Show this list'],[['Esc'],'Close a panel, or clear the selection'],['Ctrl+click or ⌘+click','Select photos for batch editing'],['Shift+click','Select a range of photos'],['Double-click the photo','Show the file in its folder'],['Scroll wheel','Zoom in or out'],['Triple-click the photo','Toggle 3× zoom']];
  const table=document.createElement('table');table.className='shortcut-table';
  rows.forEach(([keys,action])=>{const tr=document.createElement('tr');const k=document.createElement('td');if(Array.isArray(keys))keys.forEach(key=>{const kbd=document.createElement('kbd');kbd.textContent=key;k.append(kbd)});else{k.className='shortcut-mouse';k.textContent=keys}const a=document.createElement('td');a.textContent=action;tr.append(k,a);table.append(tr)});
  const note=document.createElement('p');note.className='shortcut-note';note.textContent='Ratings are saved into your photos along with names and tags, unless automatic writing is off in Settings. Use the Rating filter to show only your best shots.';
  const box=document.createElement('div');box.append(table,note);openModal('Keyboard shortcuts',box);
}
async function batchTrash(){
  if(!batchSelected.size)return;
  if(!await askConfirm('Move to Trash?',['Move '+batchSelected.size+' selected photo(s) to Trash?','They will leave the photo library and disappear from search. You can restore them from ☰ → Trash & restore.'],'Move to Trash'))return;
  const ids=[...batchSelected];
  for(const id of ids){
    const idx=items.findIndex(x=>Number(x.id)===Number(id));
    if(idx>=0)items.splice(idx,1);
    document.querySelector('.thumb[data-id="'+id+'"]')?.remove();
  }
  markSets();
  clearBatchSelection();
  if(ids.includes(selectedId)&&items.length)selectAsset(items[0].id);
  setStatus('Moving '+ids.length+' photo(s) to Trash…');
  try{
    const result=await api('/api/review-bin/batch',{ids});
    setStatus('');
    if(result.review_ids&&result.review_ids.length)showBatchUndo(result.review_ids);else setStatus(result.moved+' photo(s) moved to Trash');
    if(!items.length&&!(result.review_ids&&result.review_ids.length))location.reload();
  }catch(e){await askNotice('Could not move to Trash',['Could not move the selected photos to Trash: '+e.message]);location.reload()}
}
function inResults(){return document.body.classList.contains('results-mode')}
let resultsScroll=0;
function showViewer(){if(!inResults())return;const f=$('filmstrip');resultsScroll=f.scrollTop;document.body.classList.remove('results-mode');f.scrollTop=0;if(filmstripObserver)observeFilmstripEnd()}
function showResults(){if(inResults()||!$('filmstrip'))return;document.body.classList.add('results-mode');$('sidebar').classList.remove('open');$('sidebarBackdrop').classList.remove('open');const f=$('filmstrip');f.scrollLeft=0;f.scrollTop=resultsScroll;requestAnimationFrame(()=>{f.scrollTop=resultsScroll;document.querySelector('.thumb.active')?.scrollIntoView({block:'nearest'});if(filmstripObserver)observeFilmstripEnd()})}
document.addEventListener('keydown',e=>{if(e.key!=='Escape'||inResults()||document.body.classList.contains('people-gallery-mode'))return;if(['INPUT','SELECT','TEXTAREA'].includes(e.target.tagName)||e.target.isContentEditable)return;if(document.querySelector('dialog[open],.modal-backdrop.open,.menu-panel.open,.date-popover.open,.help-popover.open,.group-tag-dropdown.open,.sidebar.open,.lightbox.open'))return;if(batchSelected.size)return;showResults()},true);
function fileSize(bytes){const mb=bytes/1048576;return mb>=1?mb.toFixed(mb<10?1:0)+' MB':Math.max(1,Math.round(bytes/1024))+' KB'}
function buildThumb(item){const b=document.createElement('button');b.className='thumb';b.dataset.id=item.id;b.title=item.filename;if(keepLeaving.has(Number(item.id)))b.classList.add('leaving');b.onclick=e=>{
  if(e.ctrlKey||e.metaKey||(selecting&&!e.shiftKey)){
    e.preventDefault();toggleBatchSelect(Number(item.id),b);lastClickedThumbIndex=items.findIndex(x=>Number(x.id)===Number(item.id));return;
  }
  if(e.shiftKey&&lastClickedThumbIndex!=null){
    e.preventDefault();
    const currentIdx=items.findIndex(x=>Number(x.id)===Number(item.id));
    const from=Math.min(lastClickedThumbIndex,currentIdx),to=Math.max(lastClickedThumbIndex,currentIdx);
    for(let i=from;i<=to;i++){
      const thumbId=Number(items[i].id);
      batchSelected.add(thumbId);
      document.querySelector('.thumb[data-id="'+thumbId+'"]')?.classList.add('selected');
    }
    updateBatchBar();return;
  }
  clearBatchSelection();lastClickedThumbIndex=items.findIndex(x=>Number(x.id)===Number(item.id));showViewer();selectAsset(item.id);
};const typeLabel=()=>{const v=document.createElement('div');v.className='video-label';v.textContent=item.media_type==='raw'?'RAW':'▶ VIDEO';return v};if(item.media_type==='image'){const img=document.createElement('img');img.loading='lazy';img.src='/thumb?id='+item.id;b.append(img)}else if(item.media_type==='video'){const img=document.createElement('img');img.loading='lazy';img.alt='';img.src='/thumb?id='+item.id;img.onerror=()=>{img.replaceWith(typeLabel())};b.append(img);const play=document.createElement('div');play.className='video-play';play.textContent='▶';b.append(play)}else{b.append(typeLabel())}const s=document.createElement('span');s.textContent=(item.capture_date||'')+'  '+item.filename;if(item.set_size){const whole=item.folder&&item.folder!=='.'?item.folder:'Top folder';const size=item.size_bytes?' · '+fileSize(item.size_bytes):'';const where=document.createElement('small');where.className='thumb-folder';where.textContent=whole.split('/').slice(-2).join('/')+size;s.append(where);b.title=whole+'/'+item.filename+size}b.append(s);if(item.rating){const badge=document.createElement('span');badge.className='rating-badge';badge.textContent=ratingBadgeText(item.rating);badge.setAttribute('aria-label',item.rating+' star'+(item.rating>1?'s':''));b.append(badge)}return b}
let filmstripPage=LL.page||1;let filmstripHasMore=!!LL.hasMore;let filmstripLoading=false;let filmstripObserved=null;
let filmstripObserver=null;
function pageParams(page){const params=new URLSearchParams(location.search);params.delete('selected');params.set('page',page);return params}
function observeFilmstripEnd(){const f=$('filmstrip');if(filmstripObserved){filmstripObserver.unobserve(filmstripObserved);filmstripObserved=null}if(!filmstripHasMore)return;const thumbs=f.querySelectorAll('.thumb');const last=thumbs[thumbs.length-1];if(last){filmstripObserved=last;filmstripObserver.observe(last)}}
async function loadMoreFilmstripItems(){if(filmstripLoading||!filmstripHasMore)return;filmstripLoading=true;try{const response=await fetch('/api/library/items?'+pageParams(filmstripPage+1));const data=await response.json();if(!response.ok)throw new Error(data.error||'Could not load more photos');filmstripPage+=1;filmstripHasMore=!!data.has_more;const f=$('filmstrip');const have=new Set(items.map(x=>x.id));data.items.filter(item=>!have.has(item.id)).forEach(item=>{items.push(item);f.append(buildThumb(item))});markSets();placeShowRest();observeFilmstripEnd()}catch(e){setStatus(e.message,true)}finally{filmstripLoading=false}}
function markSets(){const f=$('filmstrip');f.querySelectorAll('.set-divider').forEach(d=>d.remove());const byId=new Map(items.map(x=>[String(x.id),x]));let previous=null,position=0;const counts=new Map();items.forEach(x=>{if(x.set)counts.set(x.set,(counts.get(x.set)||0)+1)});f.querySelectorAll('.thumb').forEach(thumb=>{const item=byId.get(thumb.dataset.id);if(!item||!item.set){thumb.removeAttribute('data-set-pos');previous=null;return}if(!previous||previous.set!==item.set){position=0;if(previous){const d=document.createElement('div');d.className='set-divider';d.setAttribute('aria-hidden','true');thumb.before(d)}}position+=1;thumb.dataset.setPos=position+' of '+counts.get(item.set);previous=item});markFolders()}
// The grid is split by folder when it is in date order, so each folder's photos
// sit under a heading. Other orders mix folders too much for headings to help.
let importedFolders=[];
function gridShowsFolders(){const query=LL.query||{};return ['newest','oldest'].includes(query.sort)&&!['duplicates','similar','semantic'].includes(query.scope)}
function buildFolderHeader(path){
  const text=folderTitle(path);
  const header=document.createElement('div');header.className='folder-header';
  const heading=document.createElement('h2');
  if(path&&path!=='.'){
    const link=document.createElement('a');link.href='/?folder='+encodeURIComponent(path);link.textContent=text.title;link.title='Show only the photos in '+path;
    heading.append(link);
  }else heading.textContent=text.title;
  header.append(heading);
  if(text.note){const note=document.createElement('span');note.textContent=text.note;header.append(note)}
  const folder=importedFolders.find(f=>f.library_folder===path);
  if(folder){
    const waiting=folder.waiting!==null&&!folder.waiting_error;
    const name=document.createElement('button');name.type='button';name.className=folder.needs_name?'folder-name-button':'secondary folder-name-button';
    name.textContent=waiting?'New name pending':folder.description?'Rename':'Add a name';
    name.onclick=()=>nameFolders([folder]);
    header.append(name);
  }
  return header;
}
function markFolders(){
  const f=$('filmstrip');f.querySelectorAll('.folder-header').forEach(h=>h.remove());
  if(!gridShowsFolders())return;
  const byId=new Map(items.map(x=>[String(x.id),x]));let previous=null;
  f.querySelectorAll('.thumb').forEach(thumb=>{const item=byId.get(thumb.dataset.id);if(!item||item.folder===previous)return;previous=item.folder;thumb.before(buildFolderHeader(item.folder))});
}
async function nameFolders(queue){
  const saved=await openFolderNamer({folders:importedFolders,queue,csrf});
  if(!saved.length)return;
  const params=new URLSearchParams(location.search);
  for(const entry of saved){
    const old=entry.folder.library_folder;
    if(entry.waiting||!old)continue;
    const renamed=old.slice(0,old.lastIndexOf('/')+1)+entry.name;
    // A page narrowed to the old name would come up empty after a reload.
    if(params.get('folder')===old){params.set('folder',renamed);location.search=params;return}
    items.forEach(item=>{if(item.folder===old||item.folder.startsWith(old+'/'))item.folder=renamed+item.folder.slice(old.length)});
  }
  const toast=$('toast');toast.textContent=folderRenameMessage(saved);toast.classList.add('visible');setTimeout(()=>toast.classList.remove('visible'),6000);
  await checkUnnamedFolders();
  // The photos were scanned after this page opened, so the list is out of date.
  if(newPhotosWaiting){location.reload();return}
  markFolders();
  if(!inResults()&&selectedId)selectAsset(selectedId);
}
// Meaning search lists only strong matches until asked for the others.
function showRestButton(){
  const button=Object.assign(document.createElement('button'),{type:'button',textContent:'Show the rest ('+LL.meaning.hidden.toLocaleString()+')'});
  button.onclick=showTheRest;
  return button;
}
function placeShowRest(){
  const f=$('filmstrip');
  f.querySelector('.show-rest')?.remove();
  if(!LL.meaning?.hidden||filmstripHasMore||!items.length)return;
  const box=Object.assign(document.createElement('div'),{className:'show-rest'});
  box.append(Object.assign(document.createElement('span'),{textContent:'End of the strong matches.'}),showRestButton());
  f.append(box);
}
async function showTheRest(){
  const everything=LL.meaning.strong+LL.meaning.hidden;
  const url=new URL(location.href);
  url.searchParams.set('rest','1');
  history.replaceState(history.state,'',url);
  LL.meaning.hidden=0;
  const f=$('filmstrip');
  f.querySelector('.show-rest')?.remove();
  if(!items.length){f.replaceChildren();watchFilmstripEnd()}
  const summary=document.querySelector('.summary');
  if(summary&&summary.firstChild)summary.firstChild.textContent='Meaning: “'+(LL.query?.q||'')+'” • all '+everything.toLocaleString()+' photos, strong matches first ';
  // The last page shown is read again: with the others included it holds more.
  filmstripPage=Math.max(0,filmstripPage-1);
  filmstripHasMore=true;
  await loadMoreFilmstripItems();
}
function noMatches(){
  const hidden=LL.meaning?.hidden;
  const empty=Object.assign(document.createElement('div'),{className:'filmstrip-empty',textContent:hidden?'No strong matches for this search.':'No photos match this search.'});
  if(hidden)empty.append(showRestButton());
  const asked=new URLSearchParams(location.search);
  const link=(href,text)=>empty.append(Object.assign(document.createElement('a'),{href,textContent:text}));
  if(asked.get('q')&&asked.get('scope')&&asked.get('scope')!=='all')link('/?q='+encodeURIComponent(asked.get('q')),'Search everything for it instead');
  if([...asked.keys()].length)link('/','Clear the search and filters');
  return empty;
}
function watchFilmstripEnd(){filmstripObserved=null;filmstripObserver=new IntersectionObserver(entries=>{if(entries.some(e=>e.isIntersecting))loadMoreFilmstripItems()},{root:$('filmstrip'),rootMargin:'600px 400px 600px 0px'})}
function renderFilmstrip(){const f=$('filmstrip');if(!items.length){f.replaceChildren(noMatches());return}f.replaceChildren(...items.map(buildThumb));markSets();placeShowRest();watchFilmstripEnd();observeFilmstripEnd()}
function enableFilmstripArrows(){const f=$('filmstrip'),left=$('filmArrowLeft'),right=$('filmArrowRight');if(!f||!left||!right)return;const update=()=>{const max=f.scrollWidth-f.clientWidth;left.hidden=inResults()||f.scrollLeft<=1;right.hidden=inResults()||(f.scrollLeft>=max-1&&!filmstripHasMore)};const scrollByPage=dir=>f.scrollBy({left:dir*Math.max(f.clientWidth*.8,150),behavior:'smooth'});left.onclick=()=>scrollByPage(-1);right.onclick=()=>scrollByPage(1);f.addEventListener('scroll',update,{passive:true});new ResizeObserver(update).observe(f);new MutationObserver(update).observe(f,{childList:true});new MutationObserver(update).observe(document.body,{attributes:true,attributeFilter:['class']});update()}
function enableFilmstripDrag(){const f=$('filmstrip');let active=false,startX=0,startScroll=0,moved=false,suppressClick=false,pointerId=null;f.addEventListener('pointerdown',e=>{if(inResults()||e.button!==0||e.target.closest('a'))return;active=true;moved=false;pointerId=e.pointerId;startX=e.clientX;startScroll=f.scrollLeft});f.addEventListener('pointermove',e=>{if(!active||e.pointerId!==pointerId)return;const delta=e.clientX-startX;if(!moved&&Math.abs(delta)>5){moved=true;f.classList.add('dragging');f.setPointerCapture(pointerId)}if(moved){f.scrollLeft=startScroll-delta;e.preventDefault()}});f.addEventListener('pointerup',e=>{if(!active||e.pointerId!==pointerId)return;suppressClick=moved;active=false;f.classList.remove('dragging');if(f.hasPointerCapture(pointerId))f.releasePointerCapture(pointerId);pointerId=null;if(suppressClick)setTimeout(()=>suppressClick=false,0)});f.addEventListener('pointercancel',()=>{active=false;moved=false;suppressClick=false;f.classList.remove('dragging');pointerId=null});f.addEventListener('click',e=>{if(!suppressClick)return;suppressClick=false;e.preventDefault();e.stopPropagation()},true)}
function changeDay(delta){const input=$('datePicker');let d=input.value?new Date(input.value+'T12:00:00'):new Date();d.setDate(d.getDate()+delta);input.value=d.toISOString().slice(0,10);input.form.submit()}
function submitOnEnter(event,action){if(event.key==='Enter'&&!event.isComposing){event.preventDefault();action()}}

// Hand-rolled calendar dropdown instead of the native <input type=date> picker.
// Every browser (and OS locale) renders that control's popup differently --
// this one is plain DOM/CSS we fully control, so it looks and behaves
// identically everywhere. #datePicker stays a real hidden form field so
// changeDay() and the scope-change date-clear above keep working untouched.
const MONTH_NAMES=['January','February','March','April','May','June','July','August','September','October','November','December'];
const MONTH_ABBR=['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
let calViewYear=null,calViewMonth=null;
function pad2(n){return String(n).padStart(2,'0')}
function parseDateValue(value){if(!value)return null;const[y,m,d]=value.split('-').map(Number);return{y,m,d}}
function formatTriggerLabel(value){const parsed=parseDateValue(value);return parsed?MONTH_ABBR[parsed.m-1]+' '+parsed.d+', '+parsed.y:'Any date'}
function syncDateTrigger(){$('dateTrigger').textContent=formatTriggerLabel($('datePicker').value)}
function populateCalendarSelects(){const monthSelect=$('calMonth');if(!monthSelect.options.length)monthSelect.replaceChildren(...MONTH_NAMES.map((name,i)=>Object.assign(document.createElement('option'),{value:i,textContent:name})));const yearSelect=$('calYear');const thisYear=new Date().getFullYear();const years=[];for(let y=thisYear+1;y>=1900;y--)years.push(y);yearSelect.replaceChildren(...years.map(y=>Object.assign(document.createElement('option'),{value:y,textContent:y})))}
function renderCalendarDays(){const grid=$('calDays');grid.replaceChildren();const selected=parseDateValue($('datePicker').value);const firstWeekday=new Date(calViewYear,calViewMonth,1).getDay();const daysInMonth=new Date(calViewYear,calViewMonth+1,0).getDate();const today=new Date();const cells=[];for(let i=0;i<firstWeekday;i++)cells.push(document.createElement('span'));for(let day=1;day<=daysInMonth;day++){const cell=document.createElement('button');cell.type='button';cell.className='cal-day';cell.textContent=day;if(selected&&selected.y===calViewYear&&selected.m===calViewMonth+1&&selected.d===day)cell.classList.add('selected');if(today.getFullYear()===calViewYear&&today.getMonth()===calViewMonth&&today.getDate()===day)cell.classList.add('today');cell.onclick=()=>chooseDate(calViewYear,calViewMonth+1,day);cells.push(cell)}grid.append(...cells)}
function renderCalendar(){$('calMonth').value=calViewMonth;$('calYear').value=calViewYear;renderCalendarDays()}
function openCalendar(){const now=new Date();const current=parseDateValue($('datePicker').value)||{y:now.getFullYear(),m:now.getMonth()+1};calViewYear=current.y;calViewMonth=current.m-1;populateCalendarSelects();renderCalendar();$('datePopover').classList.add('open')}
function chooseDate(y,m,d){$('datePicker').value=y+'-'+pad2(m)+'-'+pad2(d);syncDateTrigger();$('datePopover').classList.remove('open');$('datePicker').form.submit()}
function shiftCalendarMonth(delta){calViewMonth+=delta;if(calViewMonth<0){calViewMonth=11;calViewYear-=1}else if(calViewMonth>11){calViewMonth=0;calViewYear+=1}renderCalendar()}
$('reviewPeopleGallery')?.addEventListener('click',()=>location.href='/people');
$('mergePeopleGallery')?.addEventListener('click',openPersonMerge);$('findDuplicatesGallery')?.addEventListener('click',openDuplicateFinder);$('previousPhoto').onclick=()=>step(-1);$('nextPhoto').onclick=()=>step(1);$('previousDay').onclick=()=>changeDay(-1);$('nextDay').onclick=()=>changeDay(1);$('dateTrigger').onclick=e=>{e.stopPropagation();if($('datePopover').classList.contains('open')){$('datePopover').classList.remove('open')}else{openCalendar()}};$('calPrevMonth').onclick=()=>shiftCalendarMonth(-1);$('calNextMonth').onclick=()=>shiftCalendarMonth(1);$('calMonth').onchange=e=>{calViewMonth=Number(e.target.value);renderCalendarDays()};$('calYear').onchange=e=>{calViewYear=Number(e.target.value);renderCalendarDays()};$('calToday').onclick=()=>{const t=new Date();chooseDate(t.getFullYear(),t.getMonth()+1,t.getDate())};$('calClear').onclick=()=>{$('datePicker').value='';syncDateTrigger();$('datePopover').classList.remove('open');$('datePicker').form.submit()};syncDateTrigger();$('saveSubject').onclick=saveSubject;$('subjectInput').onkeydown=e=>submitOnEnter(e,saveSubject);$('addTag').onclick=addTag;$('newTag').onkeydown=e=>submitOnEnter(e,addTag);personPicker=createPersonPicker({container:$('personPickerContainer'),getNames:()=>sidebarKnownPeople,getAliasMap:()=>sidebarAliasMap,placeholder:"Person's name",onChoose:addPerson});$('publishDescription').oninput=descriptionTyped;$('publishDescription').onblur=saveDescription;$('previewPublish').onclick=previewPublish;$('restorePublish').onclick=restorePublished;$('moveToTrash').onclick=moveToBin;$('setCardPhoto')?.addEventListener('click',setCardPhoto);$('sidebarToggle').onclick=()=>{$('sidebar').classList.toggle('open');$('sidebarBackdrop').classList.toggle('open')};$('sidebarBackdrop').onclick=()=>{$('sidebar').classList.remove('open');$('sidebarBackdrop').classList.remove('open')};$('selectMode')?.addEventListener('click',()=>setSelecting(!selecting));$('batchAddTags').onclick=batchAddTags;$('batchAddPerson').onclick=batchAddPerson;$('batchPersonInput').onfocus=loadBatchPeople;$('batchPersonInput').onkeydown=e=>submitOnEnter(e,batchAddPerson);$('batchTagInput').onkeydown=e=>submitOnEnter(e,batchAddTags);$('batchTrash').onclick=batchTrash;$('batchClear').onclick=clearBatchSelection;$('batchRating').onchange=e=>{const value=e.target.value;e.target.value='';if(value!=='')rateAssets([...batchSelected],Number(value))};document.querySelectorAll('#starRating .star').forEach(star=>{star.onclick=()=>rateCurrent(Number(star.dataset.rating));star.onmouseenter=()=>previewRating(Number(star.dataset.rating))});$('starRating').onmouseleave=()=>previewRating(0);$('shortcutHint').onclick=openShortcuts;$('ratingFilter').onchange=e=>e.target.form.requestSubmit();$('sortPicker').onchange=e=>e.target.form.requestSubmit();if($('yearPicker'))$('yearPicker').onchange=e=>{const form=e.target.form,year=e.target.value;form.elements.from.value=year?year+'-01-01':'';form.elements.to.value=year?year+'-12-31':'';form.querySelector('[name=date]').value='';syncDateTrigger();form.requestSubmit()};function chooseScope(value){const form=$('viewerToolbar');$('scopePicker').value=value;if(value==='people')form.querySelector('[name=q]').value='';if(['people','semantic'].includes(value)){form.querySelector('[name=date]').value='';syncDateTrigger()}form.requestSubmit()}document.querySelectorAll('.scope-pill').forEach(pill=>pill.onclick=()=>chooseScope(pill.dataset.scope));$('viewPicker').onchange=e=>{if(e.target.value)chooseScope(e.target.value)};document.querySelectorAll('.edit-aliases').forEach(button=>button.onclick=()=>editAliases(button));document.querySelectorAll('.change-card-photo').forEach(button=>button.onclick=()=>openCardPhotoPicker(button));$('groupFilter')?.addEventListener('change',function(e){const group=e.target.value;document.querySelectorAll('.person-card').forEach(card=>{if(!group){card.style.display='';return}const groups=JSON.parse(card.querySelector('.edit-aliases')?.dataset.groups||'[]');card.style.display=groups.includes(group)?'':'none'});document.querySelectorAll('.letter-header').forEach(header=>{let next=header.nextElementSibling;let hasVisible=false;while(next&&!next.classList.contains('letter-header')){if(next.style.display!=='none')hasVisible=true;next=next.nextElementSibling}header.style.display=hasVisible?'':'none'})});function openMenu(){$('menuPanel').classList.add('open');$('menuBackdrop').classList.add('open')}function closeMenu(){$('menuPanel').classList.remove('open');$('menuBackdrop').classList.remove('open')}$('menuToggle').onclick=e=>{e.stopPropagation();closeHelp();if($('menuPanel').classList.contains('open'))closeMenu();else openMenu()};$('menuClose').onclick=closeMenu;$('menuBackdrop').onclick=closeMenu;document.querySelectorAll('[data-panel]').forEach(b=>b.onclick=()=>openMenuPanel(b.dataset.panel));document.querySelectorAll('[data-help]').forEach(b=>b.onclick=e=>{e.stopPropagation();const target=$(b.dataset.help);const opening=!target.classList.contains('open');closeHelp();if(opening)target.classList.add('open')});$('modalClose').onclick=closeModal;$('modalBackdrop').onclick=e=>{if(e.target===$('modalBackdrop'))closeModal()};document.addEventListener('click',e=>{if(!e.target.closest('.menu-panel')&&!e.target.closest('.menu-toggle'))closeMenu();if(!e.target.closest('.help-popover')&&!e.target.closest('.info-button'))closeHelp();if(!e.target.closest('.date-field'))$('datePopover').classList.remove('open')});document.addEventListener('keydown',e=>{if(e.key==='Escape'){const openGroupDD=document.querySelector('.group-tag-dropdown.open');if(openGroupDD){openGroupDD.dispatchEvent(new Event('group-dropdown-close'));return}closeMenu();closeModal();$('datePopover').classList.remove('open');closeHelp();if(selecting)setSelecting(false);else if(batchSelected.size)clearBatchSelection();$('sidebar').classList.remove('open');$('sidebarBackdrop').classList.remove('open')}if(['INPUT','SELECT','TEXTAREA'].includes(e.target.tagName)||e.target.isContentEditable)return;if(e.key==='?'&&!e.ctrlKey&&!e.metaKey&&!e.altKey){e.preventDefault();openShortcuts();return}if($('modalBackdrop').classList.contains('open'))return;if(/^[0-5]$/.test(e.key)&&!e.ctrlKey&&!e.metaKey&&!e.altKey){if(inResults()&&!batchSelected.size)return;e.preventDefault();rateSelected(Number(e.key));return}if(inResults())return;if(e.key==='ArrowLeft')step(-1);if(e.key==='ArrowRight')step(1)});renderFilmstrip();enableFilmstripDrag();enableFilmstripArrows();$('backToResults').onclick=showResults;if(inResults()){selectedId=null;updateNav()}else if(selectedId)selectAsset(selectedId);else{document.querySelectorAll('.sidebar input,.sidebar textarea,.sidebar button').forEach(control=>control.disabled=true);updateNav()}

const FOLDERS_PUT_OFF_KEY='lensledger.foldersNotNow';
let folderNoticeShown='';
function foldersPutOff(){
  try{const saved=JSON.parse(localStorage.getItem(FOLDERS_PUT_OFF_KEY));return Array.isArray(saved)?saved:[]}catch(e){return[]}
}
// Photos a scan added after this page opened are not in its list.
let newPhotosWaiting=false,newPhotosAnnounced=0;
function noticeNewPhotos(newest){
  if(!newest||newest<=(LL.newestPhoto||0))return;
  newPhotosWaiting=true;
  if(newest===newPhotosAnnounced)return;
  newPhotosAnnounced=newest;
  const t=$('toast');
  t.replaceChildren(document.createTextNode('New photos have been added. '));
  const b=document.createElement('button');b.textContent='Show them';b.onclick=()=>location.reload();
  t.append(b);t.classList.add('visible');setTimeout(()=>t.classList.remove('visible'),15000);
}
async function checkUnnamedFolders(){
  let folders;
  try{
    const reply=await fetch('/api/ingest/folders',{cache:'no-store'}).then(r=>r.json());
    folders=reply.folders;
    noticeNewPhotos(Number(reply.newest_photo));
  }catch(e){return}
  if(!folders)return;
  // Headings are redrawn only when a folder changes, so a button keeps focus.
  const changed=JSON.stringify(folders)!==JSON.stringify(importedFolders);
  importedFolders=folders;
  if(changed)markFolders();
  const notice=document.getElementById('folderNotice');
  if(!notice)return;
  const putOff=foldersPutOff();
  const unnamed=folders.filter(f=>f.needs_name&&!putOff.includes(f.path));
  notice.hidden=!unnamed.length;
  document.getElementById('folderNoticeName').onclick=()=>nameFolders(unnamed);
  document.getElementById('folderNoticeLater').onclick=()=>{
    const stillListed=putOff.filter(path=>folders.some(f=>f.path===path));
    try{localStorage.setItem(FOLDERS_PUT_OFF_KEY,JSON.stringify([...stillListed,...unnamed.map(f=>f.path)]))}catch(e){}
    notice.hidden=true;
  };
  // Up to six photos, one from each folder in turn.
  const photos=[];
  for(let turn=0;turn<6;turn++)for(const f of unnamed)if(turn<f.thumbnails.length&&photos.length<6)photos.push(f.thumbnails[turn]);
  const shown=JSON.stringify([unnamed.map(f=>f.path),photos]);
  if(shown===folderNoticeShown)return;
  folderNoticeShown=shown;
  document.getElementById('folderNoticeText').textContent=unnamed.length===1
    ?'The imported folder '+unnamed[0].display+' needs a name.'
    :unnamed.length+' imported folders need a name.';
  document.getElementById('folderNoticePhotos').replaceChildren(...photos.map(id=>{
    const img=document.createElement('img');img.src='/thumb?id='+Number(id)+'&size=160';img.alt='';return img;
  }));
}
checkUnnamedFolders();setInterval(checkUnnamedFolders,20000);
function checkServerVersion(){
  fetch('/api/version',{cache:'no-store'}).then(r=>r.json()).then(info=>{
    const existing=document.getElementById('staleBanner');
    if(!info.restartReady){if(existing)existing.remove();return}
    if(existing)return;
    const b=document.createElement('div');b.id='staleBanner';b.className='stale-banner';
    b.innerHTML='<span class="stale-icon">⚠</span>'+
      '<span class="stale-msg"><b>Server is running v'+info.version+'</b> but v'+info.onDiskVersion+' is on disk. Click <b>Restart</b> to load it.</span>'+
      '<button type="button" class="stale-restart">Restart now</button>'+
      '<button type="button" class="stale-close" title="Dismiss">×</button>';
    b.querySelector('.stale-close').onclick=()=>b.remove();
    b.querySelector('.stale-restart').onclick=()=>{
      const btn=b.querySelector('.stale-restart');const msg=b.querySelector('.stale-msg');
      btn.disabled=true;btn.textContent='Restarting…';
      msg.innerHTML=b.dataset.stopFirst==='1'?'<b>Stopping the running job, then restarting…</b>':'<b>Restarting server…</b> Page will reload when the new version is ready.';
      const oldStarted=info.startedAt;
      fetch('/api/update/restart-source',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({csrf:csrf,stop_running:b.dataset.stopFirst==='1'})}).then(r=>{
        if(r.ok){poll();return}
        return r.json().then(d=>{
          msg.textContent=d.error||'LensLedger could not restart.';btn.disabled=false;
          if(d.running_jobs&&d.running_jobs.length){b.dataset.stopFirst='1';btn.textContent='Stop and restart'}
          else btn.textContent='Restart now';
        });
      }).catch(()=>poll());
      const deadline=Date.now()+90000;
      function poll(){
        if(Date.now()>deadline){msg.innerHTML='<b>Server did not restart.</b> Close and reopen LensLedger manually.';return}
        fetch('/api/version',{cache:'no-store'}).then(r=>r.json()).then(j=>{
          if(j&&j.startedAt&&j.startedAt!==oldStarted)setTimeout(()=>location.reload(),200);
          else setTimeout(poll,500);
        }).catch(()=>setTimeout(poll,700));
      }
    };
    document.body.prepend(b);
  }).catch(()=>{});
}
checkServerVersion();setInterval(checkServerVersion,30000);
{const _q=new URLSearchParams(location.search),_p=_q.get('panel');if(_p)openMenuPanel(_p,{check:_q.get('check')==='1'})}

(function(){
  const sidebar=$('sidebar'),toggle=$('sidebarToggle'),narrow=matchMedia('(max-width:768px)');
  function syncSidebar(){
    const open=sidebar.classList.contains('open');
    sidebar.inert=narrow.matches&&!open;
    toggle.setAttribute('aria-expanded',String(open));
  }
  new MutationObserver(syncSidebar).observe(sidebar,{attributes:true,attributeFilter:['class']});
  narrow.addEventListener('change',syncSidebar);
  syncSidebar();
  const closeBtn=$('sidebarClose');
  toggle.addEventListener('click',()=>{syncSidebar();if(sidebar.classList.contains('open')&&narrow.matches)closeBtn.focus()});
  closeBtn.onclick=()=>{sidebar.classList.remove('open');$('sidebarBackdrop').classList.remove('open');syncSidebar();toggle.focus()};
})();

(function(){
  var KEY='ll.sidebarSections',saved={};
  try{saved=JSON.parse(localStorage.getItem(KEY)||'{}')||{}}catch(e){saved={}}
  function persist(){try{localStorage.setItem(KEY,JSON.stringify(saved))}catch(e){}}
  document.querySelectorAll('#sidebar .section:not(.trash-section)').forEach(function(section){
    var title=section.querySelector('.section-title'),heading=title&&title.querySelector('h2');
    if(!heading)return;
    var label=heading.textContent.trim(),toggle=document.createElement('button'),count=document.createElement('span');
    toggle.type='button';toggle.className='section-toggle';toggle.textContent=label;
    count.className='section-count';
    heading.textContent='';heading.appendChild(toggle);heading.appendChild(count);
    function set(collapsed){
      section.classList.toggle('collapsed',collapsed);
      toggle.setAttribute('aria-expanded',String(!collapsed));
      if(collapsed)saved[label]=1;else delete saved[label];
    }
    function refresh(){
      var n=0;section.querySelectorAll('.chips:not(#suggestedPeople)').forEach(function(box){n+=box.children.length});
      count.textContent=n?'· '+n:'';
    }
    toggle.onclick=function(){set(!section.classList.contains('collapsed'));persist()};
    set(!!saved[label]);
    section.querySelectorAll('.chips').forEach(function(box){new MutationObserver(refresh).observe(box,{childList:true})});
    refresh();
  });
})();

async function keepBestCopies(){
  const q=LL.query||{};
  const filters={q:q.q||'',date:q.date||'',rating:q.rating?String(q.rating):'',near:q.near||'',from:q.from||'',to:q.to||'',people:q.people||[],kind:q.kind||'',camera:q.camera||'',shape:q.shape||'',gps:q.gps||'',folder:q.folder||'',spot:q.spot||''};
  const button=$('keepBest');button.disabled=true;
  let preview;
  try{preview=await api('/api/duplicates/keep-best/preview',filters)}
  catch(e){button.disabled=false;await askNotice('Could not check the duplicate sets',[e.message]);return}
  if(!preview||!preview.sets){button.disabled=false;await askNotice('Nothing to clean up',['No set of identical photos is left in this view.']);return}
  showKeepPreview(filters,preview);
}
// A bar rather than a dialog, so the grayed copies can be looked through first.
function showKeepPreview(filters,preview){
  setSelecting(false);
  preview.move_ids.forEach(id=>keepLeaving.add(Number(id)));
  markLeaving();
  $('filmstrip').classList.add('previewing');
  const count=preview.move_ids.length,copies=count+' cop'+(count===1?'y':'ies');
  const megabytes=preview.bytes/1048576;
  const size=megabytes>=1024?(megabytes/1024).toFixed(1)+' GB':megabytes>=1?megabytes.toFixed(megabytes<10?1:0)+' MB':Math.max(1,Math.round(preview.bytes/1024))+' KB';
  const lines=[
    copies+' to move ('+size+' to free). In each set, the photo in color stays and gets the others’ ratings, tags, subjects, notes and confirmed people.',
    'Each moved copy can be put back from ☰ → Trash & restore.'
  ];
  if(preview.extras>count)lines.push('This run moves the first '+count+' of '+preview.extras+' copies. Run it again for the rest.');
  const bar=document.createElement('div');bar.className='batch-bar keep-bar visible';bar.id='keepBar';bar.setAttribute('role','region');bar.setAttribute('aria-label','Confirm Keep best copies');
  const heading=document.createElement('strong');heading.className='batch-count';heading.setAttribute('role','status');heading.textContent='Grayed photos will move to the Review Bin';
  bar.append(heading,...lines.map(text=>Object.assign(document.createElement('p'),{textContent:text})));
  const cancel=Object.assign(document.createElement('button'),{type:'button',className:'secondary',textContent:'Cancel',onclick:endKeepPreview});
  const move=Object.assign(document.createElement('button'),{type:'button',textContent:'Move '+copies});
  move.onclick=async()=>{
    move.disabled=cancel.disabled=true;heading.textContent='Moving copies to the Review Bin…';
    try{
      const done=await api('/api/duplicates/keep-best',{...filters,token:preview.token});
      const summary=[done.binned+' cop'+(done.binned===1?'y':'ies')+' from '+done.sets+' set'+(done.sets===1?'':'s')+' moved to the Review Bin.'];
      if(done.remaining)summary.push(done.remaining+' more remain. Run it again to continue.');
      await askNotice('Duplicates cleaned up',summary);
      location.reload();
    }catch(e){endKeepPreview();await askNotice('Could not clean up the duplicates',[e.message])}
  };
  bar.append(cancel,move);
  document.body.append(bar);
  cancel.focus();
}
$('keepBest')?.addEventListener('click',keepBestCopies);
// On the window, so it sees the view as it was before Escape leaves an open photo.
window.addEventListener('keydown',e=>{
  if(e.key!=='Escape'||!keepLeaving.size||!inResults())return;
  if(['INPUT','SELECT','TEXTAREA'].includes(e.target.tagName)||document.querySelector('dialog[open],.modal-backdrop.open,.menu-panel.open,.date-popover.open,.help-popover.open'))return;
  if(!$('keepBar')?.querySelector('button:disabled'))endKeepPreview();
},true);

(function(){
  const form=$('viewerToolbar'),toggle=$('moreFilters'),panel=$('filterPanel');
  if(toggle&&panel){
    toggle.addEventListener('click',function(){
      const opening=panel.hasAttribute('hidden');
      panel.toggleAttribute('hidden',!opening);
      toggle.setAttribute('aria-expanded',String(opening));
    });
  }
  if(!form)return;
  ['kind','shape','gps'].forEach(function(name){const el=form&&form.elements[name];if(el)el.addEventListener('change',function(){form.requestSubmit()})});
  const optional=['from','to','kind','shape','gps','camera','folder'];
  form.addEventListener('submit',function(){
    optional.forEach(function(name){
      const el=form.elements[name];
      if(el&&el.value===''){el.disabled=true;el.dataset.autoDisabled='1'}
    });
  });
  window.addEventListener('pageshow',function(){
    form.querySelectorAll('[data-auto-disabled]').forEach(function(el){el.disabled=false;delete el.dataset.autoDisabled});
  });
})();

async function openCollections(focusSave){
  const box=document.createElement('div');
  const intro=document.createElement('p');
  intro.textContent='A collection remembers a search and its filters, so it opens again in one click. Photos added later that match it are included.';
  const list=document.createElement('div');
  const saveRow=document.createElement('div');saveRow.className='collection-save';
  const nameInput=document.createElement('input');nameInput.placeholder='Name for the current search';nameInput.setAttribute('aria-label','Collection name');nameInput.maxLength=60;
  const saveButton=document.createElement('button');saveButton.textContent='Save current search';
  const status=document.createElement('p');status.className='status';status.setAttribute('role','status');
  saveRow.append(nameInput,saveButton);
  box.append(intro,list,saveRow,status);
  async function refresh(){
    let data;
    try{const r=await fetch('/api/collections');data=await r.json();if(!r.ok)throw new Error(data.error||'Could not load collections')}
    catch(e){list.textContent=e.message;return}
    list.replaceChildren();
    if(!data.collections.length){const empty=document.createElement('p');empty.className='collection-empty';empty.textContent='No collections yet.';list.append(empty);return}
    data.collections.forEach(function(entry){
      const row=document.createElement('div');row.className='collection-row';
      const link=document.createElement('a');link.href=entry.url;link.textContent=entry.name;
      const remove=document.createElement('button');remove.className='secondary';remove.textContent='Delete';
      remove.onclick=async function(){
        if(!await askConfirm('Delete this collection?',['“'+entry.name+'” will be deleted. The photos in it are not affected.'],'Delete'))return;
        try{await api('/api/collections/delete',{id:entry.id});refresh()}catch(e){status.textContent=e.message;status.className='status status-error'}
      };
      row.append(link,remove);list.append(row);
    });
  }
  saveButton.onclick=async function(){
    status.className='status';status.textContent='';
    try{
      const result=await api('/api/collections/save',{name:nameInput.value,query:location.search.slice(1)});
      status.textContent=result.replaced?'Updated the collection with that name.':'Saved.';
      nameInput.value='';refresh();
    }catch(e){status.textContent=e.message;status.className='status status-error'}
  };
  nameInput.addEventListener('keydown',function(e){if(e.key==='Enter'){e.preventDefault();saveButton.click()}});
  openModal('Collections',box);
  await refresh();
  if(focusSave)nameInput.focus();
}
$('openCollections')?.addEventListener('click',function(){openCollections(false)});
$('saveCollection')?.addEventListener('click',function(){openCollections(true)});
