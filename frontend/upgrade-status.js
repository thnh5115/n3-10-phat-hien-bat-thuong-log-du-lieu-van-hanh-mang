(function (root) {
  'use strict';

  function validateStatus(body) {
    if (
      body?.contract_version !== 'schedule-status-v1'
      || body.data_mode !== 'SYNTHETIC'
      || !body.components
      || Object.keys(body.components).sort().join(',') !== 'controls,lab,registered'
    ) {
      throw Error('status identity');
    }
    for (const [name, c] of Object.entries(body.components)) {
      if (!c || !['ready', 'disabled', 'unavailable'].includes(c.status)) throw Error('component');
      if (
        c.status === 'ready'
        && (!/^[a-f0-9]{24,64}$/.test(c.run_id)
          || !/^[a-f0-9]{64}$/.test(c.source_binding)
          || c.data_mode !== (name === 'lab' ? 'PUBLIC_SYNTHETIC' : 'SYNTHETIC'))
      ) {
        throw Error('binding');
      }
    }
    const expected = { input: 53, scored: 52, missing: 1, replay_eligible: 52, quarantined: 1 };
    if (
      !body.counts
      || Object.entries(expected).some(([k, v]) => body.counts[k] !== v)
      || !Array.isArray(body.quality)
      || body.quality.some((r) => !r || typeof r.record_id !== 'string' || !Array.isArray(r.reasons) || r.reasons.some((x) => typeof x !== 'string'))
    ) {
      throw Error('quality');
    }
    if (
      body.quality.length !== 2
      || new Set(body.quality.map((r) => r.record_id)).size !== 2
      || body.quality.some(
        (r) =>
          !/^[a-f0-9]{64}$/.test(r.record_id)
          || r.evidence_ref !== 'w08-' + r.record_id
          || !['log', 'metric'].includes(r.stream)
          || r.reasons.length !== 1
          || !['timezone-unknown (replay quarantine)', 'missing-value (not scoreable)'].includes(r.reasons[0])
      )
      || new Set(body.quality.map((r) => r.reasons[0])).size !== 2
    ) {
      throw Error('quality identity');
    }
    return body;
  }

  function validatePipeline(live, status) {
    if (
      status.components.registered.status !== 'ready'
      || live.run_id !== status.components.registered.run_id
      || live.storage_backend !== 'OPENSEARCH'
      || typeof live.complete !== 'boolean'
      || live.readback_verified !== true
      || !Number.isInteger(live.durable_acks)
      || live.durable_acks < 0
      || live.durable_acks > 52
      || !['prepared', 'replaying', 'awaiting_readback', 'completed'].includes(live.stage)
      || !/^[a-f0-9]{64}$/.test(live.job?.snapshot_digest)
      || (live.complete
        && (live.stage !== 'completed'
          || live.durable_acks !== 52
          || live.job.counts.acked !== 52
          || live.job.counts.quarantined !== 1
          || live.job.counts.remaining !== 0))
    ) {
      throw Error('receipt identity');
    }
    const j = live.job;
    const c = j?.counts;
    const d = live.detector_counts;
    if (
      !j
      || j.storage_backend !== 'LOCAL_SQLITE'
      || j.contract_version !== 'schedule-local-v1'
      || j.data_mode !== 'SYNTHETIC'
      || j.snapshot_id !== 'w08-synthetic-v1'
      || !c
      || c.input !== 53
      || !Number.isInteger(c.acked)
      || !Number.isInteger(c.quarantined)
      || !Number.isInteger(c.remaining)
      || c.acked < 0
      || c.quarantined < 0
      || c.remaining < 0
      || c.acked + c.quarantined + c.remaining !== 53
      || !d
      || d.input !== 53
      || d.scored !== 52
      || d.not_scoreable !== 1
      || d.flagged !== 0
      || (live.complete && j.state !== 'completed')
    ) {
      throw Error('pipeline progress');
    }
    return live;
  }

  if (typeof module !== 'undefined') module.exports = { validateStatus, validatePipeline };
  if (root) root.W08Status = { validateStatus, validatePipeline };
  if (typeof document === 'undefined') return;

  /* Read-only component status, quality reconciliation & fallback evidence-inspector. All untrusted content uses textContent. */
  document.addEventListener('DOMContentLoaded', () => {
    const mountRoot = document.getElementById('system-status-root') || document.querySelector('main');
    if (!mountRoot) return;

    const topRow = mountRoot.querySelector('.panel-top-row');
    const checkBtn = document.createElement('button');
    checkBtn.id = 'check-system-status';
    checkBtn.type = 'button';
    checkBtn.className = 'btn-primary';
    checkBtn.textContent = 'Kiểm tra thành phần';
    if (topRow) topRow.append(checkBtn);
    else mountRoot.append(checkBtn);

    const statusLine = document.createElement('p');
    statusLine.id = 'system-status-message';
    statusLine.className = 'status-note';
    statusLine.setAttribute('role', 'status');
    statusLine.setAttribute('aria-live', 'polite');
    statusLine.textContent = 'Đang kiểm tra trạng thái hệ thống…';

    const grid = document.createElement('div');
    grid.className = 'status-cards-grid';

    const compCard = document.createElement('section');
    compCard.className = 'status-card';
    const compTitle = document.createElement('h3');
    compTitle.textContent = '1. Thành phần dữ liệu (Registered / Controls / LAB)';
    const compBody = document.createElement('div');
    compCard.append(compTitle, compBody);

    const qualCard = document.createElement('section');
    qualCard.className = 'status-card';
    const qualTitle = document.createElement('h3');
    qualTitle.textContent = '2. Đếm chất lượng & lý do lỗi (W08 53 đầu vào)';
    const qualBody = document.createElement('div');
    qualCard.append(qualTitle, qualBody);

    const pipeCard = document.createElement('section');
    pipeCard.className = 'status-card';
    const pipeTitle = document.createElement('h3');
    pipeTitle.textContent = '3. Đối soát Live OpenSearch vs Replay LOCAL_SQLITE';
    const pipeBody = document.createElement('div');
    pipeCard.append(pipeTitle, pipeBody);

    grid.append(compCard, qualCard, pipeCard);

    const techDetails = document.createElement('details');
    techDetails.className = 'tech-details';
    const techSummary = document.createElement('summary');
    techSummary.textContent = 'Thông tin kỹ thuật (HTTP status, contract, hash & run ID)';
    const techBody = document.createElement('div');
    techBody.className = 'facts';
    techDetails.append(techSummary, techBody);

    mountRoot.append(statusLine, grid, techDetails);

    // Fallback inline evidence-inspector when N310Shell modal is not loaded
    const inspector = document.createElement('section');
    inspector.className = 'shell-panel';
    inspector.id = 'evidence-inspector';
    inspector.hidden = true;
    mountRoot.append(inspector);

    function addTechFact(label, val) {
      const row = document.createElement('div');
      row.className = 'fact';
      const k = document.createElement('span');
      k.textContent = label;
      const v = document.createElement('strong');
      v.textContent = String(val ?? 'chưa có');
      row.append(k, v);
      techBody.append(row);
    }

    let generation = 0;
    checkBtn.addEventListener('click', async () => {
      const turn = ++generation;
      statusLine.textContent = 'Đang kiểm tra trạng thái thành phần, chất lượng và live receipt…';
      compBody.replaceChildren();
      qualBody.replaceChildren();
      pipeBody.replaceChildren();
      techBody.replaceChildren();

      try {
        const response = await fetch('/api/schedule/v1/status', {
          headers: { Accept: 'application/json' },
          credentials: 'same-origin',
        });
        const body = await response.json();
        if (!response.ok) throw Error('Status unavailable');
        validateStatus(body);
        if (turn !== generation) return;

        addTechFact('Status endpoint', `HTTP ${response.status} OK · /api/schedule/v1/status`);
        addTechFact('Contract / Data mode', `${body.contract_version} · ${body.data_mode}`);

        // 1. Components
        for (const [name, component] of Object.entries(body.components)) {
          const row = document.createElement('div');
          row.className = 'component-row';
          const head = document.createElement('div');
          head.className = 'component-head';

          const nameEl = document.createElement('strong');
          nameEl.textContent = name.toUpperCase();

          const badge = document.createElement('span');
          badge.className = component.status === 'ready'
            ? 'badge'
            : component.status === 'disabled'
              ? 'badge amber'
              : 'badge danger';
          badge.textContent = component.status;
          head.append(nameEl, badge);
          row.append(head);

          if (component.status === 'ready') {
            addTechFact(`${name} run_id`, component.run_id);
            addTechFact(`${name} source_binding`, component.source_binding);

            const viewBtn = document.createElement('button');
            viewBtn.type = 'button';
            viewBtn.className = 'btn';
            viewBtn.textContent = 'Xem dữ liệu ' + name;
            const pane = document.createElement('div');
            pane.className = 'component-preview';
            pane.hidden = true;

            viewBtn.addEventListener('click', async () => {
              const viewTurn = ++generation;
              pane.hidden = false;
              pane.textContent = 'Đang nạp bản ghi thành phần ' + name + '…';
              try {
                const r = await fetch('/api/schedule/v1/templates?dataset=' + encodeURIComponent(name), {
                  headers: { Accept: 'application/json' },
                  credentials: 'same-origin',
                });
                const data = await r.json();
                if (viewTurn !== generation) return;
                if (
                  !r.ok
                  || data.contract_version !== 'schedule-local-v1'
                  || data.dataset !== name
                  || data.run_id !== component.run_id
                  || data.source_binding !== component.source_binding
                  || data.data_mode !== component.data_mode
                  || !Array.isArray(data.items)
                ) {
                  throw Error('identity');
                }
                pane.replaceChildren();
                const uniqTpl = new Set(data.items.map((x) => x?.template_id).filter(Boolean)).size;
                const summary = document.createElement('p');
                summary.textContent = `HTTP ${r.status} OK · ${data.items.length} bản ghi gán vào ${uniqTpl} template_id duy nhất:`;
                pane.append(summary);
                for (const item of data.items) {
                  if (!item || typeof item.record_id !== 'string' || (item.run_id !== undefined && item.run_id !== data.run_id)) {
                    throw Error('record');
                  }
                  const link = document.createElement('a');
                  link.textContent = `${item.record_id.slice(0, 14)}… · ${item.template_id || ''} · ${item.assignment_status}`;
                  link.href = '/api/schedule/v1/record/' + encodeURIComponent(name) + '/' + encodeURIComponent(item.record_id);
                  const line = document.createElement('p');
                  line.append(link);
                  pane.append(line);
                }
              } catch {
                if (viewTurn === generation) pane.textContent = 'Không xác minh được dữ liệu ' + name;
              }
            });
            row.append(viewBtn, pane);
          }
          compBody.append(row);
        }

        // 2. Quality counts & reasons
        const qSummary = document.createElement('p');
        qSummary.className = 'hint-text';
        qSummary.textContent = `Đầu vào: ${body.counts.input} · Detector chấm được: ${body.counts.scored} · Thiếu giá trị (gap): ${body.counts.missing} · Replay hợp lệ: ${body.counts.replay_eligible} · Cách ly replay: ${body.counts.quarantined}`;
        qualBody.append(qSummary);

        for (const qRow of body.quality) {
          const itemBox = document.createElement('div');
          itemBox.className = 'derived-row';
          const reasonLine = document.createElement('p');
          reasonLine.textContent = `[${qRow.stream.toUpperCase()}] ${qRow.reasons.join(', ')}`;
          const idLine = document.createElement('p');
          idLine.textContent = `Record: ${qRow.record_id}`;
          itemBox.append(reasonLine, idLine);
          if (body.components.registered?.status === 'ready') {
            const evLink = document.createElement('a');
            evLink.textContent = 'Mở bằng chứng';
            evLink.href = '/api/schedule/v1/record/registered/' + encodeURIComponent(qRow.record_id);
            itemBox.append(evLink);
          }
          qualBody.append(itemBox);
        }

        // 3. Pipeline live receipt vs LOCAL_SQLITE separation
        const pipelineRes = await fetch('/api/schedule/v1/pipeline', {
          headers: { Accept: 'application/json' },
          credentials: 'same-origin',
        });
        if (turn !== generation) return;

        const receiptBox = document.createElement('div');
        receiptBox.className = 'derived-row';
        if (pipelineRes.ok) {
          const live = await pipelineRes.json();
          if (turn !== generation) return;
          validatePipeline(live, body);
          const p1 = document.createElement('p');
          p1.textContent = `OpenSearch live: ${live.stage} · ${live.durable_acks}/52 durable ACK · Readback: ${live.readback_verified ? 'đã xác minh' : 'chưa'}`;
          const p2 = document.createElement('p');
          p2.textContent = `Đối chiếu LOCAL_SQLITE: ACK=${live.job.counts.acked} · Cách ly=${live.job.counts.quarantined} · Còn lại=${live.job.counts.remaining}`;
          receiptBox.append(p1, p2);
          addTechFact('Pipeline endpoint', `HTTP ${pipelineRes.status} OK · /api/schedule/v1/pipeline`);
          addTechFact('Live snapshot_digest', live.job.snapshot_digest);
          addTechFact('Live run_id', live.run_id);
        } else {
          const pUnavailable = document.createElement('p');
          pUnavailable.textContent = `Chưa có live receipt OpenSearch (HTTP ${pipelineRes.status}); số đếm Replay chỉ thuộc LOCAL_SQLITE.`;
          receiptBox.append(pUnavailable);
          addTechFact('Pipeline endpoint', `HTTP ${pipelineRes.status} (chưa có live receipt)`);
        }
        pipeBody.append(receiptBox);

        statusLine.textContent = `Đã kiểm tra thành phần.`;
      } catch {
        if (turn === generation) {
          statusLine.textContent = 'Không xác minh được trạng thái hệ thống từ API.';
        }
      }
    });

    const dsSelect = document.querySelector('#dataset');
    if (dsSelect) dsSelect.addEventListener('change', () => { generation++; });
    const refreshBtn = document.querySelector('#refresh');
    if (refreshBtn) refreshBtn.addEventListener('click', () => checkBtn.click());
    checkBtn.click();
  });
})(typeof window === 'undefined' ? null : window);
