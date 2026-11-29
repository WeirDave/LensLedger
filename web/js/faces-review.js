const LL = JSON.parse(document.body.dataset.ll);
const csrf = LL.csrf;
const $ = id => document.getElementById(id);
const PAGE_SIZE = 30;
let loading = false;
let remaining = 0;
let skippedCount = 0;
// Face ids currently parked inside a match group (not resolved, just pulled
// out of the grid). loadMore() must skip these or the next top-up fetch
// re-adds the very card a match group just removed.
const pending = new Set();
let knownPeople = [];
let knownAliasMap = null;

// Optimistic local add so a name just typed in one card's "+ New person" is
// immediately selectable from every other open/future picker on this page,
// without waiting for the next loadMore() poll to refresh the list.
function registerKnownPerson(name) {
  if (knownPeople.some(existing => existing.toLowerCase() === name.toLowerCase())) return;
  knownPeople.push(name);
  knownPeople.sort((a, b) => a.localeCompare(b, undefined, { sensitivity: 'base' }));
}

async function api(path, data) {
  const response = await fetch(path, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...data, csrf }),
  });
  if (response.status === 403) { location.reload(); return; }
  const value = await response.json();
  if (!response.ok) {
    const error = new Error(value.error || 'Request failed');
    error.busy = value.busy === true;
    throw error;
  }
  return value;
}

// The server already blocks a write for up to 30s (SQLITE_BUSY_TIMEOUT_MS)
// before reporting the catalog busy, so a busy failure usually means a
// background scan is mid-write right this moment, not that it's stuck. One
// automatic retry after a short pause gives it a chance to land in the next
// gap between the scan's own commits, instead of making the user notice the
// error and click the same button again themselves.
async function apiRetry(path, data, onWaiting) {
  try {
    return await api(path, data);
  } catch (error) {
    if (!error.busy) throw error;
    if (onWaiting) onWaiting('A scan is using the catalog right now -- retrying in a few seconds…');
    await new Promise(resolve => setTimeout(resolve, 3000));
    return await api(path, data);
  }
}

function updateProgress() {
  let text = remaining.toLocaleString() + ' unidentified face' + (remaining === 1 ? '' : 's');
  if (skippedCount > 0) text += ' · ' + skippedCount.toLocaleString() + ' skipped';
  $('globalProgress').textContent = text;
  const btn = $('unskipAll');
  if (btn) btn.hidden = skippedCount === 0;
}

function updatePublishReminder(people, photos) {
  const el = $('publishReminder');
  if (!el) return;
  if (people === 0) { el.hidden = true; return; }
  const ppl = people.toLocaleString() + ' ' + (people === 1 ? 'person' : 'people');
  const pho = photos.toLocaleString() + ' photo' + (photos === 1 ? '' : 's');
  $('publishReminderText').textContent = ppl + ' tagged across ' + pho + ' — not yet published to file metadata';
  el.hidden = false;
}

let initialLoadDone = false;
let autoLearnTriggered = false;
function checkEmpty() {
  const gridEmpty = $('faceGrid').children.length === 0;
  const groupsEmpty = $('matchGroups').children.length === 0;
  // Faces counted but not yet on the page are still waiting.
  const isEmpty = initialLoadDone && gridEmpty && groupsEmpty && remaining <= pending.size;
  $('emptyState').hidden = !isEmpty;
  if (isEmpty && !autoLearnTriggered) {
    autoLearnTriggered = true;
    autoLearn();
  }
}

async function autoLearn() {
  $('emptyState').hidden = true;
  $('globalProgress').textContent = 'Learning from the faces you named…';
  try {
    const result = await api('/api/people/learn', {});
    const sugCount = result.suggestions || 0;
    if (sugCount) {
      $('emptyHeading').textContent = 'Ready for review';
      $('globalProgress').textContent = sugCount + ' suggestion' + (sugCount === 1 ? '' : 's') + ' ready';
      $('emptyText').innerHTML = '<strong>' + sugCount + ' suggestion' + (sugCount === 1 ? '' : 's') + '</strong> ready for review based on the faces you named.';
      const link = document.createElement('a');
      link.className = 'button';
      link.href = '/people/review';
      link.textContent = 'Review suggestions';
      const existing = $('emptyState').querySelector('a.button');
      if (existing) existing.replaceWith(link);
    } else {
      await loadMore();
      if ($('faceGrid').children.length > 0) return;
      $('emptyHeading').textContent = 'No unidentified faces';
      $('globalProgress').textContent = 'No unidentified faces';
    }
  } catch (error) {
    $('globalProgress').textContent = error.message || String(error);
  }
  $('emptyState').hidden = false;
}

// Once a group is settled the grid may be empty while faces are still waiting.
function refill() {
  if ($('faceGrid').children.length < 12 && remaining > pending.size) loadMore();
  else checkEmpty();
}

function removeCard(card) {
  card.remove();
  remaining = Math.max(0, remaining - 1);
  updateProgress();
  if ($('faceGrid').children.length < 12 && remaining > pending.size) loadMore();
  checkEmpty();
}

// Releases face ids back into the normal queue -- called on dismiss, and on
// any match that didn't end up confirmed -- and tops the grid back up.
function releasePending(ids) {
  ids.forEach(id => pending.delete(id));
  if ($('faceGrid').children.length < 12 && remaining > pending.size) loadMore();
  checkEmpty();
}

// A suggestion settled from the enlarged view must leave its group, or a later
// "Confirm all" would reassign it to the suggested person.
function removeMatchItem(faceId) {
  const item = $('matchGroups').querySelector(`.match-item[data-face-id="${faceId}"]`);
  if (!item) return;
  const group = item.closest('.match-group');
  item.remove();
  if (group && !group.querySelector('.match-item')) group.remove();
  releasePending([faceId]);
}

function showDoneStatus(name, moreData) {
  const banner = document.createElement('div');
  banner.className = 'match-group';
  banner.innerHTML = '<div class="match-group-head"><strong></strong><span class="match-count"></span></div>'
    + '<div class="match-status"></div>';
  banner.querySelector('strong').textContent = name;
  if (moreData && moreData.confirmed) {
    banner.querySelector('.match-count').textContent = moreData.confirmed + ' confirmed';
  }
  banner.querySelector('.match-status').textContent = 'No more matches.';
  $('matchGroups').prepend(banner);
  setTimeout(() => banner.remove(), 8000);
}

const SHUTTER_SVG = '<svg class="shutter-spinner" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">'
  + '<circle cx="12" cy="12" r="10"/><path d="M14.31 8l5.74 9.94M9.69 8h11.48M7.38 12l5.74-9.94M9.69 16L3.95 6.06M14.31 16H2.83M16.62 12l-5.74 9.94"/></svg>';

function showBusy(status, text) {
  status.innerHTML = SHUTTER_SVG;
  const span = document.createElement('span');
  span.textContent = text;
  status.append(span);
}

// Naming a face asks the server to search every unnamed face for look-alikes. That is
// quick on a small library and noticeable on a big one, so say what is happening and
// for how long, instead of a bare "Saving…". The spinner is made once and only the
// text changes, so it does not restart. Returns {stop, note}: stop() when the request
// settles, note(message) to replace the text and stop counting (for a retry notice).
function showWaiting(status, name) {
  const started = Date.now();
  showBusy(status, 'Saving the name…');
  const text = status.querySelector('span');
  const timer = setInterval(() => {
    const seconds = Math.round((Date.now() - started) / 1000);
    let message = seconds < 2 ? 'Saving the name…'
      : 'Looking for faces that look like ' + name + '… ' + seconds + 's';
    if (seconds >= 10) message += ' · still working, checking ' + remaining.toLocaleString() + ' unnamed faces';
    text.textContent = message;
  }, 500);
  return {
    stop: () => clearInterval(timer),
    note: message => { clearInterval(timer); text.textContent = message; },
  };
}

function addMatchGroup(name, personId, matches, moreData) {
  const confirmedCount = moreData ? moreData.confirmed_count : 0;
  const totalRemaining = moreData ? moreData.total_remaining : 0;
  const accuracyPct = moreData ? moreData.accuracy_pct : -1;
  const reviewedCount = moreData ? moreData.reviewed_count : 0;
  const ids = matches.map(match => match.face_id);
  ids.forEach(id => pending.add(id));
  ids.forEach(id => {
    const existing = $('faceGrid').querySelector(`[data-face-id="${id}"]`);
    if (existing) existing.remove();
  });
  const group = document.createElement('div');
  group.className = 'match-group';
  group.innerHTML = '<div class="match-group-head"><strong></strong><span class="match-count"></span>'
    + '<span class="match-progress"></span>'
    + '<span class="spacer"></span>'
    + '<button type="button" class="secondary select-all">Select all</button>'
    + '<button type="button" class="secondary select-none">Select none</button>'
    + '<button type="button" class="secondary dismiss">Not these</button>'
    + '<button type="button" class="confirm-all">Confirm all</button></div>'
    + '<div class="match-thumbs"></div><div class="match-status"></div>';
  group.querySelector('strong').textContent = 'Also looks like ' + name;
  const countParts = [matches.length + ' to review'];
  if (confirmedCount >= 10 && accuracyPct === 100) {
    countParts.push('ready to confirm all');
  } else if (confirmedCount > 0) {
    if (confirmedCount < 10) {
      countParts.push(confirmedCount + '/10 confirmed — keep going');
    } else if (accuracyPct >= 0 && accuracyPct < 100) {
      countParts.push(accuracyPct + '% accuracy — review more to improve');
    }
  }
  const lowerCount = matches.filter(match => match.lower).length;
  if (lowerCount) countParts.push(lowerCount + ' lower match' + (lowerCount === 1 ? '' : 'es') + ', outlined — check them');
  group.querySelector('.match-count').textContent = countParts.join(' · ');
  if (confirmedCount >= 10 && accuracyPct === 100 && totalRemaining > 0) {
    const confirmRemBtn = document.createElement('button');
    confirmRemBtn.type = 'button';
    confirmRemBtn.className = 'confirm-remaining';
    confirmRemBtn.textContent = 'Confirm all remaining (' + totalRemaining.toLocaleString() + ')';
    group.querySelector('.match-group-head').insertBefore(confirmRemBtn, group.querySelector('.confirm-all'));
    group.querySelector('.confirm-all').hidden = true;
    confirmRemBtn.onclick = async () => {
      if (!await askConfirm('Confirm without looking?', [
        'The ticked faces and every other close match will be confirmed as ' + name + ', including ones not shown here. Unticked faces are left out.',
        'Close matches so far: ' + totalRemaining.toLocaleString() + '. More may be found along the way.',
        'The name is added to those photos, and written into the photo files if “Write changes to photos automatically” is on.'], 'Confirm them', false)) return;
      group.querySelectorAll('button').forEach(b => b.disabled = true);
      const status = group.querySelector('.match-status');
      status.textContent = `Confirming all remaining matches for ${name}…`;
      try {
        const allItems = [...group.querySelector('.match-thumbs').querySelectorAll('.match-item')];
        const checkedIds = allItems.filter(t => t.querySelector('input').checked).map(t => Number(t.dataset.faceId));
        // Set unticked faces aside first, or the server would confirm them too.
        const unticked = allItems.filter(t => !t.querySelector('input').checked).map(t => Number(t.dataset.faceId));
        if (unticked.length) await api('/api/faces/skip', { face_ids: unticked });
        if (checkedIds.length) {
          await apiRetry('/api/faces/name-batch',
            { person_id: personId, face_ids: checkedIds },
            message => status.textContent = message);
          remaining = Math.max(0, remaining - checkedIds.length);
        }
        status.innerHTML = '<span class="confirm-progress-spinner"></span>'
          + `<span class="confirm-progress-text">Confirming remaining matches for ${name}…</span>`;
        const response = await fetch('/api/faces/confirm-remaining', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ person_id: personId, csrf }),
        });
        if (response.status === 403) { location.reload(); return; }
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        let lastEvent = null;
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split('\n');
          buffer = lines.pop();
          for (const line of lines) {
            if (!line.startsWith('data: ')) continue;
            const event = JSON.parse(line.slice(6));
            if (event.error) throw new Error(event.error);
            if (event.round) {
              const txt = status.querySelector('.confirm-progress-text');
              txt.textContent = `Round ${event.round}: ${event.total_confirmed.toLocaleString()} confirmed so far…`;
            }
            lastEvent = event;
          }
        }
        const totalConfirmed = (lastEvent && lastEvent.confirmed) || 0;
        remaining = Math.max(0, remaining - totalConfirmed);
        updateProgress();
        ids.forEach(id => pending.delete(id));
        group.remove();
        if (lastEvent && lastEvent.needs_review) {
          try {
            const more = await api('/api/faces/find-more', { person_id: personId });
            if (more.matches && more.matches.length) {
              addMatchGroup(name, personId, more.matches, more);
            } else {
              showDoneStatus(name, { confirmed: totalConfirmed + checkedIds.length });
            }
          } catch (_) {
            showDoneStatus(name, { confirmed: totalConfirmed + checkedIds.length });
          }
        } else {
          showDoneStatus(name, { confirmed: totalConfirmed + checkedIds.length });
        }
        refill();
      } catch (error) {
        status.textContent = error.message;
        group.querySelectorAll('button').forEach(b => b.disabled = false);
        syncSelection();
      }
    };
  }
  const thumbs = group.querySelector('.match-thumbs');
  // Each thumbnail opens a whole photo on the server, so a big group takes a while
  // to fill in. Count them in the header so black squares read as "loading", not "hung".
  const progress = group.querySelector('.match-progress');
  let finished = 0;
  showBusy(progress, 'Loading faces… 0 of ' + matches.length);
  const noteFinished = () => {
    finished += 1;
    if (finished >= matches.length) { progress.replaceChildren(); return; }
    progress.querySelector('span').textContent = 'Loading faces… ' + finished + ' of ' + matches.length;
  };
  matches.forEach(match => {
    const wrap = document.createElement('div');
    wrap.className = 'match-item';
    wrap.dataset.faceId = match.face_id;
    if (match.lower) wrap.classList.add('lower-match');
    const thumb = document.createElement('label');
    thumb.className = 'match-thumb';
    if (match.lower) thumb.title = 'Lower similarity (' + Number(match.score).toFixed(2) + '): look closely before confirming';
    thumb.innerHTML = '<input type="checkbox" checked><img alt="Possible match">';
    wrap.classList.add('img-loading');
    const image = thumb.querySelector('img');
    const settled = failed => {
      wrap.classList.remove('img-loading');
      if (failed) { wrap.classList.add('img-error'); thumb.title = 'This face could not be loaded'; }
      noteFinished();
    };
    image.onload = () => settled(false);
    image.onerror = () => settled(true);
    image.src = '/media-face?face_id=' + match.face_id + '&size=160';
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'match-enlarge';
    btn.textContent = '⛶ Enlarge';
    btn.onclick = () => openLarge(match, null);
    wrap.append(thumb, btn);
    thumbs.append(wrap);
  });
  const status = group.querySelector('.match-status');
  const boxes = () => [...thumbs.querySelectorAll('.match-item input')];
  const syncSelection = () => {
    const all = boxes();
    const ticked = all.filter(box => box.checked).length;
    group.querySelector('.select-all').disabled = ticked === all.length;
    group.querySelector('.select-none').disabled = ticked === 0;
    group.querySelector('.confirm-all').disabled = ticked === 0;
  };
  const setAll = state => { boxes().forEach(box => { box.checked = state; }); syncSelection(); };
  group.querySelector('.select-all').onclick = () => setAll(true);
  group.querySelector('.select-none').onclick = () => setAll(false);
  thumbs.addEventListener('change', syncSelection);
  syncSelection();
  group.querySelector('.dismiss').onclick = async () => {
    const unchecked = [...thumbs.querySelectorAll('.match-item')]
      .filter(t => !t.querySelector('input').checked)
      .map(t => Number(t.dataset.faceId));
    const skipIds = unchecked.length ? unchecked : ids;
    group.remove();
    ids.forEach(id => pending.delete(id));
    try { await api('/api/faces/skip', { face_ids: skipIds }); } catch (_) {}
    if ($('faceGrid').children.length < 12 && remaining > pending.size) loadMore();
    checkEmpty();
  };
  group.querySelector('.confirm-all').onclick = async () => {
    const allItems = [...thumbs.querySelectorAll('.match-item')];
    const checked = allItems.filter(t => t.querySelector('input').checked && !t.classList.contains('failed'));
    const skipped = allItems.filter(t => !t.querySelector('input').checked).map(t => Number(t.dataset.faceId));
    if (!checked.length) {
      group.remove();
      ids.forEach(id => pending.delete(id));
      if (skipped.length) { try { await api('/api/faces/skip', { face_ids: skipped }); } catch (_) {} }
      if ($('faceGrid').children.length < 12 && remaining > pending.size) loadMore();
      checkEmpty();
      return;
    }
    const checkedIds = checked.map(t => Number(t.dataset.faceId));
    group.querySelectorAll('button').forEach(b => b.disabled = true);
    showBusy(status, `Confirming ${checkedIds.length} faces…`);
    try {
      const result = await apiRetry('/api/faces/name-batch',
        { person_id: personId, face_ids: checkedIds },
        message => status.textContent = message);
      remaining = Math.max(0, remaining - (result.confirmed || 0));
      checkedIds.forEach(id => pending.delete(id));
      updateProgress();
      showBusy(status, `${result.confirmed || checkedIds.length} confirmed. Looking for more…`);
      try {
        const more = await api('/api/faces/find-more', { person_id: personId, exclude_face_ids: skipped });
        group.remove();
        if (skipped.length) { try { await api('/api/faces/skip', { face_ids: skipped }); } catch (_) {} }
        skipped.forEach(id => pending.delete(id));
        if (more.matches && more.matches.length) {
          addMatchGroup(name, personId, more.matches, more);
        } else {
          showDoneStatus(name, { confirmed: result.confirmed || checkedIds.length });
          updateProgress();
        }
        refill();
      } catch (_) {
        group.remove();
        if (skipped.length) { try { await api('/api/faces/skip', { face_ids: skipped }); } catch (_e) {} }
        skipped.forEach(id => pending.delete(id));
        updateProgress();
        refill();
      }
    } catch (error) {
      status.textContent = error.message;
      group.querySelectorAll('button').forEach(b => b.disabled = false);
      syncSelection();
    }
  };
  $('matchGroups').prepend(group);
  if ($('faceGrid').children.length < 12 && remaining > pending.size) loadMore();
  checkEmpty();
}

let openFace = null;
let openCard = null;
const lbZoom = initLightboxZoom('largePhotoBox');
if (lbZoom) {
  const resetBtn = document.querySelector('#largePhotoBox .lb-zoom-reset');
  if (resetBtn) resetBtn.onclick = function() { lbZoom.reset(); lbZoom.repositionFaceBoxes(); };
}

// Ports people-review.js's markFace geometry (letterboxed object-fit:contain
// math) to draw a box on the full photo in the lightbox, given the face's
// own fractional box coordinates -- now included in /api/faces/unidentified
// specifically so this page can do the same "see it in context" the crop
// alone can't for a turned, blurry, or dark face.
function markFace(container, img, face) {
  container.querySelectorAll('.face-box,.location-note').forEach(node => node.remove());
  const hasBox = [face.box_left, face.box_top, face.box_right, face.box_bottom].every(Number.isFinite);
  if (!hasBox) {
    const note = document.createElement('span');
    note.className = 'location-note';
    note.textContent = 'Exact face location not recovered yet';
    container.append(note);
    return;
  }
  const marker = document.createElement('div');
  marker.className = 'face-box';
  marker.innerHTML = '<span>This face</span>';
  marker._faceData = face;
  container.append(marker);
  const position = () => {
    if (!img.naturalWidth || !img.naturalHeight) return;
    const scale = Math.min(img.clientWidth / img.naturalWidth, img.clientHeight / img.naturalHeight);
    const shownWidth = img.naturalWidth * scale, shownHeight = img.naturalHeight * scale;
    const offsetX = (img.clientWidth - shownWidth) / 2, offsetY = (img.clientHeight - shownHeight) / 2;
    const left = offsetX + face.box_left * shownWidth, top = offsetY + face.box_top * shownHeight;
    placeFaceBox(marker, left, top, (face.box_right - face.box_left) * shownWidth, (face.box_bottom - face.box_top) * shownHeight);
    marker.classList.toggle('label-right', left + 90 > container.clientWidth);
    marker.classList.toggle('label-below', top < 34);
  };
  img.addEventListener('load', position, { once: true });
  if (img.complete) position();
  new ResizeObserver(position).observe(container);
}

function openLarge(face, card) {
  openFace = face;
  openCard = card;
  const photo = $('largePhoto');
  photo.src = '/media?id=' + face.asset_id;
  if (lbZoom) lbZoom.attach(photo);
  markFace($('largePhotoBox'), photo, face);
  $('lightboxPathText').textContent = face.relative_path;
  $('lightboxPathText').title = face.relative_path;
  lbPicker.reset();
  $('lightbox').classList.add('open');
}

$('lightboxReveal').onclick = () => {
  if (openFace) api('/api/reveal-file', { id: openFace.asset_id });
};

function closeLarge() {
  openFace = null;
  openCard = null;
  lbPicker.close();
  if (lbZoom) lbZoom.reset();
  $('lightbox').classList.remove('open');
  $('largePhoto').removeAttribute('src');
  $('largePhotoBox').querySelectorAll('.face-box,.location-note').forEach(node => node.remove());
}

async function actOnOpenFace(endpoint) {
  if (!openFace) return;
  const face = openFace, card = openCard;
  closeLarge();
  if (card) { card.querySelector('.not-person').disabled = true; card.querySelector('.unknown-person').disabled = true; }
  try {
    await apiRetry(endpoint, { face_id: face.face_id });
    if (card) removeCard(card);
    else removeMatchItem(face.face_id);
  } catch (error) {
    if (card) {
      card.querySelector('.face-status').textContent = error.message;
      card.querySelector('.not-person').disabled = false;
      card.querySelector('.unknown-person').disabled = false;
    }
  }
}

function buildCard(face) {
  const card = document.createElement('article');
  card.className = 'face-card';
  card.dataset.faceId = face.face_id;
  card.innerHTML = '<div class="bulk-check"></div><div class="face-photo"><img loading="lazy" alt="Detected face"><button type="button" class="expand" title="Show the full photo larger">⛶ Enlarge</button><button type="button" class="trash" title="Move to Trash"><svg viewBox="0 0 16 16"><path d="M5.5 0h5a.5.5 0 0 1 .5.5V2h4v2h-1l-1 11.5a.5.5 0 0 1-.5.5h-9a.5.5 0 0 1-.5-.5L2 4H1V2h4V.5a.5.5 0 0 1 .5-.5zM6 1v1h4V1H6zm-2.9 3 .9 11h8l.9-11H3.1zM5.5 5v8h1V5h-1zm2 0v8h1V5h-1zm2 0v8h1V5h-1z"/></svg>Trash</button></div>'
    + '<div class="face-info"><small></small>'
    + '<div class="face-form"><div class="face-picker"></div></div>'
    + '<div class="face-actions"><button type="button" class="not-person">Not a person</button>'
    + '<button type="button" class="unknown-person">Unknown person</button></div>'
    + '<div class="face-status"></div></div>';
  const img = card.querySelector('img');
  img.src = '/media-face?face_id=' + face.face_id;
  img.ondblclick = () => api('/api/reveal-file', { id: face.asset_id });
  card.querySelector('.expand').onclick = () => openLarge(face, card);
  card.querySelector('.trash').onclick = () => trashPhoto(card, face);
  // The filename identifies which exact photo this is (folder + date alone
  // often don't, e.g. several faces from the same burst); show it first so
  // ellipsis truncation eats the folder path instead of the useful part.
  const folderParts = (face.folder || '').split(/[/\\]/).filter(Boolean);
  const sep = (face.folder || '').includes('\\') ? '\\' : '/';
  const shortPath = folderParts.length
    ? '…' + sep + folderParts[folderParts.length - 1] + sep + face.filename
    : face.filename;
  const small = card.querySelector('small');
  small.textContent = shortPath;
  small.title = (face.capture_date || 'Date unknown') + ' · ' + face.relative_path;
  if (face.similar_count > 0) {
    const similar = document.createElement('span');
    similar.className = 'similar-badge';
    similar.textContent = '+' + face.similar_count.toLocaleString() + ' similar';
    similar.title = 'About ' + face.similar_count.toLocaleString()
      + ' other unnamed faces look like this one. Name it and they are offered together.';
    small.after(similar);
  }
  if (face.publishable === false) {
    const badge = document.createElement('span');
    badge.className = 'not-publishable-badge';
    badge.textContent = 'Not publishable';
    badge.title = 'This file type does not support embedded metadata — tagging still works for search';
    small.after(badge);
  }
  const notPersonButton = card.querySelector('.not-person');
  const unknownButton = card.querySelector('.unknown-person');
  const status = card.querySelector('.face-status');
  const picker = createPersonPicker({
    container: card.querySelector('.face-picker'),
    getNames: () => knownPeople,
    getAliasMap: () => knownAliasMap,
    placeholder: 'Who is this?',
    onChoose: async name => {
      const tryName = async () => {
        notPersonButton.disabled = true; unknownButton.disabled = true;
        status.querySelectorAll('button').forEach(b => b.remove());
        const waiting = showWaiting(status, name);
        try {
          registerKnownPerson(name);
          const result = await apiRetry('/api/faces/name', { face_id: face.face_id, name },
            message => waiting.note(message));
          waiting.stop();
          removeCard(card);
          if (result.matches && result.matches.length) addMatchGroup(name, result.person_id, result.matches, result);
        } catch (error) {
          waiting.stop();
          status.textContent = error.message + ' ';
          const retry = document.createElement('button');
          retry.type = 'button';
          retry.className = 'retry';
          retry.textContent = 'Retry "' + name + '"';
          retry.onclick = tryName;
          status.append(retry);
          notPersonButton.disabled = false; unknownButton.disabled = false;
        }
      };
      tryName();
    },
  });
  notPersonButton.onclick = async () => {
    picker.close(); notPersonButton.disabled = true; unknownButton.disabled = true;
    status.textContent = 'Marking…';
    try {
      await apiRetry('/api/faces/ignore', { face_id: face.face_id }, message => status.textContent = message);
      removeCard(card);
    } catch (error) {
      status.textContent = error.message;
      notPersonButton.disabled = false; unknownButton.disabled = false;
    }
  };
  unknownButton.onclick = async () => {
    picker.close(); notPersonButton.disabled = true; unknownButton.disabled = true;
    status.textContent = 'Marking…';
    try {
      await apiRetry('/api/faces/unknown', { face_id: face.face_id }, message => status.textContent = message);
      removeCard(card);
    } catch (error) {
      status.textContent = error.message;
      notPersonButton.disabled = false; unknownButton.disabled = false;
    }
  };
  return card;
}

async function loadMore() {
  if (loading) return;
  loading = true;
  try {
    const data = await fetch('/api/faces/unidentified?limit=' + PAGE_SIZE).then(r => r.json());
    remaining = data.total;
    skippedCount = data.skipped || 0;
    updateProgress();
    updatePublishReminder(data.unpublished_people || 0, data.unpublished_photos || 0);
    knownPeople = data.people_options;
    knownAliasMap = data.people_alias_map || null;
    const existing = new Set([...$('faceGrid').children].map(el => el.dataset.faceId));
    const newFaces = data.faces.filter(face => !existing.has(String(face.face_id)) && !pending.has(face.face_id));
    if (newFaces.length) autoLearnTriggered = false;
    newFaces.forEach(face => $('faceGrid').append(buildCard(face)));
    checkEmpty();
  } catch (error) {
    $('globalProgress').textContent = error.message;
  } finally {
    loading = false;
    initialLoadDone = true;
    $('loadingOverlay').classList.add('done');
    try { if (!localStorage.getItem('ll-faces-intro-dismissed')) document.querySelector('.intro').hidden = false; } catch(e) { document.querySelector('.intro').hidden = false; }
    $('matchGroups').hidden = false;
    $('faceGrid').hidden = false;
    checkEmpty();
  }
}

async function trashPhoto(card, face) {
  if (!await askConfirm('Move to Trash?', ['Move “' + face.filename + '” to Trash?', 'It will leave the photo library and disappear from search. You can undo right away or restore it later from the Trash.'], 'Move to Trash')) return;
  try {
    const result = await api('/api/review-bin', { id: face.asset_id });
    card.remove();
    showTrashUndo(result.review_id, face.filename);
  } catch (error) { askNotice('Something went wrong', [error.message]); }
}

function showTrashUndo(reviewId, name) {
  const t = $('toast');
  t.replaceChildren(document.createTextNode('Moved ' + name + ' to Trash. '));
  const b = document.createElement('button');
  b.textContent = 'Undo';
  b.onclick = async () => { try { await api('/api/review-bin/restore', { review_id: reviewId }); location.reload(); } catch (e) { askNotice('Something went wrong', [e.message]); } };
  t.append(b);
  t.style.display = 'block';
  setTimeout(() => t.style.display = 'none', 12000);
}

const lbPicker = createPersonPicker({
  container: $('lightboxPicker'),
  getNames: () => knownPeople,
  getAliasMap: () => knownAliasMap,
  placeholder: 'Who is this?',
  onChoose: async name => {
    if (!openFace) return;
    const face = openFace, card = openCard;
    closeLarge();
    if (card) {
      card.querySelector('.not-person').disabled = true;
      card.querySelector('.unknown-person').disabled = true;
    }
    const waiting = card ? showWaiting(card.querySelector('.face-status'), name) : null;
    try {
      registerKnownPerson(name);
      const result = await apiRetry('/api/faces/name', { face_id: face.face_id, name },
        message => { if (waiting) waiting.note(message); });
      if (waiting) waiting.stop();
      if (card) removeCard(card);
      else { removeMatchItem(face.face_id); remaining = Math.max(0, remaining - 1); updateProgress(); }
      if (result.matches && result.matches.length) addMatchGroup(name, result.person_id, result.matches, result);
    } catch (error) {
      if (waiting) waiting.stop();
      if (card) {
        card.querySelector('.face-status').textContent = error.message;
        card.querySelector('.not-person').disabled = false;
        card.querySelector('.unknown-person').disabled = false;
      }
    }
  },
});

$('closeLightbox').onclick = closeLarge;
$('lightboxNotAPerson').onclick = () => actOnOpenFace('/api/faces/ignore');
$('lightboxUnknownPerson').onclick = () => actOnOpenFace('/api/faces/unknown');
$('lightboxTrash').onclick = async () => {
  if (!openFace) return;
  const face = openFace, card = openCard;
  if (!await askConfirm('Move to Trash?', ['Move “' + face.filename + '” to Trash?', 'It will leave the photo library and disappear from search. You can undo right away or restore it later from the Trash.'], 'Move to Trash')) return;
  closeLarge();
  try {
    const result = await api('/api/review-bin', { id: face.asset_id });
    if (card) card.remove();
    else removeMatchItem(face.face_id);
    showTrashUndo(result.review_id, face.filename);
    checkEmpty();
  } catch (error) { askNotice('Something went wrong', [error.message]); }
};
$('lightbox').onclick = event => { if (event.target === $('lightbox')) closeLarge(); };
$('introDismiss').onclick = () => {
  document.querySelector('.intro').hidden = true;
  try { localStorage.setItem('ll-faces-intro-dismissed', '1'); } catch (e) {}
};
function openMenu(){$('menuPanel').classList.add('open');$('menuBackdrop').classList.add('open')}function closeMenu(){$('menuPanel').classList.remove('open');$('menuBackdrop').classList.remove('open')}
document.querySelectorAll('[data-panel]').forEach(b=>b.onclick=()=>{closeMenu();if(b.dataset.panel==='about'){const o=document.getElementById('aboutOverlay');if(o)o.classList.add('open')}else window.location='/?panel='+b.dataset.panel});
document.getElementById('aboutClose').onclick=document.getElementById('aboutOverlay').onclick=function(e){if(e.target===this||e.target.id==='aboutClose')document.getElementById('aboutOverlay').classList.remove('open')};
$('menuToggle').onclick = e => { e.stopPropagation(); if($('menuPanel').classList.contains('open'))closeMenu();else openMenu(); };
$('menuClose').onclick = closeMenu; $('menuBackdrop').onclick = closeMenu;
document.addEventListener('click', e => { if (!e.target.closest('.menu-panel') && !e.target.closest('.menu-toggle')) closeMenu(); });
document.addEventListener('keydown', event => { if (event.key === 'Escape') { closeLarge(); closeMenu(); } });

// --- Quick-tag mode ---
let quickTagPerson = null;
let quickTagCount = 0;
const quickTagPicker = createPersonPicker({
  container: $('quickTagPicker'),
  getNames: () => knownPeople,
  getAliasMap: () => knownAliasMap,
  placeholder: 'Choose a person',
  onChoose: name => {
    registerKnownPerson(name);
    quickTagPerson = name;
    $('quickTagHint').textContent = 'Click faces to tag as ' + name;
    $('quickTagCount').textContent = '';
  },
});

function enterQuickTag() {
  exitBulkSelect();
  quickTagPerson = null;
  quickTagCount = 0;
  quickTagPicker.reset();
  $('quickTagBar').hidden = false;
  $('quickTagHint').textContent = 'Choose a person, then click faces';
  $('quickTagCount').textContent = '';
  $('faceGrid').classList.add('quick-tag-active');
  $('quickTagBtn').textContent = 'Exit quick tag';
}

function exitQuickTag() {
  $('quickTagBar').hidden = true;
  $('faceGrid').classList.remove('quick-tag-active');
  $('quickTagBtn').textContent = 'Quick tag';
  quickTagPerson = null;
}

$('quickTagBtn').onclick = () => {
  if ($('faceGrid').classList.contains('quick-tag-active')) exitQuickTag();
  else enterQuickTag();
};

$('quickTagStop').onclick = exitQuickTag;

$('faceGrid').addEventListener('click', async event => {
  if (!$('faceGrid').classList.contains('quick-tag-active')) return;
  if (!quickTagPerson) return;
  const card = event.target.closest('.face-card');
  if (!card) return;
  event.preventDefault();
  event.stopPropagation();
  const faceId = Number(card.dataset.faceId);
  card.classList.add('tagged-flash');
  try {
    const result = await apiRetry('/api/faces/name', { face_id: faceId, name: quickTagPerson });
    removeCard(card);
    quickTagCount++;
    $('quickTagCount').textContent = quickTagCount + ' tagged';
    if (result.matches && result.matches.length) addMatchGroup(quickTagPerson, result.person_id, result.matches, result);
  } catch (error) {
    card.classList.remove('tagged-flash');
    const status = card.querySelector('.face-status');
    if (status) status.textContent = error.message;
  }
});

// --- Bulk select mode ---
const bulkSelected = new Set();

function enterBulkSelect() {
  exitQuickTag();
  bulkSelected.clear();
  $('bulkBar').hidden = false;
  $('faceGrid').classList.add('bulk-active');
  $('bulkSelectBtn').textContent = 'Exit select';
  updateBulkCount();
  document.querySelectorAll('.face-card .bulk-check').forEach(el => { el.textContent = ''; });
}

function exitBulkSelect() {
  bulkSelected.clear();
  $('bulkBar').hidden = true;
  $('faceGrid').classList.remove('bulk-active');
  $('bulkSelectBtn').textContent = 'Select';
  document.querySelectorAll('.face-card.bulk-selected').forEach(el => el.classList.remove('bulk-selected'));
}

function updateBulkCount() {
  $('bulkCount').textContent = bulkSelected.size + ' selected';
}

$('bulkSelectBtn').onclick = () => {
  if ($('faceGrid').classList.contains('bulk-active')) exitBulkSelect();
  else enterBulkSelect();
};

$('bulkClear').onclick = () => {
  bulkSelected.clear();
  document.querySelectorAll('.face-card.bulk-selected').forEach(el => el.classList.remove('bulk-selected'));
  document.querySelectorAll('.face-card .bulk-check').forEach(el => { el.textContent = ''; });
  updateBulkCount();
};

const bulkPicker = createPersonPicker({
  container: $('bulkPicker'),
  getNames: () => knownPeople,
  getAliasMap: () => knownAliasMap,
  placeholder: 'Assign to…',
  onChoose: async name => {
    if (!bulkSelected.size) return;
    registerKnownPerson(name);
    const ids = [...bulkSelected];
    bulkPicker.reset();
    $('bulkCount').textContent = 'Saving ' + ids.length + '…';
    try {
      for (const faceId of ids) {
        await apiRetry('/api/faces/name', { face_id: faceId, name });
        const card = $('faceGrid').querySelector(`[data-face-id="${faceId}"]`);
        if (card) removeCard(card);
      }
      bulkSelected.clear();
      updateBulkCount();
    } catch (error) {
      $('bulkCount').textContent = error.message;
    }
  },
});

$('faceGrid').addEventListener('click', event => {
  if (!$('faceGrid').classList.contains('bulk-active')) return;
  const card = event.target.closest('.face-card');
  if (!card) return;
  event.preventDefault();
  event.stopPropagation();
  const faceId = Number(card.dataset.faceId);
  const check = card.querySelector('.bulk-check');
  if (bulkSelected.has(faceId)) {
    bulkSelected.delete(faceId);
    card.classList.remove('bulk-selected');
    if (check) check.textContent = '';
  } else {
    bulkSelected.add(faceId);
    card.classList.add('bulk-selected');
    if (check) check.textContent = '✓';
  }
  updateBulkCount();
});

$('unskipAll').onclick = async () => {
  $('unskipAll').disabled = true;
  try {
    await api('/api/faces/unskip', {});
    skippedCount = 0;
    updateProgress();
    loadMore();
  } catch (error) {
    askNotice('Something went wrong', [error.message]);
  } finally {
    $('unskipAll').disabled = false;
  }
};
loadMore();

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
