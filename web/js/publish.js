const LL = JSON.parse(document.body.dataset.ll);
const csrf = LL.csrf;
const $ = id => document.getElementById(id);

async function api(path, data) {
  const response = await fetch(path, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...data, csrf }),
  });
  if (response.status === 403) { location.reload(); return; }
  const value = await response.json();
  if (!response.ok) throw new Error(value.error || 'Request failed');
  return value;
}

async function loadPending() {
  try {
    const response = await fetch('/api/publish/pending');
    const data = await response.json();
    renderPending(data);
  } catch (e) {
    $('publishSummary').textContent = 'Failed to load publish status.';
  }
}

function renderPending(data) {
  const { people, total_photos } = data;
  const summary = $('publishSummary');
  if (!people.length) {
    summary.innerHTML = '';
    const nothing = document.createElement('div');
    nothing.className = 'nothing-pending';
    nothing.textContent = 'All confirmed names have been published to photo metadata. Nothing to do.';
    summary.after(nothing);
    $('publishTableWrap').hidden = true;
    $('publishActions').hidden = true;
    $('globalProgress').textContent = 'Up to date';
    return;
  }
  const totalTags = people.reduce((s, p) => s + p.pending, 0);
  summary.innerHTML = '<span class="count">' + total_photos.toLocaleString() + '</span>'
    + '<span class="label">photo' + (total_photos === 1 ? '' : 's') + ' need metadata updates'
    + ' (' + totalTags.toLocaleString() + ' name tag' + (totalTags === 1 ? '' : 's')
    + ' across ' + people.length.toLocaleString() + ' ' + (people.length === 1 ? 'person' : 'people') + ')</span>';
  const wrap = $('publishTableWrap');
  const table = document.createElement('table');
  table.className = 'publish-table';
  table.innerHTML = '<thead><tr><th>Person</th><th class="count">Unpublished photos</th></tr></thead>';
  const tbody = document.createElement('tbody');
  people.forEach(p => {
    const tr = document.createElement('tr');
    tr.innerHTML = '<td class="name"></td><td class="count"></td>';
    tr.querySelector('.name').textContent = p.name;
    tr.querySelector('.count').textContent = p.pending.toLocaleString();
    tbody.append(tr);
  });
  table.append(tbody);
  wrap.innerHTML = '';
  wrap.append(table);
  wrap.hidden = false;
  $('publishActions').hidden = false;
  $('globalProgress').textContent = total_photos.toLocaleString() + ' photo' + (total_photos === 1 ? '' : 's') + ' pending';
}

$('publishAll').onclick = async () => {
  $('publishAll').disabled = true;
  $('publishActions').hidden = true;
  $('publishTableWrap').hidden = true;
  const progress = $('publishProgress');
  progress.hidden = false;
  $('progressText').textContent = 'Starting publish…';
  $('progressFill').style.width = '0%';
  $('globalProgress').textContent = 'Publishing…';
  const pollId = setInterval(async () => {
    try {
      const r = await fetch('/api/publish/progress');
      const p = await r.json();
      if (p.state === 'running' && p.total > 0) {
        const pct = Math.round((p.done / p.total) * 100);
        $('progressFill').style.width = pct + '%';
        $('progressText').textContent = p.done + ' of ' + p.total + ' photos';
        $('globalProgress').textContent = p.done + '/' + p.total;
      }
    } catch {}
  }, 500);
  try {
    const result = await api('/api/publish/run', {});
    clearInterval(pollId);
    $('progressFill').style.width = '100%';
    $('progressText').textContent = '';
    progress.hidden = true;
    const done = $('publishDone');
    done.hidden = false;
    $('publishSummary').innerHTML = '';
    const failed = result.failed || [];
    if (failed.length === 0) {
      done.textContent = 'Published metadata to ' + result.published.toLocaleString()
        + ' of ' + result.total.toLocaleString() + ' photo' + (result.total === 1 ? '' : 's') + '.';
      $('globalProgress').textContent = 'Up to date';
    } else {
      done.innerHTML = '';
      const p = document.createElement('p');
      p.textContent = 'Published metadata to ' + result.published.toLocaleString()
        + ' of ' + result.total.toLocaleString() + ' photo' + (result.total === 1 ? '' : 's') + '.';
      done.append(p);
      const details = document.createElement('details');
      details.className = 'publish-failures';
      details.open = true;
      const summary = document.createElement('summary');
      summary.textContent = failed.length + ' photo' + (failed.length === 1 ? '' : 's') + ' failed';
      details.append(summary);
      details.append(copyButton('Copy list', () => summary.textContent + ':\n' + failureLines(failed)));
      const table = document.createElement('table');
      table.className = 'publish-table';
      table.innerHTML = '<thead><tr><th>File</th><th>Reason</th><th></th></tr></thead>';
      const tbody = document.createElement('tbody');
      failed.forEach(f => {
        const tr = document.createElement('tr');
        const pathTd = document.createElement('td');
        const link = document.createElement('button');
        link.className = 'reveal-link';
        link.textContent = f.path;
        link.title = 'Open containing folder';
        link.onclick = () => api('/api/reveal-path', { path: f.path }).catch(() => {});
        pathTd.append(link);
        const reasonTd = document.createElement('td');
        reasonTd.textContent = f.reason;
        const hint = failureHint(f);
        if (hint) reasonTd.append(hint);
        const actionTd = document.createElement('td');
        if (f.repairable === true) {
          const btn = document.createElement('button');
          btn.className = 'repair-btn';
          btn.textContent = 'Repair';
          btn.title = 'Re-save the picture to fix damaged image data. This is lossy; a backup is kept first.';
          btn.onclick = async () => {
            btn.disabled = true;
            btn.textContent = 'Repairing…';
            try {
              await api('/api/publish/repair', { path: f.path });
              btn.textContent = 'Repaired';
              btn.classList.add('repaired');
              reasonTd.textContent = 'Repaired — re-publish to write metadata';
              reasonTd.style.color = 'var(--accent)';
            } catch (e) {
              btn.textContent = 'Failed';
              btn.disabled = false;
              btn.title = e.message;
            }
          };
          actionTd.append(btn);
        }
        tr.append(pathTd, reasonTd, actionTd);
        tbody.append(tr);
      });
      table.append(tbody);
      details.append(table);
      done.append(details);
      $('globalProgress').textContent = failed.length + ' failed';
    }
  } catch (e) {
    clearInterval(pollId);
    $('progressText').textContent = 'Error: ' + e.message;
    $('publishAll').disabled = false;
    $('publishActions').hidden = false;
    $('globalProgress').textContent = 'Publish failed';
  }
};

// Menu and about (shared pattern); theme.js owns the theme toggle
function openMenu(){$('menuPanel').classList.add('open');$('menuBackdrop').classList.add('open')}
function closeMenu(){$('menuPanel').classList.remove('open');$('menuBackdrop').classList.remove('open')}
$('menuToggle').onclick = e => { e.stopPropagation(); if($('menuPanel').classList.contains('open'))closeMenu();else openMenu(); };
$('menuClose').onclick = closeMenu; $('menuBackdrop').onclick = closeMenu;
document.addEventListener('click', e => { if (!e.target.closest('.menu-panel') && !e.target.closest('.menu-toggle')) closeMenu(); });
document.querySelectorAll('[data-panel]').forEach(b=>b.onclick=()=>{closeMenu();if(b.dataset.panel==='about'){const o=document.getElementById('aboutOverlay');if(o)o.classList.add('open')}else if(b.dataset.panel==='guide'||b.dataset.panel==='update')window.location='/?panel='+b.dataset.panel});
document.getElementById('aboutClose').onclick=document.getElementById('aboutOverlay').onclick=function(e){if(e.target===this||e.target.id==='aboutClose')document.getElementById('aboutOverlay').classList.remove('open')};

function runClassify(retag) {
  const buttons = [$('classifyPhotos'), $('retagPhotos')].filter(Boolean);
  const setDisabled = value => buttons.forEach(b => { b.disabled = value; });
  return async () => {
    setDisabled(true);
    const status = $('classifyStatus');
    status.hidden = false;
    status.textContent = 'Starting classification…';
    try {
      await api('/api/classify/start', {retag});
      const poll = setInterval(async () => {
        try {
          const r = await fetch('/api/classify/status');
          const s = await r.json();
          status.textContent = s.message || s.state;
          if (s.state !== 'running') {
            clearInterval(poll);
            setDisabled(false);
          }
        } catch {}
      }, 1000);
    } catch (e) {
      status.textContent = 'Error: ' + e.message;
      setDisabled(false);
    }
  };
}
if ($('classifyPhotos')) $('classifyPhotos').onclick = runClassify(false);
if ($('retagPhotos')) $('retagPhotos').onclick = runClassify(true);

async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch (_) {}
  const area = document.createElement('textarea');
  area.value = text;
  area.setAttribute('readonly', '');
  area.style.position = 'fixed';
  area.style.opacity = '0';
  document.body.append(area);
  area.select();
  let ok = false;
  try { ok = document.execCommand('copy'); } catch (_) {}
  area.remove();
  return ok;
}

function copyButton(label, getText) {
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'secondary copy-list';
  btn.textContent = label;
  btn.onclick = async () => {
    const ok = await copyText(getText());
    btn.textContent = ok ? 'Copied' : 'Could not copy — select the text instead';
    setTimeout(() => { btn.textContent = label; }, 2500);
  };
  return btn;
}

function failureLines(items) {
  return items.map(item => (item.path || ('photo ' + item.asset_id)) + ' — '
    + (item.error || item.reason || 'no reason recorded')).join('\n');
}

function failureHint(item) {
  if (!item.hint) return null;
  const hint = document.createElement('div');
  hint.className = 'failure-hint';
  hint.textContent = item.hint;
  return hint;
}

function fileReport(title, className, items) {
  if (!items || !items.length) return null;
  const box = document.createElement('div');
  box.className = 'write-tags-group ' + className;
  const heading = document.createElement('h4');
  heading.textContent = items.length === 1 ? title.replace('photos', 'photo') : title;
  heading.textContent = heading.textContent.replace('{n}', items.length.toLocaleString());
  box.append(heading);
  box.append(copyButton('Copy list', () => heading.textContent + ':\n' + failureLines(items)));
  const list = document.createElement('ul');
  items.slice(0, 50).forEach(item => {
    const row = document.createElement('li');
    const name = document.createElement('strong');
    name.textContent = item.path || ('photo ' + item.asset_id);
    const why = document.createElement('span');
    why.textContent = ' — ' + (item.error || item.reason || 'no reason recorded');
    row.append(name, why);
    const hint = failureHint(item);
    if (hint) row.append(hint);
    list.append(row);
  });
  box.append(list);
  if (items.length > 50) {
    const more = document.createElement('p');
    more.className = 'write-tags-more';
    more.textContent = (items.length - 50).toLocaleString() + ' more not listed.';
    box.append(more);
  }
  return box;
}

function renderWriteTagsJob(job) {
  const status = $('writeTagsStatus');
  const report = $('writeTagsReport');
  const barWrap = $('writeTagsBarWrap');
  const running = job.state === 'running';

  status.hidden = false;
  status.textContent = job.message || job.state || '';
  $('writeAllTags').disabled = running;
  $('cancelWriteTags').hidden = !running;
  $('cancelWriteTags').textContent = job.phase === 'checking' ? 'Stop checking' : 'Stop writing';

  if (running && job.total) {
    barWrap.hidden = false;
    $('writeTagsBar').style.width =
      Math.min(100, Math.round(((job.done || 0) / job.total) * 100)) + '%';
  } else {
    barWrap.hidden = true;
  }

  const groups = [
    fileReport('{n} photos could not be written', 'write-tags-failed', job.failed),
    fileReport('{n} photos got a sidecar file instead', 'write-tags-fallback', job.fell_back),
    fileReport('{n} photos could not carry everything', 'write-tags-partial', job.incomplete),
    fileReport('{n} photos were skipped', 'write-tags-skipped', job.skipped),
  ].filter(Boolean);

  if (!groups.length) {
    report.hidden = true;
    report.replaceChildren();
    return;
  }
  report.hidden = false;
  report.replaceChildren(...groups);
}

let writeTagsPoll = null;
let confirmingWriteTags = false;

function startWriteTagsPoll() {
  if (!writeTagsPoll) writeTagsPoll = setInterval(pollWriteTags, 1000);
  pollWriteTags();
}

function stopWriteTagsPoll() {
  clearInterval(writeTagsPoll);
  writeTagsPoll = null;
}

function photoCount(n) {
  return n.toLocaleString() + ' photo' + (n === 1 ? '' : 's');
}

async function confirmWriteTags(job) {
  // Not enough room: the status line says why, and there is nothing to confirm.
  if (!job.space_ok) {
    await api('/api/write-tags/cancel', {});
    return;
  }
  const lines = [
    job.needs_writing.toLocaleString() + ' of ' + photoCount(job.total)
      + ' with tags need writing. Already up to date and left alone: '
      + job.up_to_date.toLocaleString() + '.',
  ];
  if (job.required_human) {
    lines.push('Safety copies will need about ' + job.required_human + '. Free space: '
      + job.free_human + '.');
  }
  if (job.skipped && job.skipped.length) {
    lines.push('Not written because Settings give the file type neither embedded tags '
      + 'nor a sidecar file: ' + photoCount(job.skipped.length) + '.');
  }
  try {
    const pending = await fetch('/api/publish/pending').then(r => r.json());
    if (pending.total_photos) {
      lines.push('To write only newly confirmed names, cancel and click “Publish all” '
        + 'under People metadata (' + photoCount(pending.total_photos) + ').');
    }
  } catch {}
  const label = 'Write ' + photoCount(job.needs_writing);
  const confirmed = await askConfirm(label + '?', lines, label, false);
  if (!confirmed) {
    await api('/api/write-tags/cancel', {});
    $('writeTagsStatus').textContent = 'Nothing was written.';
    $('writeTagsReport').hidden = true;
    return;
  }
  await api('/api/write-tags/batch', { scope: 'all' });
  startWriteTagsPoll();
}

async function pollWriteTags() {
  try {
    const job = await fetch('/api/write-tags/status').then(r => r.json());
    // An answer that arrives while the question is open must not redraw behind it.
    if (confirmingWriteTags) return;
    renderWriteTagsJob(job);
    if (job.state === 'running') return;
    stopWriteTagsPoll();
    if (job.state !== 'ready') return;
    confirmingWriteTags = true;
    $('writeAllTags').disabled = true;
    try {
      await confirmWriteTags(job);
    } catch (e) {
      $('writeTagsStatus').textContent = 'Error: ' + e.message;
    }
    confirmingWriteTags = false;
    if (writeTagsPoll) pollWriteTags();
    else $('writeAllTags').disabled = false;
  } catch {}
}

if ($('writeAllTags')) {
  $('writeAllTags').onclick = async () => {
    $('writeAllTags').disabled = true;
    const status = $('writeTagsStatus');
    status.hidden = false;
    status.textContent = 'Starting…';
    $('writeTagsReport').hidden = true;
    try {
      await api('/api/write-tags/check', { scope: 'all' });
      startWriteTagsPoll();
    } catch (e) {
      status.textContent = 'Error: ' + e.message;
      $('writeAllTags').disabled = false;
    }
  };
}

if ($('cancelWriteTags')) {
  $('cancelWriteTags').onclick = async () => {
    $('cancelWriteTags').disabled = true;
    try { await api('/api/write-tags/cancel', {}); }
    catch (e) { $('writeTagsStatus').textContent = 'Error: ' + e.message; }
    $('cancelWriteTags').disabled = false;
  };
}

// Pick a check or run back up if the page was reloaded while it was working,
// or is still waiting to be confirmed.
if ($('writeAllTags')) {
  fetch('/api/write-tags/status').then(r => r.json()).then(job => {
    if (job.state === 'running' || job.state === 'ready') startWriteTagsPoll();
  }).catch(() => {});
}

loadPending();
