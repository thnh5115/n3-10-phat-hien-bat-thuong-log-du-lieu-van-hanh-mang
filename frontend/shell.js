/* Shared navigation context validator & unified safe-text detail/evidence viewer. */
(function (root) {
  'use strict';

  const ALLOWED_SCOPES = new Set(['w08', 'custom']);
  const ALLOWED_DATASETS = new Set(['registered', 'controls']);
  const ALLOWED_STREAMS = new Set(['log', 'metric']);
  const ALLOWED_VIEWS = new Set(['records', 'detections', 'analysis', 'legacy']);
  const ALLOWED_DETECT_MODES = new Set(['point-rule', 'anomalies']);
  const ALLOWED_RUN_TABS = new Set(['replay', 'groups', 'lab', 'status']);
  const SAFE_SOURCE_ID_RE = /^[A-Za-z0-9._-]{1,128}$/;
  const SAFE_API_PATH_RE = /^\/(?:api\/(?:w08|schedule|custom-intake)\/|anomalies(?:\/|\?|$))[A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=%-]*$/;

  function isSafeSourceId(value) {
    if (typeof value !== 'string' || !SAFE_SOURCE_ID_RE.test(value)) return false;
    if (value === '.' || value === '..' || value.includes('..')) return false;
    return true;
  }

  function isSafeApiUrl(href) {
    if (typeof href !== 'string' || !href.startsWith('/') || href.startsWith('//')) return false;
    if (href.includes('..') || href.includes('\\')) return false;
    return SAFE_API_PATH_RE.test(href);
  }

  function parseExploreContext(search) {
    const params = new URLSearchParams(typeof search === 'string' ? search : '');
    const warnings = [];

    const rawScope = params.get('scope');
    let scope = 'w08';
    if (rawScope !== null) {
      if (ALLOWED_SCOPES.has(rawScope)) {
        scope = rawScope;
      } else {
        warnings.push('Tham số scope trên URL không hợp lệ; đã đưa về mặc định W08.');
      }
    }

    const rawDataset = params.get('dataset');
    let dataset = 'registered';
    if (rawDataset !== null) {
      if (ALLOWED_DATASETS.has(rawDataset)) {
        dataset = rawDataset;
      } else {
        warnings.push('Tham số dataset trên URL không hợp lệ; chỉ nhận registered hoặc controls.');
      }
    }

    const rawStream = params.get('stream');
    const explicitStream = rawStream !== null && ALLOWED_STREAMS.has(rawStream);
    let stream = 'log';
    if (rawStream !== null) {
      if (ALLOWED_STREAMS.has(rawStream)) {
        stream = rawStream;
      } else {
        warnings.push('Tham số stream trên URL không hợp lệ; chỉ nhận log hoặc metric.');
      }
    }

    let sourceId = '';
    const rawSourceId = params.get('source_id');
    if (rawSourceId !== null && rawSourceId !== '') {
      if (isSafeSourceId(rawSourceId)) {
        sourceId = rawSourceId;
      } else {
        warnings.push('Đã từ chối source_id không an toàn trên URL.');
        if (scope === 'custom') {
          return {
            scope: 'custom',
            dataset: 'registered',
            sourceId: '',
            invalidCustomSource: true,
            stream,
            explicitStream,
            view: 'records',
            detectMode: 'point-rule',
            warnings,
          };
        }
      }
    }

    const rawView = params.get('view');
    let view = scope === 'w08' && dataset === 'controls' ? 'detections' : 'records';
    if (rawView !== null) {
      if (ALLOWED_VIEWS.has(rawView)) {
        view = rawView;
      } else {
        warnings.push('Tham số view trên URL không hợp lệ; đã chuyển về chế độ mặc định.');
      }
    }

    if (view === 'analysis' && scope !== 'custom') {
      warnings.push('Phân tích ML khám phá chỉ áp dụng cho nguồn tùy chỉnh; W08 giữ phương pháp hiện có.');
      view = dataset === 'controls' ? 'detections' : 'records';
    }

    const rawDetect = params.get('detect_mode');
    let detectMode = 'point-rule';
    if (rawDetect !== null && ALLOWED_DETECT_MODES.has(rawDetect)) {
      detectMode = dataset === 'controls' ? 'point-rule' : rawDetect;
    }

    for (const forbidden of ['file', 'path', 'file_path', 'token', 'secret', 'password', 'key', 'ca_file']) {
      if (params.has(forbidden)) {
        warnings.push(`Đã bỏ qua tham số không được phép trên URL (${forbidden}).`);
      }
    }

    return {
      scope,
      dataset: scope === 'w08' ? dataset : 'registered',
      sourceId,
      invalidCustomSource: scope === 'custom' && !sourceId,
      stream,
      explicitStream,
      view,
      detectMode,
      warnings,
    };
  }

  function buildExploreUrl(ctx) {
    const params = new URLSearchParams();
    const scope = ALLOWED_SCOPES.has(ctx?.scope) ? ctx.scope : 'w08';
    const stream = ALLOWED_STREAMS.has(ctx?.stream) ? ctx.stream : 'log';
    const view = ALLOWED_VIEWS.has(ctx?.view) ? ctx.view : 'records';

    if (view === 'legacy') {
      params.set('view', 'legacy');
      params.set('stream', stream);
      return '/?' + params.toString();
    }

    params.set('scope', scope);
    if (scope === 'custom') {
      if (ctx?.sourceId && isSafeSourceId(ctx.sourceId)) {
        params.set('source_id', ctx.sourceId);
      }
    } else {
      const ds = ALLOWED_DATASETS.has(ctx?.dataset) ? ctx.dataset : 'registered';
      params.set('dataset', ds);
      if (view === 'detections' && ds === 'registered' && ctx?.detectMode === 'anomalies') {
        params.set('detect_mode', 'anomalies');
      }
    }
    params.set('stream', stream);
    params.set('view', scope !== 'custom' && view === 'analysis' ? 'records' : view);
    return '/?' + params.toString();
  }

  function parseScheduleContext(search) {
    const params = new URLSearchParams(typeof search === 'string' ? search : '');
    const rawTab = params.get('tab');
    const tab = ALLOWED_RUN_TABS.has(rawTab) ? rawTab : 'replay';
    const rawDataset = params.get('dataset');
    const dataset = ALLOWED_DATASETS.has(rawDataset) ? rawDataset : 'registered';
    return { tab, dataset };
  }

  function buildScheduleUrl({ tab = 'replay', dataset } = {}) {
    const params = new URLSearchParams();
    params.set('tab', ALLOWED_RUN_TABS.has(tab) ? tab : 'replay');
    if (dataset && ALLOWED_DATASETS.has(dataset)) {
      params.set('dataset', dataset);
    }
    return '/schedule?' + params.toString();
  }

  let toastTimer = null;
  function toast(message, mode = 'info') {
    if (typeof document === 'undefined') return;
    let box = document.getElementById('app-toast');
    if (!box) {
      box = document.createElement('div');
      box.id = 'app-toast';
      box.setAttribute('role', 'status');
      box.setAttribute('aria-live', 'polite');
      document.body.append(box);
    }
    box.textContent = String(message || '');
    box.dataset.mode = mode;
    box.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      box.hidden = true;
    }, 5500);
  }

  /* Unified Evidence / JSON / HTTP Viewer across all 3 pages */
  let evidenceTurn = 0;
  let evidenceAbort = null;
  let lastTrigger = null;

  function ensureEvidenceDialog() {
    if (typeof document === 'undefined') return null;
    let dlg = document.getElementById('shared-evidence-dialog');
    if (dlg) return dlg;

    dlg = document.createElement('dialog');
    dlg.id = 'shared-evidence-dialog';
    dlg.className = 'shell-dialog';
    dlg.setAttribute('aria-labelledby', 'shared-evidence-title');

    const inner = document.createElement('div');
    inner.className = 'dialog-inner';

    const head = document.createElement('div');
    head.className = 'dialog-heading';
    const headLeft = document.createElement('div');
    const eyebrow = document.createElement('p');
    eyebrow.className = 'eyebrow';
    eyebrow.id = 'shared-evidence-scope';
    eyebrow.textContent = 'BẰNG CHỨNG & PHẢN HỒI JSON';
    const title = document.createElement('h2');
    title.id = 'shared-evidence-title';
    title.textContent = 'Chi tiết bằng chứng đã khử nhạy cảm';
    headLeft.append(eyebrow, title);

    const closeTop = document.createElement('button');
    closeTop.type = 'button';
    closeTop.className = 'btn';
    closeTop.setAttribute('aria-label', 'Đóng hộp thoại bằng chứng');
    closeTop.textContent = '×';
    head.append(headLeft, closeTop);

    const statusLine = document.createElement('p');
    statusLine.id = 'evidence-http-status';
    statusLine.className = 'badge muted';
    statusLine.setAttribute('role', 'status');
    statusLine.setAttribute('aria-live', 'polite');
    statusLine.textContent = 'Chờ dữ liệu…';

    const note = document.createElement('p');
    note.className = 'lead';
    note.textContent = 'Bản ghi chỉ đọc đã khử nhạy cảm (trạng thái HTTP từ fetch ứng dụng, không thay DevTools Network).';

    const pre = document.createElement('pre');
    pre.id = 'evidence-json-preview';
    pre.className = 'code-block';
    pre.textContent = '';

    const actions = document.createElement('div');
    actions.className = 'dialog-actions';
    const rawLink = document.createElement('a');
    rawLink.id = 'evidence-raw-link';
    rawLink.className = 'btn';
    rawLink.target = '_blank';
    rawLink.rel = 'noopener';
    rawLink.textContent = 'Mở JSON gốc ở tab mới ↗';
    rawLink.hidden = true;

    const closeBtn = document.createElement('button');
    closeBtn.type = 'button';
    closeBtn.id = 'evidence-close-btn';
    closeBtn.className = 'btn-primary';
    closeBtn.textContent = 'Đóng xem trước';
    actions.append(rawLink, closeBtn);

    const closeDialog = () => {
      evidenceAbort?.abort();
      if (typeof dlg.close === 'function' && dlg.open) {
        dlg.close();
      } else {
        dlg.removeAttribute('open');
        dlg.hidden = true;
      }
      if (lastTrigger && typeof lastTrigger.focus === 'function') {
        lastTrigger.focus();
      }
    };
    closeTop.addEventListener('click', closeDialog);
    closeBtn.addEventListener('click', closeDialog);
    dlg.addEventListener('close', () => {
      if (lastTrigger && typeof lastTrigger.focus === 'function') {
        lastTrigger.focus();
      }
    });

    inner.append(head, statusLine, note, pre, actions);
    dlg.append(inner);
    document.body.append(dlg);
    return dlg;
  }

  async function openEvidenceModal({ title, scopeLabel, url, data, httpStatus, trigger } = {}) {
    const dlg = ensureEvidenceDialog();
    if (!dlg) return;
    lastTrigger = trigger || document.activeElement;
    const myTurn = ++evidenceTurn;
    evidenceAbort?.abort();

    const titleEl = document.getElementById('shared-evidence-title');
    const scopeEl = document.getElementById('shared-evidence-scope');
    const statusEl = document.getElementById('evidence-http-status');
    const preEl = document.getElementById('evidence-json-preview');
    const rawEl = document.getElementById('evidence-raw-link');

    titleEl.textContent = title || 'Chi tiết bằng chứng & JSON';
    scopeEl.textContent = scopeLabel || 'BẰNG CHỨNG CHỈ ĐỌC';
    preEl.textContent = '';

    const safeUrl = url && isSafeApiUrl(url) ? url : null;
    if (safeUrl) {
      rawEl.href = safeUrl;
      rawEl.hidden = false;
    } else {
      rawEl.removeAttribute('href');
      rawEl.hidden = true;
    }

    dlg.hidden = false;
    if (typeof dlg.showModal === 'function') {
      if (!dlg.open) dlg.showModal();
    } else {
      dlg.setAttribute('open', '');
    }

    if (safeUrl && data === undefined) {
      evidenceAbort = new AbortController();
      statusEl.className = 'badge muted';
      statusEl.textContent = `Đang tải từ ${safeUrl} …`;
      try {
        const res = await fetch(safeUrl, {
          signal: evidenceAbort.signal,
          headers: { Accept: 'application/json' },
          credentials: 'same-origin',
        });
        const text = await res.text();
        if (myTurn !== evidenceTurn) return;
        statusEl.className = res.ok ? 'badge' : 'badge danger';
        statusEl.textContent = `HTTP ${res.status} ${res.ok ? 'OK' : 'ERROR'} · GET ${safeUrl}`;
        try {
          preEl.textContent = JSON.stringify(JSON.parse(text), null, 2);
        } catch {
          preEl.textContent = text;
        }
      } catch (err) {
        if (err?.name === 'AbortError' || myTurn !== evidenceTurn) return;
        statusEl.className = 'badge danger';
        statusEl.textContent = `Lỗi kết nối: ${err.message}`;
        preEl.textContent = 'Không tải được phản hồi từ máy chủ.';
      }
      return;
    }

    statusEl.className = 'badge';
    statusEl.textContent = httpStatus
      ? `${httpStatus}${safeUrl ? ' · ' + safeUrl : ''}`
      : safeUrl
        ? `Dữ liệu đã xác minh · ${safeUrl}`
        : 'Dữ liệu đã xác minh trong phiên hiện tại';
    preEl.textContent = typeof data === 'string' ? data : JSON.stringify(data ?? {}, null, 2);
  }

  function wireGlobalEvidenceLinks() {
    if (typeof document === 'undefined') return;
    document.addEventListener('click', (ev) => {
      if (ev.defaultPrevented || ev.button !== 0 || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) return;
      const anchor = ev.target?.closest
        ? ev.target.closest('a[href*="/api/schedule/v1/record/"], a[href*="/api/schedule/v1/lab/records/"], [data-evidence-url]')
        : null;
      if (!anchor || anchor.id === 'evidence-raw-link' || anchor.target === '_blank') return;
      const href = anchor.getAttribute('data-evidence-url') || anchor.getAttribute('href');
      if (!isSafeApiUrl(href)) return;
      ev.preventDefault();
      openEvidenceModal({
        title: anchor.getAttribute('data-evidence-title') || 'Bằng chứng bản ghi từ API',
        scopeLabel: anchor.getAttribute('data-evidence-scope') || 'BẰNG CHỨNG HỆ THỐNG',
        url: href,
        trigger: anchor,
      });
    });
  }

  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', wireGlobalEvidenceLinks);
    } else {
      wireGlobalEvidenceLinks();
    }
  }

  const exported = {
    isSafeSourceId,
    isSafeApiUrl,
    parseExploreContext,
    buildExploreUrl,
    parseScheduleContext,
    buildScheduleUrl,
    toast,
    openEvidenceModal,
  };

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = exported;
  }
  if (root) {
    root.N310Shell = exported;
  }
})(typeof window === 'undefined' ? null : window);
