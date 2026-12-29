(function(root){
'use strict';
function validateStatus(body){
 if(body?.contract_version!=='schedule-status-v1'||body.data_mode!=='SYNTHETIC'||!body.components||Object.keys(body.components).sort().join(',')!=='controls,lab,registered')throw Error('status identity');
 for(const [name,c] of Object.entries(body.components)){
  if(!c||!['ready','disabled','unavailable'].includes(c.status))throw Error('component');
  if(c.status==='ready'&&(!/^[a-f0-9]{24,64}$/.test(c.run_id)||!/^[a-f0-9]{64}$/.test(c.source_binding)||c.data_mode!==(name==='lab'?'PUBLIC_SYNTHETIC':'SYNTHETIC')))throw Error('binding');
 }
 const expected={input:53,scored:52,missing:1,replay_eligible:52,quarantined:1};
 if(!body.counts||Object.entries(expected).some(([k,v])=>body.counts[k]!==v)||!Array.isArray(body.quality)||body.quality.some(r=>!r||typeof r.record_id!=='string'||!Array.isArray(r.reasons)||r.reasons.some(x=>typeof x!=='string')))throw Error('quality');
 if(body.quality.length!==2||new Set(body.quality.map(r=>r.record_id)).size!==2||body.quality.some(r=>!/^[a-f0-9]{64}$/.test(r.record_id)||r.evidence_ref!=='w08-'+r.record_id||!['log','metric'].includes(r.stream)||r.reasons.length!==1||!['timezone-unknown (replay quarantine)','missing-value (not scoreable)'].includes(r.reasons[0]))||new Set(body.quality.map(r=>r.reasons[0])).size!==2)throw Error('quality identity');
 return body;
}
function validatePipeline(live,status){
 if(status.components.registered.status!=='ready'||live.run_id!==status.components.registered.run_id||live.storage_backend!=='OPENSEARCH'||typeof live.complete!=='boolean'||live.readback_verified!==true||!Number.isInteger(live.durable_acks)||live.durable_acks<0||live.durable_acks>52||!['prepared','replaying','awaiting_readback','completed'].includes(live.stage)||!/^[a-f0-9]{64}$/.test(live.job?.snapshot_digest)||live.complete&&(live.stage!=='completed'||live.durable_acks!==52||live.job.counts.acked!==52||live.job.counts.quarantined!==1||live.job.counts.remaining!==0))throw Error('receipt identity');
 const j=live.job,c=j?.counts,d=live.detector_counts;
 if(!j||j.storage_backend!=='LOCAL_SQLITE'||j.contract_version!=='schedule-local-v1'||j.data_mode!=='SYNTHETIC'||j.snapshot_id!=='w08-synthetic-v1'||!c||c.input!==53||!Number.isInteger(c.acked)||!Number.isInteger(c.quarantined)||!Number.isInteger(c.remaining)||c.acked<0||c.quarantined<0||c.remaining<0||c.acked+c.quarantined+c.remaining!==53||!d||d.input!==53||d.scored!==52||d.not_scoreable!==1||d.flagged!==0||live.complete&&j.state!=='completed')throw Error('pipeline progress');
 return live;
}
if(typeof module!=='undefined')module.exports={validateStatus,validatePipeline};
if(root)root.W08Status={validateStatus,validatePipeline};
if(typeof document==='undefined')return;
/* Independent read-only component status & inline evidence HTTP inspector. All untrusted content uses textContent. */
document.addEventListener('DOMContentLoaded',()=>{
  const panel=document.createElement('section');panel.className='panel';
  const title=document.createElement('h2');title.textContent='Trạng thái thành phần và chất lượng dữ liệu';
  const result=document.createElement('pre');result.style.whiteSpace='pre-wrap';result.style.overflowWrap='anywhere';
  const button=document.createElement('button');button.textContent='Kiểm tra thành phần';button.type='button';
  panel.append(title,button,result);document.querySelector('main').append(panel);

  /* Inline Evidence & HTTP Status Inspector so clicking "Mở evidence" displays HTTP status (e.g. HTTP 200) directly without losing page state */
  const inspector=document.createElement('section');inspector.className='panel';inspector.id='evidence-inspector';inspector.hidden=true;
  const inspTitle=document.createElement('h2');inspTitle.textContent='Xem trước Bằng chứng & Trạng thái HTTP';
  const inspStatus=document.createElement('p');inspStatus.id='evidence-http-status';inspStatus.className='message';inspStatus.setAttribute('role','status');inspStatus.setAttribute('aria-live','polite');
  const inspBody=document.createElement('pre');inspBody.id='evidence-json-preview';inspBody.style.whiteSpace='pre-wrap';inspBody.style.overflowWrap='anywhere';
  const inspActions=document.createElement('div');inspActions.className='action-bar';
  const rawLink=document.createElement('a');rawLink.textContent='Mở JSON gốc ở tab mới';rawLink.target='_blank';rawLink.rel='noopener';
  const closeBtn=document.createElement('button');closeBtn.type='button';closeBtn.className='secondary';closeBtn.textContent='Đóng xem trước';
  closeBtn.addEventListener('click',()=>{inspector.hidden=true;});
  inspActions.append(rawLink,closeBtn);
  inspector.append(inspTitle,inspStatus,inspActions,inspBody);
  document.querySelector('main').append(inspector);

  let evidenceTurn=0;
  document.addEventListener('click',async(ev)=>{
    if(ev.defaultPrevented||ev.button!==0||ev.metaKey||ev.ctrlKey||ev.shiftKey||ev.altKey)return;
    const anchor=ev.target?.closest?ev.target.closest('a[href*="/api/schedule/v1/record/"]'):null;
    if(!anchor||anchor.target==='_blank')return;
    ev.preventDefault();
    const myTurn=++evidenceTurn;
    const href=anchor.getAttribute('href');
    inspector.hidden=false;
    rawLink.href=href;
    inspStatus.textContent='Đang tải bằng chứng từ '+href+' …';
    inspBody.textContent='';
    inspector.scrollIntoView({behavior:'smooth',block:'nearest'});
    try{
      const res=await fetch(href,{headers:{Accept:'application/json'},credentials:'same-origin'});
      const text=await res.text();
      if(myTurn!==evidenceTurn)return;
      inspStatus.textContent='HTTP '+res.status+' '+(res.ok?'OK':'ERROR')+' · '+href;
      try{
        const parsed=JSON.parse(text);
        inspBody.textContent=JSON.stringify(parsed,null,2);
      }catch{
        inspBody.textContent=text;
      }
    }catch(err){
      if(myTurn===evidenceTurn){
        inspStatus.textContent='Lỗi kết nối khi tải bằng chứng: '+err.message;
      }
    }
  });

  let generation=0;
  button.addEventListener('click',async()=>{
    const turn=++generation;result.textContent='Đang kiểm tra…';
    try{
      const response=await fetch('/api/schedule/v1/status');const body=await response.json();
      if(!response.ok)throw Error('Status unavailable');validateStatus(body);
      if(turn!==generation)return;
      result.textContent='';
      const statusBadge=document.createElement('p');
      statusBadge.textContent='HTTP '+response.status+' OK · /api/schedule/v1/status';
      result.append(statusBadge);
      for(const [name,component] of Object.entries(body.components)) {
        const line=document.createElement('p');line.textContent=name+': '+component.status;result.append(line);
        if(component.status==='ready') {
          const view=document.createElement('button');view.type='button';view.textContent='Xem '+name;
          view.addEventListener('click',async()=>{
            const viewTurn=++generation;
            const pane=document.createElement('div');line.replaceChildren(view,pane);
            try{
              const r=await fetch('/api/schedule/v1/templates?dataset='+encodeURIComponent(name));const data=await r.json();
              if(viewTurn!==generation)return;
              if(!r.ok||data.contract_version!=='schedule-local-v1'||data.dataset!==name||data.run_id!==component.run_id||data.source_binding!==component.source_binding||data.data_mode!==component.data_mode||!Array.isArray(data.items))throw Error('identity');
              const uniqTpl=new Set(data.items.map(x=>x?.template_id).filter(Boolean)).size;
              const summary=document.createElement('p');
              summary.textContent='HTTP '+r.status+' OK · '+data.items.length+' bản ghi gán vào '+uniqTpl+' template_id duy nhất:';
              pane.append(summary);
              for(const row of data.items){
                if(!row||typeof row.record_id!=='string'||row.run_id!==undefined&&row.run_id!==data.run_id)throw Error('record');
                const link=document.createElement('a');link.textContent=row.record_id+' · '+(row.template_id||'')+' · '+row.assignment_status;
                link.href='/api/schedule/v1/record/'+encodeURIComponent(name)+'/'+encodeURIComponent(row.record_id);
                const text=document.createElement('p');text.append(link);pane.append(text);
              }
            }catch(e){if(viewTurn===generation)pane.textContent='Không xác minh được dữ liệu '+name;}
          });line.append(view);
        }
      }
      const quality=document.createElement('p');quality.textContent='Đầu vào: '+body.counts.input+' · Detector chấm: '+body.counts.scored+' · Thiếu giá trị: '+body.counts.missing+' · Replay hợp lệ: '+body.counts.replay_eligible+' · Cách ly: '+body.counts.quarantined;result.append(quality);
      for(const row of body.quality){const line=document.createElement('p');line.textContent=row.record_id+': '+row.reasons.join(', ');result.append(line);}

      const pipeline=await fetch('/api/schedule/v1/pipeline');
      if(turn!==generation)return;
      const note=document.createElement('p');
      if(pipeline.ok){const live=await pipeline.json();if(turn!==generation)return;validatePipeline(live,body);note.textContent='HTTP '+pipeline.status+' OK · Giai đoạn: '+live.stage+' · Snapshot: '+live.job.snapshot_digest+' · Run live: '+live.run_id+' · ACK bền vững: '+live.durable_acks+' · Đã đối soát: '+live.complete;}
      else note.textContent='Live receipt chưa được xác minh (HTTP '+pipeline.status+'); ACK console vẫn LOCAL_SQLITE.';
      result.append(note);
    }catch(e){if(turn===generation)result.textContent='Không xác minh được trạng thái.';}
  });
  document.querySelector('#dataset').addEventListener('change',()=>{generation++;});
  document.querySelector('#refresh').addEventListener('click',()=>button.click());
  button.click();
});

})(typeof window==='undefined'?null:window);
