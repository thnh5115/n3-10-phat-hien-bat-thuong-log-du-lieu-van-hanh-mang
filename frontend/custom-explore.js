/* Custom source Explorer & Exploratory ML controller on / (Khám phá & Phân tích). */
(() => {
  'use strict';
  const base = '/api/custom-intake/v1';
  const $ = (id) => document.getElementById(id);
  const Shell = typeof window !== 'undefined' ? window.N310Shell : null;

  const state = {
    active: false,
    sourceId: '',
    stream: 'log',
    view: 'records',
    capabilitiesLoaded: false,
    capabilitiesPromise: null,
    capabilitiesError: null,
    storageBackend: null,
    sources: [],
    cursors: [null],
    page: 0,
    filters: {},
    mlOffset: 0,
    mlLimit: 50,
    mlHasMore: false,
    listRequest: null,
    detailRequest: null,
    mlRequest: null,
    capRequest: null,
    sequence: 0,
    detailSequence: 0,
    mlSequence: 0,
    callbacks: null,
  };

  const display = (v) => (v === null || v === undefined || v === '' ? 'Chưa có dữ liệu' : String(v));
  const filterUI = typeof window !== 'undefined' ? window.N310Filters?.create({
    fields: { severity: 'cf-severity', metric_name: 'cf-metric-name', entity: 'cf-entity' },
    start: 'cf-start', end: 'cf-end', range: 'cf-time-range', note: 'cf-filter-note',
    onChange() { if (state.active && state.view !== 'analysis') applyCustomFiltersAndLoad(); },
  }) : null;

  function loadFilterChoices() {
    const params = new URLSearchParams({ stream: state.stream, source_id: state.sourceId });
    return filterUI?.load(`${base}/filter-options?${params}`, { stream: state.stream, source_id: state.sourceId });
  }

  function ruleLabel(rule) {
    if (rule?.flagged === true && rule?.scoreable !== false) {
      return { text: '● Cảnh báo luật', cls: 'flag' };
    }
    if (!rule || rule.scoreable === false || rule.flagged === null || rule.flagged === undefined) {
      return {
        text: `◌ Không đánh giá được${rule?.reason ? ` (${rule.reason})` : ''}`,
        cls: 'subtle',
      };
    }
    return { text: '○ Không có cờ', cls: 'ok-flag' };
  }

  function severityBadgeClass(sev) {
    const s = String(sev || '').toUpperCase();
    if (s === 'ERROR' || s === 'CRITICAL' || s === 'FATAL') return 'badge danger';
    if (s === 'WARN' || s === 'WARNING') return 'badge amber';
    return 'badge muted';
  }

  function node(tag, textContent, className) {
    const el = document.createElement(tag);
    if (textContent !== undefined && textContent !== '') el.textContent = String(textContent);
    if (className) el.className = className;
    return el;
  }

  function setStatus(id, textContent, mode = '') {
    const el = $(id);
    if (!el) return;
    el.textContent = textContent;
    el.dataset.mode = mode;
    if (id === 'custom-explorer-status' && $('custom-status-strip')) {
      $('custom-status-strip').hidden = mode === 'ready';
    }
    if (id === 'ml-status' && $('ml-status-strip')) {
      $('ml-status-strip').hidden = mode === 'done';
    }
    if (id === 'custom-detail-status' || id === 'ml-detail-status') {
      el.hidden = mode === 'ready';
    }
  }

  function addField(dl, label, val) {
    const row = node('div', '', 'field');
    row.append(node('dt', label), node('dd', display(val)));
    dl.append(row);
  }

  function renderEmptyDetail(targetId, titleText, bodyText) {
    const target = $(targetId);
    if (!target) return;
    target.replaceChildren();
    const wrap = node('div', '', 'empty-guidance');
    const icon = node('span', '↖', 'empty-icon');
    icon.setAttribute('aria-hidden', 'true');
    wrap.append(icon, node('h3', titleText), node('p', bodyText));
    target.append(wrap);
  }

  async function api(path, options = {}) {
    const res = await fetch(base + path, {
      credentials: 'same-origin',
      headers: { Accept: 'application/json', ...(options.headers || {}) },
      ...options,
    });
    let data;
    try {
      data = await res.json();
    } catch {
      throw new Error(`HTTP ${res.status} (phản hồi không phải JSON hợp lệ)`);
    }
    if (!res.ok) {
      const detail = typeof data?.detail === 'string' ? data.detail : `HTTP ${res.status}`;
      throw new Error(`HTTP ${res.status}: ${detail}`);
    }
    return data;
  }

  function populateCustomDropdown(selectedKey = '') {
    const group = $('custom-sources-optgroup');
    if (!group) return;
    group.replaceChildren();
    if (!state.sources.length) {
      const emptyOpt = node(
        'option',
        state.capabilitiesError
          ? 'Nguồn tùy chỉnh chưa bật hoặc kho tạm ngắt'
          : 'Chưa có nguồn tùy chỉnh — tải tệp ở Nguồn dữ liệu'
      );
      emptyOpt.value = '';
      emptyOpt.disabled = true;
      group.append(emptyOpt);
      return;
    }
    for (const src of state.sources) {
      const key = `custom:${src.stream}:${src.source_id}`;
      const opt = node(
        'option',
        `${src.source_id} (${src.stream.toUpperCase()} · ${src.count.toLocaleString('vi-VN')} dòng)`
      );
      opt.value = key;
      group.append(opt);
    }
    if (selectedKey && $('context-source')) {
      const hasOption = Array.from(group.children).some((o) => o.value === selectedKey);
      if (hasOption) {
        $('context-source').value = selectedKey;
      } else {
        const missingOpt = node('option', `${state.sourceId || 'nguồn'} (không khả dụng)`);
        missingOpt.value = selectedKey;
        missingOpt.disabled = true;
        group.append(missingOpt);
        $('context-source').value = selectedKey;
      }
    }
  }

  async function ensureCapabilities(force = false) {
    if (state.capabilitiesLoaded && !force) return;
    if (state.capabilitiesPromise && !force) return state.capabilitiesPromise;
    state.capRequest?.abort();
    state.capRequest = new AbortController();
    state.capabilitiesPromise = (async () => {
      try {
        const data = await api('/capabilities', { signal: state.capRequest.signal });
        state.sources = Array.isArray(data.sources) ? data.sources : [];
        state.storageBackend = data.storage_backend || null;
        state.capabilitiesError = null;
        state.capabilitiesLoaded = true;
        populateCustomDropdown();
      } catch (err) {
        if (err?.name === 'AbortError') return;
        state.sources = [];
        state.storageBackend = null;
        state.capabilitiesError = err.message || 'Không thể truy vấn capabilities';
        state.capabilitiesLoaded = true;
        populateCustomDropdown();
      } finally {
        state.capabilitiesPromise = null;
      }
    })();
    return state.capabilitiesPromise;
  }

  function clearFilters() {
    filterUI?.reset();
    for (const id of ['cf-start', 'cf-end', 'cf-keyword', 'cf-severity', 'cf-metric-name', 'cf-entity']) {
      if ($(id)) $(id).value = '';
    }
    if ($('cf-threshold')) $('cf-threshold').value = '100';
    if ($('cf-rule-only')) $('cf-rule-only').checked = false;
  }

  function deactivate() {
    filterUI?.cancel();
    state.active = false;
    state.sequence += 1;
    state.detailSequence += 1;
    state.mlSequence += 1;
    state.listRequest?.abort();
    state.detailRequest?.abort();
    state.mlRequest?.abort();
    if ($('custom-explorer-workspace')) $('custom-explorer-workspace').hidden = true;
    if ($('custom-ml-workspace')) $('custom-ml-workspace').hidden = true;
  }

  function validateTimeFilters(filters) {
    const aware = /^\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:\d\d)$/i;
    for (const key of ['start', 'end']) {
      if (filters[key] && (!aware.test(filters[key]) || !Number.isFinite(Date.parse(filters[key])))) {
        return `${key}: cần ISO 8601 có múi giờ rõ ràng.`;
      }
    }
    if (filters.start && filters.end && Date.parse(filters.start) >= Date.parse(filters.end)) {
      return 'Khoảng thời gian cần start trước end.';
    }
    return null;
  }

  function syncCustomStreamUI() {
    if ($('custom-tab-log')) $('custom-tab-log').setAttribute('aria-pressed', String(state.stream === 'log'));
    if ($('custom-tab-metric')) $('custom-tab-metric').setAttribute('aria-pressed', String(state.stream === 'metric'));
    document.querySelectorAll('.custom-log-only').forEach((el) => {
      el.hidden = state.stream !== 'log';
    });
    document.querySelectorAll('.custom-metric-only').forEach((el) => {
      el.hidden = state.stream !== 'metric';
    });
    if ($('custom-metric-table')) $('custom-metric-table').hidden = state.stream !== 'metric';
    if ($('custom-metric-chart')) $('custom-metric-chart').hidden = state.stream !== 'metric';
  }

  function readFilters() {
    const filters = {
      stream: state.stream,
      source_id: state.sourceId,
      limit: '20',
    };
    const fields = [
      ['start', 'cf-start'],
      ['end', 'cf-end'],
      ...(state.stream === 'log'
        ? [['keyword', 'cf-keyword'], ['severity', 'cf-severity']]
        : [['metric_name', 'cf-metric-name'], ['entity', 'cf-entity']]),
    ];
    for (const [param, id] of fields) {
      let val = $(id)?.value.trim();
      if ((param === 'start' || param === 'end') && typeof window !== 'undefined') {
        val = window.N310Filters?.utcValue(val) ?? val;
      }
      if (val) filters[param] = val;
    }
    if (state.view === 'detections' || $('cf-rule-only')?.checked) {
      filters.rule_only_flagged = 'true';
    }
    if (state.stream === 'metric' && $('cf-threshold')?.value.trim()) {
      filters.metric_threshold = $('cf-threshold').value.trim();
    }
    return filters;
  }

  function renderMeasurements(items, threshold) {
    const body = $('custom-metric-body');
    const chart = $('custom-metric-chart');
    body.replaceChildren();
    chart.replaceChildren();

    const numeric = items.filter((item) => typeof item.value === 'number' && Number.isFinite(item.value));
    const keys = new Set(
      numeric.map((item) => JSON.stringify([item.entity, item.metric_name, item.unit, item.event_time ? 'event' : 'source']))
    );
    const plot = keys.size === 1 && numeric.length > 0;
    const low = plot ? Math.min(...numeric.map((i) => i.value)) : 0;
    const high = plot ? Math.max(...numeric.map((i) => i.value)) : 0;

    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('viewBox', '0 0 600 185');
    svg.setAttribute('aria-hidden', 'true');

    if (plot && Number.isFinite(threshold) && threshold >= low && threshold <= high && high > low) {
      const ty = 160 - 140 * (threshold - low) / (high - low);
      const tline = document.createElementNS('http://www.w3.org/2000/svg', 'line');
      tline.setAttribute('class', 'threshold');
      tline.setAttribute('x1', '20');
      tline.setAttribute('x2', '580');
      tline.setAttribute('y1', String(ty));
      tline.setAttribute('y2', String(ty));
      svg.append(tline);
    }

    let previous = null;
    items.forEach((item, index) => {
      const tr = document.createElement('tr');
      const timeText = item.event_time || (item.source_time ? `${item.source_time} (chưa rõ múi giờ)` : 'Chưa có');
      for (const val of [
        timeText,
        display(item.entity),
        display(item.metric_name),
        item.value === null ? 'Thiếu giá trị (gap)' : String(item.value),
        display(item.unit),
        Array.isArray(item.quality_flags) && item.quality_flags.length ? item.quality_flags.join(', ') : '—',
      ]) {
        tr.append(node('td', val));
      }
      body.append(tr);

      const num = typeof item.value === 'number' && Number.isFinite(item.value) ? item.value : null;
      const current = !plot || num === null
        ? null
        : {
            x: 25 + index * Math.min(28, 540 / Math.max(items.length, 1)),
            y: 160 - 140 * (num - low) / (high - low || 1),
          };
      if (previous && current) {
        const line = document.createElementNS('http://www.w3.org/2000/svg', 'line');
        line.setAttribute('class', 'series');
        line.setAttribute('x1', String(previous.x));
        line.setAttribute('y1', String(previous.y));
        line.setAttribute('x2', String(current.x));
        line.setAttribute('y2', String(current.y));
        svg.append(line);
      }
      if (current) {
        const dot = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
        dot.setAttribute('cx', String(current.x));
        dot.setAttribute('cy', String(current.y));
        dot.setAttribute('r', '3.5');
        svg.append(dot);
      }
      previous = current;
    });

    if (plot) chart.append(svg);
    chart.append(
      node(
        'p',
        plot
          ? `Min ${low} · Max ${high} · Ngưỡng ≥ ${threshold} (ngắt đoạn tại gap, không gán 0).`
          : 'Lọc về 1 Entity + 1 Tên phép đo cùng đơn vị để vẽ đồ thị; xem bảng gốc bên dưới.',
        'notice'
      )
    );
  }

  async function openCustomDetail(item, button) {
    state.detailSequence += 1;
    const detailSeq = state.detailSequence;
    const seq = state.sequence;
    state.detailRequest?.abort();
    state.detailRequest = new AbortController();
    document.querySelectorAll('#custom-explorer-results .result-card').forEach((el) => el.setAttribute('aria-current', 'false'));
    button.setAttribute('aria-current', 'true');
    $('custom-explorer-detail').replaceChildren();
    setStatus('custom-detail-status', 'Đang nạp chi tiết…', 'loading');

    try {
      const params = new URLSearchParams();
      if (state.stream === 'metric' && state.filters.metric_threshold) {
        params.set('metric_threshold', state.filters.metric_threshold);
      }
      const query = params.toString() ? `?${params}` : '';
      const relPath = `/records/${encodeURIComponent(state.stream)}/${encodeURIComponent(item.record_id)}${query}`;
      const data = await api(relPath, { signal: state.detailRequest.signal });
      if (!state.active || seq !== state.sequence || detailSeq !== state.detailSequence) return;
      const rec = data.record;
      if (!rec || rec.source_id !== state.sourceId || rec.stream !== state.stream) {
        throw new Error('Chi tiết bản ghi không khớp nguồn tùy chỉnh đang chọn');
      }
      const target = $('custom-explorer-detail');
      target.replaceChildren();

      const isLog = rec.stream === 'log';
      const timeText = rec.event_time || (rec.source_time ? `${rec.source_time} (chưa rõ múi giờ)` : 'Chưa rõ thời gian');

      // Tier 1: Prominent message/metric value + core Vietnamese summary
      const hero = node('div', '', 'detail-hero');
      const heroHead = node('div', '', 'detail-hero-head');
      heroHead.append(
        node('span', isLog ? display(rec.severity) : 'METRIC', isLog ? severityBadgeClass(rec.severity) : 'badge'),
        node('span', timeText)
      );
      const mainText = isLog
        ? display(rec.message_redacted)
        : `${display(rec.metric_name)} = ${rec.value === null ? 'Thiếu giá trị (gap)' : rec.value} ${display(rec.unit)}`;
      hero.append(heroHead, node('p', mainText, 'detail-hero-main'));
      target.append(hero);

      const rule = rec.preview_rule;
      const summaryDl = node('dl', '', 'field-grid');
      addField(summaryDl, 'Nguồn', `${rec.source_id} (${rec.source_kind})`);
      addField(summaryDl, 'Dịch vụ / Máy chủ', `${display(rec.service)} / ${display(rec.host)}`);
      if (rule) {
        const thresh = Array.isArray(rule.threshold) ? rule.threshold.join(', ') : rule.threshold;
        addField(summaryDl, 'Kết quả luật', ruleLabel(rule).text);
        addField(summaryDl, 'Điều kiện luật', `${rule.feature} ${rule.comparator} ${thresh}`);
      }
      target.append(summaryDl);

      // Tier 2: Technical metadata tucked neatly inside <details>
      const tech = node('details', '', 'detail-tech');
      tech.append(node('summary', 'Thông tin kỹ thuật'));
      const techDl = node('dl', '', 'field-grid');
      [
        ['Mã bản ghi', rec.record_id],
        ['Vị trí dòng gốc', rec.source_locator],
        ['Kho & Chỉ mục', `${data.storage_backend} · ${data.index}`],
        ['Múi giờ', rec.timezone_status],
        ['Cờ chất lượng', Array.isArray(rec.quality_flags) && rec.quality_flags.length ? rec.quality_flags.join(', ') : 'Không có'],
        ['Mã băm tệp (SHA-256)', rec.source_file_sha256],
        ['Thời điểm nạp', rec.uploaded_at],
      ].forEach(([label, val]) => addField(techDl, label, val));
      tech.append(techDl);
      target.append(tech);

      if (Shell) {
        const bar = node('div', '', 'detail-actions');
        const btn = node('button', 'Mở bằng chứng & JSON', 'btn');
        btn.type = 'button';
        btn.addEventListener('click', () => {
          Shell.openEvidenceModal({
            title: `Bản ghi ${rec.record_id}`,
            scopeLabel: `NGUỒN TÙY CHỈNH · ${rec.source_id}`,
            url: base + relPath,
            data,
            httpStatus: 'HTTP 200 OK',
            trigger: btn,
          });
        });
        bar.append(btn);
        target.append(bar);
      }

      setStatus('custom-detail-status', 'Đã nạp.', 'ready');
    } catch (err) {
      if (err?.name === 'AbortError' || !state.active || seq !== state.sequence || detailSeq !== state.detailSequence) return;
      renderEmptyDetail('custom-explorer-detail', 'Không tải được chi tiết', 'Hãy chọn lại bản ghi hoặc kiểm tra kho lưu trữ.');
      setStatus('custom-detail-status', `Không nạp được chi tiết: ${err.message}`, 'error');
    }
  }

  async function loadCustomRecords() {
    if (!state.active || (state.view !== 'records' && state.view !== 'detections')) return;
    const timeErr = validateTimeFilters(state.filters);
    state.sequence += 1;
    state.detailSequence += 1;
    const seq = state.sequence;
    state.listRequest?.abort();
    state.detailRequest?.abort();

    $('custom-explorer-results').replaceChildren();
    renderEmptyDetail('custom-explorer-detail', 'Chọn một bản ghi', 'Nội dung chi tiết và nút mở JSON bằng chứng sẽ hiện tại đây.');
    $('custom-metric-body').replaceChildren();
    $('custom-metric-chart').replaceChildren();
    $('custom-explorer-count').textContent = '—';
    $('custom-page-info').textContent = 'Trang —';
    $('custom-page-next').disabled = true;
    $('custom-page-back').disabled = true;
    setStatus('custom-detail-status', 'Chọn một bản ghi.', 'ready');

    if (timeErr) {
      setStatus('custom-explorer-status', timeErr, 'error');
      state.callbacks?.updateSummary({ count: 'Lỗi bộ lọc thời gian' });
      return;
    }

    state.listRequest = new AbortController();
    setStatus('custom-explorer-status', `Đang nạp ${state.sourceId}…`, 'loading');
    const params = new URLSearchParams(state.filters);
    const cursor = state.cursors[state.page];
    if (cursor) params.set('cursor', cursor);

    try {
      const data = await api(`/records?${params}`, { signal: state.listRequest.signal });
      if (!state.active || seq !== state.sequence) return;
      const items = Array.isArray(data.items) ? data.items : [];
      const totalPages = Math.max(1, Math.ceil(data.total / 20));
      $('custom-page-info').textContent = `Trang ${state.page + 1} / ${totalPages}`;
      $('custom-explorer-count').textContent = `${items.length} / ${data.total}`;
      state.callbacks?.updateSummary({
        count: `${data.total.toLocaleString('vi-VN')} ${state.view === 'detections' ? 'cảnh báo luật' : 'bản ghi'}`,
        method: `IF / MAD / Rule · ${data.storage_backend}`,
      });
      if ($('storage-origin')) {
        $('storage-origin').textContent = `${data.storage_backend}`;
      }

      if (data.has_more) state.cursors[state.page + 1] = data.next_cursor;
      else state.cursors.length = state.page + 1;
      $('custom-page-next').disabled = !data.has_more;
      $('custom-page-back').disabled = state.page === 0;

      const frag = document.createDocumentFragment();
      for (const item of items) {
        const btn = node('button', '', 'result-card');
        btn.type = 'button';
        const timeStr = item.event_time || (item.source_time ? `${item.source_time} (chưa rõ múi giờ)` : 'Chưa rõ giờ');
        const primaryText = state.stream === 'log'
          ? display(item.message_redacted)
          : `${display(item.metric_name)}: ${item.value === null ? 'Thiếu giá trị (gap)' : item.value + ' ' + display(item.unit)}`;
        btn.append(node('span', primaryText, 'row-primary'));

        const rBadge = ruleLabel(item.preview_rule);
        const meta = node('span', '', 'row-meta');
        if (state.stream === 'log') {
          meta.append(node('span', display(item.severity), severityBadgeClass(item.severity)));
        } else {
          meta.append(node('span', display(item.entity), 'badge muted'));
        }
        meta.append(
          node('span', timeStr),
          node('span', `· ${display(item.source_locator)}`),
          node('span', rBadge.text, rBadge.cls)
        );
        btn.append(meta);
        btn.addEventListener('click', () => {
          if (state.active && seq === state.sequence) openCustomDetail(item, btn);
        });
        frag.append(btn);
      }
      $('custom-explorer-results').append(frag);
      if (state.stream === 'metric') renderMeasurements(items, data.metric_threshold);
      setStatus(
        'custom-explorer-status',
        items.length
          ? `${items.length} mục`
          : state.view === 'detections'
            ? 'Không có bản ghi vượt luật. Chuyển sang tab Phân tích ML để dò bất thường theo phân phối.'
            : 'Không có bản ghi khớp bộ lọc.',
        items.length ? 'ready' : 'empty'
      );
    } catch (err) {
      if (err?.name === 'AbortError' || !state.active || seq !== state.sequence) return;
      state.callbacks?.updateSummary({ count: `Lỗi (${err.message})` });
      setStatus('custom-explorer-status', `Không tải được dữ liệu: ${err.message}`, 'error');
    }
  }

  function applyCustomFiltersAndLoad() {
    state.cursors = [null];
    state.page = 0;
    state.filters = readFilters();
    loadCustomRecords();
  }

  /* Custom Exploratory ML Analysis (Item 6: Clean list cards, exact numbers in detail pane) */
  function conciseMlRowBadge(ml) {
    if (!ml || ml.scoreable === false || !ml.iforest) {
      return { text: '◌ Thiếu giá trị (gap) · không chấm IF', cls: 'subtle' };
    }
    const ifFlag = ml.iforest.flagged === true;
    const ruleFlag = ml.rule?.flagged === true;
    if (ifFlag && ruleFlag) return { text: '● IF & Rule cùng vượt ngưỡng', cls: 'flag' };
    if (ifFlag) return { text: '● IF vượt ngưỡng · Rule: không', cls: 'flag' };
    if (ruleFlag) return { text: '● Rule vượt ngưỡng · IF: không', cls: 'flag' };
    return { text: '○ Không vượt ngưỡng', cls: 'ok-flag' };
  }

  function renderMlDetail(item, button) {
    document.querySelectorAll('#ml-results .result-card').forEach((el) => el.setAttribute('aria-current', 'false'));
    button.setAttribute('aria-current', 'true');
    const target = $('ml-detail');
    target.replaceChildren();

    const isLog = item.stream === 'log';
    const timeText = item.event_time || (item.source_time ? `${item.source_time} (chưa rõ múi giờ)` : 'Chưa rõ giờ');
    const ml = item.ml_analysis || {};

    const hero = node('div', '', 'detail-hero');
    const heroHead = node('div', '', 'detail-hero-head');
    heroHead.append(
      node('span', isLog ? display(item.severity) : 'METRIC', isLog ? severityBadgeClass(item.severity) : 'badge'),
      node('span', timeText)
    );
    const mainText = isLog
      ? display(item.message_redacted)
      : `${display(item.metric_name)} = ${item.value === null ? 'Thiếu giá trị (gap)' : item.value} ${display(item.unit)}`;
    hero.append(heroHead, node('p', mainText, 'detail-hero-main'));
    target.append(hero);

    const dl = node('dl', '', 'field-grid');
    [
      ['Nguồn', item.source_id],
      ['Dịch vụ / Máy chủ', `${display(item.service)} / ${display(item.host)}`],
      ['Kết hợp Hybrid OR', ml.hybrid_or_flagged ? 'Đã gắn cờ' : 'Không gắn cờ'],
    ].forEach(([l, v]) => addField(dl, l, v));
    target.append(dl);

    const compIf = node('section', '', 'component');
    compIf.append(node('h3', '1. Isolation Forest (so sánh >)'));
    if (ml.iforest) {
      const idl = node('dl', '', 'field-grid');
      [
        ['Điểm IF', ml.iforest.score],
        ['Ngưỡng phân vị', `${ml.iforest.comparator} ${ml.iforest.threshold}`],
        ['Kết quả', ml.iforest.flagged ? 'Vượt ngưỡng' : 'Không'],
      ].forEach(([l, v]) => addField(idl, l, v));
      compIf.append(idl);
    } else {
      compIf.append(node('p', 'Không chấm điểm IF (bản ghi thiếu giá trị / gap).', 'missing'));
    }
    target.append(compIf);

    const compMad = node('section', '', 'component');
    compMad.append(node('h3', '2. Median / MAD (so sánh >)'));
    if (ml.median_mad) {
      const mdl = node('dl', '', 'field-grid');
      [
        ['Độ lệch MAD', ml.median_mad.score],
        ['Ngưỡng MAD', `${ml.median_mad.comparator} ${ml.median_mad.threshold}`],
        ['Kết quả', ml.median_mad.flagged ? 'Vượt ngưỡng' : 'Không'],
      ].forEach(([l, v]) => addField(mdl, l, v));
      compMad.append(mdl);
    } else {
      compMad.append(node('p', 'Không tính được Median/MAD trên bản ghi gap.', 'missing'));
    }
    target.append(compMad);

    if (ml.rule) {
      const compRule = node('section', '', 'component');
      compRule.append(node('h3', '3. Rule cứng tách biệt'));
      const rdl = node('dl', '', 'field-grid');
      const thresh = Array.isArray(ml.rule.threshold) ? ml.rule.threshold.join(', ') : ml.rule.threshold;
      [
        ['Điều kiện', `${ml.rule.feature} ${ml.rule.comparator} ${thresh}`],
        ['Giá trị quan sát', ml.rule.observed],
        ['Kết quả', ruleLabel(ml.rule).text],
      ].forEach(([l, v]) => addField(rdl, l, v));
      compRule.append(rdl);
      target.append(compRule);
    }

    const tech = node('details', '', 'detail-tech');
    tech.append(node('summary', 'Thông tin kỹ thuật'));
    const techDl = node('dl', '', 'field-grid');
    [
      ['Mã bản ghi', item.record_id],
      ['Vị trí dòng', item.source_locator],
      ['Mô hình', ml.model_id],
      ...(ml.median_mad ? [['Chính sách MAD=0', ml.median_mad.mad_zero_policy]] : []),
    ].forEach(([l, v]) => addField(techDl, l, v));
    tech.append(techDl);
    target.append(tech);

    if (Shell) {
      const bar = node('div', '', 'detail-actions');
      const btn = node('button', 'Mở bằng chứng & JSON', 'btn');
      btn.type = 'button';
      const recordUrl = `${base}/records/${encodeURIComponent(item.stream)}/${encodeURIComponent(item.record_id)}`;
      btn.addEventListener('click', () => {
        Shell.openEvidenceModal({
          title: `Chi tiết ML & Bản ghi ${item.record_id}`,
          scopeLabel: `PHÂN TÍCH ML · ${item.source_id}`,
          url: recordUrl,
          data: item,
          httpStatus: 'HTTP 200 OK · POST /api/custom-intake/v1/analyze-ml',
          trigger: btn,
        });
      });
      bar.append(btn);
      target.append(bar);
    }

    setStatus('ml-detail-status', 'Đã nạp.', 'ready');
  }

  function resetMlOutput() {
    state.mlOffset = 0;
    state.mlHasMore = false;
    $('ml-results').replaceChildren();
    $('ml-summary').hidden = true;
    $('ml-count').textContent = '—';
    $('ml-page-info').textContent = 'Chưa chạy phân tích';
    $('ml-page-back').disabled = true;
    $('ml-page-next').disabled = true;
    renderEmptyDetail(
      'ml-detail',
      'Chưa chọn bản ghi ML',
      'Nhấn “Chạy phân tích”, rồi chọn một dòng bên trái để xem điểm IF, Median/MAD và Rule.'
    );
    setStatus('ml-detail-status', 'Chọn một bản ghi.', 'ready');
  }

  async function runMlAnalysis(event) {
    if (event) event.preventDefault();
    if (!state.active || !state.sourceId) {
      setStatus('ml-status', 'Chưa có nguồn tùy chỉnh hợp lệ.', 'error');
      return;
    }
    const quantile = Number($('ml-quantile').value);
    const metric_threshold = Number($('ml-threshold').value);
    const filter_mode = $('ml-filter-mode').value;

    if (!Number.isFinite(quantile) || quantile < 0.5 || quantile > 0.999) {
      setStatus('ml-status', 'Phân vị ngưỡng IF/MAD phải từ 0.50 đến 0.999.', 'error');
      return;
    }
    if (!Number.isFinite(metric_threshold)) {
      setStatus('ml-status', 'Ngưỡng Rule Metric phải là số hữu hạn.', 'error');
      return;
    }

    const seq = ++state.mlSequence;
    const targetSource = state.sourceId;
    const targetStream = state.stream;
    state.mlRequest?.abort();
    state.mlRequest = new AbortController();

    $('ml-results').replaceChildren();
    renderEmptyDetail('ml-detail', 'Chọn một bản ghi từ kết quả ML', 'Điểm IF, Median/MAD và Rule sẽ hiện riêng biệt tại đây.');
    $('ml-count').textContent = '—';
    setStatus('ml-status', `Đang phân tích ${targetSource}…`, 'loading');
    $('ml-submit').disabled = true;

    try {
      const res = await api('/analyze-ml', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          stream: targetStream,
          source_id: targetSource,
          quantile,
          metric_threshold,
          filter_mode,
          limit: state.mlLimit,
          offset: state.mlOffset,
        }),
        signal: state.mlRequest.signal,
      });
      if (!state.active || seq !== state.mlSequence || state.sourceId !== targetSource || state.stream !== targetStream) {
        return;
      }

      const c = res.counts;
      const sum = $('ml-summary');
      sum.replaceChildren();
      const gapNote = c.not_scoreable > 0 ? ` · Khuyết (gap): ${c.not_scoreable}` : '';
      sum.append(
        node(
          'p',
          `${c.input.toLocaleString('vi-VN')} bản ghi · ${c.hybrid_or_flagged} cờ Hybrid OR (IF: ${c.iforest_flagged} · Median/MAD: ${c.median_mad_flagged} · Rule: ${c.rule_flagged})${gapNote}`,
          'ml-summary-headline'
        )
      );
      const tech = node('details', '', 'detail-tech');
      tech.append(node('summary', 'Xem ngưỡng & mô hình chi tiết'));
      const dl = node('dl', '', 'field-grid');
      [
        ['Mô hình & Đặc trưng', `${res.model_id} (${res.feature_names.join(', ')})`],
        ['Ngưỡng IF (>)', res.if_threshold],
        ['Ngưỡng Median/MAD (>)', `${res.mad_threshold} (${res.mad_zero_policy})`],
        ['Đầu vào / Chấm được / Khuyết', `${c.input} / ${c.scoreable} / ${c.not_scoreable}`],
      ].forEach(([l, v]) => addField(dl, l, v));
      tech.append(dl);
      sum.append(tech);
      sum.hidden = false;

      const items = Array.isArray(res.items) ? res.items : [];
      state.mlHasMore = Boolean(res.has_more);
      $('ml-page-back').disabled = state.mlOffset === 0;
      $('ml-page-next').disabled = !state.mlHasMore;
      const pageNum = Math.floor(state.mlOffset / state.mlLimit) + 1;
      const totalPages = Math.max(1, Math.ceil(res.filtered_total / state.mlLimit));
      $('ml-page-info').textContent = `Trang ${pageNum} / ${totalPages}`;
      $('ml-count').textContent = `${items.length} / ${res.filtered_total}`;

      state.callbacks?.updateSummary({
        count: `${c.hybrid_or_flagged} cờ / ${c.input.toLocaleString('vi-VN')} dòng`,
        method: `IF + MAD + Rule · ${res.storage_backend}`,
      });

      const frag = document.createDocumentFragment();
      for (const item of items) {
        const btn = node('button', '', 'result-card');
        btn.type = 'button';
        const primaryText = targetStream === 'log'
          ? display(item.message_redacted)
          : `${display(item.metric_name)}: ${item.value === null ? 'Thiếu giá trị (gap)' : item.value + ' ' + display(item.unit)}`;
        btn.append(node('span', primaryText, 'row-primary'));

        const badgeInfo = conciseMlRowBadge(item.ml_analysis);
        const meta = node('span', '', 'row-meta');
        if (targetStream === 'log') {
          meta.append(node('span', display(item.severity), severityBadgeClass(item.severity)));
        } else {
          meta.append(node('span', display(item.entity), 'badge muted'));
        }
        meta.append(
          node('span', display(item.source_locator)),
          node('span', badgeInfo.text, badgeInfo.cls)
        );
        btn.append(meta);
        btn.addEventListener('click', () => {
          if (state.active && seq === state.mlSequence) renderMlDetail(item, btn);
        });
        frag.append(btn);
      }
      $('ml-results').append(frag);
      setStatus(
        'ml-status',
        items.length ? 'Hoàn tất.' : 'Không có bản ghi khớp chế độ hiển thị đã chọn.',
        items.length ? 'done' : 'empty'
      );
    } catch (err) {
      if (err?.name === 'AbortError' || !state.active || seq !== state.mlSequence) return;
      setStatus('ml-status', `Phân tích ML thất bại: ${err.message}`, 'error');
    } finally {
      $('ml-submit').disabled = false;
    }
  }

  async function activate(ctx, callbacks) {
    state.active = true;
    state.callbacks = callbacks;
    const mySeq = ++state.sequence;

    if (ctx.invalidCustomSource || !ctx.sourceId) {
      callbacks.showUnavailable(
        'Chưa chọn hoặc tên nguồn tùy chỉnh không hợp lệ',
        'Hãy chọn một nguồn có sẵn hoặc tải tệp mới tại trang Nguồn dữ liệu.'
      );
      return;
    }

    state.sourceId = ctx.sourceId;
    state.stream = ctx.stream === 'metric' ? 'metric' : 'log';
    state.view = ctx.view;

    await ensureCapabilities(false);
    if (!state.active || mySeq !== state.sequence) return;

    if (state.capabilitiesError) {
      populateCustomDropdown(`custom:${state.stream}:${state.sourceId}`);
      callbacks.showUnavailable(
        'Kho nguồn tùy chỉnh hiện không khả dụng',
        `Không kết nối được API nguồn tùy chỉnh (${state.capabilitiesError}).`
      );
      return;
    }

    let matched = state.sources.find((s) => s.source_id === state.sourceId && s.stream === state.stream);
    if (!matched && !ctx.explicitStream) {
      const alt = state.sources.find((s) => s.source_id === state.sourceId);
      if (alt) {
        state.stream = alt.stream;
        ctx.stream = alt.stream;
        matched = alt;
        if (Shell) {
          history.replaceState(null, '', Shell.buildExploreUrl(ctx));
        }
      }
    }

    const selectedKey = `custom:${state.stream}:${state.sourceId}`;
    populateCustomDropdown(selectedKey);

    if (!matched) {
      callbacks.showUnavailable(
        `Nguồn “${state.sourceId}” (${state.stream.toUpperCase()}) không tồn tại trong kho`,
        'Nguồn có thể đã bị xóa hoặc chưa được nạp cho luồng dữ liệu này. Hệ thống không tự chuyển sang nguồn khác.'
      );
      return;
    }

    callbacks.updateContextBadges(matched);
    if ($('source-scope')) {
      $('source-scope').textContent = `Lab cục bộ · Nguồn tùy chỉnh (${matched.source_kind}), tách biệt với W08; phân tích khám phá không thay nghiệm thu mô hình đóng băng.`;
    }
    if ($('data-origin')) {
      $('data-origin').textContent = matched.source_kind;
    }
    if ($('storage-origin')) {
      $('storage-origin').textContent = `${state.storageBackend}`;
    }
    callbacks.updateSummary({
      source: `${matched.source_id} (${matched.stream.toUpperCase()})`,
      count: `${matched.count.toLocaleString('vi-VN')} bản ghi`,
      method: `IF / MAD / Rule · ${state.storageBackend}`,
    });

    if (state.view === 'analysis') {
      $('custom-explorer-workspace').hidden = true;
      $('custom-ml-workspace').hidden = false;
      $('ml-source-readonly').value = `${matched.source_id} (${matched.stream.toUpperCase()} · ${matched.count.toLocaleString('vi-VN')} dòng)`;
      resetMlOutput();
      setStatus('ml-status', `Nguồn ${matched.source_id} đã sẵn sàng. Nhấn “Chạy phân tích”.`, 'ready');
      return;
    }

    $('custom-ml-workspace').hidden = true;
    $('custom-explorer-workspace').hidden = false;
    $('custom-detections-banner').hidden = state.view !== 'detections';
    if ($('cf-rule-only')) {
      $('cf-rule-only').checked = state.view === 'detections';
      $('cf-rule-only').disabled = state.view === 'detections';
    }
    syncCustomStreamUI();
    await loadFilterChoices();
    if (!state.active || mySeq !== state.sequence) return;
    applyCustomFiltersAndLoad();
  }

  async function reloadCapabilitiesAndRetry(ctx) {
    await ensureCapabilities(true);
    window.N310ExploreCoordinator?.applyContext(ctx, { pushHistory: false });
  }

  function switchCustomStream(targetStream) {
    if (targetStream === state.stream) return;
    const sameSourceOtherStream = state.sources.find((s) => s.source_id === state.sourceId && s.stream === targetStream);
    if (!sameSourceOtherStream) {
      Shell?.toast(`Nguồn “${state.sourceId}” chưa có bản ghi ở luồng ${targetStream.toUpperCase()}.`, 'error');
      return;
    }
    const coord = window.N310ExploreCoordinator;
    if (coord) {
      coord.applyContext({ ...coord.getContext(), stream: targetStream }, { resetFilters: true });
    }
  }

  if ($('custom-tab-log')) $('custom-tab-log').addEventListener('click', () => switchCustomStream('log'));
  if ($('custom-tab-metric')) $('custom-tab-metric').addEventListener('click', () => switchCustomStream('metric'));

  if ($('custom-filter-toggle')) {
    $('custom-filter-toggle').addEventListener('click', () => {
      const drawer = $('custom-filters-drawer');
      drawer.hidden = !drawer.hidden;
      $('custom-filter-toggle').setAttribute('aria-expanded', String(!drawer.hidden));
    });
  }

  if ($('custom-filter-form')) {
    $('custom-filter-form').addEventListener('submit', (e) => {
      e.preventDefault();
      applyCustomFiltersAndLoad();
    });
  }
  $('cf-rule-only')?.addEventListener('change', () => {
    if (state.active && state.view !== 'analysis') applyCustomFiltersAndLoad();
  });

  if ($('custom-explorer-reset')) {
    $('custom-explorer-reset').addEventListener('click', () => {
      clearFilters();
      if (state.view === 'detections' && $('cf-rule-only')) $('cf-rule-only').checked = true;
      applyCustomFiltersAndLoad();
      Shell?.toast('Đã đặt lại bộ lọc.');
    });
  }

  if ($('custom-explorer-refresh')) {
    $('custom-explorer-refresh').addEventListener('click', async () => {
      const source = state.sourceId, stream = state.stream;
      await loadFilterChoices();
      if (state.active && source === state.sourceId && stream === state.stream) applyCustomFiltersAndLoad();
    });
  }

  if ($('custom-page-next')) {
    $('custom-page-next').addEventListener('click', () => {
      if (state.cursors[state.page + 1] === undefined) return;
      state.page += 1;
      loadCustomRecords();
    });
  }

  if ($('custom-page-back')) {
    $('custom-page-back').addEventListener('click', () => {
      if (!state.page) return;
      state.page -= 1;
      loadCustomRecords();
    });
  }

  if ($('custom-goto-ml')) {
    $('custom-goto-ml').addEventListener('click', () => {
      const coord = window.N310ExploreCoordinator;
      if (coord) coord.applyContext({ ...coord.getContext(), view: 'analysis' });
    });
  }

  if ($('ml-form')) {
    $('ml-form').addEventListener('submit', (e) => {
      e.preventDefault();
      state.mlOffset = 0;
      runMlAnalysis();
    });
  }

  if ($('ml-filter-mode')) {
    $('ml-filter-mode').addEventListener('change', () => {
      state.mlOffset = 0;
    });
  }

  if ($('ml-page-next')) {
    $('ml-page-next').addEventListener('click', () => {
      if (!state.mlHasMore) return;
      state.mlOffset += state.mlLimit;
      runMlAnalysis();
    });
  }

  if ($('ml-page-back')) {
    $('ml-page-back').addEventListener('click', () => {
      if (state.mlOffset === 0) return;
      state.mlOffset = Math.max(0, state.mlOffset - state.mlLimit);
      runMlAnalysis();
    });
  }

  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => ensureCapabilities(false));
    } else {
      ensureCapabilities(false);
    }
  }

  if (typeof window !== 'undefined' && window) {
    window.N310CustomExplore = {
      activate,
      deactivate,
      clearFilters,
      ensureCapabilities,
      reloadCapabilitiesAndRetry,
      getSources: () => [...state.sources],
    };
  }
})();
