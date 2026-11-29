(function(){
  var saved = localStorage.getItem('ll-theme');
  if (saved === 'light' || saved === 'dark') {
    document.documentElement.setAttribute('data-theme', saved);
  }

  function current() {
    var attr = document.documentElement.getAttribute('data-theme');
    if (attr === 'light' || attr === 'dark') return attr;
    return window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
  }

  function toggle() {
    var next = current() === 'dark' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
    localStorage.setItem('ll-theme', next);
    updateButtons();
  }

  function updateButtons() {
    var isDark = current() === 'dark';
    document.querySelectorAll('.theme-toggle').forEach(function(btn) {
      btn.textContent = isDark ? '☀' : '🌙';
      btn.setAttribute('aria-label', isDark ? 'Switch to light mode' : 'Switch to dark mode');
      btn.title = isDark ? 'Light mode' : 'Dark mode';
    });
  }

  document.addEventListener('DOMContentLoaded', function() {
    document.querySelectorAll('.theme-toggle').forEach(function(btn) {
      btn.addEventListener('click', toggle);
    });
    updateButtons();
  });

  window.matchMedia('(prefers-color-scheme: light)').addEventListener('change', function() {
    if (!localStorage.getItem('ll-theme')) updateButtons();
  });
})();

function copyDiagnostics() {
  fetch('/api/diagnostics')
    .then(function(r) { return r.json(); })
    .then(function(d) {
      var lines = [];
      lines.push('LensLedger v' + d.app_version);
      lines.push('Browser    : ' + navigator.userAgent);
      lines.push('Platform   : ' + (navigator.platform || 'unknown'));
      lines.push('Database   : schema v' + d.schema_version + ' (current: v' + d.current_schema + ')');
      lines.push('Integrity  : ' + d.integrity);
      lines.push('DB size    : ' + (d.database_bytes / 1048576).toFixed(1) + ' MB');
      var c = d.counts;
      lines.push('Assets     : ' + c.assets + ' (' + c.metadata_ready + ' scanned, ' + c.cloud_only + ' cloud-only)');
      lines.push('OCR        : ' + c.ocr_complete + ' scanned, ' + c.ocr_with_text + ' with text, ' + c.ocr_errors + ' errors');
      lines.push('Faces      : ' + c.unidentified_faces + ' unidentified, ' + c.face_scan_errors + ' scan errors');
      lines.push('Semantic   : ' + c.semantic_indexed + ' indexed, ' + c.semantic_remaining + ' remaining');
      if (d.last_scan) {
        lines.push('Last scan  : ' + d.last_scan.finished_at + ' (' + d.last_scan.scanned + ' scanned, ' + d.last_scan.errors + ' errors)');
      }
      var text = lines.join('\n');
      navigator.clipboard.writeText(text).then(function() {
        var t = document.getElementById('toast');
        if (t) { t.textContent = 'Diagnostics copied to clipboard'; t.style.display = 'block'; setTimeout(function() { t.style.display = 'none'; }, 3000); }
      });
    })
    .catch(function() {
      var t = document.getElementById('toast');
      if (t) { t.textContent = 'Could not fetch diagnostics'; t.style.display = 'block'; setTimeout(function() { t.style.display = 'none'; }, 3000); }
    });
}

function reportIssue() {
  var toast = document.getElementById('toast');
  function showToast(msg) {
    if (toast) { toast.textContent = msg; toast.style.display = 'block'; setTimeout(function() { toast.style.display = 'none'; }, 3000); }
  }
  Promise.all([
    fetch('/api/diagnostics').then(function(r) { return r.json(); }),
    fetch('/api/log/recent').then(function(r) { return r.json(); })
  ]).then(function(results) {
    var d = results[0];
    var logData = results[1];
    var diag = [];
    diag.push('LensLedger v' + d.app_version);
    diag.push('Browser    : ' + navigator.userAgent);
    diag.push('Platform   : ' + (navigator.platform || 'unknown'));
    diag.push('Database   : schema v' + d.schema_version + ' (current: v' + d.current_schema + ')');
    diag.push('Integrity  : ' + d.integrity);
    diag.push('DB size    : ' + (d.database_bytes / 1048576).toFixed(1) + ' MB');
    var c = d.counts;
    diag.push('Assets     : ' + c.assets + ' (' + c.metadata_ready + ' scanned, ' + c.cloud_only + ' cloud-only)');
    diag.push('OCR        : ' + c.ocr_complete + ' scanned, ' + c.ocr_with_text + ' with text, ' + c.ocr_errors + ' errors');
    diag.push('Faces      : ' + c.unidentified_faces + ' unidentified, ' + c.face_scan_errors + ' scan errors');
    diag.push('Semantic   : ' + c.semantic_indexed + ' indexed, ' + c.semantic_remaining + ' remaining');
    if (d.last_scan) {
      diag.push('Last scan  : ' + d.last_scan.finished_at + ' (' + d.last_scan.scanned + ' scanned, ' + d.last_scan.errors + ' errors)');
    }
    var body = '## What happened?\n\nDescribe what you were doing and what went wrong.\n\n';
    body += '## Steps to reproduce\n\n1. \n2. \n3. \n\n';
    body += '## Diagnostics\n\n```\n' + diag.join('\n') + '\n```\n\n';
    if (logData.lines && logData.lines.length > 0) {
      var recent = logData.lines.slice(-50);
      body += '## Recent log\n\n```\n' + recent.join('\n') + '\n```\n';
    }
    var url = 'https://github.com/WeirDave/LensLedger/issues/new?'
      + 'title=' + encodeURIComponent('Bug: ')
      + '&body=' + encodeURIComponent(body);
    if (url.length > 8000) {
      var trimmed = logData.lines.slice(-20);
      body = '## What happened?\n\nDescribe what you were doing and what went wrong.\n\n';
      body += '## Steps to reproduce\n\n1. \n2. \n3. \n\n';
      body += '## Diagnostics\n\n```\n' + diag.join('\n') + '\n```\n\n';
      body += '## Recent log\n\n```\n' + trimmed.join('\n') + '\n```\n';
      url = 'https://github.com/WeirDave/LensLedger/issues/new?'
        + 'title=' + encodeURIComponent('Bug: ')
        + '&body=' + encodeURIComponent(body);
    }
    window.open(url, '_blank', 'noopener');
  }).catch(function() {
    showToast('Could not gather diagnostics');
  });
}

// Wired here rather than with an onclick attribute: the page's Content
// Security Policy allows only script files, so inline handlers never run.
function restartServer(stopRunning) {
  var csrf = '';
  try { csrf = JSON.parse(document.body.getAttribute('data-ll') || '{}').csrf || ''; } catch (e) {}
  var notice = document.getElementById('restartNotice');
  if (!notice) {
    notice = document.createElement('div');
    notice.id = 'restartNotice';
    notice.className = 'restart-notice';
    document.body.prepend(notice);
  }
  function say(text, offerStop) {
    notice.textContent = text;
    notice.hidden = false;
    if (offerStop) {
      var stop = document.createElement('button');
      stop.type = 'button';
      stop.className = 'restart-notice-stop';
      stop.textContent = 'Stop and restart';
      stop.addEventListener('click', function() { restartServer(true); });
      notice.append(' ', stop);
    }
  }
  function proceed() {
  fetch('/api/version', { cache: 'no-store' }).then(function(r) { return r.json(); }).then(function(before) {
    say(stopRunning ? 'Stopping the running job, then restarting LensLedger…' : 'Restarting LensLedger…');
    return fetch('/api/restart', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ csrf: csrf, stop_running: !!stopRunning })
    }).then(function(r) {
      if (r.ok) return before.startedAt;
      return r.json().catch(function() { return {}; }).then(function(d) {
        var error = new Error(d.error || 'LensLedger could not restart.');
        error.running = !!(d.running_jobs && d.running_jobs.length);
        throw error;
      });
    });
  }).then(function(oldStarted) {
    var deadline = Date.now() + 30000;
    (function poll() {
      if (Date.now() > deadline) { say('LensLedger did not come back. Start it again with Start LensLedger.cmd.'); return; }
      fetch('/api/version', { cache: 'no-store' }).then(function(r) { return r.json(); }).then(function(j) {
        if (j && j.startedAt && j.startedAt !== oldStarted) setTimeout(function() { location.reload(); }, 200);
        else setTimeout(poll, 500);
      }).catch(function() { setTimeout(poll, 700); });
    })();
  }).catch(function(error) { say(error.message, error.running); });
  }
  var approved = stopRunning ? Promise.resolve(true)
    : askConfirm('Restart LensLedger now?', ['The server stops and starts again, and this page reloads when it is back.'], 'Restart', false);
  approved.then(function(ok) { if (ok) proceed(); });
}

document.addEventListener('DOMContentLoaded', function() {
  var item = document.getElementById('restartServerMenu');
  if (item) item.addEventListener('click', function() { restartServer(false); });
  // Looked up when clicked, so a page that defines its own copyDiagnostics
  // (the Dev tools page) is the one that runs there.
  var report = document.getElementById('reportIssueMenu');
  if (report) report.addEventListener('click', function() { reportIssue(); });
  var diagnostics = document.getElementById('copyDiagnosticsMenu');
  if (diagnostics) diagnostics.addEventListener('click', function() { copyDiagnostics(); });
});

(function(){
  document.addEventListener('DOMContentLoaded', function() {
    var panel = document.getElementById('menuPanel');
    var toggle = document.getElementById('menuToggle');
    if (!panel || !toggle) return;
    toggle.setAttribute('aria-controls', 'menuPanel');
    var wasOpen = false;
    function sync() {
      var open = panel.classList.contains('open');
      panel.inert = !open;
      toggle.setAttribute('aria-expanded', String(open));
      if (open && !wasOpen) {
        var first = panel.querySelector('.menu-close-btn') || panel.querySelector('a, button');
        if (first) first.focus();
      } else if (!open && wasOpen && panel.contains(document.activeElement)) {
        toggle.focus();
      }
      wasOpen = open;
    }
    new MutationObserver(sync).observe(panel, {attributes: true, attributeFilter: ['class']});
    sync();
  });
})();

// A badge beside the version says when photos could not be written
// automatically, whichever page is open, and leads to the list of them.
(function() {
  document.addEventListener('DOMContentLoaded', function() {
    var pill = document.querySelector('header .version');
    if (!pill || !document.getElementById('menuPanel')) return;
    var badge = null;

    function show(count) {
      if (!count) {
        if (badge) { badge.remove(); badge = null; }
        return;
      }
      if (!badge) {
        badge = document.createElement('a');
        badge.className = 'unwritten-badge';
        badge.href = '/publish#notWritten';
        pill.before(badge);
      }
      badge.textContent = count.toLocaleString() + ' not written';
      badge.title = (count === 1 ? '1 photo' : count.toLocaleString() + ' photos')
        + ' could not be written. Click to see why';
    }

    function check() {
      if (document.hidden) return;
      fetch('/api/write-queue/status', { cache: 'no-store' })
        .then(function(r) { return r.json(); })
        .then(function(s) { show(s.failed || 0); })
        .catch(function() {});
    }

    check();
    setInterval(check, 10000);
    document.addEventListener('visibilitychange', check);
  });
})();

// The version badge in the page header doubles as the update button: a click
// opens the updates panel and runs a check, whether or not a newer release is
// already known. A green dot marks a newer release or a pending restart. No
// double-click binding: the panel's backdrop covers the badge after the first
// click, so a second click would close the panel again. The panel itself lives
// on the home page, so every other page navigates there.
(function() {
  document.addEventListener('DOMContentLoaded', function() {
    var pill = document.querySelector('header .version');
    if (!pill || !document.getElementById('menuPanel')) return;
    pill.setAttribute('role', 'button');
    pill.tabIndex = 0;
    pill.title = 'Check for updates';

    function openUpdates() {
      if (typeof openMenuPanel === 'function') {
        openMenuPanel('update', { check: true });
      } else {
        window.location = '/?panel=update&check=1';
      }
    }

    pill.addEventListener('click', openUpdates);
    pill.addEventListener('keydown', function(e) {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openUpdates(); }
    });

    function showDot(title) {
      pill.classList.add('update-available');
      pill.title = title;
    }

    function watch(attempt) {
      fetch('/api/update/status').then(function(r) { return r.json(); }).then(function(s) {
        // A pending restart is known from the files on disk, so it does not wait
        // for the release check, and it comes before any newer release.
        var checking = s.state === 'checking' && !s.restart_ready;
        pill.classList.toggle('update-checking', checking);
        if (s.restart_ready) {
          showDot('Restart needed to run v' + s.on_disk_version + '. Click to restart');
        } else if (s.state === 'available' && s.release) {
          showDot('Update available: v' + s.release.version + '. Click to install');
        } else if (checking && attempt < 20) {
          setTimeout(function() { watch(attempt + 1); }, 700);
        }
      }).catch(function() {});
    }
    setTimeout(function() { watch(0); }, 100);
  });
})();
