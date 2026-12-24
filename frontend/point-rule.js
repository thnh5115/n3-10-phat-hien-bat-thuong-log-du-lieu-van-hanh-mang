(() => {
  'use strict';
  const $ = (id) => document.getElementById(`point-rule-${id}`);
  const base = '/api/w08/point-rule-v1';
  const contract = 'n310-w08-point-rule-v1';
  const state = { active: false, filters: null, cursors: [null], page: 0, run: null,
    sequence: 0, detailSequence: 0, request: null, detailRequest: null };
  const display = (v) => v === null || v === undefined || v === '' ? 'Chưa có dữ liệu' : String(v);
  function node(tag, content, className) {
    const element = document.createElement(tag);
    element.textContent = content === '' ? '' : display(content);
    if (className) element.className = className;
    return element;
  }
  function message(id, content, mode = '') {
    $(id).textContent = content;
    $(id).dataset.mode = mode;
  }
  function field(target, label, content) {
    const row = document.createElement('div'); row.className = 'field';
    row.append(node('dt', label), node('dd', content)); target.append(row);
  }
  function section(target, entries) {
    const dl = document.createElement('dl'); dl.className = 'field-grid';
    entries.forEach(([label, datum]) => field(dl, label, datum)); target.append(dl);
  }
  function readFilters() {
    const filters = { dataset: $('dataset').value, stream: $('stream').value, limit: '20' };
    for (const [name, id] of [['source_id', 'source'], ['start', 'start'], ['end', 'end']]) {
      if ($(id).value.trim()) filters[name] = $(id).value.trim();
    }
    return filters;
  }
  function timeError(filters) {
    const aware = /^\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:\d\d)$/i;
    for (const key of ['start', 'end']) {
      if (filters[key] && (!aware.test(filters[key]) || !Number.isFinite(Date.parse(filters[key]))))
        return `${key}: cần ISO 8601 với múi giờ rõ ràng.`;
    }
    if (filters.start && filters.end && Date.parse(filters.start) >= Date.parse(filters.end))
      return 'Khoảng thời gian cần start trước end.';
    return null;
  }
  function reset() {
    state.cursors = [null]; state.page = 0; state.run = null;
    state.sequence++; state.detailSequence++;
    state.request?.abort(); state.detailRequest?.abort();
    $('results').replaceChildren(); $('detail').replaceChildren();
    $('count').textContent = '—'; $('page').textContent = 'Chưa có trang.';
    $('identity').textContent = 'Chưa xác minh run và coverage.';
    $('next').disabled = true; $('back').disabled = true;
    message('detail-status', 'Chọn một cờ từ trang hiện tại.');
  }
  async function request(path, signal) {
    const response = await fetch(path, { signal, credentials: 'same-origin', headers: { Accept: 'application/json' } });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  }
  function validateEnvelope(data) {
    if (!data || data.contract_version !== contract || data.data_mode !== 'SYNTHETIC'
      || data.dataset !== state.filters.dataset || typeof data.run_id !== 'string' || !data.run_id
      || typeof data.recipe_id !== 'string' || !data.recipe_id
      || typeof data.coverage_verified !== 'boolean' || !Array.isArray(data.items)
      || !Number.isSafeInteger(data.total) || data.total < 0
      || typeof data.has_more !== 'boolean'
      || !(data.next_cursor === null || typeof data.next_cursor === 'string')
      || data.has_more !== (typeof data.next_cursor === 'string' && data.next_cursor.length > 0)
      || data.items.some((item) => !exactKeys(item, publicKeys)
        || typeof item.unit_id !== 'string' || !item.unit_id
        || typeof item.record_id !== 'string' || !item.record_id
        || typeof item.source_id !== 'string' || !item.source_id
        || item.unit_id !== `w08-point-v1:${state.filters.stream}:${item.record_id}`
        || !Array.isArray(item.evidence_refs) || item.evidence_refs.length !== 1
        || item.evidence_refs[0] !== `w08-${item.record_id}`
        || item.stream !== state.filters.stream || item.flagged !== true
        || item.rule_component?.flagged !== true || item.method !== 'rule_only'
        || !['message', 'metric_point'].includes(item.unit_kind)))
      throw new Error('Phản hồi point-rule/contract không đúng định dạng');
    if (state.run && (state.run.id !== data.run_id || state.run.recipe !== data.recipe_id
      || state.run.version !== data.contract_version || state.run.coverage !== data.coverage_verified)) throw new Error('Run/coverage đổi giữa các trang; nạp lại run.');
  }
  function renderItem(item, sequence) {
    const button = node('button', '', 'result-card'); button.type = 'button';
    button.append(node('strong', item.unit_id, 'unit-id'));
    button.append(node('span', `${display(item.source_id)} · ${display(item.event_time ?? item.source_time)}`, 'subtle'));
    button.append(node('span', 'Rule-only · đã gắn cờ; không phải nhãn sự thật', 'flag'));
    button.addEventListener('click', () => { if (sequence === state.sequence && state.active) openDetail(item, button); });
    return button;
  }
  async function load() {
    if (!state.active) return;
    state.sequence++; state.detailSequence++;
    state.request?.abort(); state.detailRequest?.abort();
    const sequence = state.sequence;
    $('results').replaceChildren(); $('detail').replaceChildren();
    $('count').textContent = '—'; $('page').textContent = 'Chưa có trang.';
    $('identity').textContent = 'Đang xác minh run/coverage của trang hiện tại.';
    $('next').disabled = true; $('back').disabled = true;
    message('detail-status', 'Chọn một cờ từ trang hiện tại.');
    const invalid = timeError(state.filters);
    if (invalid) {
      $('identity').textContent = 'Không xác minh được run/coverage từ bộ lọc hiện tại.';
      message('status', invalid, 'error'); return;
    }
    state.request = new AbortController();
    message('status', 'Đang nạp cờ từ API point-rule…', 'loading');
    const params = new URLSearchParams(state.filters);
    const cursor = state.cursors[state.page];
    if (cursor !== null) params.set('cursor', cursor);
    try {
      const data = await request(`${base}/anomalies?${params}`, state.request.signal);
      if (sequence !== state.sequence || !state.active) return;
      validateEnvelope(data);
      state.run = { id: data.run_id, recipe: data.recipe_id, version: data.contract_version,
        coverage: data.coverage_verified };
      $('identity').textContent = `SYNTHETIC · ${data.dataset} · recipe ${data.recipe_id} · run ${data.run_id} · coverage_verified=${data.coverage_verified}. ${data.coverage_verified ? 'Đã xác minh coverage của run.' : 'Không thể xác nhận coverage; không suy ra hệ thống bình thường.'}`;
      $('count').textContent = String(data.items.length);
      $('page').textContent = `Trang ${state.page + 1}: ${data.items.length} cờ / tổng ${data.total} cờ khớp bộ lọc (API). ${data.has_more ? 'Còn trang tiếp.' : 'Hết trang.'}`;
      if (data.has_more) state.cursors[state.page + 1] = data.next_cursor;
      else state.cursors.length = state.page + 1;
      $('next').disabled = !data.has_more; $('back').disabled = state.page === 0;
      const fragment = document.createDocumentFragment();
      data.items.forEach((item) => fragment.append(renderItem(item, sequence)));
      $('results').append(fragment);
      const scope = data.dataset === 'controls'
        ? 'Controls: nhánh kiểm tra synthetic, không phải nhãn sự thật, độ chính xác hay SLA.'
        : 'Registered: dữ liệu synthetic; không phải kết quả IF hoặc tutorial.';
      message('status', !data.coverage_verified
        ? `Không thể xác nhận coverage của run; ${data.items.length} cờ hiển thị chỉ để kiểm tra. ${scope}`
        : data.total === 0 && !Object.hasOwn(state.filters, 'source_id') && !state.filters.start && !state.filters.end
          ? `Luồng ${state.filters.stream}: không có cờ trong run đã xác minh; không suy ra hệ thống bình thường, không suy ra đã ingest live. ${scope}`
          : data.items.length ? `Đã nạp ${data.items.length} cờ. ${scope}`
            : `Không có cờ khớp bộ lọc/trang này; không suy ra hệ thống bình thường. ${scope}`,
      !data.coverage_verified ? 'error' : data.items.length ? 'ready' : 'empty');
    } catch (error) {
      if (sequence !== state.sequence || !state.active || error.name === 'AbortError') return;
      $('identity').textContent = 'Không xác minh được run/coverage từ phản hồi hiện tại.';
      message('status', error.message === 'HTTP 403' && state.filters.dataset === 'controls'
        ? 'HTTP 403: controls bị tắt trên server. Chỉ bật bằng --point-rule-controls cho QA demo; không tự thay bằng registered hoặc tutorial.'
        : `Không tải được point-rule: ${error.message}. Nạp lại để thử; không tự chuyển nguồn.`, 'error');
    }
  }
  const publicKeys = ['unit_id', 'stream', 'source_id', 'record_id', 'event_time',
    'source_time', 'timezone_status', 'quality_flags', 'unit_kind', 'method',
    'evidence_refs', 'rule_component', 'flagged'];
  function exactKeys(value, keys) {
    return value !== null && typeof value === 'object' && !Array.isArray(value)
      && Object.keys(value).length === keys.length
      && Object.keys(value).every((key) => keys.includes(key));
  }
  function validateDetail(detail, selected) {
    // Detail has no run metadata in this API: bind every field to the validated list item.
    if (!exactKeys(detail, publicKeys) || !exactKeys(selected, publicKeys)
      || publicKeys.some((key) => JSON.stringify(detail[key]) !== JSON.stringify(selected[key]))
      || detail.stream !== state.filters.stream || detail.method !== 'rule_only'
      || detail.flagged !== true || detail.rule_component?.flagged !== true
      || !['message', 'metric_point'].includes(detail.unit_kind)
      || !Array.isArray(detail.evidence_refs) || detail.evidence_refs.length !== 1
      || typeof detail.evidence_refs[0] !== 'string'
      || typeof detail.record_id !== 'string' || !detail.record_id
      || typeof detail.source_id !== 'string' || !detail.source_id)
      throw new Error('Chi tiết không khớp cờ đã chọn trong run hiện tại');
  }
  function validateEvidence(data, detail, ref) {
    const keys = ['contract_version', 'data_mode', 'dataset', 'run_id', 'recipe_id',
      'coverage_verified', 'available', 'reason', 'record'];
    const recordKeys = ['record_id', 'source_id', 'event_time', 'source_time',
      'quality_flags', ...(detail.stream === 'log' ? ['severity', 'message_redacted']
        : ['metric_name', 'entity', 'value', 'unit'])];
    if (!exactKeys(data, keys) || data.contract_version !== contract
      || data.data_mode !== 'SYNTHETIC' || data.dataset !== state.filters.dataset
      || data.run_id !== state.run?.id || data.recipe_id !== state.run?.recipe
      || data.coverage_verified !== state.run?.coverage || data.available !== true
      || data.reason !== null || !exactKeys(data.record, recordKeys)
      || typeof data.record.record_id !== 'string' || !data.record.record_id
      || data.record.record_id !== detail.record_id
      || typeof data.record.source_id !== 'string' || !data.record.source_id
      || data.record.source_id !== detail.source_id
      || ref !== `w08-${data.record.record_id}`
      || !Array.isArray(data.record.quality_flags)
      || data.record.quality_flags.some((flag) => typeof flag !== 'string')
      || data.record.event_time !== detail.event_time
      || data.record.source_time !== detail.source_time
      || JSON.stringify(data.record.quality_flags) !== JSON.stringify(detail.quality_flags))
      throw new Error('Bằng chứng không khớp dataset/run/recipe/contract/ref/nguồn');
  }
  function renderRule(item) {
    const target = $('detail'); target.replaceChildren();
    target.append(node('h3', item.unit_id, 'detail-id'));
    target.append(node('p', 'Rule-only synthetic · không có điểm IF/xác suất, không phải sự cố hay nhãn đánh giá.', 'notice'));
    const rule = item.rule_component;
    section(target, [['Dataset (danh sách)', state.filters.dataset], ['Run ID (danh sách)', state.run.id],
      ['Recipe ID (danh sách)', state.run.recipe], ['Contract (danh sách)', state.run.version],
      ['Luồng', item.stream], ['Đơn vị', item.unit_kind], ['Source ID', item.source_id],
      ['Thời gian sự kiện', item.event_time], ['Thời gian nguồn', item.source_time],
      ['Trạng thái múi giờ', item.timezone_status],
      ['Cờ chất lượng', Array.isArray(item.quality_flags) ? item.quality_flags.join(', ') : 'Chưa có dữ liệu'],
      ['Phương pháp', item.method]]);
    if (!rule || typeof rule !== 'object') throw new Error('Thiếu thành phần rule');
    section(target, [['Rule method', rule.method], ['Feature', rule.feature], ['So sánh', rule.comparator],
      ['Ngưỡng', Array.isArray(rule.threshold) ? rule.threshold.join(', ') : rule.threshold],
      ['Rule flagged', rule.flagged === true ? 'Có' : 'Không']]);
  }
  function renderEvidence(data) {
    const target = $('detail');
    section(target, [['Bằng chứng', 'Bản ghi đã khử nhạy cảm']]);
    // Allowlist only: never display raw paths, private fields, arbitrary URLs or ledger rows.
    const keys = ['record_id', 'source_id', 'event_time', 'source_time', 'timezone_status',
      'severity', 'message_redacted', 'metric_name', 'entity', 'value', 'unit', 'quality_flags'];
    section(target, keys.filter((key) => Object.hasOwn(data.record, key)).map((key) =>
      [key, Array.isArray(data.record[key]) ? data.record[key].join(', ') : data.record[key]]));
  }
  async function openDetail(item, button) {
    state.detailSequence++; state.detailRequest?.abort();
    const detailSequence = state.detailSequence, sequence = state.sequence;
    state.detailRequest = new AbortController();
    $('results').querySelectorAll('.result-card').forEach((el) => el.setAttribute('aria-current', 'false'));
    button.setAttribute('aria-current', 'true'); $('detail').replaceChildren();
    message('detail-status', 'Đang nạp chi tiết và bằng chứng…', 'loading');
    const params = new URLSearchParams({ dataset: state.filters.dataset });
    const current = () => state.active && sequence === state.sequence && detailSequence === state.detailSequence;
    try {
      const detail = await request(`${base}/anomalies/${encodeURIComponent(item.unit_id)}?${params}`, state.detailRequest.signal);
      if (!current()) return;
      validateDetail(detail, item);
      const ref = detail.evidence_refs[0];
      if (!/^w08-[A-Za-z0-9_-]+$/.test(ref))
        throw new Error('Tham chiếu bằng chứng không hợp lệ');
      renderRule(detail);
      section($('detail'), [['Evidence ref', ref]]);
      const evidence = await request(`${base}/evidence/${encodeURIComponent(ref)}?${params}`, state.detailRequest.signal);
      if (!current()) return;
      validateEvidence(evidence, detail, ref);
      renderEvidence(evidence);
      message('detail-status', 'Chi tiết và bằng chứng từ API · chỉ đọc.', 'ready');
    } catch (error) {
      if (!current() || error.name === 'AbortError') return;
      $('detail').replaceChildren();
      message('detail-status', `Không tải được chi tiết/bằng chứng: ${error.message}. Chọn lại cờ để thử.`, 'error');
    }
  }
  document.getElementById('view-point-rule').addEventListener('click', () => {
    state.active = true;
    document.getElementById('explorer').hidden = true;
    document.getElementById('anomaly-workspace').hidden = true;
    $('workspace').hidden = false;
    document.querySelectorAll('.view-tabs button').forEach((el) =>
      el.setAttribute('aria-pressed', String(el.id === 'view-point-rule')));
    state.filters = readFilters(); reset(); load();
  });
  for (const name of ['logs', 'metrics', 'anomalies', 'legacy']) {
    document.getElementById(`view-${name}`).addEventListener('click', () => {
      state.active = false; reset(); $('workspace').hidden = true;
      document.getElementById('view-point-rule').setAttribute('aria-pressed', 'false');
    });
  }
  $('form').addEventListener('submit', (event) => { event.preventDefault(); state.filters = readFilters(); reset(); load(); });
  $('dataset').addEventListener('change', () => { $('source').value = ''; state.filters = readFilters(); reset(); load(); });
  $('stream').addEventListener('change', () => {
    state.filters = readFilters(); reset(); load();
  });
  $('refresh').addEventListener('click', () => { state.filters = readFilters(); reset(); load(); });
  $('next').addEventListener('click', () => {
    if (state.cursors[state.page + 1] === undefined) return;
    state.page++; load();
  });
  $('back').addEventListener('click', () => { if (state.page) { state.page--; load(); } });
})();
