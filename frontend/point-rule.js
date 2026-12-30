(() => {
  'use strict';
  const $ = (id) => document.getElementById(`point-rule-${id}`);
  const el = (id) => document.getElementById(id);
  const base = '/api/w08/point-rule-v1';
  const contract = 'n310-w08-point-rule-v1';
  const state = {
    active: false,
    filters: null,
    cursors: [null],
    page: 0,
    run: null,
    sequence: 0,
    detailSequence: 0,
    request: null,
    detailRequest: null,
    onSummary: null,
  };
  const display = (v) => (v === null || v === undefined || v === '' ? 'Chưa có dữ liệu' : String(v));
  const filterUI = typeof window !== 'undefined' ? window.N310Filters?.create({
    fields: { source_id: 'point-rule-source' }, start: 'point-rule-start', end: 'point-rule-end',
    range: 'pr-time-range', note: 'pr-filter-note',
    onChange() { if (state.active) { state.filters = readFilters(); reset(); load(); } },
  }) : null;

  function node(tag, content, className) {
    const element = document.createElement(tag);
    element.textContent = content === '' ? '' : display(content);
    if (className) element.className = className;
    return element;
  }

  function message(id, content, mode = '') {
    const target = $(id);
    if (!target) return;
    target.textContent = content;
    target.dataset.mode = mode;
    if (id === 'detail-status') {
      target.hidden = mode === 'ready';
    }
  }

  function field(target, label, content) {
    const row = document.createElement('div');
    row.className = 'field';
    row.append(node('dt', label), node('dd', content));
    target.append(row);
  }

  function section(target, entries) {
    const dl = document.createElement('dl');
    dl.className = 'field-grid';
    entries.forEach(([label, datum]) => field(dl, label, datum));
    target.append(dl);
  }

  function renderEmptyDetail() {
    const target = $('detail');
    if (!target) return;
    target.replaceChildren();
    const wrap = node('div', '', 'empty-guidance');
    const icon = node('span', '↖', 'empty-icon');
    icon.setAttribute('aria-hidden', 'true');
    wrap.append(
      icon,
      node('h3', 'Chọn một cờ phát hiện'),
      node('p', 'Nội dung bản ghi gốc và điều kiện kích hoạt luật sẽ hiện tại đây.')
    );
    target.append(wrap);
  }

  function syncStreamSegmented(streamValue) {
    const logBtn = el('pr-stream-log');
    const metricBtn = el('pr-stream-metric');
    if (logBtn) logBtn.setAttribute('aria-pressed', String(streamValue === 'log'));
    if (metricBtn) metricBtn.setAttribute('aria-pressed', String(streamValue === 'metric'));
  }

  function readFilters() {
    const filters = { dataset: $('dataset').value, stream: $('stream').value, limit: '20' };
    for (const [name, id] of [['source_id', 'source'], ['start', 'start'], ['end', 'end']]) {
      const value = $(id).value.trim();
      if (value) filters[name] = name !== 'source_id' && typeof window !== 'undefined'
        ? window.N310Filters?.utcValue(value) ?? value : value;
    }
    return filters;
  }

  function timeError(filters) {
    const aware = /^\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:\d\d)$/i;
    for (const key of ['start', 'end']) {
      if (filters[key] && (!aware.test(filters[key]) || !Number.isFinite(Date.parse(filters[key])))) {
        return `${key}: cần ISO 8601 với múi giờ rõ ràng.`;
      }
    }
    if (filters.start && filters.end && Date.parse(filters.start) >= Date.parse(filters.end)) {
      return 'Khoảng thời gian cần start trước end.';
    }
    return null;
  }

  function clearFilters() {
    filterUI?.reset();
    for (const id of ['source', 'start', 'end']) {
      if ($(id)) $(id).value = '';
    }
  }

  function reset() {
    state.cursors = [null];
    state.page = 0;
    state.run = null;
    state.sequence++;
    state.detailSequence++;
    state.request?.abort();
    state.detailRequest?.abort();
    $('results').replaceChildren();
    renderEmptyDetail();
    $('count').textContent = '—';
    $('page').textContent = 'Trang —';
    $('identity').textContent = 'Chưa xác minh run.';
    $('next').disabled = true;
    $('back').disabled = true;
    message('detail-status', 'Chọn một cờ.', 'ready');
  }

  async function request(path, signal) {
    const response = await fetch(path, {
      signal,
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  }

  function validateEnvelope(data) {
    if (
      !data
      || data.contract_version !== contract
      || data.data_mode !== 'SYNTHETIC'
      || data.dataset !== state.filters.dataset
      || typeof data.run_id !== 'string'
      || !data.run_id
      || typeof data.recipe_id !== 'string'
      || !data.recipe_id
      || typeof data.coverage_verified !== 'boolean'
      || !Array.isArray(data.items)
      || !Number.isSafeInteger(data.total)
      || data.total < 0
      || typeof data.has_more !== 'boolean'
      || !(data.next_cursor === null || typeof data.next_cursor === 'string')
      || data.has_more !== (typeof data.next_cursor === 'string' && data.next_cursor.length > 0)
      || data.items.some(
        (item) =>
          !exactKeys(item, publicKeys)
          || typeof item.unit_id !== 'string'
          || !item.unit_id
          || typeof item.record_id !== 'string'
          || !item.record_id
          || typeof item.source_id !== 'string'
          || !item.source_id
          || item.unit_id !== `w08-point-v1:${state.filters.stream}:${item.record_id}`
          || !Array.isArray(item.evidence_refs)
          || item.evidence_refs.length !== 1
          || item.evidence_refs[0] !== `w08-${item.record_id}`
          || item.stream !== state.filters.stream
          || item.flagged !== true
          || item.rule_component?.flagged !== true
          || item.method !== 'rule_only'
          || !['message', 'metric_point'].includes(item.unit_kind)
      )
    ) {
      throw new Error('Phản hồi point-rule/contract không đúng định dạng');
    }
    if (
      state.run
      && (state.run.id !== data.run_id
        || state.run.recipe !== data.recipe_id
        || state.run.version !== data.contract_version
        || state.run.coverage !== data.coverage_verified)
    ) {
      throw new Error('Run/coverage đổi giữa các trang; nạp lại run.');
    }
  }

  function renderItem(item, sequence) {
    const button = node('button', '', 'result-card');
    button.type = 'button';
    const rule = item.rule_component || {};
    const thresh = Array.isArray(rule.threshold) ? rule.threshold.join(', ') : rule.threshold;
    button.append(node('span', `Cờ Rule-only (${display(rule.feature)} ${display(rule.comparator)} ${display(thresh)})`, 'row-primary'));
    button.append(node('span', `${display(item.source_id)} · ${display(item.event_time ?? item.source_time)}`, 'row-meta'));
    button.addEventListener('click', () => {
      if (sequence === state.sequence && state.active) openDetail(item, button);
    });
    return button;
  }

  async function load() {
    if (!state.active) return;
    state.sequence++;
    state.detailSequence++;
    state.request?.abort();
    state.detailRequest?.abort();
    const sequence = state.sequence;
    $('results').replaceChildren();
    renderEmptyDetail();
    $('count').textContent = '—';
    $('page').textContent = 'Trang —';
    $('identity').textContent = 'Đang xác minh…';
    $('next').disabled = true;
    $('back').disabled = true;
    message('detail-status', 'Chọn một cờ.', 'ready');
    const invalid = timeError(state.filters);
    if (invalid) {
      $('identity').textContent = 'Bộ lọc thời gian chưa hợp lệ.';
      message('status', invalid, 'error');
      state.onSummary?.({ count: 'Lỗi bộ lọc thời gian' });
      return;
    }
    state.request = new AbortController();
    message('status', 'Đang nạp cờ…', 'loading');
    const params = new URLSearchParams(state.filters);
    const cursor = state.cursors[state.page];
    if (cursor !== null) params.set('cursor', cursor);
    try {
      const data = await request(`${base}/anomalies?${params}`, state.request.signal);
      if (sequence !== state.sequence || !state.active) return;
      validateEnvelope(data);
      state.run = {
        id: data.run_id,
        recipe: data.recipe_id,
        version: data.contract_version,
        coverage: data.coverage_verified,
      };
      $('identity').textContent = `${data.dataset} · recipe ${data.recipe_id} · run ${data.run_id} · coverage_verified=${data.coverage_verified}`;
      const totalPages = Math.max(1, Math.ceil(data.total / 20));
      $('page').textContent = `Trang ${state.page + 1} / ${totalPages}`;
      $('count').textContent = `${data.items.length} / ${data.total}`;
      state.onSummary?.({
        count: `${data.total} cờ (${data.dataset})`,
      });
      if (data.has_more) state.cursors[state.page + 1] = data.next_cursor;
      else state.cursors.length = state.page + 1;
      $('next').disabled = !data.has_more;
      $('back').disabled = state.page === 0;
      const fragment = document.createDocumentFragment();
      data.items.forEach((item) => fragment.append(renderItem(item, sequence)));
      $('results').append(fragment);
      const scope = data.dataset === 'controls'
        ? 'Controls: nhánh kiểm tra synthetic, không phải nhãn sự thật.'
        : 'Registered: dữ liệu mẫu synthetic.';
      message(
        'status',
        !data.coverage_verified
          ? `Không thể xác nhận coverage của run. ${scope}`
          : data.total === 0 && !Object.hasOwn(state.filters, 'source_id') && !state.filters.start && !state.filters.end
            ? `Luồng ${state.filters.stream}: không có cờ trong run đã xác minh (không suy ra hệ thống bình thường).`
            : data.items.length
              ? `${data.items.length} cờ hiển thị · ${scope}`
              : 'Không có cờ khớp bộ lọc (không suy ra hệ thống bình thường).',
        !data.coverage_verified ? 'error' : data.items.length ? 'ready' : 'empty'
      );
    } catch (error) {
      if (sequence !== state.sequence || !state.active || error.name === 'AbortError') return;
      $('identity').textContent = 'Không xác minh được run.';
      state.onSummary?.({ count: `Không khả dụng (${error.message})` });
      message(
        'status',
        error.message === 'HTTP 403' && state.filters.dataset === 'controls'
          ? 'HTTP 403: Controls đang tắt trên máy chủ (bật bằng --point-rule-controls khi cần kiểm thử).'
          : `Không tải được phát hiện: ${error.message}.`,
        'error'
      );
    }
  }

  const publicKeys = [
    'unit_id',
    'stream',
    'source_id',
    'record_id',
    'event_time',
    'source_time',
    'timezone_status',
    'quality_flags',
    'unit_kind',
    'method',
    'evidence_refs',
    'rule_component',
    'flagged',
  ];

  function exactKeys(value, keys) {
    return (
      value !== null
      && typeof value === 'object'
      && !Array.isArray(value)
      && Object.keys(value).length === keys.length
      && Object.keys(value).every((key) => keys.includes(key))
    );
  }

  function validateDetail(detail, selected) {
    if (
      !exactKeys(detail, publicKeys)
      || !exactKeys(selected, publicKeys)
      || publicKeys.some((key) => JSON.stringify(detail[key]) !== JSON.stringify(selected[key]))
      || detail.stream !== state.filters.stream
      || detail.method !== 'rule_only'
      || detail.flagged !== true
      || detail.rule_component?.flagged !== true
      || !['message', 'metric_point'].includes(detail.unit_kind)
      || !Array.isArray(detail.evidence_refs)
      || detail.evidence_refs.length !== 1
      || typeof detail.evidence_refs[0] !== 'string'
      || typeof detail.record_id !== 'string'
      || !detail.record_id
      || typeof detail.source_id !== 'string'
      || !detail.source_id
    ) {
      throw new Error('Chi tiết không khớp cờ đã chọn trong run hiện tại');
    }
  }

  function validateEvidence(data, detail, ref) {
    const keys = [
      'contract_version',
      'data_mode',
      'dataset',
      'run_id',
      'recipe_id',
      'coverage_verified',
      'available',
      'reason',
      'record',
    ];
    const recordKeys = [
      'record_id',
      'source_id',
      'event_time',
      'source_time',
      'quality_flags',
      ...(detail.stream === 'log' ? ['severity', 'message_redacted'] : ['metric_name', 'entity', 'value', 'unit']),
    ];
    if (
      !exactKeys(data, keys)
      || data.contract_version !== contract
      || data.data_mode !== 'SYNTHETIC'
      || data.dataset !== state.filters.dataset
      || data.run_id !== state.run?.id
      || data.recipe_id !== state.run?.recipe
      || data.coverage_verified !== state.run?.coverage
      || data.available !== true
      || data.reason !== null
      || !exactKeys(data.record, recordKeys)
      || typeof data.record.record_id !== 'string'
      || !data.record.record_id
      || data.record.record_id !== detail.record_id
      || typeof data.record.source_id !== 'string'
      || !data.record.source_id
      || data.record.source_id !== detail.source_id
      || ref !== `w08-${data.record.record_id}`
      || !Array.isArray(data.record.quality_flags)
      || data.record.quality_flags.some((flag) => typeof flag !== 'string')
      || data.record.event_time !== detail.event_time
      || data.record.source_time !== detail.source_time
      || JSON.stringify(data.record.quality_flags) !== JSON.stringify(detail.quality_flags)
    ) {
      throw new Error('Bằng chứng không khớp dataset/run/recipe/contract/ref/nguồn');
    }
  }

  function renderTwoTierRuleAndEvidence(detail, evidenceData, ref, evidenceUrl) {
    const target = $('detail');
    target.replaceChildren();
    const rec = evidenceData.record;
    const rule = detail.rule_component;
    if (!rule || typeof rule !== 'object') throw new Error('Thiếu thành phần rule');

    const isLog = detail.stream === 'log';
    const hero = document.createElement('div');
    hero.className = 'detail-hero';
    const heroHead = document.createElement('div');
    heroHead.className = 'detail-hero-head';
    heroHead.append(
      node('span', isLog ? display(rec.severity) : 'METRIC', 'badge danger'),
      node('span', display(rec.event_time ?? rec.source_time))
    );
    const mainContent = isLog
      ? display(rec.message_redacted)
      : `${display(rec.metric_name)} = ${rec.value === null ? 'Thiếu giá trị (gap)' : display(rec.value)} ${display(rec.unit)}`;
    hero.append(heroHead, node('p', mainContent, 'detail-hero-main'));
    target.append(hero);

    const thresh = Array.isArray(rule.threshold) ? rule.threshold.join(', ') : rule.threshold;
    section(target, [
      ['Nguồn', rec.source_id],
      ...(isLog ? [] : [['Đối tượng', rec.entity]]),
      ['Điều kiện luật', `${display(rule.feature)} ${display(rule.comparator)} ${display(thresh)}`],
      ['Kết quả', rule.flagged === true ? 'Đã gắn cờ (cần kiểm tra)' : 'Không gắn cờ'],
    ]);

    const tech = document.createElement('details');
    tech.className = 'detail-tech';
    tech.append(node('summary', 'Thông tin kỹ thuật'));
    section(tech, [
      ['Bộ dữ liệu', state.filters.dataset],
      ['Mã phát hiện', detail.unit_id],
      ['Mã bản ghi', rec.record_id],
      ['Mã bằng chứng', ref],
      ['Múi giờ', detail.timezone_status],
      ['Cờ chất lượng', Array.isArray(rec.quality_flags) && rec.quality_flags.length ? rec.quality_flags.join(', ') : 'Không có'],
      ['Recipe / Contract', `${state.run.recipe} · ${state.run.version}`],
      ['Run ID', state.run.id],
    ]);
    target.append(tech);

    if (typeof window !== 'undefined' && window?.N310Shell && evidenceUrl) {
      const bar = node('div', '', 'detail-actions');
      const btn = node('button', 'Mở bằng chứng & JSON', 'btn');
      btn.type = 'button';
      btn.addEventListener('click', () => {
        window.N310Shell.openEvidenceModal({
          title: `Bằng chứng ${rec.record_id}`,
          scopeLabel: `W08 · ${String(evidenceData.dataset).toUpperCase()}`,
          url: evidenceUrl,
          data: evidenceData,
          httpStatus: 'HTTP 200 OK',
          trigger: btn,
        });
      });
      bar.append(btn);
      target.append(bar);
    }
  }

  async function openDetail(item, button) {
    state.detailSequence++;
    state.detailRequest?.abort();
    const detailSequence = state.detailSequence;
    const sequence = state.sequence;
    state.detailRequest = new AbortController();
    $('results').querySelectorAll('.result-card').forEach((nodeEl) => nodeEl.setAttribute('aria-current', 'false'));
    button.setAttribute('aria-current', 'true');
    $('detail').replaceChildren();
    message('detail-status', 'Đang nạp chi tiết…', 'loading');
    const params = new URLSearchParams({ dataset: state.filters.dataset });
    const current = () => state.active && sequence === state.sequence && detailSequence === state.detailSequence;
    try {
      const detail = await request(`${base}/anomalies/${encodeURIComponent(item.unit_id)}?${params}`, state.detailRequest.signal);
      if (!current()) return;
      validateDetail(detail, item);
      const ref = detail.evidence_refs[0];
      if (!/^w08-[A-Za-z0-9_-]+$/.test(ref)) throw new Error('Tham chiếu bằng chứng không hợp lệ');
      const evidenceUrl = `${base}/evidence/${encodeURIComponent(ref)}?${params}`;
      const evidence = await request(evidenceUrl, state.detailRequest.signal);
      if (!current()) return;
      validateEvidence(evidence, detail, ref);
      renderTwoTierRuleAndEvidence(detail, evidence, ref, evidenceUrl);
      message('detail-status', 'Đã nạp.', 'ready');
    } catch (error) {
      if (!current() || error.name === 'AbortError') return;
      renderEmptyDetail();
      message('detail-status', `Không tải được chi tiết: ${error.message}.`, 'error');
    }
  }

  async function activate({ dataset = 'registered', stream = 'log', onSummary = null } = {}) {
    state.active = true;
    state.onSummary = onSummary;
    $('dataset').value = dataset === 'controls' ? 'controls' : 'registered';
    $('stream').value = stream === 'metric' ? 'metric' : 'log';
    syncStreamSegmented($('stream').value);
    $('workspace').hidden = false;
    const binding = { dataset: $('dataset').value, stream: $('stream').value };
    if (filterUI && !await filterUI.load(`${base}/filter-options?${new URLSearchParams(binding)}`, binding)) return;
    if (!state.active) return;
    state.filters = readFilters();
    reset();
    load();
  }

  function deactivate() {
    filterUI?.cancel();
    state.active = false;
    reset();
    $('workspace').hidden = true;
    const hook = el('view-point-rule');
    if (hook) hook.setAttribute('aria-pressed', 'false');
  }

  el('view-point-rule').addEventListener('click', () => {
    el('explorer').hidden = true;
    el('anomaly-workspace').hidden = true;
    activate({ dataset: $('dataset').value, stream: $('stream').value });
  });

  for (const name of ['logs', 'metrics', 'anomalies', 'legacy']) {
    el(`view-${name}`).addEventListener('click', () => {
      deactivate();
    });
  }

  for (const streamBtnId of ['pr-stream-log', 'pr-stream-metric']) {
    const btn = el(streamBtnId);
    if (btn) {
      btn.addEventListener('click', () => {
        const nextStream = btn.dataset.prStream === 'metric' ? 'metric' : 'log';
        $('stream').value = nextStream;
        syncStreamSegmented(nextStream);
        if (typeof window !== 'undefined' && window?.N310ExploreCoordinator) {
          const cur = window.N310ExploreCoordinator.getContext();
          window.N310ExploreCoordinator.applyContext({ ...cur, stream: nextStream });
        } else {
          state.filters = readFilters();
          reset();
          load();
        }
      });
    }
  }

  const toggleBtn = el('pr-filter-toggle');
  if (toggleBtn) {
    toggleBtn.addEventListener('click', () => {
      const drawer = el('pr-filters-drawer');
      if (!drawer) return;
      drawer.hidden = !drawer.hidden;
      toggleBtn.setAttribute('aria-expanded', String(!drawer.hidden));
    });
  }

  const resetBtn = el('pr-filter-reset');
  if (resetBtn) {
    resetBtn.addEventListener('click', () => {
      clearFilters();
      state.filters = readFilters();
      reset();
      load();
    });
  }

  $('form').addEventListener('submit', (event) => {
    event.preventDefault();
    state.filters = readFilters();
    reset();
    load();
  });
  $('dataset').addEventListener('change', () => {
    $('source').value = '';
    activate({ dataset: $('dataset').value, stream: $('stream').value, onSummary: state.onSummary });
  });
  $('stream').addEventListener('change', () => {
    syncStreamSegmented($('stream').value);
    activate({ dataset: $('dataset').value, stream: $('stream').value, onSummary: state.onSummary });
  });
  $('refresh').addEventListener('click', () => {
    activate({ dataset: $('dataset').value, stream: $('stream').value, onSummary: state.onSummary });
  });
  $('next').addEventListener('click', () => {
    if (state.cursors[state.page + 1] === undefined) return;
    state.page++;
    load();
  });
  $('back').addEventListener('click', () => {
    if (state.page) {
      state.page--;
      load();
    }
  });

  if (typeof window !== 'undefined' && window) {
    window.N310PointRule = { activate, deactivate, clearFilters };
  }
})();
