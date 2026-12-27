(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const state = { stream: new URLSearchParams(location.search).get('stream') === 'metric' ? 'metric' : 'log', listRequest: null, detailRequest: null, sequence: 0, dataMode: null };
  const value = (v) => v === null || v === undefined || v === '' ? 'Chưa có dữ liệu' : String(v);
  const origins = { PUBLIC_REAL: 'Dữ liệu công khai thực (benchmark; không phải VNPT)', PUBLIC_SYNTHETIC: 'Dữ liệu công khai tổng hợp', SYNTHETIC: 'Dữ liệu synthetic minh họa' };
  function origin(item) {
    const declared = item?.data_origin ?? item?.data_kind;
    if (Object.hasOwn(origins, declared)) return declared;
    // Legacy fixture has no item-level origin; never infer PUBLIC_REAL from /health.
    return declared == null && state.dataMode === 'synthetic-local' ? 'SYNTHETIC' : null;
  }
  function safeLocator(ref) {
    return typeof ref === 'string' && ref.length <= 128 && /^(?:[A-Za-z0-9_-]+(?::|-)source|(?:[A-Za-z0-9_-]+:)?line:[1-9][0-9]{0,9}|[A-Za-z0-9_-]+:[1-9][0-9]{0,9})$/.test(ref) ? ref : null;
  }
  function sourceTime(item) {
    if (typeof item.source_time !== 'string' || !item.source_time) return null;
    return /(?:Z|[+-][0-9]{2}:[0-9]{2})$/i.test(item.source_time)
      ? item.source_time : `${item.source_time} (múi giờ chưa xác định)`;
  }
  function scopedMode(mode) {
    state.dataMode = mode;
    $('source-scope').textContent = mode === 'PUBLIC_REAL'
      ? 'Nguồn công khai thực · nghiên cứu giới hạn; quyền tái phân phối/chạy thương mại chưa được xác nhận. Không phải dữ liệu VNPT hay đánh giá blind.'
      : mode === 'synthetic-local' || mode === 'SYNTHETIC'
        ? 'Dữ liệu synthetic minh họa; không phải sự cố hoặc kết quả VNPT.'
        : mode === 'PUBLIC_SYNTHETIC' ? 'Nguồn công khai tổng hợp; không phải dữ liệu VNPT.'
          : 'Chưa xác minh được chế độ nguồn API; không suy ra dữ liệu thực hay kết nối live.';
    $('data-origin').textContent = `Chế độ API: ${mode === 'synthetic-local' ? 'SYNTHETIC' : Object.hasOwn(origins, mode) ? mode : 'chưa xác định'}`;
  }
  function node(tag, text, className) {
    const element = document.createElement(tag);
    element.textContent = text;
    if (className) element.className = className;
    return element;
  }
  function clear(element) { element.replaceChildren(); }
  function field(parent, label, data) {
    const row = node('div', '', 'field');
    row.append(node('dt', label), node('dd', value(data)));
    parent.append(row);
  }
  function status(id, text, mode = '') {
    $(id).textContent = text;
    $(id).dataset.mode = mode;
  }
  function setStream(stream) {
    state.stream = stream;
    $('stream-log').setAttribute('aria-pressed', String(stream === 'log'));
    $('stream-metric').setAttribute('aria-pressed', String(stream === 'metric'));
    $('list-title').textContent = stream === 'log' ? 'Log · phát hiện' : 'Metric · phát hiện';
    const url = new URL(location.href);
    url.searchParams.set('stream', stream);
    history.replaceState(null, '', url);
    loadList();
  }
  async function getJson(path, signal) {
    const response = await fetch(path, { signal, headers: { Accept: 'application/json' }, credentials: 'same-origin' });
    if (!response.ok) {
      const requestId = response.headers.get('x-request-id');
      throw new Error(`HTTP ${response.status}${requestId ? ` · request_id: ${requestId}` : ''}`);
    }
    return response.json();
  }
  function card(item, index, sequence) {
    const button = node('button', '', 'result-card');
    button.type = 'button';
    button.append(node('span', `${state.stream.toUpperCase()} / ${String(index + 1).padStart(2, '0')}`, 'eyebrow'));
    button.append(node('strong', value(item.unit_id), 'unit-id'));
    button.append(node('span', item.window?.start ?? item.event_time
      ? value(item.window?.start ?? item.event_time) + ' → ' + value(item.window?.end)
      : `Thời gian nguồn: ${value(sourceTime(item))}`, 'subtle'));
    button.append(node('span', `Nguồn: ${origin(item) ? origins[origin(item)] : 'Chưa xác định'}`, 'subtle'));
    button.append(node('span', item.flagged === true ? '● Đã gắn cờ · cần xác minh' : item.flagged === false ? '○ Chưa gắn cờ' : 'Trạng thái chưa xác định', 'flag'));
    button.addEventListener('click', () => { if (sequence === state.sequence) loadDetail(item.unit_id, button); });
    return button;
  }
  async function loadList() {
    state.sequence += 1;
    const sequence = state.sequence;
    state.listRequest?.abort();
    state.detailRequest?.abort();
    state.listRequest = new AbortController();
    clear($('results'));
    clear($('detail'));
    $('count').textContent = '—';
    status('detail-status', 'Chọn một phát hiện để xem điều kiện và nguồn.');
    status('status', `Đang nạp ${state.stream === 'log' ? 'log' : 'metric'}…`, 'loading');
    scopedMode(null);
    if ($('storage-origin')) $('storage-origin').textContent = 'Kho dữ liệu chưa xác minh.';
    try {
      // Health describes the serving mode, not proof of a live search backend.
      const health = await getJson('/health', state.listRequest.signal);
      if (sequence !== state.sequence) return;
      scopedMode(health?.data_mode ?? health?.mode);
      if ($('storage-origin')) $('storage-origin').textContent = health?.storage_backend === 'OPENSEARCH' ? 'OpenSearch local · TLS · snapshot đã xác minh.' : 'Snapshot tệp local; chưa xác nhận OpenSearch live.';
    } catch (error) {
      if (sequence !== state.sequence || error.name === 'AbortError') return;
      scopedMode(null);
      if ($('storage-origin')) $('storage-origin').textContent = 'Không xác minh được kết nối kho dữ liệu.';
    }
    try {
      const data = await getJson(`/anomalies?stream=${encodeURIComponent(state.stream)}&limit=20`, state.listRequest.signal);
      if (sequence !== state.sequence) return;
      if (!data || !Array.isArray(data.items)) throw new Error('Phản hồi danh sách không đúng định dạng');
      const items = data.items.filter((item) => item && item.stream === state.stream && typeof item.unit_id === 'string');
      $('count').textContent = String(items.length);
      if (!items.length) { status('status', 'Không có phát hiện trong luồng này. Không suy ra hệ thống bình thường.', 'empty'); return; }
      const fragment = document.createDocumentFragment();
      items.forEach((item, index) => fragment.append(card(item, index, sequence)));
      $('results').append(fragment);
      status('status', `Đã nạp ${items.length} phát hiện ${state.stream}. ${state.dataMode === 'PUBLIC_REAL' ? 'Benchmark công khai, không phải VNPT.' : state.dataMode === 'synthetic-local' ? 'Chế độ synthetic minh họa; không kết luận sự cố.' : 'Chưa xác minh được nguồn từng mục.'}`, 'ready');
    } catch (error) {
      if (sequence !== state.sequence || error.name === 'AbortError') return;
      status('status', `Không tải được danh sách: ${error.message}. Nhấn Nạp lại để thử lại.`, 'error');
    }
  }
  function component(parent, key, data) {
    const names = { iforest: 'Isolation Forest', baseline: 'Baseline', rule: 'Rule' };
    if (!Object.hasOwn(names, key)) return;
    const section = node('section', '', 'component');
    section.append(node('h3', `${names[key]} · score không phải xác suất`));
    if (!data || typeof data !== 'object') { section.append(node('p', 'Thiếu bằng chứng thành phần.', 'missing')); parent.append(section); return; }
    const list = node('dl', '', 'field-grid');
    const measure = key === 'rule' ? 'observed' : 'score';
    [['Giá trị', data[measure]], ['Ngưỡng', data.threshold], ['So sánh', data.comparator],
      ['Kích hoạt', data.flagged === true ? 'Có' : data.flagged === false ? 'Không' : null],
      ['Model version', data.model_version ?? data.rule_version]].forEach(([label, datum]) => field(list, label, datum));
    section.append(list);
    parent.append(section);
  }
  function renderDetail(item, target = $('detail')) {
    clear(target);
    const title = node('h3', value(item.unit_id), 'detail-id');
    target.append(title);
    target.append(node('p', 'Tín hiệu hỗ trợ điều tra; không phải kết luận sự cố hoặc nguyên nhân gốc.', 'notice'));
    const provenance = item.provenance || {};
    const basics = node('dl', '', 'field-grid');
    const components = item.components || {};
    const componentNames = Object.entries(components).filter(([key]) => ['iforest', 'baseline', 'rule'].includes(key)).map(([key]) => key);
    [['Luồng', item.stream], ['Đơn vị phát hiện', item.unit_kind], ['Bắt đầu cửa sổ', item.window?.start ?? item.event_time], ['Kết thúc cửa sổ', item.window?.end],
      ['Trạng thái detector', item.flagged === true ? 'Đã gắn cờ' : item.flagged === false ? 'Chưa gắn cờ' : 'Chưa xác định'],
      ['Nguồn dữ liệu', origin(item) ? origins[origin(item)] : 'Chưa xác định'],
      ['Phương pháp', item.method], ['Quy tắc kết hợp', item.method === 'hybrid_or' || item.method === 'baseline_iforest_or' ? componentNames.join(' OR ') + ' (cờ thành phần, không phải xác suất)' : 'Chưa xác định'],
      ['Định danh freeze chung (manifest SHA-256; không phải version riêng của từng thành phần)', item.model_version],
      ['Phiên bản contract', item.contract_version], ['Canonical đầy đủ', item.canonical_complete === false ? 'Chưa đầy đủ (nghiên cứu)' : 'Chưa xác định'],
      ['Source ID', item.source_id ?? provenance.source_id], ['Dataset version', item.source_dataset_version ?? item.dataset_version ?? provenance.dataset_version],
      ['Thời gian nguồn', sourceTime(item)],
      ['Chất lượng thời gian / múi giờ', item.time_quality ?? provenance.time_quality],
      ['Nguồn', provenance.source], ['Vị trí nguồn', safeLocator(provenance.locator) ?? 'Chưa có locator an toàn'],
      ['Cờ chất lượng', Array.isArray(provenance.quality_flags) && provenance.quality_flags.length ? provenance.quality_flags.join(', ') : 'Không có thông tin chất lượng']
    ].forEach(([label, text]) => field(basics, label, text));
    target.append(basics);
    if (!componentNames.length) target.append(node('p', 'Thiếu bằng chứng thành phần.', 'missing'));
    Object.entries(components).forEach(([key, data]) => component(target, key, data));
    const refs = node('section', '', 'component');
    refs.append(node('h3', 'Tham chiếu nguồn đã khử nhạy cảm'));
    const safeRefs = Array.isArray(item.evidence_refs) ? item.evidence_refs.map(safeLocator).filter(Boolean) : [];
    if (safeRefs.length) {
      const list = node('ul', '', 'refs');
      safeRefs.forEach((ref) => list.append(node('li', ref)));
      refs.append(list);
    } else refs.append(node('p', 'Thiếu locator an toàn; không thể truy vết từ phản hồi này.', 'missing'));
    target.append(refs);
  }
  async function loadDetail(id, button) {
    state.detailRequest?.abort();
    const sequence = state.sequence;
    state.detailRequest = new AbortController();
    document.querySelectorAll('.result-card').forEach((card) => card.setAttribute('aria-current', 'false'));
    button.setAttribute('aria-current', 'true');
    clear($('detail'));
    status('detail-status', 'Đang nạp bằng chứng…', 'loading');
    try {
      const data = await getJson(`/anomalies/${encodeURIComponent(id)}`, state.detailRequest.signal);
      if (sequence !== state.sequence || button.getAttribute('aria-current') !== 'true') return;
      if (!data || data.unit_id !== id || data.stream !== state.stream) throw new Error('Chi tiết không khớp luồng hoặc ID');
      renderDetail(data);
      status('detail-status', `Bằng chứng từ API · chỉ đọc · ${origin(data) ? origins[origin(data)] : 'nguồn chưa xác định'}.`, 'ready');
    } catch (error) {
      if (sequence !== state.sequence || error.name === 'AbortError') return;
      status('detail-status', `Không tải được chi tiết: ${error.message}. Chọn lại mục để thử.`, 'error');
    }
  }
  // W08 explorer stays separate from the legacy first-20 anomaly list.
  const explorer = { view: 'legacy', filters: {}, cursors: [null], page: 0, request: null,
    detailRequest: null, sequence: 0, detailSequence: 0 };
  const explorerNames = { logs: 'Nhật ký', metrics: 'Đo lường', anomalies: 'Phát hiện' };
  const text = (tag, content) => node(tag, value(content));
  function explorerStatus(message, mode = '') { status('explorer-status', message, mode); }
  function resetExplorer() { explorer.cursors = [null]; explorer.page = 0; }
  function changeView(view) {
    explorer.view = view;
    explorer.sequence++;
    explorer.request?.abort();
    explorer.detailRequest?.abort();
    for (const name of ['logs', 'metrics', 'anomalies', 'legacy']) {
      $(`view-${name}`).setAttribute('aria-pressed', String(name === view));
    }
    $('anomaly-workspace').hidden = view !== 'legacy';
    $('explorer').hidden = view === 'legacy';
    if (view === 'legacy') return;
    $('explorer-title').textContent = explorerNames[view];
    document.querySelectorAll('.log-filter').forEach((el) => { el.hidden = view !== 'logs'; });
    document.querySelectorAll('.metric-filter').forEach((el) => { el.hidden = view !== 'metrics'; });
    document.querySelectorAll('.anomaly-filter').forEach((el) => { el.hidden = view !== 'anomalies'; });
    $('metric-table').hidden = view !== 'metrics';
    $('metric-chart').hidden = view !== 'metrics';
    resetExplorer();
    explorer.filters = readExplorerFilters();
    loadExplorer();
  }
  function readExplorerFilters() {
    const fields = explorer.view === 'logs' ? ['source_id', 'start', 'end', 'keyword', 'severity']
      : explorer.view === 'metrics' ? ['source_id', 'start', 'end', 'metric_name', 'entity']
        : ['source_id', 'start', 'end', 'stream'];
    const filters = Object.fromEntries(fields.filter((key) => key !== 'stream' && $(key)?.value.trim())
      .map((key) => [key, $(key).value.trim()]));
    if (explorer.view === 'anomalies') filters.stream = $('explorer-stream').value;
    return filters;
  }
  function validateTime(filters) {
    const aware = /^\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:\d\d)$/i;
    for (const key of ['start', 'end']) {
      if (filters[key] && (!aware.test(filters[key]) || !Number.isFinite(Date.parse(filters[key]))))
        return `${key}: cần ISO 8601 với múi giờ rõ ràng.`;
    }
    if (filters.start && filters.end && Date.parse(filters.start) >= Date.parse(filters.end))
      return 'Khoảng thời gian cần start trước end.';
    return null;
  }
  function explorerPath() {
    const params = new URLSearchParams({ ...explorer.filters, limit: '20' });
    // The cursor is opaque and belongs to the exact applied filters.
    const cursor = explorer.cursors[explorer.page];
    if (cursor !== null) params.set('cursor', cursor);
    return `/api/w08/${explorer.view}?${params.toString()}`;
  }
  function addField(target, label, datum) {
    const dl = node('dl', '', 'field-grid'); field(dl, label, datum); target.append(dl);
  }
  function renderEvidence(data) {
    const target = $('explorer-detail');
    if (!data || typeof data.available !== 'boolean' || !Object.hasOwn(data, 'reason') || !Object.hasOwn(data, 'record'))
      throw new Error('Bằng chứng không đúng định dạng');
    addField(target, 'Bằng chứng', data.available ? 'Bản ghi đã khử nhạy cảm' : 'Không có bằng chứng khả dụng');
    if (!data.available) { addField(target, 'Lý do', data.reason); return; }
    if (!data.record || typeof data.record !== 'object') throw new Error('Bản ghi bằng chứng không đúng định dạng');
    for (const key of ['record_id', 'source_id', 'event_time', 'source_time', 'severity',
      'message_redacted', 'metric_name', 'entity', 'value', 'unit', 'quality_flags']) {
      if (Object.hasOwn(data.record, key)) addField(target, key, Array.isArray(data.record[key]) ? data.record[key].join(', ') : data.record[key]);
    }
  }
  async function openExplorer(item, button) {
    explorer.detailRequest?.abort();
    explorer.detailRequest = new AbortController();
    const sequence = explorer.sequence, detailSequence = ++explorer.detailSequence;
    const target = $('explorer-detail'); clear(target);
    document.querySelectorAll('#explorer-results .result-card').forEach((el) => el.setAttribute('aria-current', 'false'));
    button.setAttribute('aria-current', 'true');
    status('explorer-detail-status', 'Đang nạp chi tiết…', 'loading');
    try {
      const path = explorer.view === 'logs' ? `/api/w08/logs/${encodeURIComponent(item.record_id)}`
        : explorer.view === 'anomalies' ? `/anomalies/${encodeURIComponent(item.unit_id)}` : null;
      const detail = path ? await getJson(path, explorer.detailRequest.signal) : item;
      if (sequence !== explorer.sequence || detailSequence !== explorer.detailSequence) return;
      if (path && (detail[explorer.view === 'logs' ? 'record_id' : 'unit_id'] !== (item.record_id ?? item.unit_id)
        || (explorer.view === 'anomalies' && detail.stream !== explorer.filters.stream)))
        throw new Error('ID/luồng chi tiết không khớp');
      if (explorer.view === 'anomalies') renderDetail(detail, target);
      else {
        for (const key of ['record_id', 'source_id', 'event_time', 'source_time', 'severity',
          'message_redacted', 'metric_name', 'entity', 'value', 'unit', 'quality_flags', 'evidence_ref']) {
          if (Object.hasOwn(detail, key)) addField(target, key, Array.isArray(detail[key]) ? detail[key].join(', ') : detail[key]);
        }
      }
      const ref = detail.evidence_ref;
      if (typeof ref === 'string' && ref.length && ref.length <= 256) {
        const evidence = await getJson(`/api/w08/evidence/${encodeURIComponent(ref)}`, explorer.detailRequest.signal);
        if (sequence !== explorer.sequence || detailSequence !== explorer.detailSequence) return;
        renderEvidence(evidence);
      } else addField(target, 'Bằng chứng', 'Không có tham chiếu khả dụng');
      status('explorer-detail-status', 'Chi tiết từ API · chỉ đọc; không phải kết luận sự cố.', 'ready');
    } catch (error) {
      if (sequence !== explorer.sequence || detailSequence !== explorer.detailSequence || error.name === 'AbortError') return;
      status('explorer-detail-status', `Không tải được chi tiết/bằng chứng: ${error.message}. Chọn lại mục để thử.`, 'error');
    }
  }
  function renderMeasurements(items) {
    const body = $('metric-body'); clear(body);
    const chart = $('metric-chart'); clear(chart);
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('viewBox', '0 0 600 180'); svg.setAttribute('aria-hidden', 'true');
    const numeric = items.filter((item) => typeof item.value === 'number' && Number.isFinite(item.value));
    const keys = new Set(numeric.map((item) => JSON.stringify([item.entity, item.unit, item.event_time ? 'event' : item.source_time ? 'source_unknown' : 'none'])));
    const plot = keys.size === 1 && numeric.length > 0;
    const low = plot ? Math.min(...numeric.map((item) => item.value)) : 0;
    const high = plot ? Math.max(...numeric.map((item) => item.value)) : 0;
    let previous = null;
    // One comparable entity/unit/time basis only; page index is not elapsed time.
    items.forEach((item, index) => {
      const row = document.createElement('tr');
      const date = item.event_time ?? sourceTime(item) ?? 'Chưa có dữ liệu';
      for (const datum of [date, item.entity, item.value === null ? 'Thiếu giá trị (gap)' : item.value,
        item.unit, Array.isArray(item.quality_flags) ? item.quality_flags.join(', ') : 'Chưa có dữ liệu']) {
        row.append(text('td', datum));
      }
      body.append(row);
      const number = typeof item.value === 'number' && Number.isFinite(item.value) ? item.value : null;
      const basis = item.event_time ? 'event_time' : item.source_time ? 'source_time_unknown_zone' : null;
      const current = !plot || number === null || !basis ? null : { x: 25 + index * 27,
        y: 160 - 140 * (number - low) / (high - low || 1), entity: item.entity, unit: item.unit, basis };
      if (previous && current && previous.entity === current.entity && previous.unit === current.unit && previous.basis === current.basis) {
        const line = document.createElementNS('http://www.w3.org/2000/svg', 'line');
        for (const [key, datum] of Object.entries({ x1: previous.x, y1: previous.y, x2: current.x, y2: current.y }))
          line.setAttribute(key, String(datum));
        svg.append(line);
      }
      if (current) {
        const dot = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
        dot.setAttribute('cx', String(current.x)); dot.setAttribute('cy', String(current.y)); dot.setAttribute('r', '3');
        svg.append(dot);
      }
      previous = current;
    });
    if (plot) chart.append(svg);
    chart.append(node('p', plot
      ? `Đồ thị trang hiện tại: min ${low}, max ${high}; vị trí ngang theo thứ tự bản ghi, không phải thời gian thực. Bảng giữ giá trị gốc và khoảng trống.`
      : 'Không vẽ đường khi có nhiều entity/đơn vị/cơ sở thời gian hoặc không có giá trị hữu hạn. Xem bảng dữ liệu.', 'notice'));
  }
  async function loadExplorer() {
    if (explorer.view === 'legacy') return;
    const invalid = validateTime(explorer.filters);
    explorer.sequence++;
    explorer.detailSequence++;
    explorer.request?.abort(); explorer.detailRequest?.abort();
    const sequence = explorer.sequence;
    clear($('explorer-results')); clear($('explorer-detail')); clear($('metric-body')); clear($('metric-chart'));
    $('explorer-count').textContent = '—'; $('page-info').textContent = 'Đang tải trang.';
    $('page-next').disabled = true; $('page-back').disabled = true;
    status('explorer-detail-status', 'Chọn một bản ghi.');
    if (invalid) { explorerStatus(invalid, 'error'); return; }
    explorer.request = new AbortController();
    explorerStatus('Đang nạp bản ghi…', 'loading');
    $('explorer-mode').textContent = 'Nguồn đang kiểm tra';
    try {
      const data = await getJson(explorerPath(), explorer.request.signal);
      if (sequence !== explorer.sequence) return;
      if (!data || data.contract_version !== 'n310-w08-local-v1' || !Array.isArray(data.items)
        || !Number.isSafeInteger(data.total) || data.total < 0 || typeof data.has_more !== 'boolean'
        || !(data.next_cursor === null || typeof data.next_cursor === 'string')
        || data.has_more !== (typeof data.next_cursor === 'string' && data.next_cursor.length > 0))
        throw new Error('Phản hồi phân trang/contract không đúng định dạng');
      const mode = data.data_mode;
      $('explorer-mode').textContent = (Object.hasOwn(origins, mode) ? origins[mode] : 'Chế độ nguồn chưa xác minh') + (data.storage_backend === 'OPENSEARCH' ? ' · OpenSearch local' : '');
      const items = data.items;
      if (items.some((item) => !item || typeof (explorer.view === 'anomalies' ? item.unit_id : item.record_id) !== 'string'))
        throw new Error('ID bản ghi không đúng định dạng');
      $('explorer-count').textContent = String(items.length);
      $('page-info').textContent = `Trang ${explorer.page + 1}: ${items.length} mục hiện tại / tổng ${data.total} mục khớp lọc (API). ${data.has_more ? 'Còn trang tiếp.' : 'Hết trang.'}`;
      if (data.has_more) explorer.cursors[explorer.page + 1] = data.next_cursor;
      else explorer.cursors.length = explorer.page + 1;
      $('page-next').disabled = !data.has_more;
      $('page-back').disabled = explorer.page === 0;
      const fragment = document.createDocumentFragment();
      items.forEach((item) => {
        const id = explorer.view === 'anomalies' ? item?.unit_id : item?.record_id;
        if (typeof id !== 'string') throw new Error('ID bản ghi không đúng định dạng');
        const button = node('button', '', 'result-card'); button.type = 'button';
        button.append(node('strong', id, 'unit-id'));
        button.append(node('span', value(item.event_time ?? sourceTime(item)), 'subtle'));
        button.append(node('span', explorer.view === 'logs' ? value(item.message_redacted)
          : explorer.view === 'metrics' ? `${value(item.metric_name)} · ${value(item.entity)} · ${value(item.value)} ${item.unit ?? '(đơn vị chưa biết)'}`
            : item.flagged === true ? 'Đã gắn cờ · không phải sự cố' : 'Trạng thái chưa xác định', 'subtle'));
        button.addEventListener('click', () => { if (sequence === explorer.sequence) openExplorer(item, button); });
        fragment.append(button);
      });
      $('explorer-results').append(fragment);
      if (explorer.view === 'metrics') renderMeasurements(items);
      explorerStatus(items.length ? `Đã nạp ${items.length} mục; ${mode === 'PUBLIC_REAL' ? 'benchmark công khai, không phải VNPT' : mode === 'SYNTHETIC' ? 'fixture synthetic' : 'nguồn chưa xác định'}.`
        : 'Không có bản ghi khớp bộ lọc; không suy ra hệ thống bình thường.', items.length ? 'ready' : 'empty');
    } catch (error) {
      if (sequence !== explorer.sequence || error.name === 'AbortError') return;
      $('explorer-mode').textContent = 'Nguồn chưa xác minh';
      explorerStatus(`Không tải được trang: ${error.message}. Nạp lại để thử; không tự chuyển sang dữ liệu synthetic.`, 'error');
    }
  }
  for (const view of ['logs', 'metrics', 'anomalies', 'legacy'])
    $(`view-${view}`).addEventListener('click', () => changeView(view));
  $('explorer-form').addEventListener('submit', (event) => {
    event.preventDefault(); explorer.filters = readExplorerFilters(); resetExplorer(); loadExplorer();
  });
  $('explorer-refresh').addEventListener('click', () => { resetExplorer(); loadExplorer(); });
  $('page-next').addEventListener('click', () => {
    if (explorer.cursors[explorer.page + 1] === undefined) return;
    explorer.page++; loadExplorer();
  });
  $('page-back').addEventListener('click', () => {
    if (!explorer.page) return;
    explorer.page--; loadExplorer();
  });
  $('stream-log').addEventListener('click', () => setStream('log'));
  $('stream-metric').addEventListener('click', () => setStream('metric'));
  $('refresh').addEventListener('click', loadList);
  setStream(state.stream);
})();
