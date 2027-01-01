(function(){
const B=JSON.parse(document.body.dataset.ll);
const csrf=B.csrf;
const post=(url,body)=>fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({csrf,...body})}).then(r=>r.json());
const $=s=>document.querySelector(s);
const $$=s=>[...document.querySelectorAll(s)];

let settings=B.settings||{};
let libraries=B.libraries||[];
let currentRoot=B.currentRoot||'';
let models=B.models||[];
let modelCache={};

function toast(msg,isError){
  const t=$('#toast');t.textContent=msg;
  t.classList.toggle('error',!!isError);
  t.classList.add('show');
  clearTimeout(t._tid);t._tid=setTimeout(()=>t.classList.remove('show'),3500);
}

function renderLibraries(){
  const el=$('#libraryList');if(!el)return;
  el.innerHTML='';
  libraries.forEach(lib=>{
    const item=document.createElement('div');item.className='library-item';
    const isCurrent=lib.path.replace(/\\/g,'/').toLowerCase()===currentRoot.replace(/\\/g,'/').toLowerCase();
    item.innerHTML=`<span class="path">${esc(lib.path)}</span>`
      +(isCurrent?'<span class="current-badge">Current</span>':'<button type="button" class="secondary switch-btn">Switch</button>')
      +`<button type="button" class="secondary relocate-btn">Relocate…</button>`
      +`<button type="button" class="secondary remove-btn" ${isCurrent?'disabled':''}>Remove</button>`;
    if(!isCurrent){
      item.querySelector('.switch-btn').onclick=()=>switchLibrary(lib.path);
      item.querySelector('.remove-btn').onclick=()=>removeLibrary(lib.path);
    }
    item.querySelector('.relocate-btn').onclick=()=>relocateLibrary(lib.path);
    el.appendChild(item);
  });
}

function renderModels(){
  const el=$('#modelList');if(!el)return;
  const current=(settings.scan||{}).semantic_model||'ViT-B-32/openai';
  el.innerHTML='';
  models.forEach(m=>{
    const info=modelCache[m.id]||{};
    const downloaded=info.downloaded||false;
    const sizeMb=info.size_mb?info.size_mb.toFixed(0)+' MB':'';
    const isCurrent=m.id===current;
    const item=document.createElement('label');
    item.className='model-item'+(isCurrent?' active':'');
    const statusBadge=downloaded
      ?`<span class="model-status downloaded">Downloaded${sizeMb?' · '+sizeMb:''}</span>`
      :`<span class="model-status not-downloaded">Not downloaded</span>`;
    const deleteBtn=downloaded&&!isCurrent
      ?`<button type="button" class="secondary model-delete-btn" title="Delete downloaded model">Delete</button>`:'';
    const dlBtn=!downloaded
      ?`<button type="button" class="secondary model-download-btn" title="Download model now">Download</button>`:'';
    item.innerHTML=`<input type="radio" name="semantic_model" value="${esc(m.id)}" ${isCurrent?'checked':''}>`
      +`<div class="model-info"><div class="model-name">${esc(m.name)}</div><div class="model-desc">${esc(m.description)}</div></div>`
      +`<div class="model-meta">${statusBadge}<span class="model-size">${esc(m.size)}</span>${dlBtn}${deleteBtn}</div>`;
    item.querySelector('input').onchange=()=>{
      $$('.model-item').forEach(i=>i.classList.remove('active'));
      item.classList.add('active');
    };
    const delBtnEl=item.querySelector('.model-delete-btn');
    if(delBtnEl)delBtnEl.onclick=e=>{e.preventDefault();e.stopPropagation();deleteModel(m.id,m.name)};
    const dlBtnEl=item.querySelector('.model-download-btn');
    if(dlBtnEl)dlBtnEl.onclick=e=>{e.preventDefault();e.stopPropagation();downloadModel(m.id,m.name)};
    el.appendChild(item);
  });
}

let downloadPolling=false;
async function downloadModel(modelId,modelName){
  const res=await post('/api/semantic/download-model',{model:modelId});
  if(res.error){toast(res.error,true);return}
  toast('Downloading '+modelName+'… this may take several minutes.');
  if(!downloadPolling){downloadPolling=true;pollDownload();}
}
async function pollDownload(){
  try{
    const res=await fetch('/api/semantic/status');
    const data=await res.json();
    if(data.model_cache)modelCache=data.model_cache;
    const dl=data.model_download||{};
    if(dl.state==='downloading'){
      renderModels();
      setTimeout(pollDownload,3000);
      return;
    }
    if(dl.state==='complete'){
      renderModels();
      toast('Model downloaded successfully.');
    }else if(dl.state==='error'){
      renderModels();
      toast('Model download failed: '+(dl.message||'unknown error'),true);
    }
  }catch(e){}
  downloadPolling=false;
}

async function deleteModel(modelId,modelName){
  if(!await askConfirm('Delete the downloaded model?',['Delete the downloaded model "'+modelName+'"?','You can re-download it later by selecting it and running meaning search.'],'Delete'))return;
  const res=await post('/api/semantic/delete-model',{model:modelId});
  if(res.error){toast(res.error,true);return}
  if(modelCache[modelId])modelCache[modelId]={downloaded:false,size_mb:0};
  renderModels();
  toast('Model deleted: '+modelName);
}

function collectSettings(){
  const s=JSON.parse(JSON.stringify(settings));
  const n=(id)=>{const el=$('#'+id);return el?parseInt(el.value,10)||0:0};
  const c=(id)=>{const el=$('#'+id);return el?el.checked:false};
  s.scan=s.scan||{};
  s.scan.semantic_batch_size=n('semanticBatchSize');
  const modelRadio=document.querySelector('input[name="semantic_model"]:checked');
  if(modelRadio)s.scan.semantic_model=modelRadio.value;
  s.watch=s.watch||{};
  s.watch.enabled=c('watchEnabled');
  s.watch.interval_minutes=n('watchInterval');
  s.ingest=s.ingest||{};
  s.ingest.enabled=c('ingestEnabled');
  s.ingest.interval_minutes=Math.max(5,Math.min(1440,n('ingestInterval')||10));
  s.startup=s.startup||{};
  s.startup.show_library_picker=c('showLibraryPicker');
  s.startup.terminal_tab=c('terminalTab');
  if($('#browserLink'))s.startup.browser_link=c('browserLink');
  s.startup.update_packages=c('updatePackages');
  s.publish=s.publish||{};
  delete s.publish.write_mode;
  s.publish.embed=c('embedTags');
  s.publish.sidecar_types={};
  document.querySelectorAll('[data-sidecar-type]').forEach(box=>{s.publish.sidecar_types[box.dataset.sidecarType]=box.checked});
  s.publish.auto_write=c('autoWrite');
  s.publish.auto_classify=c('autoClassify');
  s.publish.keep_write_copies=c('keepWriteCopies');
  s.publish.backup_keep_days=Math.max(0,n('backupKeepDays'));
  s.publish.backup_max_gb=Math.max(0,n('backupMaxGb'));
  return s;
}

async function saveSettings(){
  const s=collectSettings();
  const res=await post('/api/settings/save',{settings:s});
  if(res.error){toast(res.error,true);return}
  settings=s;
  toast('Settings saved.');
}

async function switchLibrary(path){
  if(!await askConfirm('Switch library?',['Switch to this library? Your current library will remain in the list.'],'Switch',false))return;
  const res=await post('/api/library/open',{path});
  if(res.error){toast(res.error,true);return}
  currentRoot=path;
  renderLibraries();
  toast('Switched to '+path);
}

async function addLibrary(){
  const res=await post('/api/library/browse',{});
  if(res.error){toast(res.error,true);return}
  if(!res.path)return;
  const dbLocation=await askChoice('Where should the database be stored?',[res.path],[
    {label:'Inside the photo library folder',detail:'Default. The index travels with your photos.',value:'library'},
    {label:'Application data folder',detail:'Keeps the photo library folder clean.',value:'appdata'}]);
  if(!dbLocation)return;
  const addRes=await post('/api/library/add',{path:res.path,db_location:dbLocation});
  if(addRes.error){toast(addRes.error,true);return}
  const exists=libraries.some(l=>l.path.replace(/\\/g,'/').toLowerCase()===res.path.replace(/\\/g,'/').toLowerCase());
  if(!exists)libraries.unshift({label:res.path.split(/[\\/]/).pop(),path:res.path});
  renderLibraries();
  toast('Library added: '+res.path+'. Switch to it and scan when ready.');
}

async function relocateLibrary(oldPath){
  const res=await post('/api/library/browse',{});
  if(res.error){toast(res.error,true);return}
  if(!res.path)return;
  if(!await askConfirm('Move library?',['Move library from:',oldPath,'To:',res.path,'This updates the database to point at the new location. Your photos must already be at the new path.'],'Move library',false))return;
  const result=await post('/api/library/relocate',{old_path:oldPath,new_path:res.path});
  if(result.error){toast(result.error,true);return}
  const oldNorm=oldPath.replace(/\\/g,'/').toLowerCase();
  libraries=libraries.map(l=>l.path.replace(/\\/g,'/').toLowerCase()===oldNorm?{label:res.path.split(/[\\/]/).pop(),path:res.path}:l);
  if(currentRoot.replace(/\\/g,'/').toLowerCase()===oldNorm)currentRoot=res.path;
  renderLibraries();
  toast('Library relocated to '+res.path);
}

async function removeLibrary(path){
  if(!await askConfirm('Remove library?',['Remove this library from the list? Your photos and index data are not deleted.'],'Remove'))return;
  const res=await post('/api/settings/remove-library',{path});
  if(res.error){toast(res.error,true);return}
  libraries=libraries.filter(l=>l.path.replace(/\\/g,'/').toLowerCase()!==path.replace(/\\/g,'/').toLowerCase());
  renderLibraries();
  toast('Removed from list.');
}

function esc(s){return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');}

// A change is saved when it is made, so leaving the page cannot lose it.
document.addEventListener('change',e=>{
  if(e.target.matches('input,select')&&e.target.closest('.card'))saveSettings();
});

document.addEventListener('click',e=>{
  if(e.target.id==='saveSettings')saveSettings();
  if(e.target.id==='addLibrary')addLibrary();
  const menuToggle=$('#menuToggle');
  const menuPanel=$('#menuPanel');
  const menuBackdrop=$('#menuBackdrop');
  if(e.target===menuToggle||e.target.closest('#menuToggle')){
    menuPanel.classList.toggle('open');menuBackdrop.classList.toggle('open');
  }
  if(e.target===menuBackdrop||e.target.id==='menuClose'){
    menuPanel.classList.remove('open');menuBackdrop.classList.remove('open');
  }
});
document.querySelectorAll('[data-panel]').forEach(b=>b.onclick=()=>{$('#menuPanel').classList.remove('open');$('#menuBackdrop').classList.remove('open');if(b.dataset.panel==='about'){const o=document.getElementById('aboutOverlay');if(o)o.classList.add('open')}else window.location='/?panel='+b.dataset.panel});
document.getElementById('aboutClose').onclick=document.getElementById('aboutOverlay').onclick=function(e){if(e.target===this||e.target.id==='aboutClose')document.getElementById('aboutOverlay').classList.remove('open')};

async function loadExportStatus(){
  try{
    const res=await fetch('/api/settings/export-status');
    const data=await res.json();
    const el=$('#exportStatus');
    if(el&&data.last_backup)el.textContent='Last backup: '+data.last_backup;
  }catch(e){}
}

async function loadBackups(){
  const el=$('#backupList');if(!el)return;
  try{
    const data=await (await fetch('/api/database/backups')).json();
    el.replaceChildren();
    if(!data.backups.length){el.textContent='No backups yet.';return}
    data.backups.forEach(copy=>{
      const item=document.createElement('div');item.className='library-item';
      const text=document.createElement('span');text.className='path';
      const label=new Date(copy.made).toLocaleString()+' · '+Number(copy.photos).toLocaleString()+' photos · '+copy.kind;
      text.textContent=label;
      const button=document.createElement('button');button.type='button';button.className='secondary';button.textContent='Restore';
      button.onclick=()=>restoreBackup(copy,label,button);
      item.append(text,button);el.append(item);
    });
  }catch(e){el.textContent='Could not list the backups.'}
}
async function restoreBackup(copy,label,button){
  if(!await askConfirm('Restore this backup?',[label,'Tags, people and scan results go back to how they were then. Photo files are not changed. The database as it is now is backed up first.'],'Restore'))return;
  button.disabled=true;
  const res=await post('/api/database/restore',{name:copy.name});
  button.disabled=false;
  if(res.error){toast(res.error,true);return}
  toast(res.message);loadBackups();
}
loadBackups();

const exportBtn=$('#exportDatabase');
if(exportBtn)exportBtn.onclick=async()=>{
  exportBtn.disabled=true;exportBtn.textContent='Exporting…';
  const res=await post('/api/settings/export',{});
  exportBtn.disabled=false;exportBtn.textContent='Export database';
  if(res.error){toast(res.error,true);return}
  toast('Database exported to '+res.path);
  const el=$('#exportStatus');if(el)el.textContent='Last export: just now';
};

const importBtn=$('#importDatabase');
if(importBtn)importBtn.onclick=async()=>{
  if(!await askConfirm('Import a database?',['This replaces the tags, people and scan results of the library now open with those in the export file you choose.','Photo files are not changed. The current database is backed up first.'],'Choose file'))return;
  importBtn.disabled=true;importBtn.textContent='Importing…';
  const res=await post('/api/settings/import',{});
  importBtn.disabled=false;importBtn.textContent='Import database';
  if(res.error){toast(res.error,true);return}
  toast('Database imported: '+res.message);loadBackups();
};

let semanticInstalled=false;
let semanticPolling=false;

async function checkSemanticStatus(){
  try{
    const res=await fetch('/api/semantic/status');
    const data=await res.json();
    const setupArea=$('#semanticSetupArea');
    const intro=$('#modelIntro');
    const modelList=$('#modelList');
    const msg=$('#semanticSetupMsg');
    const barWrap=$('#semanticInstallBarWrap');
    const installBtn=$('#installSemantic');
    const install=data.install||{};
    if(data.model_cache)modelCache=data.model_cache;
    if(data.installed){
      semanticInstalled=true;
      setupArea.hidden=true;
      intro.hidden=false;
      modelList.hidden=false;
      renderModels();
      semanticPolling=false;
    }else{
      intro.hidden=true;
      modelList.hidden=true;
      setupArea.hidden=false;
      if(install.state==='installing'){
        msg.textContent=install.message||'Installing meaning search software…';
        barWrap.hidden=false;
        barWrap.classList.add('indeterminate');
        installBtn.hidden=true;
        if(!semanticPolling){semanticPolling=true;setTimeout(checkSemanticStatus,2000);}
        else setTimeout(checkSemanticStatus,2000);
        return;
      }else if(install.state==='complete'){
        semanticInstalled=true;
        setupArea.hidden=true;
        intro.hidden=false;
        modelList.hidden=false;
        if(data.model_cache)modelCache=data.model_cache;
        renderModels();
        semanticPolling=false;
        toast('Meaning search installed successfully.');
        return;
      }else if(install.state==='error'){
        msg.textContent=install.message||'Install failed.';
        barWrap.hidden=true;
        installBtn.hidden=false;
        installBtn.disabled=false;
        semanticPolling=false;
      }else{
        msg.textContent='Meaning search is not installed. Click the button below to download and install the model software (roughly 1–2 GB).';
        barWrap.hidden=true;
        installBtn.hidden=false;
        installBtn.disabled=false;
        semanticPolling=false;
      }
    }
  }catch(e){
    const msg=$('#semanticSetupMsg');
    if(msg)msg.textContent='Could not check meaning search status.';
    semanticPolling=false;
  }
}

$('#installSemantic').onclick=async(e)=>{
  e.preventDefault();
  if(!await askConfirm('Install meaning search?',['This downloads and installs the local meaning-search model software (roughly 1–2 GB) and may take several minutes. It runs entirely on this computer and nothing is uploaded.'],'Download and install',false))return;
  const btn=$('#installSemantic');
  btn.disabled=true;
  try{
    const res=await post('/api/semantic/install',{});
    if(res.error){toast(res.error,true);btn.disabled=false;checkSemanticStatus();return}
    semanticPolling=true;
    checkSemanticStatus();
  }catch(err){
    toast(err.message||'Install failed',true);
    btn.disabled=false;
  }
};

let faceInstalled=false;
let facePolling=false;

function renderFaceModel(cache){
  const el=$('#faceModelList');if(!el)return;
  el.innerHTML='';
  const item=document.createElement('div');
  item.className='model-item active';
  const downloaded=cache.downloaded||false;
  const sizeMb=cache.size_mb?cache.size_mb.toFixed(0)+' MB':'';
  const badge=downloaded
    ?'<span class="model-status downloaded">Downloaded'+(sizeMb?' · '+sizeMb:'')+'</span>'
    :'<span class="model-status not-downloaded">Not downloaded</span>';
  let desc='InsightFace face detection and recognition model';
  if(downloaded&&cache.path)desc+=' · '+esc(cache.path);
  item.innerHTML='<div class="model-info"><div class="model-name">buffalo_l</div><div class="model-desc">'+desc+'</div></div>'
    +'<div class="model-meta">'+badge+'</div>';
  el.appendChild(item);
}

async function checkFaceStatus(){
  try{
    const res=await fetch('/api/faces/status');
    const data=await res.json();
    const setupArea=$('#faceSetupArea');
    const modelInfo=$('#faceModelInfo');
    const msg=$('#faceSetupMsg');
    const barWrap=$('#faceInstallBarWrap');
    const installBtn=$('#installFaceBtn');
    const install=data.install||{};
    if(data.installed){
      faceInstalled=true;
      setupArea.hidden=true;
      modelInfo.hidden=false;
      renderFaceModel(data.model_cache||{});
      facePolling=false;
    }else{
      modelInfo.hidden=true;
      setupArea.hidden=false;
      if(install.state==='installing'){
        msg.textContent=install.message||'Installing face detection software…';
        barWrap.hidden=false;
        barWrap.classList.add('indeterminate');
        installBtn.hidden=true;
        if(!facePolling){facePolling=true;setTimeout(checkFaceStatus,2000);}
        else setTimeout(checkFaceStatus,2000);
        return;
      }else if(install.state==='complete'){
        faceInstalled=true;
        setupArea.hidden=true;
        modelInfo.hidden=false;
        renderFaceModel(data.model_cache||{});
        facePolling=false;
        toast('Face detection installed successfully.');
        return;
      }else if(install.state==='error'){
        msg.textContent=install.message||'Install failed.';
        barWrap.hidden=true;
        installBtn.hidden=false;
        installBtn.disabled=false;
        facePolling=false;
      }else{
        msg.textContent='Face detection is not installed. Click the button below to download and install the model software (roughly 500 MB).';
        barWrap.hidden=true;
        installBtn.hidden=false;
        installBtn.disabled=false;
        facePolling=false;
      }
    }
  }catch(e){
    const msg=$('#faceSetupMsg');
    if(msg)msg.textContent='Could not check face detection status.';
    facePolling=false;
  }
}

$('#installFaceBtn').onclick=async(e)=>{
  e.preventDefault();
  if(!await askConfirm('Install face detection?',['This downloads and installs the local face-detection model software (roughly 500 MB) and may take several minutes. It runs entirely on this computer and nothing is uploaded.'],'Download and install',false))return;
  const btn=$('#installFaceBtn');
  btn.disabled=true;
  try{
    const res=await post('/api/faces/install',{});
    if(res.error){toast(res.error,true);btn.disabled=false;checkFaceStatus();return}
    facePolling=true;
    checkFaceStatus();
  }catch(err){
    toast(err.message||'Install failed',true);
    btn.disabled=false;
  }
};

if(location.hash){
  const el=$(location.hash);
  if(el){const y=el.getBoundingClientRect().top+window.scrollY-80;try{window.scrollTo({top:y,behavior:'smooth'})}catch(_){window.scrollTo(0,y)}}
}

renderLibraries();
renderModels();
loadExportStatus();
checkSemanticStatus();
checkFaceStatus();

const tocLinks=$$('.settings-toc a');
if(tocLinks.length){
  const sections=tocLinks.map(a=>document.querySelector(a.getAttribute('href'))).filter(Boolean);
  function updateToc(){
    let active=sections[0];
    for(const s of sections){if(s.getBoundingClientRect().top<=100)active=s}
    tocLinks.forEach(a=>{a.classList.toggle('active',a.getAttribute('href')==='#'+active.id)});
  }
  window.addEventListener('scroll',updateToc,{passive:true});
  updateToc();
  tocLinks.forEach(a=>a.addEventListener('click',e=>{
    e.preventDefault();
    const t=document.querySelector(a.getAttribute('href'));
    if(!t)return;
    const y=t.getBoundingClientRect().top+window.scrollY-80;
    try{window.scrollTo({top:y,behavior:'smooth'})}catch(_){window.scrollTo(0,y)}
    history.replaceState(null,'',a.getAttribute('href'));
  }));
}

function checkServerVersion(){
  fetch('/api/version',{cache:'no-store'}).then(r=>r.json()).then(info=>{
    const existing=document.getElementById('staleBanner');
    if(!info.restartReady){if(existing)existing.remove();return}
    if(existing)return;
    const b=document.createElement('div');b.id='staleBanner';b.className='stale-banner';
    b.innerHTML='<span class="stale-icon">⚠</span>'
      +'<span class="stale-msg"><b>Server is running v'+info.version+'</b> but v'+info.onDiskVersion+' is on disk. Click <b>Restart</b> to load it.</span>'
      +'<button type="button" class="stale-restart">Restart now</button>'
      +'<button type="button" class="stale-close" title="Dismiss">×</button>';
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
})();
