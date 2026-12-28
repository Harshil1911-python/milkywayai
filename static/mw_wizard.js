/* Milkyway Add-Memory wizard: SuperMemory-style import + stages */
(function () {
  function ready(fn) {
    if (document.readyState !== 'loading') fn();
    else document.addEventListener('DOMContentLoaded', fn);
  }
  ready(function () {
    var form = document.getElementById('memWizardForm');
    if (!form) return;
    var importPanel = form.querySelector('.mw-import-panel');
    var contentField = document.getElementById('mwContent');
    var fileInput = document.getElementById('mwFileInput');

    if (importPanel) {
      importPanel.innerHTML =
        '<p class="mw-hint" style="font-size:0.85rem;color:var(--text-muted);margin:0 0 10px">' +
        'Paste text or a link, or drop files (PDF, PNG, JPG, code, TXT…). Use + to attach, then Extract.' +
        '</p>' +
        '<div id="mwDropzone" class="mw-dropzone" style="border:1px dashed var(--border-strong,#334155);border-radius:12px;padding:16px;background:color-mix(in srgb,var(--bg-muted) 80%,transparent)">' +
        '<div style="font-weight:600;margin-bottom:4px">Drop files, or paste a link or text</div>' +
        '<div style="font-size:0.78rem;color:var(--text-muted);margin-bottom:10px">TXT · MD · PDF · PNG · JPG · code · URL</div>' +
        '<div id="mwContentHost"></div>' +
        '<div style="display:flex;gap:10px;align-items:center;margin-top:12px">' +
        '<button type="button" id="mwPlusBtn" title="Add files" style="width:40px;height:40px;border-radius:10px;border:1px solid var(--border);background:var(--bg-elevated);color:var(--text);font-size:1.4rem;cursor:pointer">+</button>' +
        '<button type="button" class="btn-primary" id="mwExtractBtn2">Extract</button>' +
        '<span id="mwFileName2" style="font-size:0.8rem;color:var(--text-muted)"></span>' +
        '</div>' +
        '<p id="mwFetchStatus2" hidden style="font-size:0.85rem;margin-top:8px"></p>' +
        '</div>' +
        '<div id="mwProgress" hidden style="margin-top:14px;border:1px solid var(--border);border-radius:12px;padding:16px">' +
        '<strong>Importing…</strong>' +
        '<ul id="mwStages" style="list-style:none;padding:0;margin:12px 0">' +
        '<li data-s="extracting">● Extracting</li>' +
        '<li data-s="chunking">○ Chunking</li>' +
        '<li data-s="embedding">○ Embedding</li>' +
        '<li data-s="indexing">○ Indexing</li>' +
        '</ul>' +
        '<p id="mwProgressDetail" style="font-size:0.85rem;color:var(--text-muted)"></p>' +
        '</div>';

      if (contentField) {
        var host = document.getElementById('mwContentHost');
        if (host) {
          contentField.rows = 6;
          contentField.placeholder = 'Paste text or links here…';
          contentField.style.width = '100%';
          host.appendChild(contentField);
        }
      }
      if (fileInput) {
        fileInput.accept = '.pdf,.txt,.md,.csv,.json,.html,.htm,.png,.jpg,.jpeg,.webp,.gif,.py,.js,.ts,.java,.go,.rs,.cpp,.c,.css,.xml,.yaml,.yml,.docx';
        importPanel.appendChild(fileInput);
        fileInput.hidden = true;
      }
    }

    var plusBtn = document.getElementById('mwPlusBtn');
    var extract2 = document.getElementById('mwExtractBtn2');
    var fileName2 = document.getElementById('mwFileName2');
    var status2 = document.getElementById('mwFetchStatus2');
    var progress = document.getElementById('mwProgress');
    var dropzone = document.getElementById('mwDropzone');

    function showStatus(msg, err) {
      if (!status2) return;
      status2.hidden = !msg;
      status2.textContent = msg || '';
      status2.style.color = err ? '#ef4444' : 'var(--text-muted)';
    }
    function setStage(name) {
      var order = ['extracting', 'chunking', 'embedding', 'indexing'];
      var idx = order.indexOf(name);
      document.querySelectorAll('#mwStages li').forEach(function (li) {
        var s = li.getAttribute('data-s');
        var i = order.indexOf(s);
        var label = s.charAt(0).toUpperCase() + s.slice(1);
        if (i < idx) li.textContent = '✓ ' + label;
        else if (i === idx) li.textContent = '● ' + label;
        else li.textContent = '○ ' + label;
      });
    }
    function runStagesThen(cb) {
      if (progress) progress.hidden = false;
      setStage('extracting');
      setTimeout(function () {
        setStage('chunking');
        setTimeout(function () {
          setStage('embedding');
          setTimeout(function () {
            setStage('indexing');
            setTimeout(function () { if (cb) cb(); }, 300);
          }, 300);
        }, 300);
      }, 200);
    }

    function applyImport(data) {
      if (!data || !data.ok) {
        showStatus((data && data.error) || 'Import failed', true);
        if (progress) progress.hidden = true;
        return;
      }
      var text = data.content || '';
      var el = document.getElementById('mwContent');
      if (el) {
        var prev = (el.value || '').trim();
        el.value = prev ? prev + '\n\n' + text : text;
      }
      runStagesThen(function () {
        showStatus('Imported' + (data.chars ? ' (' + data.chars + ' chars, ' + (data.chunk_count || 0) + ' chunks)' : ''));
        var det = document.getElementById('mwProgressDetail');
        if (det) det.textContent = 'Done';
      });
    }

    function extractFiles(files) {
      if (!files || !files.length) return;
      if (progress) progress.hidden = false;
      setStage('extracting');
      var names = [];
      var chain = Promise.resolve();
      Array.prototype.forEach.call(files, function (file) {
        names.push(file.name);
        chain = chain.then(function () {
          showStatus('Extracting ' + file.name + '…');
          var fd = new FormData();
          fd.append('file', file);
          return fetch('/api/extract-file', { method: 'POST', credentials: 'same-origin', body: fd })
            .then(function (r) { return r.json(); })
            .then(applyImport);
        });
      });
      if (fileName2) fileName2.textContent = names.join(', ');
      chain.catch(function () {
        showStatus('Could not read file', true);
        if (progress) progress.hidden = true;
      });
    }

    function extractTextOrUrl() {
      var el = document.getElementById('mwContent');
      var raw = (el && el.value || '').trim();
      if (!raw) {
        showStatus('Paste text, a URL, or attach a file first', true);
        return;
      }
      var lines = raw.split(/\n+/).map(function (s) { return s.trim(); }).filter(Boolean);
      var allUrls = lines.length && lines.every(function (l) { return /^https?:\/\//i.test(l); });
      if (allUrls) {
        if (progress) progress.hidden = false;
        setStage('extracting');
        fetch('/api/fetch-url', {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ urls: lines, organize: true })
        }).then(function (r) { return r.json(); }).then(applyImport)
          .catch(function () { showStatus('Could not fetch URL', true); });
        return;
      }
      applyImport({ ok: true, content: raw, chars: raw.length, chunk_count: 0 });
    }

    if (plusBtn && fileInput) plusBtn.addEventListener('click', function () { fileInput.click(); });
    if (fileInput) fileInput.addEventListener('change', function () {
      if (fileInput.files && fileInput.files.length) extractFiles(fileInput.files);
    });
    if (extract2) extract2.addEventListener('click', function () {
      if (fileInput && fileInput.files && fileInput.files.length) extractFiles(fileInput.files);
      else extractTextOrUrl();
    });
    if (dropzone) {
      ['dragenter', 'dragover'].forEach(function (ev) {
        dropzone.addEventListener(ev, function (e) { e.preventDefault(); dropzone.style.borderColor = '#3b82f6'; });
      });
      ['dragleave', 'drop'].forEach(function (ev) {
        dropzone.addEventListener(ev, function (e) { e.preventDefault(); dropzone.style.borderColor = ''; });
      });
      dropzone.addEventListener('drop', function (e) {
        var files = e.dataTransfer && e.dataTransfer.files;
        if (files && files.length) extractFiles(files);
      });
    }
  });
})();
