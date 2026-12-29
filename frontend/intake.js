(() => {
  'use strict';
  const base = '/api/custom-intake/v1';
  const $ = (id) => document.getElementById(id);
  const state = {
    stream: 'log',
    cursors: [null],
    page: 0,
    filters: {},
    listRequest: null,
    detailRequest: null,
    mlRequest: null,
    sequence: 0,
    detailSequence: 0,
    mlSequence: 0,
    maxBytes: 2_000_000,
    maxRows: 5_000,
    lastQuarantine: [],
  };

  const display = (v) => (v === null || v === undefined || v === '' ? 'Chưa có dữ liệu' : String(v));
  function node(tag, text, className) {
    const el = document.createElement(tag);
    if (text !== undefined && text !== '') el.textContent = String(text);
    if (className) el.className = className;
    return el;
  }
  function setStatus(id, text, mode = '') {
    const el = $(id);
    el.textContent = text;
    el.dataset.mode = mode;
  }
  function addField(dl, label, value) {
    const row = node('div', '', 'field');
    row.append(node('dt', label), node('dd', display(value)));
    dl.append(row);
  }

  function downloadJsonl(filename, rows) {
    const text = rows.map((r) => JSON.stringify(r)).join('\n') + '\n';
    const blob = new Blob([text], { type: 'application/x-ndjson;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function api(path, options = {}) {
    const method = options.method || 'GET';
    const shortPath = path.split('?')[0];
    const res = await fetch(base + path, {
      credentials: 'same-origin',
      headers: { Accept: 'application/json', ...(options.headers || {}) },
      ...options,
    });
    const badge = $('http-status-badge');
    if (badge) {
      badge.textContent = `HTTP ${res.status} ${res.ok ? 'OK' : 'ERR'} · ${method} ${shortPath}`;
    }
    let data;
    try {
      data = await res.json();
    } catch {
      throw new Error(`HTTP ${res.status} (không phải JSON hợp lệ)`);
    }
    if (!res.ok) {
      const detail = typeof data?.detail === 'string' ? data.detail : `HTTP ${res.status}`;
      throw new Error(`HTTP ${res.status}: ${detail}`);
    }
    return data;
  }

  function resetTransientFilters({ keepSource = false } = {}) {
    if (!keepSource) {
      $('f-source-id').value = '';
      $('f-source-kind').value = '';
    }
    $('f-start').value = '';
    $('f-end').value = '';
    $('f-keyword').value = '';
    $('f-severity').value = '';
    $('f-metric-name').value = '';
    $('f-entity').value = '';
    $('f-rule-only').checked = false;
  }

  function validateTimeFilters(filters) {
    const aware = /^\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:\d\d)$/i;
    for (const key of ['start', 'end']) {
      if (filters[key] && (!aware.test(filters[key]) || !Number.isFinite(Date.parse(filters[key])))) {
        return `${key}: cần ISO 8601 có múi giờ rõ ràng (vd 2026-12-29T00:00:00+07:00).`;
      }
    }
    if (filters.start && filters.end && Date.parse(filters.start) >= Date.parse(filters.end)) {
      return 'Khoảng thời gian cần start trước end.';
    }
    return null;
  }

  function sampleData(stream, fmt) {
    if (stream === 'log') {
      if (fmt === 'csv') {
        return [
          'timestamp,severity,service,host,message',
          '2026-12-29T09:00:00+07:00,INFO,api-gateway,node-1,Service booted normally',
          '2026-12-29T09:01:00+07:00,WARN,auth-service,node-1,Login retry for user=ops@example.com token=secret123',
          '2026-12-29T09:02:00+07:00,ERROR,api-gateway,node-1,Upstream timeout after 5000ms',
          '2026-12-29T09:03:00,INFO,api-gateway,node-1,Naive timestamp kept without guessing timezone',
        ].join('\n');
      }
      return [
        JSON.stringify({ timestamp: '2026-12-29T09:00:00+07:00', severity: 'INFO', service: 'api-gateway', host: 'node-1', message: 'Service booted normally' }),
        JSON.stringify({ timestamp: '2026-12-29T09:01:00+07:00', severity: 'WARN', service: 'auth-service', host: 'node-1', message: 'Retry login email=admin@example.com password=demo-pass' }),
        JSON.stringify({ timestamp: '2026-12-29T09:02:00+07:00', severity: 'ERROR', service: 'api-gateway', host: 'node-1', message: 'Upstream timeout after 5000ms' }),
        JSON.stringify({ timestamp: '2026-12-29T09:03:00', severity: 'INFO', service: 'api-gateway', host: 'node-1', message: 'Record without timezone offset (preserved safely)' }),
      ].join('\n');
    }
    if (fmt === 'csv') {
      return [
        'timestamp,metric_name,service,host,value,unit',
        '2026-12-29T09:00:00+07:00,request_rate,api-gateway,node-1,42.5,requests_per_second',
        '2026-12-29T09:01:00+07:00,request_rate,api-gateway,node-1,68.0,requests_per_second',
        '2026-12-29T09:02:00+07:00,request_rate,api-gateway,node-1,135.4,requests_per_second',
        '2026-12-29T09:03:00+07:00,request_rate,api-gateway,node-1,81.2,requests_per_second',
      ].join('\n');
    }
    return [
      JSON.stringify({ timestamp: '2026-12-29T09:00:00+07:00', metric_name: 'request_rate', service: 'api-gateway', host: 'node-1', value: 42.5, unit: 'requests_per_second' }),
      JSON.stringify({ timestamp: '2026-12-29T09:01:00+07:00', metric_name: 'request_rate', service: 'api-gateway', host: 'node-1', value: null, unit: 'requests_per_second' }),
      JSON.stringify({ timestamp: '2026-12-29T09:02:00+07:00', metric_name: 'request_rate', service: 'api-gateway', host: 'node-1', value: 135.4, unit: 'requests_per_second' }),
      JSON.stringify({ timestamp: '2026-12-29T09:03:00+07:00', metric_name: 'request_rate', service: 'api-gateway', host: 'node-1', value: 81.2, unit: 'requests_per_second' }),
    ].join('\n');
  }

  function renderSources(sources) {
    const box = $('sources-list');
    box.replaceChildren();
    if (!sources.length) {
      setStatus('sources-status', 'Chưa có nguồn tùy chỉnh nào trong kho. Tải tệp lên ở cột bên trái.', 'empty');
      return;
    }
    setStatus('sources-status', `Đang lưu ${sources.length} nguồn tùy chỉnh.`, 'ready');
    if (!$('ml-source-id').value.trim() && sources[0]) {
      $('ml-stream').value = sources[0].stream;
      $('ml-source-id').value = sources[0].source_id;
    }
    for (const src of sources) {
      const card = node('article', '', 'source-card');
      const meta = node('div', '', 'source-meta');
      meta.append(node('strong', src.source_id, 'unit-id'), node('span', `${src.stream.toUpperCase()} · ${src.count} bản ghi`, 'pill'));
      card.append(meta);
      card.append(node('span', `Phân loại: ${src.source_kind} · Index: ${src.index}`, 'subtle'));
      const actions = node('div', '', 'source-actions');

      const openBtn = node('button', 'Xem trên Explorer', 'secondary-btn');
      openBtn.type = 'button';
      openBtn.addEventListener('click', () => {
        // Clear any leftover keyword/rule/time filters before viewing selected source!
        resetTransientFilters({ keepSource: false });
        setStream(src.stream, false);
        $('f-source-id').value = src.source_id;
        $('f-source-kind').value = src.source_kind;
        applyFiltersAndLoad();
      });

      const mlBtn = node('button', 'Phân tích ML', 'secondary-btn');
      mlBtn.type = 'button';
      mlBtn.addEventListener('click', () => {
        $('ml-stream').value = src.stream;
        $('ml-source-id').value = src.source_id;
        $('ml-title').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        runMlAnalysis();
      });

      const expBtn = node('button', 'Tải JSONL chuẩn hóa', 'secondary-btn');
      expBtn.type = 'button';
      expBtn.addEventListener('click', async () => {
        setStatus('sources-status', `Đang xuất JSONL chuẩn hóa của ${src.source_id}…`, 'loading');
        try {
          const res = await api(`/export/${encodeURIComponent(src.stream)}/${encodeURIComponent(src.source_id)}`);
          downloadJsonl(`${src.source_id}-${src.stream}-canonical.jsonl`, res.items || []);
          setStatus('sources-status', `Đã xuất ${res.count} bản ghi chuẩn hóa của ${src.source_id}.`, 'ready');
        } catch (err) {
          setStatus('sources-status', `Không xuất được JSONL: ${err.message}`, 'error');
        }
      });

      const delBtn = node('button', 'Xóa nguồn', 'danger-btn');
      delBtn.type = 'button';
      delBtn.addEventListener('click', async () => {
        if (!window.confirm(`Xóa toàn bộ dữ liệu tùy chỉnh của ${src.stream}:${src.source_id}?`)) return;
        setStatus('sources-status', `Đang xóa ${src.source_id}…`, 'loading');
        try {
          const res = await api(`/sources/${encodeURIComponent(src.stream)}/${encodeURIComponent(src.source_id)}`, { method: 'DELETE' });
          setStatus('sources-status', `Đã xóa ${res.deleted} bản ghi của ${src.source_id}.`, 'ready');
          if ($('f-source-id').value === src.source_id) resetTransientFilters({ keepSource: false });
          await loadCapabilities();
          await loadExplorer();
        } catch (err) {
          setStatus('sources-status', `Không xóa được nguồn: ${err.message}`, 'error');
        }
      });

      actions.append(openBtn, mlBtn, expBtn, delBtn);
      card.append(actions);
      box.append(card);
    }
  }

  async function loadCapabilities() {
    setStatus('capability-status', 'Đang kiểm tra kho lưu trữ…', 'loading');
    try {
      const data = await api('/capabilities');
      state.maxBytes = data.max_bytes;
      state.maxRows = data.max_rows;
      $('storage-badge').textContent = data.storage_backend === 'OPENSEARCH'
        ? '● OPENSEARCH TLS · n310-custom-*'
        : `● ${data.storage_backend}`;
      $('upload-limits').textContent = `Tối đa ${Math.round(data.max_bytes / 1_000_000)} MB · ${data.max_rows.toLocaleString('vi-VN')} dòng`;
      setStatus('capability-status', `Kho sẵn sàng: ${data.storage_backend} (${data.indices.log}, ${data.indices.metric}).`, 'ready');
      renderSources(Array.isArray(data.sources) ? data.sources : []);
    } catch (err) {
      $('storage-badge').textContent = '● KHO KHÔNG KHẢ DỤNG';
      setStatus('capability-status', `Không kết nối được kho lưu trữ: ${err.message}`, 'error');
      setStatus('sources-status', `Không nạp được danh sách nguồn: ${err.message}`, 'error');
    }
  }

  async function handleUpload(event) {
    event.preventDefault();
    const stream = $('upload-stream').value;
    const format = $('upload-format').value;
    const source_id = $('upload-source-id').value.trim();
    const source_kind = $('upload-source-kind').value;
    const filename = $('upload-filename').value.trim();
    const authorized_local = $('upload-authorized').checked;
    const content = $('upload-content').value;

    $('upload-summary').hidden = true;
    $('quarantine-box').hidden = true;
    if (!source_id || !filename || !content.trim()) {
      setStatus('upload-status', 'Vui lòng nhập Source ID, tên tệp và nội dung tệp (.jsonl/.csv).', 'error');
      return;
    }
    const byteSize = new TextEncoder().encode(content).length;
    if (byteSize > state.maxBytes) {
      setStatus('upload-status', `Tệp vượt giới hạn ${state.maxBytes} bytes.`, 'error');
      return;
    }
    setStatus('upload-status', 'Đang chuẩn hóa, khử nhạy cảm và nạp vào kho…', 'loading');
    $('upload-submit').disabled = true;
    try {
      const res = await api('/uploads', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          filename, format, stream, source_id, source_kind, authorized_local, content,
        }),
      });
      const c = res.counts;
      setStatus(
        'upload-status',
        `Hoàn tất nạp vào ${res.storage_backend} (${res.index}): ${c.acked}/${c.input} bản ghi đã ACK, ${c.quarantined} cách ly, ${c.duplicates} trùng.`,
        'ready'
      );
      const summary = $('upload-summary');
      summary.replaceChildren();
      const dl = node('dl', '', 'field-grid');
      [
        ['Kho lưu trữ', res.storage_backend],
        ['Index', res.index],
        ['Source ID', res.source_id],
        ['Phân loại', res.source_kind],
        ['Đầu vào / Hợp lệ / ACK', `${c.input} / ${c.accepted} / ${c.acked}`],
        ['Cách ly / Trùng / Bỏ qua', `${c.quarantined} / ${c.duplicates} / ${c.skipped}`],
        ['SHA-256 tệp', res.file_sha256],
      ].forEach(([label, val]) => addField(dl, label, val));
      summary.append(dl);
      summary.hidden = false;

      state.lastQuarantine = Array.isArray(res.quarantine_preview) ? res.quarantine_preview : [];
      if (state.lastQuarantine.length) {
        const qbox = $('quarantine-box');
        qbox.replaceChildren();
        qbox.append(node('strong', `Các dòng bị cách ly (${c.quarantined}, chỉ hiển thị vị trí & lý do, không lưu nội dung thô):`));
        const list = node('ul');
        for (const item of state.lastQuarantine) {
          list.append(node('li', `${item.locator}: ${item.reason}`));
        }
        const dlBtn = node('button', 'Tải JSONL cách ly', 'secondary-btn');
        dlBtn.type = 'button';
        dlBtn.addEventListener('click', () => downloadJsonl(`${res.source_id}-quarantine.jsonl`, state.lastQuarantine));
        qbox.append(list, dlBtn);
        qbox.hidden = false;
      }

      await loadCapabilities();
      // Reset transient filters so the newly uploaded source displays all its rows immediately!
      resetTransientFilters({ keepSource: false });
      setStream(stream, false);
      $('f-source-id').value = source_id;
      $('f-source-kind').value = '';
      $('ml-stream').value = stream;
      $('ml-source-id').value = source_id;
      applyFiltersAndLoad();
    } catch (err) {
      setStatus('upload-status', `Tải lên thất bại: ${err.message}`, 'error');
    } finally {
      $('upload-submit').disabled = false;
    }
  }

  function setStream(stream, reload = true) {
    state.stream = stream;
    $('tab-log').setAttribute('aria-pressed', String(stream === 'log'));
    $('tab-metric').setAttribute('aria-pressed', String(stream === 'metric'));
    document.querySelectorAll('.log-only').forEach((el) => { el.hidden = stream !== 'log'; });
    document.querySelectorAll('.metric-only').forEach((el) => { el.hidden = stream !== 'metric'; });
    $('metric-table').hidden = stream !== 'metric';
    $('metric-chart').hidden = stream !== 'metric';
    if (reload) applyFiltersAndLoad();
  }

  function readFilters() {
    const filters = { stream: state.stream, limit: '20' };
    const fields = [
      ['source_id', 'f-source-id'],
      ['source_kind', 'f-source-kind'],
      ['start', 'f-start'],
      ['end', 'f-end'],
      ...(state.stream === 'log'
        ? [['keyword', 'f-keyword'], ['severity', 'f-severity']]
        : [['metric_name', 'f-metric-name'], ['entity', 'f-entity']]),
    ];
    for (const [param, id] of fields) {
      const val = $(id).value.trim();
      if (val) filters[param] = val;
    }
    if ($('f-rule-only').checked) filters.rule_only_flagged = 'true';
    if (state.stream === 'metric' && $('f-threshold').value.trim()) {
      filters.metric_threshold = $('f-threshold').value.trim();
    }
    return filters;
  }

  function applyFiltersAndLoad() {
    state.cursors = [null];
    state.page = 0;
    state.filters = readFilters();
    loadExplorer();
  }

  function renderMeasurements(items, threshold) {
    const body = $('metric-body');
    const chart = $('metric-chart');
    body.replaceChildren();
    chart.replaceChildren();
    const numeric = items.filter((item) => typeof item.value === 'number' && Number.isFinite(item.value));
    const keys = new Set(numeric.map((item) => JSON.stringify([item.entity, item.metric_name, item.unit, item.event_time ? 'event' : 'source'])));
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
      const current = !plot || num === null ? null : {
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
    chart.append(node(
      'p',
      plot
        ? `Đồ thị trang hiện tại: min ${low}, max ${high} (ngưỡng rule xem trước: >= ${threshold}). Trục ngang theo thứ tự bản ghi.`
        : 'Chọn lọc về 1 Entity + 1 Tên metric cùng đơn vị để vẽ đồ thị SVG. Bảng bên dưới luôn giữ nguyên mọi bản ghi và khoảng trống.',
      'notice'
    ));
  }

  async function openDetail(item, button) {
    state.detailSequence++;
    const detailSeq = state.detailSequence;
    const seq = state.sequence;
    state.detailRequest?.abort();
    state.detailRequest = new AbortController();
    document.querySelectorAll('#explorer-results .result-card').forEach((el) => el.setAttribute('aria-current', 'false'));
    button.setAttribute('aria-current', 'true');
    $('explorer-detail').replaceChildren();
    setStatus('detail-status', 'Đang nạp chi tiết bản ghi từ kho…', 'loading');
    try {
      const params = new URLSearchParams();
      if (state.stream === 'metric' && state.filters.metric_threshold) {
        params.set('metric_threshold', state.filters.metric_threshold);
      }
      const query = params.toString() ? `?${params}` : '';
      const data = await api(`/records/${encodeURIComponent(state.stream)}/${encodeURIComponent(item.record_id)}${query}`, {
        signal: state.detailRequest.signal,
      });
      if (seq !== state.sequence || detailSeq !== state.detailSequence) return;
      const rec = data.record;
      const target = $('explorer-detail');
      target.replaceChildren();
      target.append(node('p', data.notice, 'notice'));
      const dl = node('dl', '', 'field-grid');
      const fields = [
        ['Record ID', rec.record_id],
        ['Kho lưu trữ / Index', `${data.storage_backend} · ${data.index}`],
        ['Source ID', rec.source_id],
        ['Phân loại nguồn', rec.source_kind],
        ['Source locator', rec.source_locator],
        ['SHA-256 tệp nguồn', rec.source_file_sha256],
        ['Event time (ISO 8601)', rec.event_time],
        ['Source time (gốc)', rec.source_time],
        ['Trạng thái múi giờ', rec.timezone_status],
        ['Cờ chất lượng', Array.isArray(rec.quality_flags) && rec.quality_flags.length ? rec.quality_flags.join(', ') : 'Không có'],
        ['Service / Host', `${display(rec.service)} / ${display(rec.host)}`],
        ...(rec.stream === 'log'
          ? [['Mức độ (Severity)', rec.severity], ['Nội dung đã khử nhạy cảm', rec.message_redacted]]
          : [['Tên metric', rec.metric_name], ['Giá trị', rec.value === null ? 'Thiếu giá trị (gap)' : rec.value], ['Đơn vị', rec.unit]]),
        ['Thời điểm nạp', rec.uploaded_at],
      ];
      fields.forEach(([label, val]) => addField(dl, label, val));
      target.append(dl);

      const rule = rec.preview_rule;
      if (rule) {
        target.append(node('h3', 'Kiểm tra ngưỡng xem trước (Rule-only, không phải ML)'));
        const rdl = node('dl', '', 'field-grid');
        [
          ['Phương pháp', rule.method],
          ['Trường kiểm tra', rule.feature],
          ['So sánh', rule.comparator],
          ['Ngưỡng', Array.isArray(rule.threshold) ? rule.threshold.join(', ') : rule.threshold],
          ['Giá trị quan sát', rule.observed],
          ['Kết quả rule', rule.flagged ? 'Vượt ngưỡng (cần kiểm tra)' : rule.scoreable ? 'Chưa vượt ngưỡng' : 'Không chấm điểm được'],
        ].forEach(([label, val]) => addField(rdl, label, val));
        target.append(rdl);
      }
      setStatus('detail-status', 'Đã nạp bản ghi đã khử nhạy cảm từ API.', 'ready');
    } catch (err) {
      if (err.name === 'AbortError' || seq !== state.sequence || detailSeq !== state.detailSequence) return;
      setStatus('detail-status', `Không nạp được chi tiết: ${err.message}`, 'error');
    }
  }

  async function loadExplorer() {
    const timeErr = validateTimeFilters(state.filters);
    state.sequence++;
    state.detailSequence++;
    const seq = state.sequence;
    state.listRequest?.abort();
    state.detailRequest?.abort();
    $('explorer-results').replaceChildren();
    $('explorer-detail').replaceChildren();
    $('metric-body').replaceChildren();
    $('metric-chart').replaceChildren();
    $('explorer-count').textContent = '—';
    $('page-next').disabled = true;
    $('page-back').disabled = true;
    setStatus('detail-status', 'Chọn một bản ghi để xem chi tiết.');
    if (timeErr) {
      setStatus('explorer-status', timeErr, 'error');
      return;
    }
    state.listRequest = new AbortController();
    setStatus('explorer-status', 'Đang truy vấn dữ liệu tùy chỉnh…', 'loading');
    const params = new URLSearchParams(state.filters);
    const cursor = state.cursors[state.page];
    if (cursor) params.set('cursor', cursor);
    try {
      const data = await api(`/records?${params}`, { signal: state.listRequest.signal });
      if (seq !== state.sequence) return;
      const items = Array.isArray(data.items) ? data.items : [];
      $('explorer-count').textContent = String(items.length);
      $('page-info').textContent = `Trang ${state.page + 1}: ${items.length} mục / tổng ${data.total} bản ghi trong ${data.storage_backend} (${data.index}). ${data.has_more ? 'Còn trang tiếp.' : 'Hết trang.'}`;
      if (data.has_more) state.cursors[state.page + 1] = data.next_cursor;
      else state.cursors.length = state.page + 1;
      $('page-next').disabled = !data.has_more;
      $('page-back').disabled = state.page === 0;

      const frag = document.createDocumentFragment();
      for (const item of items) {
        const btn = node('button', '', 'result-card');
        btn.type = 'button';
        btn.append(node('strong', item.record_id, 'unit-id'));
        const timeStr = item.event_time || (item.source_time ? `${item.source_time} (chưa rõ múi giờ)` : 'Chưa có thời gian');
        btn.append(node('span', `${item.source_id} · ${item.source_kind} · ${timeStr}`, 'subtle'));
        btn.append(node(
          'span',
          state.stream === 'log'
            ? `[${display(item.severity)}] ${display(item.message_redacted)}`
            : `${display(item.metric_name)} · ${display(item.entity)} · ${item.value === null ? 'Thiếu giá trị' : item.value} ${display(item.unit)}`,
          'subtle'
        ));
        const flagged = item.preview_rule?.flagged === true;
        btn.append(node('span', flagged ? '● Vượt ngưỡng rule xem trước' : '○ Trong ngưỡng xem trước', flagged ? 'flag' : 'ok-flag'));
        btn.addEventListener('click', () => {
          if (seq === state.sequence) openDetail(item, btn);
        });
        frag.append(btn);
      }
      $('explorer-results').append(frag);
      if (state.stream === 'metric') renderMeasurements(items, data.metric_threshold);
      setStatus(
        'explorer-status',
        items.length ? `Đã nạp ${items.length} bản ghi ${state.stream} từ ${data.storage_backend}.` : 'Không có bản ghi khớp bộ lọc hiện tại.',
        items.length ? 'ready' : 'empty'
      );
    } catch (err) {
      if (err.name === 'AbortError' || seq !== state.sequence) return;
      setStatus('explorer-status', `Không tải được dữ liệu: ${err.message}`, 'error');
    }
  }

  function renderMlDetail(item, button) {
    document.querySelectorAll('#ml-results .result-card').forEach((el) => el.setAttribute('aria-current', 'false'));
    button.setAttribute('aria-current', 'true');
    const target = $('ml-detail');
    target.replaceChildren();
    const ml = item.ml_analysis || {};
    const dl = node('dl', '', 'field-grid');
    [
      ['Record ID', item.record_id],
      ['Source ID / Locator', `${item.source_id} · ${display(item.source_locator)}`],
      ['Thời gian', item.event_time || (item.source_time ? `${item.source_time} (chưa rõ múi giờ)` : 'Chưa có')],
      ['Service / Host', `${display(item.service)} / ${display(item.host)}`],
      ...(item.stream === 'log'
        ? [['Severity', item.severity], ['Nội dung đã khử nhạy cảm', item.message_redacted]]
        : [['Metric', item.metric_name], ['Giá trị / Đơn vị', `${item.value === null ? 'Thiếu giá trị (gap)' : item.value} ${display(item.unit)}`]]),
      ['Model ID', ml.model_id],
      ['Hybrid OR (IF > HOẶC Rule)', ml.hybrid_or_flagged ? 'Đã gắn cờ' : 'Không gắn cờ'],
    ].forEach(([l, v]) => addField(dl, l, v));
    target.append(dl);

    if (ml.iforest) {
      target.append(node('h3', '1. Thành phần Isolation Forest (so sánh >)'));
      const idl = node('dl', '', 'field-grid');
      [
        ['Điểm IF (cao hơn = bất thường hơn)', ml.iforest.score],
        ['Ngưỡng phân vị', ml.iforest.threshold],
        ['Phép so sánh', ml.iforest.comparator],
        ['Kích hoạt IF', ml.iforest.flagged ? 'Có (score > threshold)' : 'Không'],
      ].forEach(([l, v]) => addField(idl, l, v));
      target.append(idl);
    }

    if (ml.median_mad) {
      target.append(node('h3', '2. Thành phần Thống kê bền vững Median/MAD (so sánh >)'));
      const mdl = node('dl', '', 'field-grid');
      [
        ['Độ lệch chuẩn hóa MAD', ml.median_mad.score],
        ['Ngưỡng phân vị MAD', ml.median_mad.threshold],
        ['Phép so sánh / Chính sách MAD=0', `${ml.median_mad.comparator} (${ml.median_mad.mad_zero_policy})`],
        ['Kích hoạt Median/MAD', ml.median_mad.flagged ? 'Có (score > threshold)' : 'Không'],
      ].forEach(([l, v]) => addField(mdl, l, v));
      target.append(mdl);
    }

    if (ml.rule) {
      target.append(node('h3', '3. Thành phần Rule cứng tách biệt'));
      const rdl = node('dl', '', 'field-grid');
      [
        ['Trường / Phép so sánh', `${ml.rule.feature} ${ml.rule.comparator}`],
        ['Ngưỡng Rule', Array.isArray(ml.rule.threshold) ? ml.rule.threshold.join(', ') : ml.rule.threshold],
        ['Giá trị quan sát', ml.rule.observed],
        ['Kích hoạt Rule', ml.rule.flagged ? 'Có' : 'Không'],
      ].forEach(([l, v]) => addField(rdl, l, v));
      target.append(rdl);
    }
    setStatus('ml-detail-status', 'Đã hiển thị tách biệt 3 thành phần: Isolation Forest, Median/MAD và Rule.', 'ready');
  }

  async function runMlAnalysis(event) {
    if (event) event.preventDefault();
    const stream = $('ml-stream').value;
    const source_id = $('ml-source-id').value.trim();
    const quantile = Number($('ml-quantile').value);
    const metric_threshold = Number($('ml-threshold').value);
    const filter_mode = $('ml-filter-mode').value;
    if (!source_id) {
      setStatus('ml-status', 'Vui lòng nhập Source ID cần chạy phân tích ML.', 'error');
      return;
    }
    const seq = ++state.mlSequence;
    state.mlRequest?.abort();
    state.mlRequest = new AbortController();
    $('ml-results').replaceChildren();
    $('ml-detail').replaceChildren();
    $('ml-summary').hidden = true;
    $('ml-count').textContent = '—';
    setStatus('ml-status', `Đang chạy Isolation Forest (64 cây, seed=17) + Median/MAD trên ${stream}:${source_id}…`, 'loading');
    $('ml-submit').disabled = true;
    try {
      const res = await api('/analyze-ml', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          stream, source_id, quantile, metric_threshold, filter_mode, limit: 100, offset: 0,
        }),
        signal: state.mlRequest.signal,
      });
      if (seq !== state.mlSequence) return;
      const c = res.counts;
      const sum = $('ml-summary');
      sum.replaceChildren();
      sum.append(node('p', res.notice, 'notice'));
      const dl = node('dl', '', 'field-grid');
      [
        ['Model / Đặc trưng', `${res.model_id} (${res.feature_names.join(', ')})`],
        ['Đầu vào / Chấm được / Khuyết', `${c.input} / ${c.scoreable} / ${c.not_scoreable}`],
        ['Ngưỡng IF (>) / Cờ IF', `${res.if_threshold} → ${c.iforest_flagged} cờ`],
        ['Ngưỡng MAD (>) / Cờ MAD', `${res.mad_threshold} → ${c.median_mad_flagged} cờ`],
        ['Cờ Rule cứng', `${c.rule_flagged} cờ`],
        ['Tổng cờ Hybrid OR (IF ∪ Rule)', `${c.hybrid_or_flagged} cờ`],
      ].forEach(([l, v]) => addField(dl, l, v));
      sum.append(dl);
      sum.hidden = false;

      const items = Array.isArray(res.items) ? res.items : [];
      $('ml-count').textContent = `${items.length} / ${res.filtered_total}`;
      const frag = document.createDocumentFragment();
      for (const item of items) {
        const btn = node('button', '', 'result-card');
        btn.type = 'button';
        const ml = item.ml_analysis || {};
        const ifPart = ml.iforest ? `IF=${ml.iforest.score} (${ml.iforest.flagged ? '>' : '<='} ${ml.iforest.threshold})` : 'IF=N/A';
        const rulePart = `Rule=${ml.rule?.flagged ? 'CÓ' : 'KHÔNG'}`;
        btn.append(node('strong', item.record_id, 'unit-id'));
        btn.append(node('span', `${display(item.source_locator)} · ${item.event_time || item.source_time || '—'} · ${ifPart} · ${rulePart}`, 'subtle'));
        btn.append(node(
          'span',
          stream === 'log'
            ? `[${display(item.severity)}] ${display(item.message_redacted)}`
            : `${display(item.metric_name)} · ${display(item.entity)} · ${item.value === null ? 'Thiếu giá trị' : item.value} ${display(item.unit)}`,
          'subtle'
        ));
        btn.append(node(
          'span',
          ml.hybrid_or_flagged ? '● Cờ Hybrid OR (IF > ngưỡng hoặc Rule)' : '○ Không vượt ngưỡng',
          ml.hybrid_or_flagged ? 'flag' : 'ok-flag'
        ));
        btn.addEventListener('click', () => renderMlDetail(item, btn));
        frag.append(btn);
      }
      $('ml-results').append(frag);
      setStatus(
        'ml-status',
        `Hoàn tất phân tích ML trên ${c.input} bản ghi (${res.storage_backend}): ${c.iforest_flagged} cờ Isolation Forest, ${c.rule_flagged} cờ Rule, ${c.hybrid_or_flagged} cờ Hybrid OR.`,
        items.length ? 'ready' : 'empty'
      );
    } catch (err) {
      if (err.name === 'AbortError' || seq !== state.mlSequence) return;
      setStatus('ml-status', `Phân tích ML thất bại: ${err.message}`, 'error');
    } finally {
      $('ml-submit').disabled = false;
    }
  }

  $('upload-source-kind').addEventListener('change', () => {
    const isVnpt = $('upload-source-kind').value === 'VNPT_AUTHORIZED';
    $('vnpt-confirm-wrap').hidden = !isVnpt;
    if (!isVnpt) $('upload-authorized').checked = false;
  });

  $('upload-stream').addEventListener('change', () => {
    const stream = $('upload-stream').value;
    const fmt = $('upload-format').value;
    if ($('upload-source-id').value.startsWith('custom-demo-')) {
      $('upload-source-id').value = `custom-demo-${stream}`;
    }
    if ($('upload-filename').value.startsWith('sample-')) {
      $('upload-filename').value = `sample-${stream}.${fmt}`;
    }
  });

  $('upload-format').addEventListener('change', () => {
    const stream = $('upload-stream').value;
    const fmt = $('upload-format').value;
    if ($('upload-filename').value.startsWith('sample-')) {
      $('upload-filename').value = `sample-${stream}.${fmt}`;
    }
  });

  $('upload-file').addEventListener('change', async (event) => {
    const file = event.target.files?.[0];
    if (!file) return;
    if (file.size > state.maxBytes) {
      setStatus('upload-status', `Tệp quá lớn (${file.size} bytes > giới hạn ${state.maxBytes} bytes).`, 'error');
      return;
    }
    const lower = file.name.toLowerCase();
    if (lower.endsWith('.csv')) $('upload-format').value = 'csv';
    else if (lower.endsWith('.jsonl')) $('upload-format').value = 'jsonl';
    $('upload-filename').value = file.name;
    try {
      const text = await file.text();
      $('upload-content').value = text;
      setStatus('upload-status', `Đã đọc tệp ${file.name} (${file.size} bytes). Bấm “Tải lên & Nạp vào kho” để xử lý.`, 'ready');
    } catch {
      setStatus('upload-status', 'Không đọc được nội dung tệp cục bộ.', 'error');
    }
  });

  $('fill-sample').addEventListener('click', () => {
    const stream = $('upload-stream').value;
    const fmt = $('upload-format').value;
    $('upload-source-id').value = `custom-demo-${stream}`;
    $('upload-filename').value = `sample-${stream}.${fmt}`;
    $('upload-source-kind').value = 'SYNTHETIC';
    $('vnpt-confirm-wrap').hidden = true;
    $('upload-authorized').checked = false;
    $('upload-content').value = sampleData(stream, fmt);
    setStatus('upload-status', `Đã điền dữ liệu mẫu ${stream.toUpperCase()} (${fmt.toUpperCase()}). Bấm “Tải lên & Nạp vào kho”.`, 'ready');
  });

  $('clear-form').addEventListener('click', () => {
    $('upload-file').value = '';
    $('upload-content').value = '';
    $('upload-summary').hidden = true;
    $('quarantine-box').hidden = true;
    setStatus('upload-status', 'Đã xóa nội dung biểu mẫu.');
  });

  $('upload-form').addEventListener('submit', handleUpload);
  $('refresh-sources').addEventListener('click', loadCapabilities);
  $('tab-log').addEventListener('click', () => setStream('log'));
  $('tab-metric').addEventListener('click', () => setStream('metric'));
  $('filter-form').addEventListener('submit', (e) => { e.preventDefault(); applyFiltersAndLoad(); });
  $('explorer-reset').addEventListener('click', () => {
    resetTransientFilters({ keepSource: false });
    applyFiltersAndLoad();
  });
  $('explorer-refresh').addEventListener('click', () => loadExplorer());
  $('page-next').addEventListener('click', () => {
    if (state.cursors[state.page + 1] === undefined) return;
    state.page++;
    loadExplorer();
  });
  $('page-back').addEventListener('click', () => {
    if (!state.page) return;
    state.page--;
    loadExplorer();
  });
  $('ml-form').addEventListener('submit', runMlAnalysis);

  loadCapabilities().then(() => applyFiltersAndLoad());
})();
