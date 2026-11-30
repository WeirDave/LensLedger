const LL = JSON.parse(document.body.dataset.ll);
const csrf = LL.csrf;
const $ = id => document.getElementById(id);

async function api(path, payload) {
  const response = await fetch(path, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...payload, csrf }),
  });
  const data = await response.json();
  if (!response.ok) throw Object.assign(new Error(data.error || 'Request failed'), { data });
  return data;
}

function metric(label, value, onClick, tip) {
  const box = document.createElement(onClick ? 'button' : 'div');
  if (onClick) { box.type = 'button'; box.onclick = onClick; }
  if (tip) box.title = tip;
  const strong = document.createElement('strong');
  strong.textContent = Number(value || 0).toLocaleString();
  const span = document.createElement('span');
  span.textContent = label;
  box.append(strong, span);
  return box;
}

function elapsedText(startedAt) {
  if (!startedAt) return '';
  const seconds = Math.max(0, Math.floor((Date.now() - new Date(startedAt).getTime()) / 1000));
  const minutes = Math.floor(seconds / 60);
  const hours = Math.floor(minutes / 60);
  if (hours > 0) return `${hours}h ${minutes % 60}m ${seconds % 60}s elapsed`;
  return minutes > 0 ? `${minutes}m ${seconds % 60}s elapsed` : `${seconds}s elapsed`;
}

function formatDuration(ms) {
  const totalSeconds = Math.max(0, Math.round(ms / 1000));
  const minutes = Math.floor(totalSeconds / 60);
  const hours = Math.floor(minutes / 60);
  if (hours > 0) return `${hours}h ${minutes % 60}m`;
  if (minutes > 0) return `${minutes}m ${totalSeconds % 60}s`;
  return `${totalSeconds}s`;
}

function progressSuffix(done, total, startedAt) {
  if (!total) return '';
  const pct = Math.min(100, Math.round((done / total) * 100));
  const elapsedMs = startedAt ? Date.now() - new Date(startedAt).getTime() : 0;
  let eta = '';
  if (done > 0 && done < total && elapsedMs > 3000) {
    const remainingMs = (elapsedMs / done) * (total - done);
    eta = ` · ~${formatDuration(remainingMs)} remaining`;
  }
  return ` · ${pct}%${eta}`;
}

function setBar(id, done, total) {
  const wrap = $(id + 'Wrap');
  wrap.classList.remove('indeterminate');
  if (!total) { wrap.hidden = true; return; }
  wrap.hidden = false;
  $(id).style.width = Math.max(0, Math.min(100, Math.round((done / total) * 100))) + '%';
}

function setSpinner(id, active) {
  $(id).classList.toggle('active', !!active);
}

function closeHelp() {
  document.querySelectorAll('.help-popover.open').forEach(el => el.classList.remove('open'));
}

function openScanModal(title, node) {
  $('scanModalTitle').textContent = title;
  $('scanModalBody').replaceChildren(node);
  $('scanModalBackdrop').classList.add('open');
}

const ERROR_HINTS = [
  { pattern: /AggregateException|Exception calling.*Wait/i, hint: 'Windows could not decode this image for text recognition. The photo itself is fine — it just uses an encoding the OCR engine cannot read. No action needed.' },
  { pattern: /MaxImageDimension|image.*too.*large/i, hint: 'This image is larger than the OCR engine supports. LensLedger normally scales these down automatically — if you see this, the fallback also failed. The photo is fine; OCR just cannot process it.' },
  { pattern: /timed?\s*out|timeout/i, hint: 'OCR took too long on this image and was skipped. This can happen with very large or complex files. The photo is not affected.' },
  { pattern: /access.*denied|permission/i, hint: 'LensLedger could not open this file. It may be locked by another program, or the file permissions may need adjusting.' },
  { pattern: /not.*found|no.*such.*file/i, hint: 'The file was moved or deleted since the last scan. Run a new scan to update the inventory.' },
  { pattern: /corrupt|invalid.*data|bad.*image/i, hint: 'The image file appears to be damaged. The photo may need to be restored from a backup.' },
  { pattern: /out.*of.*memory|insufficient.*memory/i, hint: 'Your computer ran out of memory processing this image. Closing other applications and retrying may help.' },
  { pattern: /face.*detect|mediapipe|onnx/i, hint: 'The face-detection model could not process this image. The photo is fine — this particular file just could not be analyzed for faces.' },
];

function explainError(errorText) {
  for (const { pattern, hint } of ERROR_HINTS) {
    if (pattern.test(errorText)) return hint;
  }
  return null;
}

function errorListNode(errors) {
  const wrapper = document.createElement('div');
  wrapper.className = 'error-list-wrapper';
  const box = document.createElement('div');
  box.className = 'error-list';
  if (!errors.length) {
    const empty = document.createElement('p');
    empty.className = 'error-empty';
    empty.textContent = 'No errors on record.';
    box.append(empty);
    wrapper.append(box);
    return wrapper;
  }
  errors.forEach(({ path, full_path, error }) => {
    const row = document.createElement('div');
    row.className = 'error-row';
    const displayPath = full_path || path;
    const fileName = displayPath.split(/[\\/]/).pop() || displayPath;

    const pathEl = document.createElement('div');
    pathEl.className = 'error-path';
    pathEl.textContent = displayPath;

    const toolbar = document.createElement('div');
    toolbar.className = 'error-toolbar';
    const copyPathBtn = document.createElement('button');
    copyPathBtn.type = 'button';
    copyPathBtn.className = 'error-btn';
    copyPathBtn.textContent = 'Copy filename';
    copyPathBtn.title = 'Copy filename to clipboard (paste into Explorer search after Open folder)';
    copyPathBtn.onclick = () => {
      navigator.clipboard.writeText(fileName).then(() => {
        copyPathBtn.textContent = 'Copied!';
        setTimeout(() => { copyPathBtn.textContent = 'Copy filename'; }, 1500);
      });
    };
    const openBtn = document.createElement('button');
    openBtn.type = 'button';
    openBtn.className = 'error-btn';
    openBtn.textContent = 'Open folder';
    openBtn.title = 'Open the containing folder';
    openBtn.onclick = () => {
      api('/api/reveal-path', { path }).catch(() => {});
    };
    toolbar.append(copyPathBtn, openBtn);

    const msgEl = document.createElement('pre');
    msgEl.className = 'error-detail';
    msgEl.textContent = error.replaceAll('\\\\', '\\');

    const hint = explainError(error);
    row.append(pathEl, toolbar, msgEl);
    if (hint) {
      const hintEl = document.createElement('div');
      hintEl.className = 'error-hint';
      hintEl.textContent = hint;
      row.append(hintEl);
    }
    box.append(row);
  });
  wrapper.append(box);

  const footer = document.createElement('div');
  footer.className = 'error-modal-footer';
  const copyBtn = document.createElement('button');
  copyBtn.type = 'button';
  copyBtn.className = 'secondary';
  copyBtn.textContent = 'Copy all to clipboard';
  copyBtn.onclick = () => {
    const text = errors.map(e => `${e.full_path || e.path}\n  ${e.error}`).join('\n\n');
    navigator.clipboard.writeText(text).then(() => {
      copyBtn.textContent = 'Copied!';
      setTimeout(() => { copyBtn.textContent = 'Copy all to clipboard'; }, 2000);
    });
  };
  footer.append(copyBtn);
  wrapper.append(footer);
  return wrapper;
}

async function showScanErrors(endpoint, title) {
  openScanModal(title, Object.assign(document.createElement('p'), { className: 'error-empty', textContent: 'Loading…' }));
  try {
    const data = await fetch(endpoint).then(r => r.json());
    openScanModal(title, errorListNode(data.errors || []));
  } catch (error) {
    openScanModal(title, Object.assign(document.createElement('p'), { className: 'error-empty', textContent: error.message }));
  }
}

function renderLiveFailures(metricsId, failures) {
  const host = $(metricsId);
  if (!host) return;
  const existing = host.parentElement.querySelector('.live-failures');
  if (existing) existing.remove();
  if (!failures || !failures.length) return;
  const box = document.createElement('div');
  box.className = 'live-failures';
  const heading = document.createElement('p');
  heading.className = 'live-failures-heading';
  heading.textContent = failures.length === 1
    ? '1 photo could not be read:'
    : `${failures.length.toLocaleString()} photos could not be read:`;
  box.append(heading);
  failures.slice(-5).forEach(({ path, error }) => {
    const row = document.createElement('p');
    row.className = 'live-failure-row';
    const name = document.createElement('strong');
    name.textContent = path;
    const why = document.createElement('span');
    why.textContent = ' — ' + (error || 'no reason recorded');
    row.append(name, why);
    box.append(row);
  });
  host.parentElement.insertBefore(box, host.nextSibling);
}

async function refreshPhotoBackups() {
  if (!$('photoBackupMetrics')) return;
  backupsAt = Date.now();
  let info;
  try { info = await fetch('/api/photo-backups/status').then(r => r.json()); }
  catch { return; }

  $('photoBackupMetrics').replaceChildren(
    metric('Safety copies', info.count, null, 'One copy of each photo written, kept so the change can be undone'),
    metric('Space used', 0, null, 'Total size of the safety copies on disk'),
    metric('Free on disk', 0, null, 'Space still free where the safety copies are kept'),
  );
  // The size figures are text, not counts, so write them after the fact.
  const boxes = $('photoBackupMetrics').children;
  if (boxes[1]) boxes[1].querySelector('strong').textContent = info.human;
  if (boxes[2]) boxes[2].querySelector('strong').textContent = info.free_human;

  const warn = $('interruptedWrites');
  const interrupted = info.interrupted || [];
  if (!interrupted.length) {
    warn.hidden = true;
    warn.replaceChildren();
  } else {
    warn.hidden = false;
    const heading = document.createElement('p');
    heading.className = 'interrupted-heading';
    heading.textContent = interrupted.length === 1
      ? 'One photo was being written when LensLedger stopped:'
      : `${interrupted.length.toLocaleString()} photos were being written when LensLedger stopped:`;
    const explain = document.createElement('p');
    explain.className = 'interrupted-explain';
    explain.textContent = 'Each photo is written in a single step, so it is either fully written or '
      + 'still as it was. Keeping them as they are is usually right. Put back the originals to undo '
      + 'these writes from the safety copies taken just before them.';
    const list = document.createElement('ul');
    interrupted.slice(0, 20).forEach(item => {
      const row = document.createElement('li');
      const name = document.createElement('strong');
      name.textContent = item.path;
      row.append(name);
      if (!item.backup_exists) {
        const state = document.createElement('span');
        state.textContent = ' — no safety copy remains for this one.';
        row.append(state);
      }
      list.append(row);
    });
    if (interrupted.length > 20) {
      const more = document.createElement('li');
      more.textContent = `and ${(interrupted.length - 20).toLocaleString()} more`;
      list.append(more);
    }
    const actions = document.createElement('div');
    actions.className = 'interrupted-actions';
    const keep = document.createElement('button');
    keep.type = 'button';
    keep.textContent = 'Keep the photos as they are';
    const restore = document.createElement('button');
    restore.type = 'button';
    restore.className = 'secondary';
    restore.textContent = 'Put back the originals';
    const status = document.createElement('span');
    const settle = async action => {
      if (action === 'restore' && !await askConfirm('Put back the originals?', [`Put back the originals of ${interrupted.length.toLocaleString()} photos from their safety copies?`], 'Put back originals', false)) return;
      keep.disabled = restore.disabled = true;
      status.textContent = action === 'restore' ? 'Putting back the originals…' : 'Saving…';
      try {
        const result = await api('/api/publish/interrupted', { action });
        await refreshPhotoBackups();
        $('photoBackupStatus').textContent = result.message;
      } catch (error) {
        status.textContent = error.message;
        keep.disabled = restore.disabled = false;
      }
    };
    keep.onclick = () => settle('keep');
    restore.onclick = () => settle('restore');
    actions.append(keep, restore, status);
    warn.replaceChildren(heading, explain, list, actions);
  }
}

async function clearPhotoBackups(scope, button) {
  const status = $('photoBackupStatus');
  button.disabled = true;
  status.textContent = 'Clearing…';
  try {
    const result = await api('/api/photo-backups/clear', { scope });
    status.textContent = result.message;
    await refreshPhotoBackups();
  } catch (error) {
    status.textContent = error.message;
  }
  button.disabled = false;
}


// One polling loop for the whole page. Every action button calls refresh() to
// update straight away; that must reschedule the loop, not start another one.
const POLL_ACTIVE_MS = 700, POLL_IDLE_MS = 4000, POLL_HIDDEN_MS = 15000;
const DIAGNOSTICS_ACTIVE_MS = 5000, DIAGNOSTICS_IDLE_MS = 30000, BACKUPS_MS = 30000;
let pollTimer = null, pollInFlight = false, pollQueued = false;
let diagnosticsCache = null, diagnosticsAt = 0, diagnosticsWhileActive = false, backupsAt = 0;

// Database health and the library counts are the costly part of a poll, so
// they are refetched less often than the live scan states, and once more as
// soon as a scan finishes so the final counts show.
async function currentDiagnostics(active) {
  const maxAge = active ? DIAGNOSTICS_ACTIVE_MS : DIAGNOSTICS_IDLE_MS;
  const justFinished = diagnosticsWhileActive && !active;
  if (!diagnosticsCache || justFinished || Date.now() - diagnosticsAt > maxAge) {
    diagnosticsCache = await fetch('/api/diagnostics').then(r => r.json());
    diagnosticsAt = Date.now();
  }
  diagnosticsWhileActive = active;
  return diagnosticsCache;
}

async function refresh() {
  if (pollInFlight) { pollQueued = true; return; }
  clearTimeout(pollTimer);
  pollInFlight = true;
  let delay;
  try { delay = await pollOnce(); }
  finally { pollInFlight = false; }
  if (pollQueued) { pollQueued = false; delay = Math.min(delay, POLL_ACTIVE_MS); }
  pollTimer = setTimeout(refresh, document.hidden ? Math.max(delay, POLL_HIDDEN_MS) : delay);
}

document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });

async function pollOnce() {
  try {
    const [locationStatus, ocr, semantic, faceScan, scanAll] = await Promise.all([
      fetch('/api/library/status').then(r => r.json()),
      fetch('/api/ocr/status').then(r => r.json()),
      fetch('/api/semantic/status').then(r => r.json()),
      fetch('/api/faces/status').then(r => r.json()),
      fetch('/api/scan-all/status').then(r => r.json()),
    ]);
    const diagnostics = await currentDiagnostics(
      scanAll.state === 'running' || locationStatus.state === 'scanning' || ocr.state === 'running'
      || semantic.state === 'running' || faceScan.state === 'running');
    const scanAllRunning = scanAll.state === 'running';
    const STEP_LABELS = { location: 'photo locations', ocr: 'OCR', semantic: 'meaning search', face: 'face detection' };
    const scanAllSteps = ['location', ...(ocr.available === false ? [] : ['ocr']), ...(semantic.installed ? ['semantic'] : []), ...(faceScan.installed ? ['face'] : [])];
    const scanAllStepIndex = scanAllSteps.indexOf(scanAll.step) + 1;
    $('scanAllMessage').textContent = scanAllRunning
      ? `Step ${scanAllStepIndex} of ${scanAllSteps.length}: running ${STEP_LABELS[scanAll.step] || '…'}…`
      : (scanAll.message || 'Not run yet — runs every scan below, back to back.');
    $('startScanAll').disabled = scanAllRunning;
    if (!scanAllRunning) $('startScanAll').textContent = 'Run all scans';
    $('pauseScanAll').disabled = !scanAllRunning;
    setSpinner('scanAllSpinner', scanAllRunning);
    let scanAllStepFraction = 0;
    let stepDone = 0, stepTotal = 0, stepStartedAt = null;
    if (scanAll.step === 'ocr') { stepDone = ocr.attempted; stepTotal = ocr.total; stepStartedAt = ocr.started_at; }
    else if (scanAll.step === 'semantic') { stepDone = semantic.indexed_this_pass; stepTotal = semantic.total; stepStartedAt = semantic.started_at; }
    else if (scanAll.step === 'face') { stepDone = faceScan.processed; stepTotal = faceScan.total; stepStartedAt = faceScan.started_at; }
    if (stepTotal) scanAllStepFraction = stepDone / stepTotal;
    $('scanAllElapsed').textContent = scanAllRunning
      ? elapsedText(scanAll.started_at) + ` · step ${scanAllStepIndex} of ${scanAllSteps.length}` + progressSuffix(stepDone, stepTotal, stepStartedAt)
      : '';
    setBar('scanAllBar', scanAllRunning ? (scanAllStepIndex - 1 + scanAllStepFraction) : 0, scanAllRunning ? scanAllSteps.length : 0);
    const c = diagnostics.counts || {};
    $('healthSummary').replaceChildren(
      metric('Library files', c.assets, null, 'Total photos and videos in your library'),
      metric('Mapped photos', c.mapped, c.mapped ? () => { window.location.href = '/map'; } : null, 'Photos with GPS coordinates — click to view on the map'),
      metric('People to review', c.people_pending, c.people_pending ? () => { window.location.href = '/people/review'; } : null, 'People with suggested matches waiting for you to confirm or reject — click to review them'),
      metric('Unidentified faces', c.unidentified_faces, c.unidentified_faces ? () => { window.location.href = '/people'; } : null, 'Detected faces that haven\'t been given a name yet'),
      metric('OCR complete', c.ocr_complete, null, 'Photos scanned for visible text (signs, documents, screens, etc.)'),
      metric('Meaning indexed', c.semantic_indexed, null, 'Photos indexed for meaning search — lets you search by describing what\'s in the photo'),
      metric('Review Bin', c.review_bin, c.review_bin ? () => { window.location.href = '/?panel=trash'; } : null, 'Photos you\'ve moved to the Review Bin, not yet permanently deleted — click to restore or delete them'),
    );
    $('cloudScope').textContent = c.cloud_only
      ? `Scans below only cover the ${Number(c.metadata_ready || 0).toLocaleString()} of ${Number(c.assets || 0).toLocaleString()} files already downloaded to this computer. The other ${Number(c.cloud_only).toLocaleString()} are cloud-only placeholders (OneDrive/Dropbox files not yet synced locally) — LensLedger never opens those automatically, since doing so would silently trigger a large download. "Complete" below means complete for the downloaded files, not your whole library.`
      : '';
    $('healthPaths').replaceChildren(
      Object.assign(document.createElement('div'), { textContent: 'Database health: ' + diagnostics.integrity + ' · schema ' + diagnostics.schema_version + '/' + diagnostics.current_schema + ' · ' + (diagnostics.database_bytes / 1048576).toFixed(1) + ' MB' }),
      Object.assign(document.createElement('div'), { textContent: 'Library: ' + diagnostics.library }),
      Object.assign(document.createElement('div'), { textContent: 'Database: ' + diagnostics.database }),
    );

    // Photo locations (reuses the general incremental library scan)
    const locationScanning = locationStatus.state === 'scanning';
    $('locationMessage').textContent = locationStatus.message || 'Not run yet — click below to find GPS coordinates in your photos.';
    const locationErrorCount = Math.max(c.scan_errors || 0, locationStatus.errors || 0);
    $('locationMetrics').replaceChildren(
      metric('Scanned', locationStatus.scanned), metric('Changed', locationStatus.changed),
      metric('Unchanged', locationStatus.unchanged),
      metric('Errors', locationErrorCount, locationErrorCount ? () => showScanErrors('/api/library/errors', 'Photo location scan errors') : null),
    );
    $('startLocation').disabled = locationScanning || scanAllRunning;
    $('pauseLocation').disabled = !locationScanning || scanAllRunning;
    setSpinner('locationSpinner', locationScanning);
    const locationTotal = locationStatus.total_estimate || 0;
    $('locationElapsed').textContent = locationScanning
      ? elapsedText(locationStatus.started_at) + progressSuffix(locationStatus.scanned, locationTotal, locationStatus.started_at)
      : '';
    if (locationTotal) setBar('locationBar', locationStatus.scanned, locationScanning ? locationTotal : 0);
    else { $('locationBarWrap').classList.toggle('indeterminate', locationScanning); $('locationBarWrap').hidden = !locationScanning; }

    // OCR
    const ocrUnavailable = ocr.available === false;
    $('ocrMetrics').hidden = ocrUnavailable;
    $('ocrActions').hidden = ocrUnavailable;
    $('ocrMessage').textContent = ocrUnavailable
      ? 'Text recognition uses the built-in Windows OCR engine, so it is only available on Windows. Everything else on this page works here, and Run all scans skips this step.'
      : ocr.message || 'OCR has not run in this session.';
    const ocrErrorCount = Math.max(c.ocr_errors || 0, ocr.errors || 0);
    $('ocrMetrics').replaceChildren(
      metric('Remaining', c.ocr_pending), metric('This pass', ocr.attempted),
      metric('Text found', ocr.with_text),
      metric('Errors', ocrErrorCount, ocrErrorCount ? () => showScanErrors('/api/ocr/errors', 'OCR errors') : null),
    );
    const ocrRunning = ocr.state === 'running';
    $('startOcr').disabled = ocrRunning || scanAllRunning;
    $('pauseOcr').disabled = !ocrRunning || scanAllRunning;
    setSpinner('ocrSpinner', ocrRunning);
    $('ocrElapsed').textContent = ocrRunning
      ? elapsedText(ocr.started_at) + progressSuffix(ocr.attempted, ocr.total, ocr.started_at) : '';
    setBar('ocrBar', ocr.attempted, ocrRunning ? ocr.total : 0);

    // Meaning search
    const semanticInstall = semantic.install || {};
    const semanticInstalling = semanticInstall.state === 'installing';
    $('semanticInstallActions').hidden = !!semantic.installed;
    $('semanticBuildActions').hidden = !semantic.installed;
    if (!semantic.installed) {
      $('semanticMessage').textContent = semanticInstalling ? semanticInstall.message
        : (semanticInstall.state === 'error' ? semanticInstall.message
          : 'Not set up yet — click below to install the local meaning-search model software (a large one-time download).');
      $('installSemantic').disabled = semanticInstalling || scanAllRunning;
      $('semanticMetrics').replaceChildren();
      $('semanticBarWrap').hidden = !semanticInstalling;
      $('semanticBarWrap').classList.toggle('indeterminate', semanticInstalling);
    } else {
      $('semanticMessage').textContent = (semantic.message || 'Ready. Build the index below to make your photos searchable by meaning.')
        + (semantic.device_summary ? ' ' + semantic.device_summary : '');
      const semanticErrorCount = Math.max(semantic.failed || 0, semantic.errors || 0);
      const semanticMissing = semantic.missing || 0;
      $('semanticMetrics').replaceChildren(
        metric('Indexed', semantic.indexed), metric('Remaining', semantic.remaining),
        metric('Missing', semanticMissing, semanticMissing ? () => showScanErrors('/api/semantic/errors', 'Photos missing meaning data') : null,
          'Photos with no meaning data at all — use "Fill in missing" to index them'),
        metric('This pass', semantic.indexed_this_pass),
        metric('Errors', semanticErrorCount, semanticErrorCount ? () => showScanErrors('/api/semantic/errors', 'Meaning search errors') : null),
      );
    }
    const semanticRunning = semantic.state === 'running';
    $('startSemantic').disabled = semanticRunning || scanAllRunning;
    $('fillSemantic').disabled = semanticRunning || scanAllRunning;
    $('rescanSemantic').disabled = semanticRunning || scanAllRunning;
    $('pauseSemantic').disabled = !semanticRunning || scanAllRunning;
    $('useGpu').hidden = !semantic.gpu_switch_available;
    $('useGpu').disabled = semanticRunning || scanAllRunning;
    setSpinner('semanticSpinner', semanticRunning || semanticInstalling);
    $('semanticElapsed').textContent = semanticInstalling ? elapsedText(semanticInstall.started_at)
      : (semanticRunning
        ? elapsedText(semantic.started_at) + progressSuffix(semantic.indexed_this_pass, semantic.total, semantic.started_at)
        : '');
    if (!semanticInstalling) setBar('semanticBar', semantic.indexed_this_pass, semanticRunning ? semantic.total : 0);
    renderLiveFailures('semanticMetrics', semantic.failures);
    if (Date.now() - backupsAt > BACKUPS_MS) refreshPhotoBackups();

    // Face detection
    const faceInstall = faceScan.install || {};
    const faceInstalling = faceInstall.state === 'installing';
    $('faceInstallActions').hidden = !!faceScan.installed;
    $('faceScanActions').hidden = !faceScan.installed;
    if (!faceScan.installed) {
      $('faceScanMessage').textContent = faceInstalling ? faceInstall.message
        : (faceInstall.state === 'error' ? faceInstall.message
          : 'Not set up yet — use the link below to install face detection from Settings.');
      $('faceScanMetrics').replaceChildren();
      $('faceScanBarWrap').hidden = !faceInstalling;
      $('faceScanBarWrap').classList.toggle('indeterminate', faceInstalling);
    } else {
      $('faceScanMessage').textContent = (faceScan.message || 'Ready. Scan for faces below to find people in photos LensLedger has not looked at yet.')
        + (faceScan.device_summary ? ' ' + faceScan.device_summary : '');
      const faceErrorCount = Math.max(c.face_scan_errors || 0, faceScan.errors || 0);
      $('faceScanMetrics').replaceChildren(
        metric('Faces found', faceScan.faces_found, faceScan.faces_found ? () => { window.location.href = '/people'; } : null),
        metric('Remaining photos', faceScan.remaining),
        metric('This pass', faceScan.processed),
        metric('Errors', faceErrorCount, faceErrorCount ? () => showScanErrors('/api/faces/errors', 'Face detection errors') : null),
      );
    }
    const faceScanRunning = faceScan.state === 'running';
    $('startFaceScan').disabled = faceScanRunning || scanAllRunning;
    $('rescanFaces').disabled = faceScanRunning || scanAllRunning;
    $('useGpuFaces').hidden = !faceScan.gpu_switch_available;
    $('useGpuFaces').disabled = faceScanRunning || scanAllRunning;
    $('pauseFaceScan').disabled = !faceScanRunning || scanAllRunning;
    setSpinner('faceScanSpinner', faceScanRunning || faceInstalling);
    $('faceScanElapsed').textContent = faceInstalling ? elapsedText(faceInstall.started_at)
      : (faceScanRunning
        ? elapsedText(faceScan.started_at) + progressSuffix(faceScan.processed, faceScan.total, faceScan.started_at)
        : '');
    if (!faceInstalling) setBar('faceScanBar', faceScan.processed, faceScanRunning ? faceScan.total : 0);

    const anyActive = locationScanning || ocrRunning || semanticRunning || semanticInstalling || faceScanRunning || faceInstalling || scanAllRunning;
    return anyActive ? POLL_ACTIVE_MS : POLL_IDLE_MS;
  } catch (error) {
    $('ocrMessage').textContent = error.message;
    return POLL_IDLE_MS;
  }
}

$('startScanAll').onclick = async () => {
  $('startScanAll').disabled = true;
  $('startScanAll').textContent = 'Starting scan...';
  try { await api('/api/scan-all/start', {}); refresh(); }
  catch (error) { $('scanAllMessage').textContent = error.message; $('startScanAll').disabled = false; $('startScanAll').textContent = 'Start Scan All'; }
};

$('pauseScanAll').onclick = async () => {
  try { await api('/api/scan-all/cancel', {}); $('scanAllMessage').textContent = 'Stopping after the current step…'; }
  catch (error) { $('scanAllMessage').textContent = error.message; }
};

$('startLocation').onclick = async () => {
  $('startLocation').disabled = true;
  try { await api('/api/library/open', { path: LL.currentLibrary }); refresh(); }
  catch (error) { $('locationMessage').textContent = error.message; $('startLocation').disabled = false; }
};
$('pauseLocation').onclick = async () => {
  try { await api('/api/library/cancel', {}); $('locationMessage').textContent = 'Pausing after the current file…'; }
  catch (error) { $('locationMessage').textContent = error.message; }
};

$('startOcr').onclick = async () => {
  const rescan = $('ocrRescan').checked;
  if (rescan && !await askConfirm('Read every photo again?', ['Read every photo again, including ones already done?', 'This can take a long time on a large library.'], 'Read again', false)) return;
  $('startOcr').disabled = true;
  try { await api('/api/ocr/start', { since: $('ocrSince').value, workers: 4, rescan }); refresh(); }
  catch (error) { $('ocrMessage').textContent = error.message; $('startOcr').disabled = false; }
};
$('pauseOcr').onclick = async () => {
  try { await api('/api/ocr/cancel', {}); $('ocrMessage').textContent = 'Pausing after active images finish…'; }
  catch (error) { $('ocrMessage').textContent = error.message; }
};

async function startSemantic(mode, button) {
  button.disabled = true;
  try { await api('/api/semantic/start', { mode }); refresh(); }
  catch (error) { $('semanticMessage').textContent = error.message; button.disabled = false; }
}
$('startSemantic').onclick = () => startSemantic('new', $('startSemantic'));
$('fillSemantic').onclick = () => startSemantic('missing', $('fillSemantic'));
$('rescanSemantic').onclick = async () => {
  if (!await askConfirm('Read every photo again?', ['Read every photo again from scratch, including ones already indexed?', 'This can take a long time on a large library.'], 'Read again', false)) return;
  startSemantic('all', $('rescanSemantic'));
};
async function useGraphicsCard(button, message, parts, details) {
  if (!await askConfirm('Use your graphics card?', details, 'Restart and download', false)) return;
  button.disabled = true;
  try {
    try { await api('/api/semantic/gpu-setup', { parts }); }
    catch (error) {
      const jobs = error.data && error.data.running_jobs;
      if (!(jobs && jobs.length) || !await askConfirm('LensLedger is busy', ['LensLedger is still busy with ' + jobs.join(' and ') + '.', ...(error.data.warnings || []), 'Stop it at its next safe point and continue?'], 'Stop and continue', false)) throw error;
      await api('/api/semantic/gpu-setup', { parts, stop_running: true });
    }
    message.textContent = 'Restarting to download graphics-card support. LensLedger reopens when it is done…';
  }
  catch (error) { message.textContent = error.message; button.disabled = false; }
}
$('useGpu').onclick = () => useGraphicsCard($('useGpu'), $('semanticMessage'), ['torch'], ['LensLedger will restart and download the PyTorch build that can use your NVIDIA graphics card (about 2.5 GB).', 'The terminal window shows the download, and LensLedger reopens when it is done. Photos already indexed stay indexed.']);
$('useGpuFaces').onclick = () => useGraphicsCard($('useGpuFaces'), $('faceScanMessage'), ['faces'], ['LensLedger will restart and switch face detection to the graphics-card runtime (a few hundred MB, more if PyTorch is not set up for your card).', 'The terminal window shows the download, and LensLedger reopens when it is done. Faces already found stay as they are.']);
$('pauseSemantic').onclick = async () => {
  try { await api('/api/semantic/cancel', {}); $('semanticMessage').textContent = 'Pausing after the active image batch…'; }
  catch (error) { $('semanticMessage').textContent = error.message; }
};

// Face detection install moved to Settings page
async function startFaceScan(mode, button) {
  button.disabled = true;
  try { await api('/api/faces/start', { mode }); refresh(); }
  catch (error) { $('faceScanMessage').textContent = error.message; button.disabled = false; }
}
$('startFaceScan').onclick = () => startFaceScan('new', $('startFaceScan'));
$('rescanFaces').onclick = async () => {
  if (!await askConfirm('Scan every photo again?', ['Look for faces in every photo again, including ones already scanned?', 'Faces already found, and the names given to them, are kept; only faces missed before are added.', 'This can take a long time on a large library.'], 'Scan again', false)) return;
  startFaceScan('all', $('rescanFaces'));
};
$('pauseFaceScan').onclick = async () => {
  try { await api('/api/faces/cancel', {}); $('faceScanMessage').textContent = 'Pausing after the active photo finishes…'; }
  catch (error) { $('faceScanMessage').textContent = error.message; }
};

$('backupDatabase').onclick = async () => {
  $('backupDatabase').disabled = true;
  $('backupStatus').textContent = 'Creating verified backup…';
  try { const result = await api('/api/database/backup', {}); $('backupStatus').textContent = 'Saved ' + result.path; }
  catch (error) { $('backupStatus').textContent = error.message; }
  finally { $('backupDatabase').disabled = false; }
};

document.querySelectorAll('[data-help]').forEach(button => button.onclick = e => {
  e.stopPropagation();
  const target = $(button.dataset.help);
  const opening = !target.classList.contains('open');
  closeHelp();
  if (opening) target.classList.add('open');
});
$('scanModalClose').onclick = () => $('scanModalBackdrop').classList.remove('open');
$('scanModalBackdrop').onclick = e => { if (e.target === $('scanModalBackdrop')) $('scanModalBackdrop').classList.remove('open'); };
document.addEventListener('click', e => {
  if (!e.target.closest('.help-popover') && !e.target.closest('.info-button')) closeHelp();
});
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') { $('scanModalBackdrop').classList.remove('open'); closeHelp(); closeMenu(); }
});

function openMenu(){$('menuPanel').classList.add('open');$('menuBackdrop').classList.add('open')}function closeMenu(){$('menuPanel').classList.remove('open');$('menuBackdrop').classList.remove('open')}
document.querySelectorAll('[data-panel]').forEach(b=>b.onclick=()=>{closeMenu();if(b.dataset.panel==='about'){const o=document.getElementById('aboutOverlay');if(o)o.classList.add('open')}else window.location='/?panel='+b.dataset.panel});
document.getElementById('aboutClose').onclick=document.getElementById('aboutOverlay').onclick=function(e){if(e.target===this||e.target.id==='aboutClose')document.getElementById('aboutOverlay').classList.remove('open')};
$('menuToggle').onclick = e => { e.stopPropagation(); if($('menuPanel').classList.contains('open'))closeMenu();else openMenu(); };
$('menuClose').onclick = closeMenu; $('menuBackdrop').onclick = closeMenu;
document.addEventListener('click', e => { if (!e.target.closest('.menu-panel') && !e.target.closest('.menu-toggle')) closeMenu(); });

refresh();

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

if ($('prunePhotoBackups')) {
  $('prunePhotoBackups').onclick = () => clearPhotoBackups('retention', $('prunePhotoBackups'));
}
if ($('clearPhotoBackups')) {
  $('clearPhotoBackups').onclick = async () => {
    if (!await askConfirm('Delete every safety copy?', ['Writes already made to your photos can no longer be undone afterwards. Your photos themselves are not touched.'], 'Delete safety copies')) return;
    clearPhotoBackups('all', $('clearPhotoBackups'));
  };
}
