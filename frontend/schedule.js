/* Isolated schedule-local-v1 console. Unit harness is not browser acceptance. */
(function (root) {
  'use strict';
  const base = '/api/schedule/v1';
  const actions = ['start', 'pause', 'resume', 'cancel', 'step'];
  const names = { start: 'Bắt đầu', pause: 'Tạm dừng', resume: 'Tiếp tục', cancel: 'Hủy', step: 'Chạy bước thủ công' };
  const allowed = {queued:['start','cancel'],running:['pause','cancel','step'],paused:['resume','cancel'],partial_failed:['resume','cancel']};
  function createScheduleUI({document, fetch, newKey}) {
    const el = id => document.getElementById(id);
    const channels = new Map();
    let selected = null, currentJob = null, pendingCreate = null, actionBusy = false;
    let derivedIdentity, selectionGeneration = 0;
    const text = (id, value) => { el(id).textContent = String(value); };
    const value = x => x === null || x === undefined || x === '' ? 'chưa có' : String(x);
    const node = (tag, content) => { const item = document.createElement(tag); item.textContent = String(content); return item; };
    function channel(name) {
      const prior = channels.get(name);
      if (prior) prior.controller.abort();
      const next = {controller:new AbortController(), sequence:(prior?.sequence || 0)+1};
      channels.set(name,next);
      return {signal:next.controller.signal, live:()=>channels.get(name)===next && !next.controller.signal.aborted};
    }
    async function request(path, options={}) {
      const res = await fetch(base + path, options);
      let body;
      try { body = await res.json(); } catch { throw new Error('Máy chủ không trả JSON hợp lệ. Nạp lại để thử lại.'); }
      if (!res.ok) {
        const detail = typeof body?.detail === 'string' ? body.detail :
          typeof body?.reason === 'string' ? body.reason : 'Yêu cầu bị từ chối';
        throw new Error(`HTTP ${res.status}: ${detail}`);
      }
      const expectedMode = /(?:\?|&)dataset=lab(?:&|$)/.test(path) ? 'PUBLIC_SYNTHETIC' : 'SYNTHETIC';
      const isJob = path.startsWith('/replays/') || (path === '/replays' && options.method === 'POST');
      if ((!isJob && (body?.contract_version !== 'schedule-local-v1' || body?.data_mode !== expectedMode)) ||
          (isJob && (body?.contract_version && body.contract_version !== 'schedule-local-v1' || body?.data_mode && body.data_mode !== 'SYNTHETIC'))) {
        throw new Error('Không xác minh được contract_version / data_mode; không hiển thị dữ liệu.');
      }
      return body;
    }
    function renderJob(job) {
      if (!job || job.job_id !== selected) return;
      currentJob = job;
      const counts = job.counts || {};
      const detail = el('job-detail'); detail.replaceChildren();
      const pairs = [
        ['Job',job.job_id],['Trạng thái',job.state],['Snapshot',job.snapshot_id],
        ['Snapshot digest',job.snapshot_digest],['Run',job.run_id],['Tốc độ',job.speed],
        ['Lưu trữ',job.storage_backend],['Đầu vào (bản ghi)',counts.input],
        ['Đã ACK (bản ghi)',counts.acked],['Cách ly (bản ghi)',counts.quarantined],
        ['Còn lại (bản ghi)',counts.remaining]
      ];
      for(const [label,data] of pairs) {
        const row=node('div',''); row.className='fact';
        row.append(node('span',label),node('strong',value(data))); detail.append(row);
      }
      if (job.error || job.last_error) detail.append(node('p','Lỗi máy chủ: '+value(job.error || job.last_error)));
      const available = allowed[job.state] || [];
      const controls = el('actions'); controls.replaceChildren();
      for (const actionName of actions) {
        const button=node('button',names[actionName]); button.type='button';
        button.disabled=actionBusy || !available.includes(actionName);
        button.addEventListener('click',()=>action(actionName)); controls.append(button);
      }
    }
    async function loadJobs(createdJob=null) {
      const op=channel('jobs'); text('job-status','Đang nạp danh sách job…');
      try {
        const data=await request('/replays',{signal:op.signal}); if(!op.live()) return;
        const items=Array.isArray(data.items) ? [...data.items] : [];
        // The bounded server list may not yet include a just-created job.
        if(createdJob && !items.some(item=>item.job_id===createdJob.job_id)) items.unshift(createdJob);
        const container=el('jobs'); container.replaceChildren();
        if(!items.length) container.append(node('p','Chưa có job. Chọn snapshot và tạo replay.'));
        for(const job of items) {
          const button=node('button',`${value(job.job_id)} — ${value(job.state)}`);
          button.type='button'; button.addEventListener('click',()=>selectJob(job.job_id)); container.append(button);
        }
        text('job-status',`${items.length} job hiển thị (danh sách máy chủ tối đa 100; có thể gồm job vừa tạo).`);
      } catch(err) { if(op.live()) text('job-status',`Không nạp được job: ${err.message}`); }
    }
    async function selectJob(id, automatic=false) {
      if(typeof id !== 'string' || !id) return;
      if(!automatic) selectionGeneration++;
      selected=id; currentJob=null; actionBusy=false;
      channel('actions'); channel('detail');
      el('job-detail').replaceChildren(); el('actions').replaceChildren();
      const op=channel('detail'); text('job-status',`Đang nạp job ${id}…`);
      try {
        const data=await request('/replays/'+encodeURIComponent(id),{signal:op.signal});
        if(!op.live() || selected!==id) return;
        const job=data.job || data;
        if(job.job_id!==id) throw new Error('Sai danh tính job trong phản hồi.');
        renderJob(job); text('job-status',`Đã nạp job ${id}.`);
      } catch(err) { if(op.live() && selected===id) text('job-status',`Không nạp được job: ${err.message}`); }
    }
    async function submitCreate() {
      if(!pendingCreate) return;
      const generationAtStart=selectionGeneration;
      const op=channel('create'); text('create-status','Đang gửi yêu cầu tạo job…');
      try {
        const data=await request('/replays',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(pendingCreate),signal:op.signal});
        if(!op.live()) return;
        const job=data.job || data;
        if(!job.job_id || job.snapshot_id!==pendingCreate.snapshot_id) throw new Error('Sai danh tính snapshot/job trong phản hồi.');
        pendingCreate=null; text('create-status','Máy chủ trả job; chọn job để kiểm tra tiến độ.');
        await loadJobs(job);
        if(op.live() && selectionGeneration===generationAtStart) await selectJob(job.job_id,true);
      } catch(err) { if(op.live()) text('create-status',`Không tạo được job: ${err.message}. Bấm “Thử lại cùng yêu cầu” để giữ nguyên idempotency key và payload.`); }
    }
    async function create() {
      const speed=Number(el('speed').value), snapshot_id=el('snapshot').value;
      if(!snapshot_id || !Number.isFinite(speed) || speed<=0 || speed>1000) {
        text('create-status','Chọn snapshot và tốc độ > 0, ≤ 1000.'); return;
      }
      pendingCreate={snapshot_id,idempotency_key:newKey(),speed};
      await submitCreate();
    }
    function retryCreate() { return submitCreate(); }
    async function action(actionName) {
      if (!selected || !currentJob || actionBusy || !(allowed[currentJob.state] || []).includes(actionName)) return;
      const id=selected, op=channel('actions');
      const body={action:actionName};
      if(actionName==='step') {
        const count=Number(el('max-records').value);
        if(!Number.isInteger(count) || count<1 || count>100) { text('job-status','Bước thủ công cần 1–100 bản ghi.'); return; }
        body.max_records=count;
      }
      actionBusy=true; renderJob(currentJob); text('job-status',`Đang gửi ${names[actionName]}…`);
      try {
        const data=await request('/replays/'+encodeURIComponent(id)+'/actions',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body),signal:op.signal});
        if(!op.live() || selected!==id) return;
        const job=data.job || data;
        if(job.job_id!==id) throw new Error('Sai danh tính job trong phản hồi.');
        actionBusy=false; renderJob(job); text('job-status',`Máy chủ xác nhận ${names[actionName]}. ACK và counts lấy từ phản hồi máy chủ.`);
        await loadJobs();
      } catch(err) { if(op.live() && selected===id) text('job-status',`Không thực hiện được ${names[actionName]}: ${err.message}. Kiểm tra trạng thái rồi thử lại.`); }
      finally { if(op.live() && selected===id) { actionBusy=false; if(currentJob) renderJob(currentJob); } }
    }
    async function loadCapabilities() {
      const op=channel('capabilities'); text('capability-status','Đang kiểm tra khả năng API…');
      // Revoke the previous trust context before fetching its replacement.
      derivedIdentity=undefined;
      text('capability','Chưa xác minh nguồn và storage.');
      el('snapshot').replaceChildren(); el('snapshot').value='';
      channel('derived');
      for(const id of ['templates','groups','related']) el(id).replaceChildren();
      try {
        const data=await request('/capabilities',{signal:op.signal}); if(!op.live()) return;
        derivedIdentity = data.derived_identity;
        text('capability',`Nguồn: ${data.data_mode} · Lưu trữ: ${value(data.storage_backend)}. ${Array.isArray(data.limitations)?data.limitations.join(' '):''}`);
        const snapshots=el('snapshot'); snapshots.replaceChildren();
        for(const snapshot of (Array.isArray(data.snapshots)?data.snapshots:[])) {
          const option=node('option',snapshot.snapshot_id); option.value=snapshot.snapshot_id; snapshots.append(option);
        }
        if(snapshots.children.length) snapshots.value=snapshots.children[0].value;
        text('capability-status',snapshots.children.length ? 'Có snapshot đã đăng ký.' : 'Không có snapshot đã đăng ký; không thể tạo job.');
      } catch(err) { if(op.live()) {
        text('capability-status',`Không xác minh được API: ${err.message}`);
        if(root?.W08Status)try{
          const r=await fetch(base+'/status',{signal:op.signal});const status=root.W08Status.validateStatus(await r.json());
          if(!r.ok||!op.live())return;
          derivedIdentity=Object.fromEntries(Object.entries(status.components).filter(([name,c])=>c.status==='ready').map(([name,c])=>[name,{run_id:c.run_id,source_binding:c.source_binding}]));
          text('capability-status','Một số thành phần không sẵn sàng; dataset độc lập đã xác minh vẫn có thể xem.');
        }catch(ignore){}
      } }
    }
    function renderDerived(id, data) {
      const container=el(id); container.replaceChildren();
      const items=id==='related' ? data.related : data.items;
      if(!Array.isArray(items) || !items.length) {
        container.append(node('p',id==='related' ? `Không có liên kết; lý do: ${value(data.reason)}. Không suy diễn RCA.` :
          id==='groups' ? 'Không có nhóm trong dataset này; không suy ra hệ thống bình thường.' : 'Không có assignment mẫu trong dataset này.'));
        if(id==='groups') for(const row of (data.ungrouped || []))
          { const p=node('p',`Không gộp detection ${value(row.detection_id)}: ${value(row.reason)}`); const a=node('a','Mở evidence'); a.href=base+'/record/'+encodeURIComponent(data.dataset)+'/'+encodeURIComponent(row.detection_id);p.append(a);container.append(p); }
        return;
      }
      for(const item of items) {
        const row=node('article',''); row.className='derived-row';
        const fields=id==='templates' ? ['record_id','template_id','assignment_status','state_version'] :
          id==='groups' ? ['group_id','member_detection_ids','policy_version','source_id','run_id','entity','stream','method','reason'] :
          ['relation','evidence_refs','map_version','source_id','run_id'];
        for(const field of fields) if(item[field] !== undefined) row.append(node('p',`${field}: ${Array.isArray(item[field])?item[field].join(', '):value(item[field])}`));
        const refs=id==='groups' ? item.member_detection_ids : id==='related' ? item.evidence_refs : [item.record_id];
        for(const ref of (refs || [])) if(typeof ref==='string' && ref && ref.length<256) {
          const link=node('a','Mở evidence: '+ref);link.href=base+'/record/'+encodeURIComponent(data.dataset)+'/'+encodeURIComponent(ref);
          row.append(link);
        }
        container.append(row);
      }
      if(id==='groups') for(const row of (data.ungrouped || []))
        { const p=node('p',`Không gộp detection ${value(row.detection_id)}: ${value(row.reason)}`); const a=node('a','Mở evidence'); a.href=base+'/record/'+encodeURIComponent(data.dataset)+'/'+encodeURIComponent(row.detection_id);p.append(a);container.append(p); }
    }
    function verifyDerived(results, dataset) {
      const names=['templates','groups','related'];
      const expected=derivedIdentity?.[dataset];
      const hasExpected=typeof expected?.run_id==='string' && !!expected.run_id &&
        typeof expected?.source_binding==='string' && !!expected.source_binding;
      let observed=null;
      results.forEach((data,i)=>{
        let rows=names[i]==='related' ? data.related : data.items;
        if(data.dataset!==dataset) throw new Error(`Sai danh tính dataset ở ${names[i]}; phản hồi thiếu hoặc khác dataset đã chọn.`);
        if(!Array.isArray(rows)) throw new Error(`Không có dữ liệu ${names[i]} hợp lệ; derivation không khả dụng.`);
        if(names[i]==='groups' && data.ungrouped !== undefined) {
          if(!Array.isArray(data.ungrouped) || data.ungrouped.some(row=>!row || typeof row.detection_id!=='string' || typeof row.reason!=='string'))
            throw new Error('Danh sách detection chưa gộp không hợp lệ.');
          rows=[...rows,...data.ungrouped];
        }
        if(rows.length && !hasExpected) throw new Error(`Thiếu run/source binding của dataset ${dataset} trong capabilities`);
        if(!rows.length && (typeof data.reason!=='string' || !data.reason.trim()))
          throw new Error(`Thiếu lý do dữ liệu trống ở ${names[i]}; derivation không khả dụng.`);
        const hasRun=typeof data.run_id==='string' && !!data.run_id;
        const hasSource=typeof data.source_binding==='string' && !!data.source_binding;
        if(rows.length && (!hasRun || !hasSource)) throw new Error(`Thiếu run/source binding ở ${names[i]}; derivation không khả dụng.`);
        if(hasRun !== hasSource) throw new Error(`Run/source binding chưa đầy đủ ở ${names[i]}.`);
        if(hasRun) {
          const identity=data.run_id+'\u0000'+data.source_binding;
          if(observed && observed!==identity) throw new Error('Run/source binding khác nhau giữa các derivation.');
          observed=identity;
        }
        if((rows.length || hasRun) && hasExpected && (data.run_id!==expected.run_id || data.source_binding!==expected.source_binding))
          throw new Error(`Sai run/source binding ở ${names[i]} so với capabilities.`);
        for(const row of rows) {
          if(!row || typeof row !== 'object' || Array.isArray(row)) throw new Error('Derivation có bản ghi không hợp lệ.');
          for(const key of ['dataset','run_id','source_binding'])
            if(row[key] !== undefined && row[key] !== data[key]) throw new Error(`Sai ${key} trong bản ghi derivation.`);
        }
      });
    }
    async function loadDerived() {
      const dataset=el('dataset').value, op=channel('derived');
      for(const id of ['templates','groups','related']) el(id).replaceChildren();
      text('derived-status',`Đang nạp ${dataset}…`);
      try {
        // Commit all three sections together so 403/errors cannot leave mixed datasets.
        const results=await Promise.all(['templates','groups','related'].map(name=>request('/'+name+'?dataset='+encodeURIComponent(dataset),{signal:op.signal})));
        if(!op.live() || el('dataset').value!==dataset) return;
        verifyDerived(results,dataset);
        ['templates','groups','related'].forEach((id,i)=>renderDerived(id,results[i]));
        text('derived-status',`Đã nạp dataset ${dataset}. Derivation mới; không cập nhật detection v1.`);
      } catch(err) { if(op.live() && el('dataset').value===dataset) {
        for(const id of ['templates','groups','related']) el(id).replaceChildren();
        text('derived-status',`Không nạp được ${dataset}: ${err.message}. Kiểm tra quyền rồi nạp lại; không dùng dữ liệu cũ.`);
      } }
    }
    function init() {
      el('create-form').addEventListener('submit',event=>{ event.preventDefault(); create(); });
      el('create-key').addEventListener('click',retryCreate);
      el('dataset').addEventListener('change',loadDerived);
      el('refresh').addEventListener('click',()=>{
        const refresh=loadCapabilities().then(loadDerived);
        loadJobs(); if(selected) selectJob(selected);
        return refresh;
      });
      return Promise.all([loadCapabilities().then(loadDerived),loadJobs()]);
    }
    return {init,create,retryCreate,selectJob,action,loadDerived,loadJobs};
  }
  if(typeof module!=='undefined' && module.exports) module.exports={createScheduleUI};
  if(root && root.document) {
    root.addEventListener('DOMContentLoaded',()=>createScheduleUI({document:root.document,fetch:root.fetch.bind(root),newKey:()=>root.crypto.randomUUID()}).init());
  }
})(typeof window==='undefined' ? null : window);
