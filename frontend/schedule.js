/* Isolated schedule-local-v1 console with 4-tab layout (Replay / Mẫu & Nhóm / Liên kết LAB / Trạng thái). */
(function (root) {
  'use strict';
  const base = '/api/schedule/v1';
  const actions = ['start', 'pause', 'resume', 'cancel', 'step'];
  const names = {
    start: 'Bắt đầu',
    pause: 'Tạm dừng',
    resume: 'Tiếp tục',
    cancel: 'Hủy',
    step: 'Chạy bước thủ công',
  };
  const allowed = {
    queued: ['start', 'cancel'],
    running: ['pause', 'cancel', 'step'],
    paused: ['resume', 'cancel'],
    partial_failed: ['resume', 'cancel'],
  };

  function createScheduleUI({ document, fetch, newKey }) {
    const el = (id) => document.getElementById(id);
    const channels = new Map();
    let selected = null;
    let currentJob = null;
    let pendingCreate = null;
    let actionBusy = false;
    let derivedIdentity;
    let selectionGeneration = 0;

    const text = (id, val) => {
      const target = el(id);
      if (target) target.textContent = String(val);
    };
    const value = (x) => (x === null || x === undefined || x === '' ? 'chưa có' : String(x));
    const node = (tag, content) => {
      const item = document.createElement(tag);
      item.textContent = String(content);
      return item;
    };

    function channel(name) {
      const prior = channels.get(name);
      if (prior) prior.controller.abort();
      const next = { controller: new AbortController(), sequence: (prior?.sequence || 0) + 1 };
      channels.set(name, next);
      return {
        signal: next.controller.signal,
        live: () => channels.get(name) === next && !next.controller.signal.aborted,
      };
    }

    async function request(path, options = {}) {
      const res = await fetch(base + path, options);
      const httpBadge = el('schedule-http-badge');
      if (httpBadge) {
        const method = options.method || 'GET';
        httpBadge.textContent = `HTTP ${res.status} ${res.ok ? 'OK' : 'ERR'} · ${method} ${path.split('?')[0]}`;
      }
      let body;
      try {
        body = await res.json();
      } catch {
        throw new Error('Máy chủ không trả JSON hợp lệ. Nạp lại để thử lại.');
      }
      if (!res.ok) {
        const detail = typeof body?.detail === 'string'
          ? body.detail
          : typeof body?.reason === 'string'
            ? body.reason
            : 'Yêu cầu bị từ chối';
        throw new Error(`HTTP ${res.status}: ${detail}`);
      }
      const expectedMode = /(?:\?|&)dataset=lab(?:&|$)/.test(path) ? 'PUBLIC_SYNTHETIC' : 'SYNTHETIC';
      const isJob = path.startsWith('/replays/') || (path === '/replays' && options.method === 'POST');
      if (
        (!isJob && (body?.contract_version !== 'schedule-local-v1' || body?.data_mode !== expectedMode))
        || (isJob && ((body?.contract_version && body.contract_version !== 'schedule-local-v1') || (body?.data_mode && body.data_mode !== 'SYNTHETIC')))
      ) {
        throw new Error('Không xác minh được contract_version / data_mode; không hiển thị dữ liệu.');
      }
      return body;
    }

    function updateJobSummaryVisuals(job) {
      const emptyHint = el('job-empty-hint');
      if (emptyHint) emptyHint.hidden = Boolean(job);

      const heading = el('selected-job-heading');
      if (heading) {
        heading.textContent = job ? `Job ${job.job_id} (${job.state})` : 'Phát lại dữ liệu mẫu W08';
      }

      const counts = job?.counts || {};
      if (el('count-acked')) text('count-acked', job ? value(counts.acked) : '—');
      if (el('count-quarantined')) text('count-quarantined', job ? value(counts.quarantined) : '—');
      if (el('count-remaining')) text('count-remaining', job ? value(counts.remaining) : '—');

      const stepsBar = el('job-steps-bar');
      if (stepsBar && stepsBar.querySelectorAll) {
        const st = job?.state || '';
        stepsBar.querySelectorAll('[data-step-state]').forEach((sp) => {
          const key = sp.getAttribute('data-step-state');
          const isMatch = (key === 'queued' && st === 'queued')
            || (key === 'running' && ['running', 'paused', 'partial_failed'].includes(st))
            || (key === 'completed' && ['completed', 'cancelled'].includes(st));
          sp.className = isMatch ? 'active' : '';
        });
      }

      const jobsContainer = el('jobs');
      if (jobsContainer && jobsContainer.querySelectorAll) {
        jobsContainer.querySelectorAll('button').forEach((btn) => {
          if (btn.dataset && btn.dataset.jobId) {
            if (job && btn.dataset.jobId === job.job_id) btn.setAttribute('aria-current', 'true');
            else btn.removeAttribute('aria-current');
          }
        });
      }
    }

    function renderJob(job) {
      if (!job || job.job_id !== selected) return;
      currentJob = job;
      updateJobSummaryVisuals(job);
      const counts = job.counts || {};
      const detail = el('job-detail');
      detail.replaceChildren();
      const pairs = [
        ['Job', job.job_id],
        ['Trạng thái', job.state],
        ['Snapshot', job.snapshot_id],
        ['Snapshot digest', job.snapshot_digest],
        ['Run', job.run_id],
        ['Tốc độ', job.speed],
        ['Lưu trữ', job.storage_backend],
        ['Đầu vào (bản ghi)', counts.input],
        ['Đã ACK (bản ghi)', counts.acked],
        ['Cách ly (bản ghi)', counts.quarantined],
        ['Còn lại (bản ghi)', counts.remaining],
      ];
      for (const [label, data] of pairs) {
        const row = node('div', '');
        row.className = 'fact';
        row.append(node('span', label), node('strong', value(data)));
        detail.append(row);
      }
      if (job.error || job.last_error) {
        detail.append(node('p', 'Lỗi máy chủ: ' + value(job.error || job.last_error)));
      }
      const available = allowed[job.state] || [];
      const controls = el('actions');
      controls.replaceChildren();
      for (const actionName of actions) {
        const button = node('button', names[actionName]);
        button.type = 'button';
        button.disabled = actionBusy || !available.includes(actionName);
        button.addEventListener('click', () => action(actionName));
        controls.append(button);
      }
    }

    async function loadJobs(createdJob = null) {
      const op = channel('jobs');
      text('job-status', 'Đang nạp danh sách job…');
      try {
        const data = await request('/replays', { signal: op.signal });
        if (!op.live()) return;
        const items = Array.isArray(data.items) ? [...data.items] : [];
        // The bounded server list may not yet include a just-created job.
        if (createdJob && !items.some((item) => item.job_id === createdJob.job_id)) {
          items.unshift(createdJob);
        }
        const container = el('jobs');
        container.replaceChildren();
        if (!items.length) {
          container.append(node('p', 'Chưa có job. Chọn snapshot và tạo replay.'));
        }
        for (const job of items) {
          const button = node('button', `${value(job.job_id)} — ${value(job.state)}`);
          button.type = 'button';
          if (button.dataset) button.dataset.jobId = String(job.job_id || '');
          if (selected && job.job_id === selected && button.setAttribute) {
            button.setAttribute('aria-current', 'true');
          }
          button.addEventListener('click', () => selectJob(job.job_id));
          container.append(button);
        }
        text('job-status', `${items.length} job hiển thị (danh sách máy chủ tối đa 100; có thể gồm job vừa tạo).`);
      } catch (err) {
        if (op.live()) text('job-status', `Không nạp được job: ${err.message}`);
      }
    }

    async function selectJob(id, automatic = false) {
      if (typeof id !== 'string' || !id) return;
      if (!automatic) selectionGeneration++;
      selected = id;
      currentJob = null;
      actionBusy = false;
      channel('actions');
      channel('detail');
      el('job-detail').replaceChildren();
      el('actions').replaceChildren();
      updateJobSummaryVisuals(null);
      const op = channel('detail');
      text('job-status', `Đang nạp job ${id}…`);
      try {
        const data = await request('/replays/' + encodeURIComponent(id), { signal: op.signal });
        if (!op.live() || selected !== id) return;
        const job = data.job || data;
        if (job.job_id !== id) throw new Error('Sai danh tính job trong phản hồi.');
        renderJob(job);
        text('job-status', `Đã nạp job ${id}.`);
      } catch (err) {
        if (op.live() && selected === id) text('job-status', `Không nạp được job: ${err.message}`);
      }
    }

    async function submitCreate() {
      if (!pendingCreate) return;
      const generationAtStart = selectionGeneration;
      const op = channel('create');
      text('create-status', 'Đang gửi yêu cầu tạo job…');
      try {
        const data = await request('/replays', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(pendingCreate),
          signal: op.signal,
        });
        if (!op.live()) return;
        const job = data.job || data;
        if (!job.job_id || job.snapshot_id !== pendingCreate.snapshot_id) {
          throw new Error('Sai danh tính snapshot/job trong phản hồi.');
        }
        pendingCreate = null;
        text('create-status', 'Máy chủ trả job; chọn job để kiểm tra tiến độ.');
        await loadJobs(job);
        if (op.live() && selectionGeneration === generationAtStart) {
          await selectJob(job.job_id, true);
        }
      } catch (err) {
        if (op.live()) {
          text('create-status', `Không tạo được job: ${err.message}. Bấm “Thử lại cùng yêu cầu” để giữ nguyên idempotency key và payload.`);
        }
      }
    }

    async function create() {
      const speed = Number(el('speed').value);
      const snapshot_id = el('snapshot').value;
      if (!snapshot_id || !Number.isFinite(speed) || speed <= 0 || speed > 1000) {
        text('create-status', 'Chọn snapshot và tốc độ > 0, ≤ 1000.');
        return;
      }
      pendingCreate = { snapshot_id, idempotency_key: newKey(), speed };
      await submitCreate();
    }

    function retryCreate() {
      return submitCreate();
    }

    async function action(actionName) {
      if (!selected || !currentJob || actionBusy || !(allowed[currentJob.state] || []).includes(actionName)) return;
      const id = selected;
      const op = channel('actions');
      const body = { action: actionName };
      if (actionName === 'step') {
        const count = Number(el('max-records').value);
        if (!Number.isInteger(count) || count < 1 || count > 100) {
          text('job-status', 'Bước thủ công cần 1–100 bản ghi.');
          return;
        }
        body.max_records = count;
      }
      actionBusy = true;
      renderJob(currentJob);
      text('job-status', `Đang gửi ${names[actionName]}…`);
      try {
        const data = await request('/replays/' + encodeURIComponent(id) + '/actions', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
          signal: op.signal,
        });
        if (!op.live() || selected !== id) return;
        const job = data.job || data;
        if (job.job_id !== id) throw new Error('Sai danh tính job trong phản hồi.');
        actionBusy = false;
        renderJob(job);
        text('job-status', `Máy chủ xác nhận ${names[actionName]}. ACK và counts lấy từ phản hồi máy chủ.`);
        await loadJobs();
      } catch (err) {
        if (op.live() && selected === id) {
          text('job-status', `Không thực hiện được ${names[actionName]}: ${err.message}. Kiểm tra trạng thái rồi thử lại.`);
        }
      } finally {
        if (op.live() && selected === id) {
          actionBusy = false;
          if (currentJob) renderJob(currentJob);
        }
      }
    }

    async function loadCapabilities() {
      const op = channel('capabilities');
      text('capability-status', 'Đang kiểm tra khả năng API…');
      // Revoke the previous trust context before fetching its replacement.
      derivedIdentity = undefined;
      text('capability', 'Chưa xác minh nguồn và storage.');
      el('snapshot').replaceChildren();
      el('snapshot').value = '';
      channel('derived');
      channel('lab');
      for (const id of ['templates', 'groups', 'related']) el(id).replaceChildren();
      if (el('lab-relations')) el('lab-relations').replaceChildren();
      if (el('lab-tech')) el('lab-tech').replaceChildren();
      try {
        const data = await request('/capabilities', { signal: op.signal });
        if (!op.live()) return;
        derivedIdentity = data.derived_identity;
        text(
          'capability',
          `Nguồn: ${data.data_mode} · Lưu trữ: ${value(data.storage_backend)}. ${Array.isArray(data.limitations) ? data.limitations.join(' ') : ''}`
        );
        const snapshots = el('snapshot');
        snapshots.replaceChildren();
        for (const snapshot of Array.isArray(data.snapshots) ? data.snapshots : []) {
          const option = node('option', snapshot.snapshot_id);
          option.value = snapshot.snapshot_id;
          snapshots.append(option);
        }
        if (snapshots.children.length) snapshots.value = snapshots.children[0].value;
        text('capability-status', snapshots.children.length ? 'Có snapshot đã đăng ký.' : 'Không có snapshot đã đăng ký; không thể tạo job.');
      } catch (err) {
        if (op.live()) {
          text('capability-status', `Không xác minh được API: ${err.message}`);
          if (root?.W08Status) {
            try {
              const r = await fetch(base + '/status', { signal: op.signal });
              const statusBody = root.W08Status.validateStatus(await r.json());
              if (!r.ok || !op.live()) return;
              derivedIdentity = Object.fromEntries(
                Object.entries(statusBody.components)
                  .filter(([, c]) => c.status === 'ready')
                  .map(([name, c]) => [name, { run_id: c.run_id, source_binding: c.source_binding }])
              );
              text('capability-status', 'Một số thành phần không sẵn sàng; dataset độc lập đã xác minh vẫn có thể xem.');
            } catch {
              // Keep primary error status when fallback check is unavailable.
            }
          }
        }
      }
    }

    function renderDerived(id, data) {
      const container = el(id);
      container.replaceChildren();
      const items = id === 'related' ? data.related : data.items;
      if (!Array.isArray(items) || !items.length) {
        container.append(
          node(
            'p',
            id === 'related'
              ? `Không có liên kết; lý do: ${value(data.reason)}. Không suy diễn RCA.`
              : id === 'groups'
                ? 'Không có nhóm trong dataset này; không suy ra hệ thống bình thường.'
                : 'Không có assignment mẫu trong dataset này.'
          )
        );
        if (id === 'groups') {
          for (const row of data.ungrouped || []) {
            const p = node('p', `Không gộp detection ${value(row.detection_id)}: ${value(row.reason)} `);
            const a = node('a', 'Mở bằng chứng');
            a.href = base + '/record/' + encodeURIComponent(data.dataset) + '/' + encodeURIComponent(row.detection_id);
            p.append(a);
            container.append(p);
          }
        }
        return;
      }
      for (const item of items) {
        const row = node('article', '');
        row.className = 'derived-row';
        const fields = id === 'templates'
          ? ['record_id', 'template_id', 'assignment_status', 'state_version']
          : id === 'groups'
            ? ['group_id', 'member_detection_ids', 'policy_version', 'source_id', 'run_id', 'entity', 'stream', 'method', 'reason']
            : ['relation', 'evidence_refs', 'map_version', 'source_id', 'run_id'];
        for (const field of fields) {
          if (item[field] !== undefined) {
            row.append(node('p', `${field}: ${Array.isArray(item[field]) ? item[field].join(', ') : value(item[field])}`));
          }
        }
        const refs = id === 'groups' ? item.member_detection_ids : id === 'related' ? item.evidence_refs : [item.record_id];
        for (const ref of refs || []) {
          if (typeof ref === 'string' && ref && ref.length < 256) {
            const link = node('a', 'Mở bằng chứng: ' + ref);
            link.href = base + '/record/' + encodeURIComponent(data.dataset) + '/' + encodeURIComponent(ref);
            row.append(link);
          }
        }
        container.append(row);
      }
      if (id === 'groups') {
        for (const row of data.ungrouped || []) {
          const p = node('p', `Không gộp detection ${value(row.detection_id)}: ${value(row.reason)} `);
          const a = node('a', 'Mở bằng chứng');
          a.href = base + '/record/' + encodeURIComponent(data.dataset) + '/' + encodeURIComponent(row.detection_id);
          p.append(a);
          container.append(p);
        }
      }
    }

    function verifyDerived(results, dataset) {
      const sectionNames = ['templates', 'groups', 'related'];
      const expected = derivedIdentity?.[dataset];
      const hasExpected = typeof expected?.run_id === 'string'
        && !!expected.run_id
        && typeof expected?.source_binding === 'string'
        && !!expected.source_binding;
      let observed = null;
      results.forEach((data, i) => {
        let rows = sectionNames[i] === 'related' ? data.related : data.items;
        if (data.dataset !== dataset) {
          throw new Error(`Sai danh tính dataset ở ${sectionNames[i]}; phản hồi thiếu hoặc khác dataset đã chọn.`);
        }
        if (!Array.isArray(rows)) {
          throw new Error(`Không có dữ liệu ${sectionNames[i]} hợp lệ; derivation không khả dụng.`);
        }
        if (sectionNames[i] === 'groups' && data.ungrouped !== undefined) {
          if (
            !Array.isArray(data.ungrouped)
            || data.ungrouped.some((row) => !row || typeof row.detection_id !== 'string' || typeof row.reason !== 'string')
          ) {
            throw new Error('Danh sách detection chưa gộp không hợp lệ.');
          }
          rows = [...rows, ...data.ungrouped];
        }
        if (rows.length && !hasExpected) {
          throw new Error(`Thiếu run/source binding của dataset ${dataset} trong capabilities`);
        }
        if (!rows.length && (typeof data.reason !== 'string' || !data.reason.trim())) {
          throw new Error(`Thiếu lý do dữ liệu trống ở ${sectionNames[i]}; derivation không khả dụng.`);
        }
        const hasRun = typeof data.run_id === 'string' && !!data.run_id;
        const hasSource = typeof data.source_binding === 'string' && !!data.source_binding;
        if (rows.length && (!hasRun || !hasSource)) {
          throw new Error(`Thiếu run/source binding ở ${sectionNames[i]}; derivation không khả dụng.`);
        }
        if (hasRun !== hasSource) {
          throw new Error(`Run/source binding chưa đầy đủ ở ${sectionNames[i]}.`);
        }
        if (hasRun) {
          const identity = data.run_id + '\u0000' + data.source_binding;
          if (observed && observed !== identity) {
            throw new Error('Run/source binding khác nhau giữa các derivation.');
          }
          observed = identity;
        }
        if ((rows.length || hasRun) && hasExpected && (data.run_id !== expected.run_id || data.source_binding !== expected.source_binding)) {
          throw new Error(`Sai run/source binding ở ${sectionNames[i]} so với capabilities.`);
        }
        for (const row of rows) {
          if (!row || typeof row !== 'object' || Array.isArray(row)) {
            throw new Error('Derivation có bản ghi không hợp lệ.');
          }
          for (const key of ['dataset', 'run_id', 'source_binding']) {
            if (row[key] !== undefined && row[key] !== data[key]) {
              throw new Error(`Sai ${key} trong bản ghi derivation.`);
            }
          }
        }
      });
    }

    function updateGroupsExploreHref(dataset) {
      const link = el('groups-open-explore');
      if (!link) return;
      if (dataset === 'controls') {
        link.href = '/?scope=w08&dataset=controls&stream=log&view=detections';
      } else {
        link.href = '/?scope=w08&dataset=registered&stream=log&view=records';
      }
    }

    function updateGroupsSummaryMetrics(results) {
      if (!results) {
        text('stat-assigned-records', '—');
        text('stat-unique-templates', '—');
        text('stat-groups-count', '—');
        return;
      }
      const tplItems = Array.isArray(results[0]?.items) ? results[0].items : [];
      const uniqueTpls = new Set(tplItems.map((x) => x?.template_id).filter(Boolean)).size;
      const grpItems = Array.isArray(results[1]?.items) ? results[1].items : [];
      const ungroupedItems = Array.isArray(results[1]?.ungrouped) ? results[1].ungrouped : [];
      text('stat-assigned-records', `${tplItems.length} bản ghi`);
      text('stat-unique-templates', `${uniqueTpls} template_id`);
      text('stat-groups-count', `${grpItems.length} nhóm · ${ungroupedItems.length} chưa gộp`);
    }

    async function loadDerived() {
      const dataset = el('dataset').value;
      updateGroupsExploreHref(dataset);
      const op = channel('derived');
      for (const id of ['templates', 'groups', 'related']) el(id).replaceChildren();
      updateGroupsSummaryMetrics(null);
      text('derived-status', `Đang nạp ${dataset}…`);
      try {
        // Commit all three sections together so 403/errors cannot leave mixed datasets.
        const results = await Promise.all(
          ['templates', 'groups', 'related'].map((name) => request('/' + name + '?dataset=' + encodeURIComponent(dataset), { signal: op.signal }))
        );
        if (!op.live() || el('dataset').value !== dataset) return;
        verifyDerived(results, dataset);
        ['templates', 'groups', 'related'].forEach((id, i) => renderDerived(id, results[i]));
        updateGroupsSummaryMetrics(results);
        text('derived-status', `Đã nạp dataset ${dataset}. Derivation mới; không cập nhật detection v1.`);
      } catch (err) {
        if (op.live() && el('dataset').value === dataset) {
          for (const id of ['templates', 'groups', 'related']) el(id).replaceChildren();
          updateGroupsSummaryMetrics(null);
          text('derived-status', `Không nạp được ${dataset}: ${err.message}. Kiểm tra quyền rồi nạp lại; không dùng dữ liệu cũ.`);
        }
      }
    }

    async function loadLab() {
      const labBox = el('lab-relations');
      const techBox = el('lab-tech');
      if (!labBox) return;
      const op = channel('lab');
      labBox.replaceChildren();
      if (techBox) techBox.replaceChildren();
      text('lab-status', 'Đang nạp liên kết LAB (PUBLIC_SYNTHETIC)…');
      try {
        const results = await Promise.all(
          ['templates', 'groups', 'related'].map((name) => request('/' + name + '?dataset=lab', { signal: op.signal }))
        );
        if (!op.live()) return;
        verifyDerived(results, 'lab');
        const [tplData, , relData] = results;
        const pairs = Array.isArray(relData.related) ? relData.related : [];
        if (!pairs.length) {
          labBox.append(node('p', `Không có cặp liên kết LAB; lý do: ${value(relData.reason)}. Không suy diễn RCA.`));
        } else {
          for (const item of pairs) {
            const card = node('article', '');
            card.className = 'derived-row';
            card.append(
              node('p', `Quan hệ: ${value(item.relation || 'log-metric-pair')} · Phiên bản mapping: ${value(item.map_version)}`),
              node('p', `Log ref: ${value(item.log_ref)} ↔ Metric ref: ${value(item.metric_ref)}`)
            );
            for (const ref of item.evidence_refs || []) {
              if (typeof ref === 'string' && ref && ref.length < 256) {
                const link = node('a', 'Mở bằng chứng: ' + ref);
                link.href = base + '/record/lab/' + encodeURIComponent(ref);
                card.append(link);
              }
            }
            labBox.append(card);
          }
        }
        if (techBox) {
          const uniqTpls = new Set((tplData.items || []).map((x) => x?.template_id).filter(Boolean)).size;
          [
            ['Dataset / Chế độ', `${relData.dataset} · ${relData.data_mode}`],
            ['Số cặp liên kết đã đăng ký', pairs.length],
            ['Mẫu cấu trúc LAB', `${(tplData.items || []).length} bản ghi / ${uniqTpls} template_id duy nhất`],
            ['Run ID', relData.run_id],
            ['Source binding', relData.source_binding],
          ].forEach(([k, v]) => {
            const row = node('div', '');
            row.className = 'fact';
            row.append(node('span', k), node('strong', value(v)));
            techBox.append(row);
          });
        }
        text('lab-status', `Đã xác minh ${pairs.length} cặp liên kết PUBLIC_SYNTHETIC từ mapping đã đăng ký.`);
      } catch (err) {
        if (op.live()) {
          labBox.replaceChildren();
          if (techBox) techBox.replaceChildren();
          text('lab-status', `Không nạp được liên kết LAB: ${err.message}.`);
        }
      }
    }

    function init() {
      el('create-form').addEventListener('submit', (event) => {
        event.preventDefault();
        create();
      });
      el('create-key').addEventListener('click', retryCreate);
      el('dataset').addEventListener('change', () => {
        loadDerived();
        if (root?.N310Shell && root?.history) {
          const activeTabBtn = document.querySelector?.('[data-run-tab][aria-pressed="true"]');
          const tab = activeTabBtn?.dataset?.runTab || 'groups';
          root.history.replaceState(null, '', root.N310Shell.buildScheduleUrl({ tab, dataset: el('dataset').value }));
        }
      });
      el('refresh').addEventListener('click', () => {
        const refresh = loadCapabilities().then(() => Promise.all([loadDerived(), loadLab()]));
        loadJobs();
        if (selected) selectJob(selected);
        return refresh;
      });
      if (el('refresh-lab')) {
        el('refresh-lab').addEventListener('click', () => loadCapabilities().then(loadLab));
      }
      if (el('toggle-create-btn')) {
        el('toggle-create-btn').addEventListener('click', () => {
          const box = el('create-box');
          if (box) {
            box.hidden = false;
            el('snapshot')?.focus?.();
          }
        });
      }
      return Promise.all([
        loadCapabilities().then(() => Promise.all([loadDerived(), loadLab()])),
        loadJobs(),
      ]);
    }

    return { init, create, retryCreate, selectJob, action, loadDerived, loadLab, loadJobs };
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = { createScheduleUI };
  }

  if (root && root.document) {
    root.addEventListener('DOMContentLoaded', () => {
      const doc = root.document;
      const Shell = root.N310Shell;
      const ui = createScheduleUI({
        document: doc,
        fetch: root.fetch.bind(root),
        newKey: () => root.crypto.randomUUID(),
      });

      function setRunTab(tab, pushHistory = true) {
        const validTab = ['replay', 'groups', 'lab', 'status'].includes(tab) ? tab : 'replay';
        doc.querySelectorAll('[data-run-tab]').forEach((btn) => {
          btn.setAttribute('aria-pressed', String(btn.dataset.runTab === validTab));
        });
        doc.querySelectorAll('[data-run-panel]').forEach((panel) => {
          panel.hidden = panel.dataset.runPanel !== validTab;
        });
        if (Shell && root.history) {
          const ds = doc.getElementById('dataset')?.value;
          const nextUrl = Shell.buildScheduleUrl({ tab: validTab, dataset: validTab === 'groups' ? ds : undefined });
          if (location.pathname + location.search !== nextUrl) {
            if (pushHistory) root.history.pushState(null, '', nextUrl);
            else root.history.replaceState(null, '', nextUrl);
          }
        }
      }

      doc.querySelectorAll('[data-run-tab]').forEach((btn) => {
        btn.addEventListener('click', () => setRunTab(btn.dataset.runTab, true));
      });

      function applyLocationContext(pushHistory = false) {
        if (!Shell) return;
        const parsed = Shell.parseScheduleContext(root.location.search);
        const dsSelect = doc.getElementById('dataset');
        if (dsSelect && parsed.dataset && dsSelect.value !== parsed.dataset) {
          dsSelect.value = parsed.dataset;
          ui.loadDerived();
        }
        setRunTab(parsed.tab, pushHistory);
      }

      root.addEventListener('popstate', () => applyLocationContext(false));
      applyLocationContext(false);
      ui.init();
    });
  }
})(typeof window === 'undefined' ? null : window);
