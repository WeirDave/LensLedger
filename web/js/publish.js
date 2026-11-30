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
  const section = $('namesWaiting');
  if (!people.length) {
    summary.textContent = 'No newly named people are waiting to be written.';
    if (section) section.hidden = true;
    $('globalProgress').textContent = '';
    return;
  }
  const totalTags = people.reduce((s, p) => s + p.pending, 0);
  summary.innerHTML = '<span class="count">' + total_photos.toLocaleString() + '</span>'
    + '<span class="label">photo' + (total_photos === 1 ? ' has' : 's have') + ' newly named people waiting'
    + ' (' + totalTags.toLocaleString() + ' name tag' + (totalTags === 1 ? '' : 's')
    + ' across ' + people.length.toLocaleString() + ' ' + (people.length === 1 ? 'person' : 'people') + ')</span>';
  const table = document.createElement('table');
  table.className = 'publish-table';
  table.innerHTML = '<thead><tr><th>Person</th><th class="count">Photos waiting</th></tr></thead>';
  const tbody = document.createElement('tbody');
  people.forEach(p => {
    const tr = document.createElement('tr');
    tr.innerHTML = '<td class="name"></td><td class="count"></td>';
    tr.querySelector('.name').textContent = p.name;
    tr.querySelector('.count').textContent = p.pending.toLocaleString();
    tbody.append(tr);
  });
  table.append(tbody);
  $('publishTableWrap').replaceChildren(table);
  if (section) section.hidden = false;
  $('globalProgress').textContent = total_photos.toLocaleString() + ' photo'
    + (total_photos === 1 ? '' : 's') + ' with new names';
}

// Menu and about (shared pattern); theme.js owns the theme toggle
function openMenu(){$('menuPanel').classList.add('open');$('menuBackdrop').classList.add('open')}
function closeMenu(){$('menuPanel').classList.remove('open');$('menuBackdrop').classList.remove('open')}
$('menuToggle').onclick = e => { e.stopPropagation(); if($('menuPanel').classList.contains('open'))closeMenu();else openMenu(); };
$('menuClose').onclick = closeMenu; $('menuBackdrop').onclick = closeMenu;
document.addEventListener('click', e => { if (!e.target.closest('.menu-panel') && !e.target.closest('.menu-toggle')) closeMenu(); });
document.querySelectorAll('[data-panel]').forEach(b=>b.onclick=()=>{closeMenu();if(b.dataset.panel==='about'){const o=document.getElementById('aboutOverlay');if(o)o.classList.add('open')}else window.location='/?panel='+b.dataset.panel});
document.getElementById('aboutClose').onclick=document.getElementById('aboutOverlay').onclick=function(e){if(e.target===this||e.target.id==='aboutClose')document.getElementById('aboutOverlay').classList.remove('open')};

function runClassify(retag) {
  const buttons = [$('classifyPhotos'), $('retagPhotos')].filter(Boolean);
  const setDisabled = value => buttons.forEach(b => { b.disabled = value; });
  return async () => {
    setDisabled(true);
    const stop = $('stopClassify');
    stop.disabled = false;
    const status = $('classifyStatus');
    status.hidden = false;
    status.textContent = 'Starting classification…';
    try {
      await api('/api/classify/start', {retag});
      stop.hidden = false;
      const poll = setInterval(async () => {
        try {
          const r = await fetch('/api/classify/status');
          const s = await r.json();
          status.textContent = s.message || s.state;
          if (s.state !== 'running') {
            clearInterval(poll);
            setDisabled(false);
            stop.hidden = true;
          }
        } catch {}
      }, 1000);
    } catch (e) {
      status.textContent = 'Error: ' + e.message;
      setDisabled(false);
    }
  };
}
if ($('stopClassify')) $('stopClassify').onclick = async () => {
  $('stopClassify').disabled = true;
  try { await api('/api/classify/cancel', {}); } catch (e) { $('stopClassify').disabled = false; }
};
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

function repairButton(path, why, repaired) {
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'repair-btn';
  btn.textContent = 'Repair';
  btn.title = 'Re-save the picture to fix damaged image data. This is lossy; a backup is kept first.';
  btn.onclick = async () => {
    btn.disabled = true;
    btn.textContent = 'Repairing…';
    try {
      await api('/api/publish/repair', { path });
      btn.textContent = 'Repaired';
      btn.classList.add('repaired');
      why.textContent = ' — repaired. ' + (repaired || 'Write outstanding tags again to write it.');
    } catch (e) {
      btn.textContent = 'Failed';
      btn.disabled = false;
      btn.title = e.message;
    }
  };
  return btn;
}

function actionButton(label, onClick) {
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'secondary';
  btn.textContent = label;
  btn.onclick = () => onClick(btn);
  return btn;
}

function actionRow(...controls) {
  const row = document.createElement('div');
  row.className = 'failure-actions';
  row.append(...controls);
  return row;
}

// The choice for a photo whose write did not finish.
function cutOffActions(item, why) {
  const open = document.createElement('a');
  open.href = '/media?id=' + item.asset_id;
  open.target = '_blank';
  open.rel = 'noopener';
  open.textContent = 'Open photo';
  const actions = actionRow(open);
  const settle = async action => {
    if (action === 'restore' && !await askConfirm('Put back the safety copy?', [
      'This replaces ' + item.path + ' with the copy made just before the write that was cut off.',
      'The changes LensLedger was writing will not be in the photo.',
    ], 'Put back the safety copy', false)) return;
    const buttons = actions.querySelectorAll('button');
    buttons.forEach(b => { b.disabled = true; });
    try {
      const result = await api('/api/publish/interrupted', { action, id: item.asset_id });
      if (result.failed.length) throw new Error(result.failed[0].error);
      why.textContent = ' — ' + result.message;
      actions.remove();
    } catch (e) {
      why.textContent = ' — ' + e.message;
      buttons.forEach(b => { b.disabled = false; });
    }
  };
  actions.append(actionButton('Keep the photo as it is', () => settle('keep')));
  if (item.can_restore) {
    actions.append(actionButton('Put back the safety copy', () => settle('restore')));
  }
  return actions;
}

function retryButton(item, why) {
  return actionButton('Try again', async btn => {
    btn.disabled = true;
    btn.textContent = 'Trying again…';
    try {
      await api('/api/write-queue/retry', { id: item.asset_id });
      why.textContent = ' — waiting to be written.';
    } catch (e) {
      why.textContent = ' — ' + e.message;
      btn.textContent = 'Try again';
      btn.disabled = false;
    }
  });
}

function fileReport(title, className, items, repaired, canRetry) {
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
    const controls = [];
    if (item.repairable === true) controls.push(repairButton(item.path, why, repaired));
    if (canRetry && !item.unfinished) controls.push(retryButton(item, why));
    if (controls.length) row.append(actionRow(...controls));
    if (item.unfinished) row.append(cutOffActions(item, why));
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

// Not rounded to whole percents: in a large run that leaves the bar empty for
// the first hundreds of photos.
function barWidth(done, total) {
  return done ? 'max(8px, ' + Math.min(100, (done / total) * 100) + '%)' : '0';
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
    $('writeTagsBar').style.width = barWidth(job.done, job.total);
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
  if (job.new_names) {
    lines.push(photoCount(job.new_names) + ' with newly named people '
      + (job.new_names === 1 ? 'is' : 'are') + ' written first.');
  }
  if (job.required_human) {
    lines.push(job.keep_copies
      ? 'Safety copies will need about ' + job.required_human + '. Free space: '
        + job.free_human + '.'
      : 'Each photo is copied, written and checked, and the copy of a photo that passes '
        + 'is then removed, so “Restore last publish” is not offered for it. To keep the '
        + 'copies, turn on “Keep safety copies after writing tags” in Settings.');
  }
  if (job.skipped && job.skipped.length) {
    lines.push('Not written because Settings give the file type neither embedded tags '
      + 'nor a sidecar file: ' + photoCount(job.skipped.length) + '.');
  }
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
    loadPending();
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

// What the automatic writer still has to do, and what it could not.
let shownFailures = '';
let shownWaiting = 0;
let scrolledToFailures = false;

function renderQueue(queue) {
  const status = $('queueStatus');
  const waiting = queue.auto ? queue.waiting : 0;
  status.hidden = !waiting;
  status.textContent = photoCount(waiting) + (waiting === 1 ? ' is' : ' are')
    + ' waiting to be written automatically.'
    + (queue.paused ? ' Writing is on hold while ' + queue.paused + '.' : '');

  // Redrawn only when it changes, so a button just clicked keeps what it says.
  const key = JSON.stringify(queue.failures);
  if (key !== shownFailures) {
    shownFailures = key;
    const box = $('notWritten');
    const group = fileReport('{n} photos could not be written automatically', 'write-tags-failed',
      queue.failures, queue.auto ? 'It will be written shortly.' : '', queue.auto);
    // The list carries only the first photos; the heading and the note under
    // it count them all.
    if (group && queue.failed > queue.failures.length) {
      group.querySelector('h4').textContent = queue.failed.toLocaleString()
        + ' photos could not be written automatically';
      group.querySelector('.write-tags-more').textContent =
        (queue.failed - 50).toLocaleString() + ' more not listed.';
    }
    box.replaceChildren(...(group ? [group] : []));
    box.hidden = !group;
    if (group && !scrolledToFailures && location.hash === '#notWritten') {
      scrolledToFailures = true;
      box.scrollIntoView({ block: 'center' });
    }
  }
}

async function pollQueue() {
  // Often enough to show a change that is only a few seconds from being written.
  let delay = 3000;
  try {
    if (!document.hidden) {
      const queue = await fetch('/api/write-queue/status?detail=1').then(r => r.json());
      renderQueue(queue);
      const waiting = queue.auto ? queue.waiting : 0;
      if (waiting !== shownWaiting) loadPending();
      shownWaiting = waiting;
      if (waiting) delay = 2000;
    }
  } catch {}
  setTimeout(pollQueue, delay);
}

if ($('queueStatus')) pollQueue();

// Pick a check or run back up if the page was reloaded while it was working,
// or is still waiting to be confirmed.
if ($('writeAllTags')) {
  fetch('/api/write-tags/status').then(r => r.json()).then(job => {
    if (job.state === 'running' || job.state === 'ready') startWriteTagsPoll();
  }).catch(() => {});
}

// Garbled copies of accented names, left by versions before 1.57.1. The card
// appears only when the database lists a photo that may hold one.
let garbledPoll = null;
let garbledJob = null;

function counted(n, word) {
  return n.toLocaleString() + ' ' + word + (n === 1 ? '' : 's');
}

function garbledList(items) {
  if (!items || !items.length) return null;
  const box = document.createElement('div');
  box.className = 'write-tags-group write-tags-partial';
  const heading = document.createElement('h4');
  heading.textContent = 'To be removed, from ' + photoCount(items.length);
  const removals = item => item.remove.map(
    r => 'remove “' + r.keyword + '”, keep “' + r.original + '”').join('; ');
  box.append(heading, copyButton('Copy list',
    () => items.map(item => item.path + ' — ' + removals(item)).join('\n')));
  const list = document.createElement('ul');
  list.className = 'garbled-list';
  list.tabIndex = 0;
  items.forEach(item => {
    const row = document.createElement('li');
    const name = document.createElement('strong');
    name.textContent = item.path;
    const what = document.createElement('span');
    what.textContent = ' — ' + removals(item);
    row.append(name, what);
    list.append(row);
  });
  box.append(list);
  return box;
}

function renderGarbledJob(job) {
  garbledJob = job;
  const idle = job.state === 'idle';
  const running = job.state === 'running';
  const status = $('garbledStatus');
  status.hidden = idle;
  status.textContent = job.message || '';
  $('checkGarbled').disabled = running;
  $('cancelGarbled').hidden = !running;
  $('removeGarbled').hidden = job.state !== 'ready';
  $('removeGarbled').disabled = !job.space_ok;
  const working = running && job.total;
  $('garbledBarWrap').hidden = !working;
  if (working) {
    $('garbledBar').style.width = barWidth(job.done, job.total);
  }
  const left = job.left || [];
  const groups = [
    garbledList(job.items),
    fileReport('{n} photos could not be changed', 'write-tags-failed', job.failed,
      'Check the photos again to remove its garbled keywords.'),
    fileReport(counted(left.length, 'keyword') + ' left in place', 'write-tags-skipped', left),
    fileReport('{n} photos skipped', 'write-tags-skipped', job.skipped),
  ].filter(Boolean);
  $('garbledReport').hidden = !groups.length;
  $('garbledReport').replaceChildren(...groups);
}

async function loadGarbled() {
  const job = await fetch('/api/garbled-keywords/status?count=1').then(r => r.json());
  const summary = $('garbledSummary');
  summary.hidden = !job.candidates;
  summary.textContent = 'The library database lists ' + photoCount(job.candidates || 0)
    + ' that may hold garbled keywords.';
  // Once on the page the card stays, so the result of a run can be read.
  if (job.candidates || job.state === 'running') $('garbledSection').hidden = false;
  return job;
}

async function pollGarbled() {
  try {
    const job = await fetch('/api/garbled-keywords/status').then(r => r.json());
    if (job.state === 'running') {
      renderGarbledJob(job);
    } else {
      clearInterval(garbledPoll);
      garbledPoll = null;
      renderGarbledJob(job);
      await loadGarbled();
    }
  } catch {}
}

function startGarbledPoll() {
  if (!garbledPoll) garbledPoll = setInterval(pollGarbled, 1000);
  pollGarbled();
}

async function startGarbled(path) {
  $('checkGarbled').disabled = true;
  $('removeGarbled').hidden = true;
  const status = $('garbledStatus');
  status.hidden = false;
  status.textContent = 'Starting…';
  $('garbledReport').hidden = true;
  try {
    await api(path, {});
    startGarbledPoll();
  } catch (e) {
    status.textContent = 'Error: ' + e.message;
    $('checkGarbled').disabled = false;
  }
}

async function confirmRemoveGarbled() {
  const job = garbledJob;
  const lines = [
    counted(job.keywords, 'garbled keyword') + ' will be removed from ' + photoCount(job.photos)
      + '. Only the keywords listed are removed, and each photo is checked afterwards.',
    'Each photo is copied first. The copies need about ' + job.required_human + ' (free space: '
      + job.free_human + ') and are kept within the safety copy limits in Settings.'
      + ' Until LensLedger next writes to a photo, “Restore last publish” on its page puts it back.',
  ];
  if (job.over_limit) {
    lines.push('The copies need more than the ' + job.limit_human + ' limit, so the oldest of '
      + 'them are removed when the run ends. To keep them all, raise the limit in Settings '
      + 'first.');
  }
  const label = 'Remove garbled keywords';
  if (await askConfirm(label + '?', lines, label)) {
    await startGarbled('/api/garbled-keywords/remove');
  }
}

if ($('garbledSection')) {
  $('checkGarbled').onclick = () => startGarbled('/api/garbled-keywords/check');
  $('removeGarbled').onclick = confirmRemoveGarbled;
  $('cancelGarbled').onclick = async () => {
    $('cancelGarbled').disabled = true;
    try { await api('/api/garbled-keywords/cancel', {}); }
    catch (e) { $('garbledStatus').textContent = 'Error: ' + e.message; }
    $('cancelGarbled').disabled = false;
  };
  loadGarbled().then(job => {
    if (job.state === 'running') startGarbledPoll();
    else if (job.state === 'ready') renderGarbledJob(job);
  }).catch(() => {});
}

loadPending();
