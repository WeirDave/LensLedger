// How a folder is shown to people, and the dialog that names one. Shared by the
// photo grid and the Auto-import page.
//
//   folderTitle(path)                            -> {title, note}
//   openFolderNamer({folders, queue, csrf})      -> Promise<[{folder, name, waiting}]>

// "2026_08_22" as "Saturday, August 22, 2026", or "" when it is not a date.
function folderDateInWords(base){
  const match=/^(\d{4})[_.\-]?(\d{2})(?:[_.\-]?(\d{2}))?$/.exec(base);
  if(!match)return '';
  const month=Number(match[2]),day=match[3]?Number(match[3]):1;
  const date=new Date(Number(match[1]),month-1,day);
  if(date.getMonth()!==month-1||date.getDate()!==day)return '';
  return date.toLocaleDateString('en-US',match[3]
    ?{weekday:'long',month:'long',day:'numeric',year:'numeric'}
    :{month:'long',year:'numeric'});
}

// A library folder path as a heading: the description first, then its date.
function folderTitle(path){
  if(!path||path==='.')return {title:'Not in a folder',note:''};
  const parts=path.split('/'),leaf=parts.pop(),parent=parts.join('/');
  const match=/^(\d{4}(?:[_.\-]?\d{2}){1,2})(?:(?:\s+-+\s*|\s*-+\s+|\s+)(\S.*))?$/.exec(leaf);
  const date=match?folderDateInWords(match[1]):'';
  if(!date)return {title:leaf,note:parent};
  // A parent that is only the year adds nothing beside the full date.
  const where=/^\d{4}$/.test(parent)?'':parent;
  if(match[2])return {title:match[2],note:[date,where].filter(Boolean).join(' · ')};
  return {title:date,note:where};
}

function folderPhotoCount(folder){
  return Number(folder.items).toLocaleString()+(folder.items===1?' item':' items');
}

// Names already used on the days closest to this one, for an event that runs
// over several days.
function folderNameSuggestions(folder,folders){
  const day=base=>{
    const match=/^(\d{4})[_.\-]?(\d{2})[_.\-]?(\d{2})/.exec(base||'');
    return match?Date.UTC(match[1],match[2]-1,match[3]):NaN;
  };
  const own=day(folder.base);
  const distance=other=>{const gap=Math.abs(day(other.base)-own);return Number.isNaN(gap)?Infinity:gap};
  const current=folder.waiting??folder.description;
  const named=folders.filter(f=>f.description&&f.path!==folder.path&&f.description!==current)
    .sort((a,b)=>distance(a)-distance(b));
  return [...new Set(named.map(f=>f.description))].slice(0,3);
}

function openFolderNamer({folders,queue,csrf}){
  return new Promise(resolve=>{
    const known=folders.map(f=>({...f}));
    const saved=[];
    let index=0,busy=false,input=null,startValue='';
    const dialog=document.createElement('dialog');
    dialog.className='folder-namer';
    dialog.setAttribute('aria-labelledby','folderNamerTitle');

    const el=(tag,className,text)=>{
      const node=document.createElement(tag);
      if(className)node.className=className;
      if(text!==undefined)node.textContent=text;
      return node;
    };
    const button=(label,className,onclick)=>{
      const node=el('button',className,label);
      node.type='button';node.onclick=onclick;
      return node;
    };

    function advance(){
      index+=1;
      if(index<queue.length)show();else dialog.close();
    }

    function show(){
      const folder=queue[index];
      const more=index<queue.length-1;
      const date=folderDateInWords(folder.base);
      startValue=folder.waiting??folder.description;

      const head=el('div','folder-namer-head');
      const titles=el('div');
      if(queue.length>1)titles.append(el('span','folder-namer-step','Folder '+(index+1)+' of '+queue.length));
      const title=el('h2','',date||folder.base);
      title.id='folderNamerTitle';
      titles.append(title,el('p','folder-namer-meta',folderPhotoCount(folder)+' · '+folder.display));
      const close=button('×','secondary folder-namer-close',()=>dialog.close());
      close.setAttribute('aria-label','Close');
      head.append(titles,close);

      const photos=el('div','folder-namer-photos');
      folder.thumbnails.forEach(id=>{
        const img=el('img');img.src='/thumb?id='+Number(id)+'&size=320';img.alt='';
        photos.append(img);
      });
      if(!folder.thumbnails.length)photos.append(el('p','folder-namer-meta',
        folder.library_folder?'Previews appear after these photos are scanned.':'This folder is outside the open library, so there are no previews.'));

      const form=el('form','folder-namer-form');
      const label=el('label','','What are these photos?');
      label.htmlFor='folderNamerInput';
      input=el('input');
      input.type='text';input.id='folderNamerInput';input.maxLength=100;input.autocomplete='off';
      input.placeholder='Example: Beach day';input.value=startValue;
      const result=el('p','folder-namer-result');
      const error=el('p','folder-namer-error');
      error.setAttribute('role','alert');error.hidden=true;

      const chips=el('div','folder-namer-suggestions');
      const suggestions=folderNameSuggestions(folder,known);
      if(suggestions.length){
        chips.append(el('span','folder-namer-meta','Used nearby:'));
        suggestions.forEach(name=>chips.append(button(name,'secondary folder-namer-chip',()=>{
          input.value=name;update();input.focus();
        })));
      }

      const actions=el('div','folder-namer-actions');
      if(folder.library_folder){
        const view=el('a','folder-namer-view','View all photos');
        view.href='/?folder='+encodeURIComponent(folder.library_folder);
        actions.append(view);
      }
      const skip=button(more?'Skip':'Cancel','secondary',more?advance:()=>dialog.close());
      const save=el('button','folder-namer-save',more?'Save and next':'Save name');
      save.type='submit';
      actions.append(skip,save);

      function update(){
        const value=input.value.trim();
        save.disabled=busy||value===(startValue||'');
        result.textContent='Folder name: '+folder.base+(value?' - '+value:'');
        error.hidden=true;
      }
      input.oninput=update;

      form.onsubmit=async event=>{
        event.preventDefault();
        if(save.disabled)return;
        const description=input.value;
        busy=true;save.disabled=true;skip.disabled=true;close.disabled=true;
        let reply;
        try{
          reply=await fetch('/api/ingest/rename-folder',{method:'POST',headers:{'Content-Type':'application/json'},
            body:JSON.stringify({csrf,path:folder.path,description})}).then(r=>r.json());
        }catch(e){reply={error:'Rename failed: '+e.message}}
        busy=false;skip.disabled=false;close.disabled=false;
        if(reply.error){
          update();
          error.textContent=reply.error;error.hidden=false;
          input.focus();
          return;
        }
        saved.push({folder,name:reply.name,waiting:!!reply.waiting});
        const entry=known.find(f=>f.path===folder.path);
        if(entry)entry.description=description.trim();
        advance();
      };

      form.append(label,input,result,chips,error,actions);
      dialog.replaceChildren(head,photos,form);
      update();
      if(dialog.open)input.focus();
    }

    // The page's own shortcut keys must not act on what is behind the dialog.
    dialog.addEventListener('keydown',event=>event.stopPropagation());
    dialog.addEventListener('cancel',event=>{if(busy)event.preventDefault()});
    // A click outside closes it, unless that would lose something typed.
    dialog.addEventListener('mousedown',event=>{
      if(event.target===dialog&&!busy&&input.value===(startValue||''))dialog.close();
    });
    dialog.addEventListener('close',()=>{dialog.remove();resolve(saved)});
    document.body.append(dialog);
    show();
    dialog.showModal();
    input.focus();
  });
}

function folderRenameMessage(saved){
  const waiting=saved.filter(entry=>entry.waiting).length;
  if(waiting)return 'Saved. '+(waiting===1?'The folder':waiting+' folders')+' will be renamed when the current work has finished.';
  return saved.length===1?'Folder renamed to '+saved[0].name:saved.length+' folders renamed';
}
