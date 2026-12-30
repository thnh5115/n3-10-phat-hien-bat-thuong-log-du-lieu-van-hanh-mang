/* Data Sources (/intake): custom source management, upload dialog, export & confirmed delete. */
(() => {
  'use strict';
  const base = '/api/custom-intake/v1';
  const $ = (id) => document.getElementById(id);
  const Shell = typeof window !== 'undefined' ? window.N310Shell : null;

  const state = {
    maxBytes: 2_000_000,
    maxRows: 5_000,
    storageBackend: null,
    sources: [],
    lastQuarantine: [],
    pendingDelete: null,
    fileReadVersion: 0,
    selectedFileText: null,
    selectedFilePreview: null,
  };

  const display = (v) => (v === null || v === undefined || v === '' ? 'Chưa có dữ liệu' : String(v));

  function ruleLabel(rule) {
    if (rule?.flagged === true && rule?.scoreable !== false) {
      return '● Cảnh báo vượt luật (cần kiểm tra)';
    }
    if (!rule || rule.scoreable === false || rule.flagged === null || rule.flagged === undefined) {
      return `◌ Không đánh giá được${rule?.reason ? ` (${rule.reason})` : ''}`;
    }
    return '○ Đã xét, không có cờ';
  }

  function renderUploadRules(target, rules, stream) {
    if (!rules || typeof rules !== 'object') {
      target.append(node('p', 'Chưa có kết quả chấm luật cho lần tải lên này.'));
      return;
    }
    const isLogRuleB = stream === 'log' && rules.method === 'rule_only' && Boolean(rules.rule_version);
    const headingText = isLogRuleB
      ? `Kết quả luật B (${rules.rule_version} · chỉ tính lô vừa ACK)`
      : `Kết quả rule metric xem trước (${rules.method || 'custom_preview_rule_only'})`;
    target.append(node('strong', headingText));

    const dl = node('dl', '', 'field-grid');
    const unscoreableReason = isLogRuleB && rules.not_scoreable > 0 ? ' (unknown-severity)' : '';
    addField(dl, 'Đã chấm / Không đánh giá được', `${rules.scored} / ${rules.not_scoreable}${unscoreableReason}`);
    addField(dl, 'Cảnh báo / Đã xét không cờ', `${rules.flagged} / ${rules.unflagged}`);
    target.append(dl);

    if (!rules.flagged) {
      const extra = rules.not_scoreable > 0 ? ` (${rules.not_scoreable} bản ghi không đánh giá được)` : '';
      target.append(
        node('p', `Không có cảnh báo trong lô vừa nạp${extra}; không kết luận mọi bản ghi bình thường.`)
      );
      return;
    }

    const alerts = Array.isArray(rules.alerts) ? rules.alerts : [];
    if (alerts.length) {
      const cap = rules.alerts_truncated
        ? `Hiển thị ${alerts.length}/${rules.flagged} cảnh báo đầu tiên (mở Khám phá nguồn vừa nạp để xem thêm):`
        : `Danh sách cảnh báo trong lô vừa nạp (${alerts.length} cảnh báo):`;
      target.append(node('p', cap));
      const ul = node('ul');
      for (const item of alerts) {
        const line = stream === 'log'
          ? `${display(item.source_locator)} · ${display(item.severity)} · ${display(item.message_redacted)}`
          : `${display(item.source_locator)} · ${display(item.metric_name)} = ${display(item.value)} ${display(item.unit)}`;
        ul.append(node('li', line));
      }
      target.append(ul);
    }
  }

  function renderV2(target, rules) {
    if (!rules) return;
    target.append(node('h3', `B v2 · ${rules.rule_version} · phạm vi ${rules.scope}`));
    target.append(node('p', `${rules.flagged} bản ghi cảnh báo · ${rules.unflagged} không có cờ · ${rules.unknown} chưa xác định · ${rules.partial} đánh giá chưa đầy đủ.`));
    for (const [reason, count] of Object.entries(rules.unavailable_reasons || {})) {
      target.append(node('p', `${reason}: ${count} bản ghi`));
    }
    target.append(node('p', 'B v1 được giữ riêng để so sánh. B v2 là luật thử nghiệm, không thay thế ML hoặc kết luận sự cố.'));
    for (const item of rules.alerts || []) {
      for (const alert of item.alerts || []) {
        const box = node('details');
        box.append(node('summary', `${alert.rule_id}: ${alert.observed} ${alert.comparator} ${Array.isArray(alert.threshold) ? alert.threshold.join(', ') : alert.threshold}`));
        box.append(node('p', `${alert.reason} · ${alert.rule_version}`));
        if (alert.window) box.append(node('p', `(${alert.window.start_exclusive}, ${alert.window.end_inclusive}] · ${JSON.stringify(alert.window.group)}`));
        for (const ref of alert.evidence || []) box.append(node('p', `${ref.source_locator} · ${ref.record_id} · ${ref.message_redacted}`));
        box.append(node('p', `Bằng chứng ${alert.evidence.length}/${alert.evidence_count}${alert.evidence_truncated ? ' (rút gọn)' : ''}`));
        target.append(box);
      }
    }
    if (rules.alerts_truncated) target.append(node('p', 'Danh sách rút gọn tối đa 50 bản ghi cảnh báo.'));
    target.append(node('p', `Cấu hình: ${JSON.stringify(rules.config.thresholds)} · ${rules.config_sha256}`));
  }

  function node(tag, text, className) {
    const el = document.createElement(tag);
    if (text !== undefined && text !== '') el.textContent = String(text);
    if (className) el.className = className;
    return el;
  }

  function setStatus(id, text, mode = '') {
    const el = $(id);
    if (!el) return;
    el.textContent = text;
    el.dataset.mode = mode;
    if (id === 'sources-status') {
      el.hidden = mode === 'ready';
    }
  }

  function addField(dl, label, val) {
    const row = node('div', '', 'field');
    row.append(node('dt', label), node('dd', display(val)));
    dl.append(row);
  }

  function openDialog(dlg) {
    if (!dlg) return;
    dlg.hidden = false;
    if (typeof dlg.showModal === 'function') {
      if (!dlg.open) dlg.showModal();
    } else {
      dlg.setAttribute('open', '');
    }
  }

  function closeDialog(dlg) {
    if (!dlg) return;
    if (typeof dlg.close === 'function' && dlg.open) {
      dlg.close();
    } else {
      dlg.removeAttribute('open');
      dlg.hidden = true;
    }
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

  function buildExploreHref(sourceId, stream, view = 'records') {
    if (Shell) {
      return Shell.buildExploreUrl({ scope: 'custom', sourceId, stream, view });
    }
    const p = new URLSearchParams({ scope: 'custom', source_id: sourceId, stream, view });
    return '/?' + p.toString();
  }

  function sampleData(stream, fmt) {
    if (stream === 'log') {
      if (fmt === 'log') {
        return [
          '2026-12-30 09:00:00,000 - INFO [main:DemoServer@10] - Service started',
          '2026-12-30 09:00:01,000 - WARN [main:DemoServer@11] - Request timed out',
          '2026-12-30 09:00:02,000 - ERROR [main:DemoServer@12] - Connection refused',
          '2026-12-30 09:00:03,000 - INFO [main:DemoServer@13] - Service ready',
        ].join('\n');
      }
      if (fmt === 'csv') {
        return [
          'timestamp,severity,service,host,message',
          '2026-12-29T09:00:00+07:00,INFO,api-gateway,node-1,Service booted normally',
          '2026-12-29T09:01:00+07:00,WARN,auth-service,node-1,Login retry for user=ops@example.com',
          '2026-12-29T09:02:00+07:00,ERROR,api-gateway,node-1,Upstream timeout after 5000ms',
          '2026-12-29T09:03:00,INFO,api-gateway,node-1,Naive timestamp kept without guessing timezone',
        ].join('\n');
      }
      return [
        JSON.stringify({ timestamp: '2026-12-29T09:00:00+07:00', severity: 'INFO', service: 'api-gateway', host: 'node-1', message: 'Service booted normally' }),
        JSON.stringify({ timestamp: '2026-12-29T09:01:00+07:00', severity: 'WARN', service: 'auth-service', host: 'node-1', message: 'Retry login for account=admin@example.com' }),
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

  /* Delete Source Dialog with Exact Source Name Confirmation */
  function promptDeleteSource(src) {
    state.pendingDelete = src;
    $('delete-expected-id').textContent = src.source_id;
    $('delete-dialog-desc').textContent = `Bạn sắp xóa toàn bộ ${src.count} bản ghi của nguồn tùy chỉnh “${src.source_id}” (luồng ${src.stream.toUpperCase()}, chỉ mục ${src.index}). Thao tác này không ảnh hưởng W08 chuẩn nhưng không thể hoàn tác.`;
    $('delete-confirm-input').value = '';
    $('confirm-delete-btn').disabled = true;
    $('delete-dialog-status').hidden = true;
    openDialog($('delete-dialog'));
    $('delete-confirm-input').focus();
  }

  async function executeConfirmedDelete(event) {
    event.preventDefault();
    const src = state.pendingDelete;
    if (!src) return;
    if ($('delete-confirm-input').value.trim() !== src.source_id) {
      $('delete-dialog-status').hidden = false;
      setStatus('delete-dialog-status', `Tên nguồn nhập vào chưa khớp chính xác với “${src.source_id}”.`, 'error');
      return;
    }
    $('confirm-delete-btn').disabled = true;
    $('delete-dialog-status').hidden = false;
    setStatus('delete-dialog-status', `Đang xóa ${src.source_id}…`, 'loading');
    try {
      const res = await api(`/sources/${encodeURIComponent(src.stream)}/${encodeURIComponent(src.source_id)}`, {
        method: 'DELETE',
      });
      closeDialog($('delete-dialog'));
      state.pendingDelete = null;
      setStatus('sources-status', `Đã xóa ${res.deleted} bản ghi của nguồn ${src.source_id} (${src.stream.toUpperCase()}).`, 'ready');
      Shell?.toast(`Đã xóa nguồn tùy chỉnh ${src.source_id}.`);
      await loadCapabilities();
    } catch (err) {
      $('confirm-delete-btn').disabled = false;
      setStatus('delete-dialog-status', `Không xóa được nguồn: ${err.message}`, 'error');
    }
  }

  function renderSources(sources) {
    state.sources = sources;
    const box = $('sources-list');
    box.replaceChildren();

    if (!sources.length) {
      setStatus('sources-status', 'Chưa có nguồn tùy chỉnh nào trong kho. Nhấn “+ Tải tệp mới” để nạp dữ liệu JSONL hoặc CSV.', 'empty');
      const emptyWrap = node('div', '', 'empty-guidance empty-sources');
      emptyWrap.append(
        node('span', '+', 'empty-icon'),
        node('h3', 'Kho nguồn tùy chỉnh đang trống'),
        node('p', 'Tải lên .log (BGL / Zookeeper), .jsonl hoặc .csv (tối đa 2 MB / 5.000 dòng) để chuẩn hóa, khử nhạy cảm và phân tích ML.')
      );
      const btn = node('button', '+ Tải tệp mới', 'btn-primary');
      btn.type = 'button';
      btn.addEventListener('click', () => openDialog($('upload-dialog')));
      emptyWrap.append(btn);
      box.append(emptyWrap);
      return;
    }

    setStatus('sources-status', `Đang lưu ${sources.length} nguồn tùy chỉnh sẵn sàng khám phá và phân tích ML.`, 'ready');

    for (const src of sources) {
      const card = node('article', '', 'source-card');
      card.dataset.sourceId = src.source_id;
      card.dataset.stream = src.stream;

      const head = node('div', '', 'source-card-head');
      const mark = node('span', src.stream === 'metric' ? 'M' : 'L', 'source-mark');
      mark.setAttribute('aria-hidden', 'true');

      const badges = node('div', '', 'card-badges');
      const kindBadge = node('span', src.source_kind, src.source_kind === 'VNPT_AUTHORIZED' ? 'badge amber' : 'badge');
      const countBadge = node('span', `${src.stream.toUpperCase()} · ${src.count.toLocaleString('vi-VN')} bản ghi`, 'badge muted');
      badges.append(kindBadge, countBadge);
      head.append(mark, badges);

      const title = node('h3', src.source_id);
      const desc = node(
        'p',
        `${src.stream === 'metric' ? 'Đo lường' : 'Nhật ký'} · ${src.index}`,
        'source-desc'
      );

      const actions = node('div', '', 'source-actions');
      const exploreLink = node('a', 'Khám phá nguồn', 'btn-primary');
      exploreLink.href = buildExploreHref(src.source_id, src.stream, 'records');

      const mlLink = node('a', 'Phân tích ML →', 'btn');
      mlLink.href = buildExploreHref(src.source_id, src.stream, 'analysis');

      actions.append(exploreLink, mlLink);

      const more = node('details', '', 'source-more');
      const sum = node('summary', 'Thao tác khác & kỹ thuật');
      const techInfo = node('p', `Chỉ mục: ${src.index} · Phân loại: ${src.source_kind} · Kho: ${state.storageBackend || 'LOCAL'}`);

      const moreBtns = node('div', '', 'more-actions-list');
      let v2Pane = null;
      if (src.stream === 'log') {
        const checkV2 = node('button', 'Kiểm tra B v2 theo nguồn', 'btn');
        checkV2.type = 'button';
        const resultV2 = node('div', '', 'v2-result-box');
        resultV2.hidden = true;
        v2Pane = resultV2;
        checkV2.addEventListener('click', async () => {
          checkV2.disabled = true;
          resultV2.hidden = false;
          resultV2.replaceChildren(node('p', 'Đang kiểm tra B v2…'));
          try {
            const data = await api(`/rules-v2?source_id=${encodeURIComponent(src.source_id)}`);
            resultV2.replaceChildren();
            renderV2(resultV2, data.rule_v2_summary);
          } catch (err) { resultV2.replaceChildren(node('p', `Không đánh giá được B v2: ${err.message}`)); }
          finally { checkV2.disabled = false; }
        });
        moreBtns.append(checkV2);
      }
      const expBtn = node('button', 'Tải JSONL chuẩn hóa', 'btn');
      expBtn.type = 'button';
      expBtn.addEventListener('click', async () => {
        setStatus('sources-status', `Đang xuất JSONL chuẩn hóa của ${src.source_id}…`, 'loading');
        try {
          const res = await api(`/export/${encodeURIComponent(src.stream)}/${encodeURIComponent(src.source_id)}`);
          downloadJsonl(`${src.source_id}-${src.stream}-canonical.jsonl`, res.items || []);
          setStatus('sources-status', `Đã xuất ${res.count} bản ghi chuẩn hóa của ${src.source_id}.`, 'ready');
          Shell?.toast(`Đã tải xuống ${res.count} bản ghi JSONL chuẩn hóa.`);
        } catch (err) {
          setStatus('sources-status', `Không xuất được JSONL: ${err.message}`, 'error');
        }
      });

      const delBtn = node('button', 'Xóa nguồn…', 'btn-danger');
      delBtn.type = 'button';
      delBtn.addEventListener('click', () => promptDeleteSource(src));

      moreBtns.append(expBtn, delBtn);
      more.append(sum, techInfo, moreBtns);
      if (v2Pane) more.append(v2Pane);

      card.append(head, title, desc, actions, more);
      box.append(card);
    }
  }

  async function probeBuiltinStatus() {
    try {
      const h = await fetch('/health', { headers: { Accept: 'application/json' }, credentials: 'same-origin' });
      if (h.ok) {
        const body = await h.json();
        const mode = body.data_mode || body.mode || 'SYNTHETIC';
        const storage = body.storage_backend || 'FILE_SNAPSHOT';
        if ($('w08-reg-tech')) {
          $('w08-reg-tech').textContent = `Trạng thái: sẵn sàng (HTTP ${h.status}) · Chế độ: ${mode} · Kho: ${storage}.`;
        }
      } else if ($('w08-reg-tech')) {
        $('w08-reg-tech').textContent = `Kho W08 hiện trả HTTP ${h.status}.`;
      }
    } catch {
      if ($('w08-reg-tech')) $('w08-reg-tech').textContent = 'Không kiểm tra được kết nối /health.';
    }

    try {
      const c = await fetch('/api/w08/point-rule-v1/anomalies?dataset=controls&stream=log&limit=1', {
        headers: { Accept: 'application/json' },
        credentials: 'same-origin',
      });
      if ($('w08-ctrl-tech')) {
        $('w08-ctrl-tech').textContent = c.ok
          ? `Bộ đối chứng đang BẬT trên máy chủ (HTTP ${c.status}) · tách biệt hoàn toàn với Registered.`
          : c.status === 403
            ? 'Đang TẮT trên máy chủ (HTTP 403). Bật bằng --point-rule-controls khi cần kiểm thử QA.'
            : `Phản hồi kiểm tra Controls: HTTP ${c.status}.`;
      }
    } catch {
      if ($('w08-ctrl-tech')) $('w08-ctrl-tech').textContent = 'Không kiểm tra được trạng thái Controls.';
    }
  }

  async function loadCapabilities() {
    setStatus('capability-status', 'Đang kiểm tra kho lưu trữ…', 'loading');
    try {
      const data = await api('/capabilities');
      state.maxBytes = data.max_bytes;
      state.maxRows = data.max_rows;
      state.storageBackend = data.storage_backend;
      $('storage-badge').className = 'badge';
      $('storage-badge').textContent = data.storage_backend === 'OPENSEARCH'
        ? '● OpenSearch local'
        : `● ${data.storage_backend}`;
      $('upload-limits').textContent = `Tối đa ${Math.round(data.max_bytes / 1_000_000)} MB · ${data.max_rows.toLocaleString('vi-VN')} dòng`;
      setStatus('capability-status', `Lab cục bộ · Kho ${data.storage_backend} (${data.indices.log}, ${data.indices.metric}) tách biệt với W08.`, 'ready');
      renderSources(Array.isArray(data.sources) ? data.sources : []);
    } catch (err) {
      $('storage-badge').className = 'badge danger';
      $('storage-badge').textContent = '● KHO KHÔNG KHẢ DỤNG';
      setStatus('capability-status', `Không kết nối được kho lưu trữ: ${err.message}`, 'error');
      setStatus('sources-status', `Không nạp được danh sách nguồn: ${err.message}`, 'error');
      $('sources-list').replaceChildren();
    }
  }

  function renderReceptionDetails(targetSummaryEl, res, stream) {
    targetSummaryEl.replaceChildren();
    const c = res.counts || {};
    const rs = res.rule_summary;
    const v2 = res.rule_v2_summary;
    const parts = [
      `${c.acked ?? 0}/${c.input ?? 0} đã ACK`,
      `${c.quarantined ?? 0} cách ly`,
    ];
    if (rs && typeof rs === 'object') {
      parts.push(`${stream === 'metric' ? 'Rule' : 'B v1'}: ${rs.flagged} cảnh báo${rs.not_scoreable ? ` (${rs.not_scoreable} chưa đánh giá)` : ''}`);
    }
    if (v2 && typeof v2 === 'object') {
      parts.push(`B v2: ${v2.flagged} cảnh báo`);
    }
    targetSummaryEl.append(node('p', parts.join(' · '), 'reception-headline'));

    const details = node('details', '', 'reception-details');
    details.append(node('summary', 'Xem chi tiết đối soát & cảnh báo'));
    const body = node('div', '', 'reception-details-body');
    const dl = node('dl', '', 'field-grid');
    [
      ['Kho / Chỉ mục', `${res.storage_backend} · ${res.index}`],
      ['Nguồn & Phân loại', `${res.source_id} (${(res.stream || stream || '').toUpperCase()} · ${res.source_kind})`],
      ['Đầu vào / Hợp lệ / ACK', `${c.input} / ${c.accepted} / ${c.acked}`],
      ['Cách ly / Trùng / Bỏ qua', `${c.quarantined} / ${c.duplicates} / ${c.skipped}`],
      ['Tệp & SHA-256', `${display(res.filename)} · ${display(res.file_sha256)}`],
      ['Định dạng nhận diện', res.detected_log_format ? `${res.detected_log_format.toUpperCase()} (.log) · đã tự chuẩn hóa` : display(res.input_format)],
    ].forEach(([label, val]) => addField(dl, label, val));
    body.append(dl);
    renderUploadRules(body, rs, res.stream || stream);
    renderV2(body, v2);
    details.append(body);
    targetSummaryEl.append(details);
  }

  function buildPostUploadActions(res, fallbackStream = 'log') {
    const frag = document.createDocumentFragment();
    const activeStream = res.stream || fallbackStream;
    const hasUsableRecords = res.counts.acked > 0 || state.sources.some((s) => s.source_id === res.source_id && s.stream === activeStream && s.count > 0);

    if (hasUsableRecords) {
      const exploreLink = node('a', 'Khám phá nguồn vừa nạp →', 'btn-primary');
      exploreLink.href = buildExploreHref(res.source_id, activeStream, 'records');

      const mlLink = node('a', 'Phân tích ML →', 'btn');
      mlLink.href = buildExploreHref(res.source_id, activeStream, 'analysis');

      frag.append(exploreLink, mlLink);
    } else {
      const note = node('span', 'Chưa có bản ghi hợp lệ được ACK cho nguồn này; hãy kiểm tra lại các dòng bị cách ly trước khi khám phá.', 'section-sub');
      frag.append(note);
    }
    return frag;
  }

  async function handleUpload(event) {
    event.preventDefault();
    const stream = $('upload-stream').value;
    const format = $('upload-format').value;
    const source_id = $('upload-source-id').value.trim();
    const source_kind = $('upload-source-kind').value;
    const filename = $('upload-filename').value.trim();
    const authorized_local = $('upload-authorized').checked;
    const preview = $('upload-content').value;
    // Textareas normalize CRLF to LF; preserve selected-file bytes for provenance.
    const content = state.selectedFileText !== null && state.selectedFilePreview === preview
      ? state.selectedFileText : preview;

    $('upload-summary').hidden = true;
    $('quarantine-box').hidden = true;
    $('upload-next-actions').hidden = true;

    if (!source_id || !filename || !content.trim()) {
      setStatus('upload-status', 'Vui lòng nhập Mã nguồn (Source ID), tên tệp và nội dung tệp (.log/.jsonl/.csv).', 'error');
      return;
    }
    if (format === 'log' && stream !== 'log') {
      setStatus('upload-status', 'Tệp .log BGL / Zookeeper chỉ hỗ trợ luồng Nhật ký (Log).', 'error');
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
          filename,
          format,
          stream,
          source_id,
          source_kind,
          authorized_local,
          content,
        }),
      });

      const c = res.counts;
      const rs = res.rule_summary;
      const ruleText = rs && typeof rs === 'object'
        ? ` · ${rs.flagged} cảnh báo, ${rs.not_scoreable} không đánh giá được`
        : '';
      setStatus(
        'upload-status',
        `Đã nạp ${res.source_id}: ${c.acked}/${c.input} đã ACK · ${c.quarantined} cách ly${ruleText}${res.rule_v2_summary ? ` · B v2: ${res.rule_v2_summary.flagged} cảnh báo` : ''}.`,
        'ready'
      );

      renderReceptionDetails($('upload-summary'), res, stream);
      $('upload-summary').hidden = false;

      state.lastQuarantine = Array.isArray(res.quarantine_preview) ? res.quarantine_preview : [];
      if (state.lastQuarantine.length) {
        const qbox = $('quarantine-box');
        qbox.replaceChildren();
        const qDetails = node('details');
        qDetails.append(node('summary', `Xem ${c.quarantined} dòng bị cách ly (chỉ vị trí & lý do)`));
        const list = node('ul');
        for (const item of state.lastQuarantine) {
          list.append(node('li', `${item.locator}: ${item.reason}`));
        }
        const dlBtn = node('button', 'Tải JSONL cách ly', 'btn');
        dlBtn.type = 'button';
        dlBtn.addEventListener('click', () => downloadJsonl(`${res.source_id}-quarantine.jsonl`, state.lastQuarantine));
        qDetails.append(list, dlBtn);
        qbox.append(qDetails);
        qbox.hidden = false;
      }

      const nextBox = $('upload-next-actions');
      nextBox.replaceChildren(buildPostUploadActions(res, stream));
      nextBox.hidden = false;

      // Mirror reception summary on main page banner so closing modal never loses it
      $('recent-upload-title').textContent = `Đã tiếp nhận nguồn “${res.source_id}” (${(res.stream || stream).toUpperCase()}): ${c.acked}/${c.input} ACK`;
      const recentBody = $('recent-upload-body');
      recentBody.replaceChildren();
      const recentSummary = node('div', '', 'summary-box');
      renderReceptionDetails(recentSummary, res, stream);
      recentBody.append(recentSummary);
      $('recent-upload-actions').replaceChildren(buildPostUploadActions(res, stream));
      $('recent-upload-panel').hidden = false;

      await loadCapabilities();
    } catch (err) {
      setStatus('upload-status', `Tải lên thất bại: ${err.message}`, 'error');
    } finally {
      $('upload-submit').disabled = false;
    }
  }

  /* Wire Dialogs & Form Controls */
  $('open-upload').addEventListener('click', () => openDialog($('upload-dialog')));
  $('open-upload-secondary').addEventListener('click', () => openDialog($('upload-dialog')));
  $('close-upload').addEventListener('click', () => closeDialog($('upload-dialog')));
  $('cancel-upload').addEventListener('click', () => closeDialog($('upload-dialog')));

  $('dismiss-recent-upload').addEventListener('click', () => {
    $('recent-upload-panel').hidden = true;
  });

  $('close-delete-dialog').addEventListener('click', () => closeDialog($('delete-dialog')));
  $('cancel-delete-btn').addEventListener('click', () => closeDialog($('delete-dialog')));
  $('delete-confirm-input').addEventListener('input', () => {
    const expected = state.pendingDelete?.source_id || '';
    $('confirm-delete-btn').disabled = !expected || $('delete-confirm-input').value.trim() !== expected;
  });
  $('delete-confirm-form').addEventListener('submit', executeConfirmedDelete);

  $('upload-source-kind').addEventListener('change', () => {
    const isVnpt = $('upload-source-kind').value === 'VNPT_AUTHORIZED';
    $('vnpt-confirm-wrap').hidden = !isVnpt;
    if (!isVnpt) $('upload-authorized').checked = false;
  });

  $('upload-stream').addEventListener('change', () => {
    const stream = $('upload-stream').value;
    $('upload-format-log').disabled = stream !== 'log';
    if (stream === 'metric' && $('upload-format').value === 'log') {
      state.fileReadVersion += 1;
      state.selectedFileText = state.selectedFilePreview = null;
      $('upload-format').value = 'jsonl';
      $('upload-file').value = '';
      $('upload-content').value = '';
      $('upload-filename').value = 'sample-metric.jsonl';
      setStatus('upload-status', 'Luồng Metric dùng JSONL hoặc CSV; hãy chọn lại tệp.', 'ready');
    }
    const fmt = $('upload-format').value;
    if ($('upload-source-id').value.startsWith('custom-demo-')) {
      $('upload-source-id').value = `custom-demo-${stream}`;
    }
    if ($('upload-filename').value.startsWith('sample-')) {
      $('upload-filename').value = `sample-${stream}.${fmt}`;
    }
  });

  $('upload-format').addEventListener('change', () => {
    if ($('upload-format').value === 'log') {
      $('upload-stream').value = 'log';
      $('upload-format-log').disabled = false;
    }
    const stream = $('upload-stream').value;
    const fmt = $('upload-format').value;
    if ($('upload-filename').value.startsWith('sample-')) {
      $('upload-filename').value = `sample-${stream}.${fmt}`;
    }
  });

  $('upload-file').addEventListener('change', async (event) => {
    const version = ++state.fileReadVersion;
    const file = event.target.files?.[0];
    state.selectedFileText = state.selectedFilePreview = null;
    if (!file) return;
    $('upload-content').value = '';
    if (file.size > state.maxBytes) {
      setStatus('upload-status', `Tệp quá lớn (${file.size} bytes > giới hạn ${state.maxBytes} bytes).`, 'error');
      return;
    }
    const lower = file.name.toLowerCase();
    if (lower.endsWith('.csv')) $('upload-format').value = 'csv';
    else if (lower.endsWith('.jsonl')) $('upload-format').value = 'jsonl';
    else if (lower.endsWith('.log')) {
      $('upload-format').value = 'log';
      $('upload-stream').value = 'log';
      $('upload-format-log').disabled = false;
    } else {
      setStatus('upload-status', 'Chỉ hỗ trợ tệp .log (BGL / Zookeeper), .jsonl hoặc .csv.', 'error');
      return;
    }
    $('upload-filename').value = file.name;
    try {
      const text = await file.text();
      if (version !== state.fileReadVersion) return;
      $('upload-content').value = text;
      state.selectedFileText = text;
      state.selectedFilePreview = $('upload-content').value;
      $('paste-details').open = true;
      setStatus('upload-status', `Đã đọc tệp ${file.name} (${file.size} bytes). Kiểm tra thông tin và nhấn “Tải lên & Nạp vào kho”.`, 'ready');
    } catch {
      if (version !== state.fileReadVersion) return;
      setStatus('upload-status', 'Không đọc được nội dung tệp cục bộ.', 'error');
    }
  });

  $('fill-sample').addEventListener('click', () => {
    state.fileReadVersion += 1;
    state.selectedFileText = state.selectedFilePreview = null;
    const stream = $('upload-stream').value;
    const fmt = $('upload-format').value;
    $('upload-source-id').value = `custom-demo-${stream}`;
    $('upload-filename').value = `sample-${stream}.${fmt}`;
    $('upload-source-kind').value = 'SYNTHETIC';
    $('vnpt-confirm-wrap').hidden = true;
    $('upload-authorized').checked = false;
    $('upload-content').value = sampleData(stream, fmt);
    $('paste-details').open = true;
    setStatus('upload-status', `Đã điền dữ liệu mẫu ${stream.toUpperCase()} (${fmt.toUpperCase()}). Nhấn “Tải lên & Nạp vào kho”.`, 'ready');
  });

  $('clear-form').addEventListener('click', () => {
    state.fileReadVersion += 1;
    state.selectedFileText = state.selectedFilePreview = null;
    $('upload-file').value = '';
    $('upload-content').value = '';
    $('upload-summary').hidden = true;
    $('quarantine-box').hidden = true;
    $('upload-next-actions').hidden = true;
    setStatus('upload-status', 'Đã xóa nội dung biểu mẫu.');
  });

  $('upload-form').addEventListener('submit', handleUpload);
  $('upload-content').addEventListener('input', () => {
    state.fileReadVersion += 1;
    state.selectedFileText = state.selectedFilePreview = null;
  });
  $('refresh-sources').addEventListener('click', () => {
    loadCapabilities();
    probeBuiltinStatus();
  });

  function applyFiltersAndLoad() {
    return probeBuiltinStatus();
  }

  loadCapabilities().then(() => applyFiltersAndLoad());
})();
