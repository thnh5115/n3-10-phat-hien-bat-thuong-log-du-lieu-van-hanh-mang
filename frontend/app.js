(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const Shell = typeof window !== 'undefined' ? window.N310Shell : null;

  const state = {
    stream: new URLSearchParams(location.search).get('stream') === 'metric' ? 'metric' : 'log',
    listRequest: null,
    detailRequest: null,
    healthRequest: null,
    sequence: 0,
    healthSequence: 0,
    dataMode: null,
    storageBackend: null,
  };

  const value = (v) => (v === null || v === undefined || v === '' ? 'Chưa có dữ liệu' : String(v));
  const origins = {
    PUBLIC_REAL: 'Benchmark công khai (không phải VNPT)',
    PUBLIC_SYNTHETIC: 'Nguồn công khai tổng hợp',
    SYNTHETIC: 'Dữ liệu mẫu synthetic',
  };

  function origin(item) {
    const declared = item?.data_origin ?? item?.data_kind;
    if (Object.hasOwn(origins, declared)) return declared;
    // Legacy fixture has no item-level origin; never infer PUBLIC_REAL from /health.
    return declared == null && state.dataMode === 'synthetic-local' ? 'SYNTHETIC' : null;
  }

  function safeLocator(ref) {
    return typeof ref === 'string'
      && ref.length <= 128
      && /^(?:[A-Za-z0-9_-]+(?::|-)source|(?:[A-Za-z0-9_-]+:)?line:[1-9][0-9]{0,9}|[A-Za-z0-9_-]+:[1-9][0-9]{0,9})$/.test(ref)
      ? ref
      : null;
  }

  function sourceTime(item) {
    if (typeof item.source_time !== 'string' || !item.source_time) return null;
    return /(?:Z|[+-][0-9]{2}:[0-9]{2})$/i.test(item.source_time)
      ? item.source_time
      : `${item.source_time} (múi giờ chưa xác định)`;
  }

  function scopedMode(mode) {
    state.dataMode = mode;
    $('source-scope').textContent = mode === 'PUBLIC_REAL'
      ? 'Lab cục bộ · Benchmark công khai (không phải VNPT); cảnh báo là tín hiệu kiểm tra, không đồng nghĩa sự cố.'
      : mode === 'synthetic-local' || mode === 'SYNTHETIC'
        ? 'Lab cục bộ · Dữ liệu mẫu synthetic; cảnh báo là tín hiệu kiểm tra (≠ sự cố/RCA, không phải VNPT).'
        : mode === 'PUBLIC_SYNTHETIC'
          ? 'Lab cục bộ · Nguồn công khai tổng hợp (không phải VNPT); cảnh báo là tín hiệu kiểm tra.'
          : 'Lab cục bộ · Chưa xác minh được chế độ nguồn API.';
    $('data-origin').textContent = mode === 'synthetic-local' ? 'SYNTHETIC' : Object.hasOwn(origins, mode) ? mode : 'chưa xác định';
  }

  function node(tag, textContent, className) {
    const element = document.createElement(tag);
    element.textContent = textContent;
    if (className) element.className = className;
    return element;
  }

  function clear(element) {
    if (element) element.replaceChildren();
  }

  function field(parent, label, data) {
    const row = node('div', '', 'field');
    row.append(node('dt', label), node('dd', value(data)));
    parent.append(row);
  }

  function status(id, textContent, mode = '') {
    const target = $(id);
    if (!target) return;
    target.textContent = textContent;
    target.dataset.mode = mode;
    if (id === 'explorer-status' && $('w08-status-strip')) {
      $('w08-status-strip').hidden = mode === 'ready';
    }
    if (id === 'explorer-detail-status' || id === 'detail-status') {
      target.hidden = mode === 'ready';
    }
  }

  function renderEmptyGuidance(target, titleText, bodyText) {
    if (!target) return;
    clear(target);
    const wrap = node('div', '', 'empty-guidance');
    const icon = node('span', '↖', 'empty-icon');
    icon.setAttribute('aria-hidden', 'true');
    wrap.append(icon, node('h3', titleText), node('p', bodyText));
    target.append(wrap);
  }

  function updateSummary({ source, count, method } = {}) {
    if (source !== undefined && $('summary-source')) $('summary-source').textContent = source;
    if (count !== undefined && $('summary-count')) $('summary-count').textContent = count;
    if (method !== undefined && $('summary-method')) $('summary-method').textContent = method;
  }

  async function getJson(path, signal) {
    const response = await fetch(path, {
      signal,
      headers: { Accept: 'application/json' },
      credentials: 'same-origin',
    });
    if (!response.ok) {
      const requestId = response.headers.get('x-request-id');
      throw new Error(`HTTP ${response.status}${requestId ? ` · request_id: ${requestId}` : ''}`);
    }
    return response.json();
  }

  async function probeW08Health() {
    state.healthSequence += 1;
    const seq = state.healthSequence;
    state.healthRequest?.abort();
    state.healthRequest = new AbortController();
    try {
      const health = await getJson('/health', state.healthRequest.signal);
      if (seq !== state.healthSequence) return;
      scopedMode(health?.data_mode ?? health?.mode);
      state.storageBackend = health?.storage_backend || 'FILE_SNAPSHOT';
      if ($('storage-origin')) {
        $('storage-origin').textContent = health?.storage_backend === 'OPENSEARCH'
          ? 'OpenSearch local'
          : 'Snapshot tệp local';
      }
    } catch (error) {
      if (seq !== state.healthSequence || error.name === 'AbortError') return;
      scopedMode(null);
      state.storageBackend = null;
      if ($('storage-origin')) {
        $('storage-origin').textContent = 'Kho chưa kết nối';
      }
    }
  }

  /* Legacy First-20 Workspace (/anomalies?limit=20) */
  function setStream(stream, updateUrl = true) {
    state.stream = stream === 'metric' ? 'metric' : 'log';
    $('stream-log').setAttribute('aria-pressed', String(state.stream === 'log'));
    $('stream-metric').setAttribute('aria-pressed', String(state.stream === 'metric'));
    $('list-title').textContent = state.stream === 'log' ? 'Log · phát hiện' : 'Metric · phát hiện';
    if (updateUrl) {
      const url = Shell ? Shell.buildExploreUrl({ view: 'legacy', stream: state.stream }) : `/?view=legacy&stream=${state.stream}`;
      history.replaceState(null, '', url);
    }
    loadList();
  }

  function card(item, index, sequence) {
    const button = node('button', '', 'result-card');
    button.type = 'button';
    button.append(node('strong', value(item.unit_id), 'unit-id'));
    const timeLabel = item.window?.start ?? item.event_time ?? sourceTime(item);
    button.append(
      node(
        'span',
        `${state.stream.toUpperCase()} #${index + 1} · ${value(timeLabel)} · ${item.flagged === true ? 'Đã gắn cờ' : 'Chưa gắn cờ'}`,
        'subtle'
      )
    );
    button.addEventListener('click', () => {
      if (sequence === state.sequence) loadDetail(item.unit_id, button);
    });
    return button;
  }

  async function loadList() {
    state.sequence += 1;
    const sequence = state.sequence;
    state.listRequest?.abort();
    state.detailRequest?.abort();
    state.listRequest = new AbortController();
    clear($('results'));
    renderEmptyGuidance($('detail'), 'Chọn một phát hiện', 'Điểm thành phần và nguồn chứng cứ sẽ hiện ở đây.');
    $('count').textContent = '—';
    status('detail-status', 'Chọn một phát hiện.', '');
    status('status', `Đang nạp ${state.stream}…`, 'loading');
    updateSummary({
      source: `Danh sách cũ (${state.stream === 'log' ? 'Log' : 'Metric'})`,
      count: 'Đang nạp…',
      method: 'Tương thích 20 mục đầu',
    });
    try {
      const health = await getJson('/health', state.listRequest.signal);
      if (sequence !== state.sequence) return;
      scopedMode(health?.data_mode ?? health?.mode);
      if ($('storage-origin')) {
        $('storage-origin').textContent = health?.storage_backend === 'OPENSEARCH'
          ? 'OpenSearch local'
          : 'Snapshot tệp local';
      }
    } catch (error) {
      if (sequence !== state.sequence || error.name === 'AbortError') return;
      scopedMode(null);
      if ($('storage-origin')) $('storage-origin').textContent = 'Kho chưa kết nối';
    }
    try {
      const data = await getJson(`/anomalies?stream=${encodeURIComponent(state.stream)}&limit=20`, state.listRequest.signal);
      if (sequence !== state.sequence) return;
      if (!data || !Array.isArray(data.items)) throw new Error('Phản hồi danh sách không đúng định dạng');
      const items = data.items.filter((item) => item && item.stream === state.stream && typeof item.unit_id === 'string');
      $('count').textContent = String(items.length);
      updateSummary({ count: `${items.length} mục (tối đa 20)` });
      if (!items.length) {
        status('status', 'Không có phát hiện trong luồng này (không suy ra hệ thống bình thường).', 'empty');
        return;
      }
      const fragment = document.createDocumentFragment();
      items.forEach((item, index) => fragment.append(card(item, index, sequence)));
      $('results').append(fragment);
      status('status', `${items.length} mục hiển thị.`, 'ready');
    } catch (error) {
      if (sequence !== state.sequence || error.name === 'AbortError') return;
      updateSummary({ count: 'Lỗi tải danh sách' });
      status('status', `Không tải được danh sách: ${error.message}.`, 'error');
    }
  }

  function component(parent, key, data) {
    const names = { iforest: 'Isolation Forest', baseline: 'Baseline', rule: 'Rule' };
    if (!Object.hasOwn(names, key)) return;
    const section = node('section', '', 'component');
    section.append(node('h3', names[key]));
    if (!data || typeof data !== 'object') {
      section.append(node('p', 'Thiếu bằng chứng thành phần.', 'missing'));
      parent.append(section);
      return;
    }
    const list = node('dl', '', 'field-grid');
    const measure = key === 'rule' ? 'observed' : 'score';
    [
      ['Giá trị', data[measure]],
      ['Ngưỡng', `${value(data.comparator)} ${value(data.threshold)}`],
      ['Kích hoạt', data.flagged === true ? 'Có' : data.flagged === false ? 'Không' : null],
    ].forEach(([label, datum]) => field(list, label, datum));
    section.append(list);
    parent.append(section);
  }

  function appendEvidenceModalButton(target, { title, scopeLabel, url, data }) {
    if (!Shell || !target) return;
    const bar = node('div', '', 'detail-actions');
    const btn = node('button', 'Mở bằng chứng & JSON', 'btn');
    btn.type = 'button';
    btn.addEventListener('click', () => {
      Shell.openEvidenceModal({
        title,
        scopeLabel,
        url,
        data,
        httpStatus: 'HTTP 200 OK',
        trigger: btn,
      });
    });
    bar.append(btn);
    target.append(bar);
  }

  function renderDetail(item, target = $('detail'), detailUrl = null) {
    clear(target);
    const provenance = item.provenance || {};
    const components = item.components || {};
    const componentNames = Object.entries(components)
      .filter(([key]) => ['iforest', 'baseline', 'rule'].includes(key))
      .map(([key]) => key);

    const hero = node('div', '', 'detail-hero');
    const heroHead = node('div', '', 'detail-hero-head');
    heroHead.append(
      node('span', item.flagged === true ? 'Đã gắn cờ' : 'Chưa gắn cờ', item.flagged === true ? 'badge amber' : 'badge muted'),
      node('span', value(item.window?.start ?? item.event_time ?? sourceTime(item)))
    );
    hero.append(heroHead, node('p', value(item.unit_id), 'detail-hero-main'));
    target.append(hero);

    const basics = node('dl', '', 'field-grid');
    [
      ['Nguồn', item.source_id ?? provenance.source_id ?? provenance.source],
      ['Phân loại', origin(item) ? origins[origin(item)] : 'Chưa xác định'],
      ['Phương pháp', item.method === 'hybrid_or' || item.method === 'baseline_iforest_or' ? componentNames.join(' OR ') : item.method],
      ['Luồng / Đơn vị', `${value(item.stream)} · ${value(item.unit_kind)}`],
    ].forEach(([label, textVal]) => field(basics, label, textVal));
    target.append(basics);

    if (!componentNames.length) target.append(node('p', 'Thiếu bằng chứng thành phần.', 'missing'));
    Object.entries(components).forEach(([key, data]) => component(target, key, data));

    const tech = node('details', '', 'detail-tech');
    tech.append(node('summary', 'Thông tin kỹ thuật'));
    const techDl = node('dl', '', 'field-grid');
    const safeRefs = Array.isArray(item.evidence_refs) ? item.evidence_refs.map(safeLocator).filter(Boolean) : [];
    [
      ['Kết thúc cửa sổ', item.window?.end],
      ['Thời gian nguồn', sourceTime(item)],
      ['Chất lượng thời gian', item.time_quality ?? provenance.time_quality],
      ['Vị trí nguồn', safeLocator(provenance.locator) ?? 'Chưa có locator an toàn'],
      ['Tham chiếu bằng chứng', safeRefs.length ? safeRefs.join(', ') : 'Không có'],
      ['Phiên bản dữ liệu', item.source_dataset_version ?? item.dataset_version ?? provenance.dataset_version],
      ['Mã đóng băng (SHA-256)', item.model_version],
      ['Contract', `${value(item.contract_version)}${item.canonical_complete === false ? ' (nghiên cứu)' : ''}`],
      ['Cờ chất lượng', Array.isArray(provenance.quality_flags) && provenance.quality_flags.length ? provenance.quality_flags.join(', ') : 'Không có'],
    ].forEach(([label, textVal]) => field(techDl, label, textVal));
    tech.append(techDl);
    target.append(tech);

    appendEvidenceModalButton(target, {
      title: `Phát hiện ${value(item.unit_id)}`,
      scopeLabel: 'PHÁT HIỆN · JSON GỐC',
      url: detailUrl || `/anomalies/${encodeURIComponent(item.unit_id)}`,
      data: item,
    });
  }

  async function loadDetail(id, button) {
    state.detailRequest?.abort();
    const sequence = state.sequence;
    state.detailRequest = new AbortController();
    document.querySelectorAll('#results .result-card').forEach((c) => c.setAttribute('aria-current', 'false'));
    button.setAttribute('aria-current', 'true');
    clear($('detail'));
    status('detail-status', 'Đang nạp bằng chứng…', 'loading');
    try {
      const detailUrl = `/anomalies/${encodeURIComponent(id)}`;
      const data = await getJson(detailUrl, state.detailRequest.signal);
      if (sequence !== state.sequence || button.getAttribute('aria-current') !== 'true') return;
      if (!data || data.unit_id !== id || data.stream !== state.stream) throw new Error('Chi tiết không khớp luồng hoặc ID');
      renderDetail(data, $('detail'), detailUrl);
      status('detail-status', 'Đã nạp.', 'ready');
    } catch (error) {
      if (sequence !== state.sequence || error.name === 'AbortError') return;
      status('detail-status', `Không tải được chi tiết: ${error.message}.`, 'error');
    }
  }

  /* W08 Explorer (/api/w08/logs, /api/w08/metrics, /api/w08/anomalies) */
  const explorer = {
    view: 'logs',
    filters: {},
    cursors: [null],
    page: 0,
    request: null,
    detailRequest: null,
    sequence: 0,
    detailSequence: 0,
  };
  const explorerNames = { logs: 'Nhật ký', metrics: 'Đo lường', anomalies: 'Phát hiện' };
  const filterUI = typeof window !== 'undefined' ? window.N310Filters?.create({
    fields: { severity: 'severity', source_id: 'source_id', metric_name: 'metric_name', entity: 'entity' },
    start: 'start', end: 'end', range: 'w08-time-range', note: 'w08-filter-note',
    onChange() {
      if (ctx.scope !== 'w08' || (ctx.view !== 'records' && ctx.detectMode !== 'anomalies')) return;
      explorer.filters = readExplorerFilters(); resetExplorer(); loadExplorer();
    },
  }) : null;
  const text = (tag, content) => node(tag, value(content));

  function explorerStatus(message, mode = '') {
    status('explorer-status', message, mode);
  }

  function resetExplorer() {
    explorer.cursors = [null];
    explorer.page = 0;
  }

  function clearW08FilterInputs() {
    filterUI?.reset();
    for (const id of ['source_id', 'start', 'end', 'keyword', 'severity', 'metric_name', 'entity']) {
      if ($(id)) $(id).value = '';
    }
  }

  function abortW08AndLegacy() {
    filterUI?.cancel();
    explorer.sequence += 1;
    explorer.detailSequence += 1;
    explorer.request?.abort();
    explorer.detailRequest?.abort();
    state.sequence += 1;
    state.listRequest?.abort();
    state.detailRequest?.abort();
  }

  function syncW08StreamButtons(viewName) {
    const activeStream = viewName === 'metrics'
      ? 'metric'
      : viewName === 'logs'
        ? 'log'
        : $('explorer-stream').value === 'metric'
          ? 'metric'
          : 'log';
    if ($('w08-stream-log')) $('w08-stream-log').setAttribute('aria-pressed', String(activeStream === 'log'));
    if ($('w08-stream-metric')) $('w08-stream-metric').setAttribute('aria-pressed', String(activeStream === 'metric'));
  }

  async function changeView(view) {
    explorer.view = view;
    explorer.sequence += 1;
    explorer.request?.abort();
    explorer.detailRequest?.abort();
    for (const name of ['logs', 'metrics', 'anomalies', 'legacy']) {
      if ($(`view-${name}`)) $(`view-${name}`).setAttribute('aria-pressed', String(name === view));
    }
    $('anomaly-workspace').hidden = view !== 'legacy';
    $('explorer').hidden = view === 'legacy';
    if (view === 'legacy') {
      setStream(state.stream, false);
      return;
    }
    $('explorer-title').textContent = explorerNames[view];
    document.querySelectorAll('.log-filter').forEach((el) => {
      el.hidden = view !== 'logs';
    });
    document.querySelectorAll('.metric-filter').forEach((el) => {
      el.hidden = view !== 'metrics';
    });
    document.querySelectorAll('.anomaly-filter').forEach((el) => {
      el.hidden = view !== 'anomalies';
    });
    $('metric-table').hidden = view !== 'metrics';
    $('metric-chart').hidden = view !== 'metrics';
    syncW08StreamButtons(view);
    resetExplorer();
    const stream = view === 'metrics' ? 'metric' : view === 'logs' ? 'log' : $('explorer-stream').value;
    if (filterUI && !await filterUI.load(`/api/w08/filter-options?stream=${stream}`, { stream })) return;
    if (explorer.view !== view) return;
    explorer.filters = readExplorerFilters();
    loadExplorer();
  }

  function readExplorerFilters() {
    const fields = explorer.view === 'logs'
      ? ['source_id', 'start', 'end', 'keyword', 'severity']
      : explorer.view === 'metrics'
        ? ['source_id', 'start', 'end', 'metric_name', 'entity']
        : ['source_id', 'start', 'end', 'stream'];
    const filters = Object.fromEntries(
      fields
        .filter((key) => key !== 'stream' && $(key)?.value.trim())
        .map((key) => [key, (key === 'start' || key === 'end') && typeof window !== 'undefined'
          ? window.N310Filters?.utcValue($(key).value.trim()) ?? $(key).value.trim() : $(key).value.trim()])
    );
    if (explorer.view === 'anomalies') filters.stream = $('explorer-stream').value;
    return filters;
  }

  function validateTime(filters) {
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

  function explorerPath() {
    const params = new URLSearchParams({ ...explorer.filters, limit: '20' });
    const cursor = explorer.cursors[explorer.page];
    if (cursor !== null) params.set('cursor', cursor);
    return `/api/w08/${explorer.view}?${params.toString()}`;
  }

  function verifyEvidenceEnvelope(data) {
    if (!data || typeof data.available !== 'boolean' || !Object.hasOwn(data, 'reason') || !Object.hasOwn(data, 'record')) {
      throw new Error('Bằng chứng không đúng định dạng');
    }
    if (data.available && (!data.record || typeof data.record !== 'object')) {
      throw new Error('Bản ghi bằng chứng không đúng định dạng');
    }
    return data.available ? 'Đã xác minh bản ghi gốc' : `Không khả dụng (${value(data.reason)})`;
  }

  function severityBadgeClass(sev) {
    const s = String(sev || '').toUpperCase();
    if (s === 'ERROR' || s === 'CRITICAL' || s === 'FATAL') return 'badge danger';
    if (s === 'WARN' || s === 'WARNING') return 'badge amber';
    return 'badge muted';
  }

  function renderW08RecordTwoTier(detail, evidenceLabel, evidenceUrl, evidencePayload, target) {
    clear(target);
    const isLog = explorer.view === 'logs';
    const timeText = detail.event_time ?? sourceTime(detail) ?? 'Chưa rõ thời gian';

    // Tier 1: Prominent content hero + 3 concise Vietnamese fields
    const hero = node('div', '', 'detail-hero');
    const heroHead = node('div', '', 'detail-hero-head');
    heroHead.append(
      node('span', isLog ? value(detail.severity || 'LOG') : 'METRIC', isLog ? severityBadgeClass(detail.severity) : 'badge'),
      node('span', timeText)
    );
    const mainText = isLog
      ? value(detail.message_redacted)
      : `${value(detail.metric_name)} = ${detail.value === null ? 'Thiếu giá trị (gap)' : value(detail.value)} ${detail.unit ?? ''}`.trim();
    hero.append(heroHead, node('p', mainText, 'detail-hero-main'));
    target.append(hero);

    const summaryDl = node('dl', '', 'field-grid');
    field(summaryDl, 'Nguồn', detail.source_id);
    if (!isLog) {
      field(summaryDl, 'Đối tượng', detail.entity);
      field(summaryDl, 'Đơn vị', detail.unit);
    }
    field(summaryDl, 'Bằng chứng', evidenceLabel);
    target.append(summaryDl);

    // Tier 2: Technical metadata tucked neatly inside <details>
    const tech = node('details', '', 'detail-tech');
    tech.append(node('summary', 'Thông tin kỹ thuật'));
    const techDl = node('dl', '', 'field-grid');
    [
      ['Mã bản ghi', detail.record_id],
      ['Mã bằng chứng', detail.evidence_ref],
      ['Thời gian gốc', sourceTime(detail) ?? detail.event_time],
      ['Cờ chất lượng', Array.isArray(detail.quality_flags) && detail.quality_flags.length ? detail.quality_flags.join(', ') : 'Không có'],
    ].forEach(([k, v]) => field(techDl, k, v));
    tech.append(techDl);
    target.append(tech);

    appendEvidenceModalButton(target, {
      title: `Bằng chứng ${value(detail.record_id)}`,
      scopeLabel: 'W08 · REGISTERED',
      url: evidenceUrl,
      data: evidencePayload || detail,
    });
  }

  async function openExplorer(item, button) {
    explorer.detailRequest?.abort();
    explorer.detailRequest = new AbortController();
    const sequence = explorer.sequence;
    const detailSequence = ++explorer.detailSequence;
    const target = $('explorer-detail');
    clear(target);
    document.querySelectorAll('#explorer-results .result-card').forEach((el) => el.setAttribute('aria-current', 'false'));
    button.setAttribute('aria-current', 'true');
    status('explorer-detail-status', 'Đang nạp chi tiết…', 'loading');
    try {
      const path = explorer.view === 'logs'
        ? `/api/w08/logs/${encodeURIComponent(item.record_id)}`
        : explorer.view === 'anomalies'
          ? `/anomalies/${encodeURIComponent(item.unit_id)}`
          : null;
      const detail = path ? await getJson(path, explorer.detailRequest.signal) : item;
      if (sequence !== explorer.sequence || detailSequence !== explorer.detailSequence) return;
      if (
        path
        && (detail[explorer.view === 'logs' ? 'record_id' : 'unit_id'] !== (item.record_id ?? item.unit_id)
          || (explorer.view === 'anomalies' && detail.stream !== explorer.filters.stream))
      ) {
        throw new Error('ID/luồng chi tiết không khớp');
      }

      const ref = detail.evidence_ref;
      let evidencePayload = null;
      let evidenceUrl = path;
      let evidenceLabel = 'Không có tham chiếu';
      if (typeof ref === 'string' && ref.length && ref.length <= 256) {
        evidenceUrl = `/api/w08/evidence/${encodeURIComponent(ref)}`;
        evidencePayload = await getJson(evidenceUrl, explorer.detailRequest.signal);
        if (sequence !== explorer.sequence || detailSequence !== explorer.detailSequence) return;
        evidenceLabel = verifyEvidenceEnvelope(evidencePayload);
      }

      if (explorer.view === 'anomalies') {
        renderDetail(detail, target, path);
      } else {
        renderW08RecordTwoTier(detail, evidenceLabel, evidenceUrl, evidencePayload, target);
      }
      status('explorer-detail-status', 'Đã nạp.', 'ready');
    } catch (error) {
      if (sequence !== explorer.sequence || detailSequence !== explorer.detailSequence || error.name === 'AbortError') return;
      status('explorer-detail-status', `Không tải được chi tiết: ${error.message}.`, 'error');
    }
  }

  function renderMeasurements(items) {
    const body = $('metric-body');
    clear(body);
    const chart = $('metric-chart');
    clear(chart);
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('viewBox', '0 0 600 180');
    svg.setAttribute('aria-hidden', 'true');
    const numeric = items.filter((item) => typeof item.value === 'number' && Number.isFinite(item.value));
    const keys = new Set(
      numeric.map((item) => JSON.stringify([item.entity, item.unit, item.event_time ? 'event' : item.source_time ? 'source_unknown' : 'none']))
    );
    const plot = keys.size === 1 && numeric.length > 0;
    const low = plot ? Math.min(...numeric.map((item) => item.value)) : 0;
    const high = plot ? Math.max(...numeric.map((item) => item.value)) : 0;
    let previous = null;

    items.forEach((item, index) => {
      const row = document.createElement('tr');
      const date = item.event_time ?? sourceTime(item) ?? 'Chưa có dữ liệu';
      for (const datum of [
        date,
        item.entity,
        item.value === null ? 'Thiếu giá trị (gap)' : item.value,
        item.unit,
        Array.isArray(item.quality_flags) && item.quality_flags.length ? item.quality_flags.join(', ') : '—',
      ]) {
        row.append(text('td', datum));
      }
      body.append(row);

      const number = typeof item.value === 'number' && Number.isFinite(item.value) ? item.value : null;
      const basis = item.event_time ? 'event_time' : item.source_time ? 'source_time_unknown_zone' : null;
      const current = !plot || number === null || !basis
        ? null
        : {
            x: 25 + index * 27,
            y: 160 - 140 * (number - low) / (high - low || 1),
            entity: item.entity,
            unit: item.unit,
            basis,
          };
      if (previous && current && previous.entity === current.entity && previous.unit === current.unit && previous.basis === current.basis) {
        const line = document.createElementNS('http://www.w3.org/2000/svg', 'line');
        for (const [key, datum] of Object.entries({ x1: previous.x, y1: previous.y, x2: current.x, y2: current.y })) {
          line.setAttribute(key, String(datum));
        }
        svg.append(line);
      }
      if (current) {
        const dot = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
        dot.setAttribute('cx', String(current.x));
        dot.setAttribute('cy', String(current.y));
        dot.setAttribute('r', '3');
        svg.append(dot);
      }
      previous = current;
    });
    if (plot) chart.append(svg);
    chart.append(
      node(
        'p',
        plot
          ? `Min ${low} · Max ${high} (ngắt đoạn tại điểm gap, không gán 0).`
          : 'Lọc về 1 Entity + 1 đơn vị để vẽ đồ thị; xem bảng gốc bên dưới.',
        'notice'
      )
    );
  }

  async function loadExplorer() {
    if (explorer.view === 'legacy') return;
    const invalid = validateTime(explorer.filters);
    explorer.sequence += 1;
    explorer.detailSequence += 1;
    explorer.request?.abort();
    explorer.detailRequest?.abort();
    const sequence = explorer.sequence;
    clear($('explorer-results'));
    renderEmptyGuidance($('explorer-detail'), 'Chọn một bản ghi', 'Nội dung chi tiết và nút mở JSON bằng chứng sẽ hiện ở đây.');
    clear($('metric-body'));
    clear($('metric-chart'));
    $('explorer-count').textContent = '—';
    $('page-info').textContent = 'Trang —';
    $('page-next').disabled = true;
    $('page-back').disabled = true;
    status('explorer-detail-status', 'Chọn một bản ghi.', 'ready');
    if (invalid) {
      explorerStatus(invalid, 'error');
      updateSummary({ count: 'Lỗi bộ lọc thời gian' });
      return;
    }
    explorer.request = new AbortController();
    explorerStatus('Đang nạp dữ liệu…', 'loading');
    updateSummary({ count: 'Đang nạp…' });
    try {
      const data = await getJson(explorerPath(), explorer.request.signal);
      if (sequence !== explorer.sequence) return;
      if (
        !data
        || data.contract_version !== 'n310-w08-local-v1'
        || !Array.isArray(data.items)
        || !Number.isSafeInteger(data.total)
        || data.total < 0
        || typeof data.has_more !== 'boolean'
        || !(data.next_cursor === null || typeof data.next_cursor === 'string')
        || data.has_more !== (typeof data.next_cursor === 'string' && data.next_cursor.length > 0)
      ) {
        throw new Error('Phản hồi phân trang/contract không đúng định dạng');
      }
      const backendLabel = data.storage_backend === 'OPENSEARCH' ? 'OpenSearch' : 'Snapshot tệp';
      $('explorer-mode').textContent = backendLabel;
      const items = data.items;
      if (items.some((item) => !item || typeof (explorer.view === 'anomalies' ? item.unit_id : item.record_id) !== 'string')) {
        throw new Error('ID bản ghi không đúng định dạng');
      }
      const totalPages = Math.max(1, Math.ceil(data.total / 20));
      $('page-info').textContent = `Trang ${explorer.page + 1} / ${totalPages}`;
      $('explorer-count').textContent = `${items.length} / ${data.total}`;
      updateSummary({
        count: `${data.total} bản ghi`,
        method: `Rule-only W08 · ${backendLabel}`,
      });
      if (data.has_more) explorer.cursors[explorer.page + 1] = data.next_cursor;
      else explorer.cursors.length = explorer.page + 1;
      $('page-next').disabled = !data.has_more;
      $('page-back').disabled = explorer.page === 0;

      const fragment = document.createDocumentFragment();
      items.forEach((item) => {
        const id = explorer.view === 'anomalies' ? item?.unit_id : item?.record_id;
        if (typeof id !== 'string') throw new Error('ID bản ghi không đúng định dạng');
        const button = node('button', '', 'result-card');
        button.type = 'button';

        if (explorer.view === 'logs') {
          button.append(node('span', value(item.message_redacted), 'row-primary'));
          const meta = node('span', '', 'row-meta');
          meta.append(
            node('span', value(item.severity || 'LOG'), severityBadgeClass(item.severity)),
            node('span', value(item.event_time ?? sourceTime(item))),
            node('span', `· ${value(item.source_id)}`)
          );
          button.append(meta);
        } else if (explorer.view === 'metrics') {
          const valStr = item.value === null ? 'Thiếu giá trị (gap)' : `${value(item.value)} ${item.unit ?? ''}`.trim();
          button.append(node('span', `${value(item.metric_name)}: ${valStr}`, 'row-primary'));
          button.append(node('span', `${value(item.entity)} · ${value(item.event_time ?? sourceTime(item))}`, 'row-meta'));
        } else {
          button.append(node('strong', id, 'unit-id'));
          button.append(node('span', `${value(item.event_time ?? sourceTime(item))} · ${item.flagged === true ? 'Đã gắn cờ' : 'Chưa xác định'}`, 'subtle'));
        }

        button.addEventListener('click', () => {
          if (sequence === explorer.sequence) openExplorer(item, button);
        });
        fragment.append(button);
      });
      $('explorer-results').append(fragment);
      if (explorer.view === 'metrics') renderMeasurements(items);
      explorerStatus(
        items.length ? `${items.length} mục` : 'Không có bản ghi khớp bộ lọc (không suy ra hệ thống bình thường).',
        items.length ? 'ready' : 'empty'
      );
    } catch (error) {
      if (sequence !== explorer.sequence || error.name === 'AbortError') return;
      $('explorer-mode').textContent = 'Lỗi';
      updateSummary({ count: `Lỗi (${error.message})` });
      explorerStatus(`Không tải được dữ liệu: ${error.message}.`, 'error');
    }
  }

  /* Unified Page Coordinator */
  const ctx = {
    scope: 'w08',
    dataset: 'registered',
    sourceId: '',
    stream: 'log',
    view: 'records',
    detectMode: 'point-rule',
    invalidCustomSource: false,
  };

  function hideAllWorkspaces() {
    for (const id of [
      'explorer',
      'point-rule-workspace',
      'custom-explorer-workspace',
      'custom-ml-workspace',
      'anomaly-workspace',
      'custom-unavailable-box',
      'controls-records-box',
    ]) {
      if ($(id)) $(id).hidden = true;
    }
  }

  function updateMainTabsUI() {
    const isCustom = ctx.scope === 'custom' && !ctx.invalidCustomSource;
    const analysisTab = $('tab-analysis');
    if (analysisTab) {
      analysisTab.disabled = !isCustom;
      analysisTab.title = isCustom
        ? 'Phân tích Isolation Forest, Median/MAD và Rule trên nguồn tùy chỉnh'
        : 'Chỉ bật cho nguồn tùy chỉnh; W08 giữ phương pháp Rule-only';
    }
    for (const btn of document.querySelectorAll('[data-main-view]')) {
      btn.setAttribute('aria-pressed', String(btn.dataset.mainView === ctx.view));
    }
    if ($('view-legacy')) {
      $('view-legacy').setAttribute('aria-pressed', String(ctx.view === 'legacy'));
    }
  }

  function updateContextBadges(customMeta = null) {
    const badge = $('kind-badge');
    if (!badge) return;
    if (ctx.scope === 'w08') {
      if (ctx.dataset === 'controls') {
        badge.className = 'badge amber';
        badge.textContent = 'BỘ ĐỐI CHỨNG';
      } else {
        badge.className = 'badge';
        badge.textContent = state.dataMode === 'PUBLIC_REAL' ? 'PUBLIC_REAL' : 'SYNTHETIC';
      }
    } else if (customMeta) {
      badge.className = customMeta.source_kind === 'VNPT_AUTHORIZED' ? 'badge amber' : 'badge';
      badge.textContent = customMeta.source_kind || 'CUSTOM';
    } else {
      badge.className = 'badge danger';
      badge.textContent = 'KHÔNG KHẢ DỤNG';
    }
  }

  function syncUrl(push = true) {
    if (!Shell) return;
    const targetUrl = Shell.buildExploreUrl(ctx);
    const currentUrl = location.pathname + location.search;
    if (targetUrl === currentUrl) return;
    if (push) history.pushState(null, '', targetUrl);
    else history.replaceState(null, '', targetUrl);
  }

  function applyContext(nextCtx, { pushHistory = true, resetFilters = false, notify = '' } = {}) {
    abortW08AndLegacy();
    window.N310PointRule?.deactivate();
    window.N310CustomExplore?.deactivate();

    Object.assign(ctx, nextCtx);
    if (ctx.scope !== 'custom' && ctx.view === 'analysis') {
      ctx.view = ctx.dataset === 'controls' ? 'detections' : 'records';
    }
    if (ctx.dataset === 'controls') {
      ctx.detectMode = 'point-rule';
    }

    if (resetFilters) {
      clearW08FilterInputs();
      window.N310PointRule?.clearFilters?.();
      window.N310CustomExplore?.clearFilters?.();
    }

    hideAllWorkspaces();
    updateMainTabsUI();
    syncUrl(pushHistory);
    if (notify && Shell) Shell.toast(notify);

    const selectEl = $('context-source');

    if (ctx.view === 'legacy') {
      $('anomaly-workspace').hidden = false;
      if ($('advanced-legacy-menu')) $('advanced-legacy-menu').open = false;
      setStream(ctx.stream, false);
      return;
    }

    if (ctx.scope === 'w08') {
      const optionValue = `w08:${ctx.dataset}`;
      if (selectEl && selectEl.value !== optionValue) {
        selectEl.value = optionValue;
      }
      updateContextBadges();
      probeW08Health();

      const streamLabel = ctx.stream === 'metric' ? 'Metric' : 'Log';
      if (ctx.dataset === 'controls' && ctx.view === 'records') {
        $('controls-records-box').hidden = false;
        updateSummary({
          source: `W08 · Controls (${streamLabel})`,
          count: 'Xem ở tab Phát hiện',
          method: 'Rule-only W08',
        });
        return;
      }

      if (ctx.view === 'records') {
        if ($('w08-detect-switcher')) $('w08-detect-switcher').hidden = true;
        updateSummary({
          source: `W08 · Registered (${streamLabel})`,
          count: 'Đang nạp…',
          method: 'Rule-only W08',
        });
        changeView(ctx.stream === 'metric' ? 'metrics' : 'logs');
        return;
      }

      document.querySelectorAll('[data-w08-detect]').forEach((b) => {
        b.setAttribute('aria-pressed', String(b.dataset.w08Detect === ctx.detectMode));
      });
      if ($('pr-detect-switcher')) {
        $('pr-detect-switcher').hidden = ctx.dataset !== 'registered';
      }

      if (ctx.dataset === 'registered' && ctx.detectMode === 'anomalies') {
        if ($('w08-detect-switcher')) $('w08-detect-switcher').hidden = false;
        $('explorer-stream').value = ctx.stream;
        updateSummary({
          source: `W08 · Registered (${streamLabel})`,
          count: 'Đang nạp…',
          method: 'Phát hiện w08-local-v1',
        });
        changeView('anomalies');
      } else {
        $('point-rule-workspace').hidden = false;
        updateSummary({
          source: `W08 · ${ctx.dataset === 'controls' ? 'Controls' : 'Registered'} (${streamLabel})`,
          count: 'Đang nạp…',
          method: 'Rule-only W08',
        });
        window.N310PointRule?.activate({
          dataset: ctx.dataset,
          stream: ctx.stream,
          onSummary: updateSummary,
        });
      }
      return;
    }

    if (window.N310CustomExplore) {
      window.N310CustomExplore.activate(ctx, {
        updateSummary,
        updateContextBadges,
        showUnavailable(titleText, msgText) {
          hideAllWorkspaces();
          $('custom-unavailable-box').hidden = false;
          $('unavailable-title').textContent = titleText;
          $('unavailable-message').textContent = msgText;
          updateContextBadges(null);
          updateSummary({
            source: ctx.sourceId ? `${ctx.sourceId} (không khả dụng)` : 'Nguồn không hợp lệ',
            count: 'Không khả dụng',
            method: 'Kiểm tra tại Nguồn dữ liệu',
          });
        },
      });
    }
  }

  for (const view of ['logs', 'metrics', 'anomalies', 'legacy']) {
    if ($(`view-${view}`)) {
      $(`view-${view}`).addEventListener('click', () => {
        if (view === 'legacy') {
          applyContext({ ...ctx, view: 'legacy' });
        } else if (view === 'anomalies') {
          applyContext({ ...ctx, scope: 'w08', dataset: 'registered', view: 'detections', detectMode: 'anomalies' });
        } else {
          applyContext({ ...ctx, scope: 'w08', dataset: 'registered', view: 'records', stream: view === 'metrics' ? 'metric' : 'log' });
        }
      });
    }
  }

  document.querySelectorAll('[data-main-view]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const targetView = btn.dataset.mainView;
      if (targetView === 'analysis' && ctx.scope !== 'custom') {
        Shell?.toast('Phân tích ML chỉ bật cho nguồn tùy chỉnh.');
        return;
      }
      applyContext({ ...ctx, view: targetView });
    });
  });

  if ($('exit-legacy')) {
    $('exit-legacy').addEventListener('click', () => {
      applyContext({ ...ctx, view: ctx.scope === 'w08' && ctx.dataset === 'controls' ? 'detections' : 'records' });
    });
  }

  if ($('context-source')) {
    $('context-source').addEventListener('change', (e) => {
      const val = e.target.value;
      if (val === 'w08:registered') {
        applyContext(
          { scope: 'w08', dataset: 'registered', sourceId: '', invalidCustomSource: false, stream: ctx.stream, view: ctx.view === 'analysis' || ctx.view === 'legacy' ? 'records' : ctx.view, detectMode: 'point-rule' },
          { resetFilters: true, notify: 'Đã chuyển sang W08 · Registered.' }
        );
      } else if (val === 'w08:controls') {
        applyContext(
          { scope: 'w08', dataset: 'controls', sourceId: '', invalidCustomSource: false, stream: ctx.stream, view: 'detections', detectMode: 'point-rule' },
          { resetFilters: true, notify: 'Đã chuyển sang W08 · Controls.' }
        );
      } else if (val.startsWith('custom:')) {
        const parts = val.split(':');
        const nextStream = parts[1] === 'metric' ? 'metric' : 'log';
        const nextSource = parts.slice(2).join(':');
        applyContext(
          { scope: 'custom', dataset: 'registered', sourceId: nextSource, invalidCustomSource: false, stream: nextStream, view: ctx.view === 'legacy' ? 'records' : ctx.view },
          { resetFilters: true, notify: `Đã chọn nguồn ${nextSource} (${nextStream.toUpperCase()}).` }
        );
      }
    });
  }

  document.querySelectorAll('[data-w08-stream]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const nextStream = btn.dataset.w08Stream === 'metric' ? 'metric' : 'log';
      if (ctx.view === 'detections' && ctx.detectMode === 'anomalies') {
        $('explorer-stream').value = nextStream;
      }
      applyContext({ ...ctx, stream: nextStream });
    });
  });

  document.querySelectorAll('[data-w08-detect]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const mode = btn.dataset.w08Detect === 'anomalies' ? 'anomalies' : 'point-rule';
      applyContext({ ...ctx, scope: 'w08', dataset: 'registered', view: 'detections', detectMode: mode });
    });
  });

  if ($('w08-filter-toggle')) {
    $('w08-filter-toggle').addEventListener('click', () => {
      const drawer = $('w08-filters-drawer');
      drawer.hidden = !drawer.hidden;
      $('w08-filter-toggle').setAttribute('aria-expanded', String(!drawer.hidden));
    });
  }

  if ($('w08-filter-reset')) {
    $('w08-filter-reset').addEventListener('click', () => {
      clearW08FilterInputs();
      explorer.filters = readExplorerFilters();
      resetExplorer();
      loadExplorer();
      Shell?.toast('Đã đặt lại bộ lọc.');
    });
  }

  if ($('controls-open-detections')) {
    $('controls-open-detections').addEventListener('click', () => {
      applyContext({ ...ctx, view: 'detections' });
    });
  }

  if ($('controls-switch-registered')) {
    $('controls-switch-registered').addEventListener('click', () => {
      applyContext({ ...ctx, scope: 'w08', dataset: 'registered', view: 'records' }, { resetFilters: true });
    });
  }

  if ($('unavailable-go-w08')) {
    $('unavailable-go-w08').addEventListener('click', () => {
      applyContext(
        { scope: 'w08', dataset: 'registered', sourceId: '', invalidCustomSource: false, stream: 'log', view: 'records', detectMode: 'point-rule' },
        { resetFilters: true }
      );
    });
  }

  if ($('unavailable-retry')) {
    $('unavailable-retry').addEventListener('click', () => {
      window.N310CustomExplore?.reloadCapabilitiesAndRetry(ctx);
    });
  }

  $('explorer-form').addEventListener('submit', (event) => {
    event.preventDefault();
    explorer.filters = readExplorerFilters();
    resetExplorer();
    loadExplorer();
  });
  $('explorer-refresh').addEventListener('click', () => {
    resetExplorer();
    loadExplorer();
  });
  $('page-next').addEventListener('click', () => {
    if (explorer.cursors[explorer.page + 1] === undefined) return;
    explorer.page += 1;
    loadExplorer();
  });
  $('page-back').addEventListener('click', () => {
    if (!explorer.page) return;
    explorer.page -= 1;
    loadExplorer();
  });
  $('stream-log').addEventListener('click', () => {
    ctx.stream = 'log';
    setStream('log', true);
  });
  $('stream-metric').addEventListener('click', () => {
    ctx.stream = 'metric';
    setStream('metric', true);
  });
  $('refresh').addEventListener('click', loadList);

  function bootFromLocation(isPopState = false) {
    const parsed = Shell
      ? Shell.parseExploreContext(location.search)
      : { scope: 'w08', dataset: 'registered', sourceId: '', invalidCustomSource: false, stream: state.stream, view: 'records', detectMode: 'point-rule', warnings: [] };
    if (parsed.warnings?.length && !isPopState) {
      Shell?.toast(parsed.warnings[0], 'error');
    }
    applyContext(parsed, { pushHistory: false, resetFilters: isPopState });
  }

  window.addEventListener('popstate', () => {
    bootFromLocation(true);
  });

  window.N310ExploreCoordinator = {
    getContext: () => ({ ...ctx }),
    applyContext,
    renderEmptyGuidance,
    updateSummary,
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => bootFromLocation(false));
  } else {
    bootFromLocation(false);
  }
})();
