// Unit DOM/fetch harness only; NOT browser or live HTTP acceptance.
const assert = require('node:assert/strict');
const { test } = require('node:test');
const { createScheduleUI } = require('../frontend/schedule.js');
class Element {
  constructor() { this.children = []; this.listeners = {}; this.value = ''; this.disabled = false; this.hidden = false; this.dataset = {}; this._text = ''; }
  set textContent(value) { this._text = String(value); this.children = []; }
  get textContent() { return this._text + this.children.map(x => x.textContent).join(''); }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this._text = ''; this.children = [...children]; }
  addEventListener(name, fn) { this.listeners[name] = fn; }
  dispatch(name) { return this.listeners[name]?.({ preventDefault() {} }); }
}
function harness(fetcher) {
  const ids = ['capability-status','capability','snapshot','dataset','speed','create-form','create-key','create-status','jobs','job-status','job-detail','actions','max-records','refresh','templates','groups','related','derived-status'];
  const elements = Object.fromEntries(ids.map(id => [id,new Element()]));
  elements.dataset.value = 'registered'; elements.speed.value = '1'; elements['max-records'].value = '10';
  const document = { getElementById(id) { return elements[id]; }, createElement() { return new Element(); } };
  const app = createScheduleUI({ document, fetch: fetcher, newKey: () => 'key-1' });
  return { app, elements };
}
const response = (value, status=200) => ({ ok: status < 400, status, json: async () => value });
const cap = {contract_version:'schedule-local-v1',data_mode:'SYNTHETIC',storage_backend:'LOCAL_SQLITE',snapshots:[{snapshot_id:'w08-synthetic-v1'}],limitations:['Không có live storage']};
const list = {contract_version:'schedule-local-v1',data_mode:'SYNTHETIC',items:[],limitations:[]};
const derived = {dataset:'registered',run_id:'run-registered',source_binding:'registered-source-v1'};
const job = {job_id:'job-1',state:'queued',snapshot_id:'w08-synthetic-v1',snapshot_digest:'digest-1',run_id:'run-1',speed:1,counts:{input:53,acked:0,quarantined:0,remaining:53},storage_backend:'LOCAL_SQLITE'};
function api(paths) { return async (url, opts={}) => { paths.push([url,opts]); if (url.endsWith('/capabilities')) return response(cap); if (url.endsWith('/replays') && !opts.method) return response(list); if (url.endsWith('/replays') && opts.method) return response(job,202); if (url.includes('/actions')) return response(job); if (url.includes('/replays/')) return response(job); if (url.includes('dataset=controls')) return response({...list,dataset:'controls',items:[],related:[],reason:'mapping-unavailable'}); if (url.includes('/related')) return response({...list,...derived,related:[],reason:'mapping-unavailable'}); if (url.includes('dataset=registered')) return response({...list,...derived,reason:'mapping-unavailable'}); return response(list); }; }

test('unit: capability and create preserve snapshot and idempotency payload for retry', async () => {
  const paths=[]; let attempts=0; const normal=api(paths);
  const {app,elements}=harness((url,opts={})=> {
    if(url.endsWith('/replays') && opts.method && ++attempts===1) {
      paths.push([url,opts]); return response({detail:'temporary failure'},503);
    }
    return normal(url,opts);
  }); await app.init();
  assert.equal(elements.snapshot.children[0].value,'w08-synthetic-v1');
  elements.snapshot.value='w08-synthetic-v1'; await app.create(); await app.retryCreate();
  const posts=paths.filter(([,opts])=>opts.method==='POST');
  assert.equal(posts.length,2); assert.equal(posts[0][1].body,posts[1][1].body);
  assert.deepEqual(JSON.parse(posts[0][1].body),{snapshot_id:'w08-synthetic-v1',speed:1,idempotency_key:'key-1'});
  assert.match(elements['job-detail'].textContent,/53/);
});

test('unit: controls 403 shows denied reason and clears prior derived results',async()=>{
  const {app,elements}=harness(async (url,opts)=> url.includes('dataset=controls') ? response({detail:'Controls disabled'},403) : api([])(url,opts));
  await app.init(); elements.dataset.value='controls'; await app.loadDerived();
  assert.match(elements['derived-status'].textContent,/403.*Controls disabled/);
  assert.equal(elements.groups.children.length,0);
});

test('unit: late job action cannot overwrite newly selected job',async()=>{
  let release; const paths=[];
  const {app,elements}=harness(async (url,opts={})=> {
    paths.push(url); if(url.includes('/job-1/actions')) return new Promise(resolve=>{release=()=>resolve(response(job));});
    if(url.includes('/job-2')) return response({...job,job_id:'job-2',counts:{input:0,acked:0,quarantined:0,remaining:0}});
    return api([])(url,opts);
  });
  await app.init(); await app.selectJob('job-1'); const pending=app.action('start');
  await app.selectJob('job-2'); release(); await pending;
  assert.match(elements['job-detail'].textContent,/job-2/);
  assert.doesNotMatch(elements['job-detail'].textContent,/job-1/);
});

test('unit: stale dataset response never replaces current dataset',async()=>{
  let release; const {app,elements}=harness(async (url,opts)=> {
    if(url.includes('/groups?dataset=registered')) return new Promise(resolve=>{release=()=>resolve(response({...list,...derived,items:[{group_id:'old'}]}));});
    return api([])(url,opts);
  });
  elements.dataset.value='registered'; const old=app.loadDerived();
  elements.dataset.value='controls'; await app.loadDerived(); release(); await old;
  assert.equal(elements.groups.textContent,'Không có nhóm trong dataset này; không suy ra hệ thống bình thường.');
});

test('unit: unsafe server strings rendered as text and mapping gap explicit',async()=>{
  const {app,elements}=harness(async (url,opts)=> {
    if(url.endsWith('/capabilities')) return response({...cap,derived_identity:{registered:derived}});
    if(url.includes('/groups?')) return response({...list,...derived,items:[{group_id:'<img src=x onerror=alert(1)>',member_detection_ids:['d-1'],policy_version:'v1'}]});
    return api([])(url,opts);
  });
  await app.init();
  assert.match(elements.groups.textContent,/<img src=x onerror=alert\(1\)>/);
  assert.match(elements.related.textContent,/mapping-unavailable/);
});

test('unit: missing dataset identity clears old derived rows with explicit reason',async()=>{
  let missing=false;
  const {app,elements}=harness(async(url,opts)=>{
    if(url.endsWith('/capabilities')) return response({...cap,derived_identity:{registered:derived}});
    if(url.includes('/groups?')) return response({...list,...derived,dataset:missing ? undefined : 'registered',items:[{group_id:missing?'unbound':'valid',member_detection_ids:['d-1']}]});
    return api([])(url,opts);
  });
  await app.init(); assert.match(elements.groups.textContent,/valid/);
  missing=true; await app.loadDerived();
  assert.doesNotMatch(elements.groups.textContent,/valid|unbound/);
  assert.match(elements['derived-status'].textContent,/dataset|danh tính/i);
});

test('unit: nonempty groups without run/source binding cannot render',async()=>{
  const {app,elements}=harness(async(url,opts)=>url.includes('/groups?')
    ? response({...list,dataset:'registered',items:[{group_id:'unbound'}]}) : api([])(url,opts));
  await app.loadDerived();
  assert.doesNotMatch(elements.groups.textContent,/unbound/);
  assert.match(elements['derived-status'].textContent,/run\/source binding/);
});

test('unit: capabilities run/source binding rejects foreign otherwise valid rows',async()=>{
  const {app,elements}=harness(async(url,opts)=>{
    if(url.endsWith('/capabilities')) return response({...cap,derived_identity:{registered:derived}});
    if(url.includes('/groups?')) return response({...list,...derived,run_id:'foreign-run',items:[{group_id:'foreign-group'}]});
    return api([])(url,opts);
  });
  await app.init();
  assert.doesNotMatch(elements.groups.textContent,/foreign-group/);
  assert.match(elements['derived-status'].textContent,/binding/);
});

test('unit: delayed list refresh preserves explicit job-2 and includes created job',async()=>{
  let release, posted=false;
  const {app,elements}=harness(async(url,opts={})=>{
    if(url.endsWith('/replays') && opts.method==='POST') {posted=true; return response(job,202);}
    if(url.endsWith('/replays') && posted) return new Promise(resolve=>{release=()=>resolve(response(list));});
    if(url.includes('/job-2')) return response({...job,job_id:'job-2'});
    return api([])(url,opts);
  });
  await app.init(); elements.snapshot.value='w08-synthetic-v1'; const creating=app.create();
  for(let i=0;i<20 && !release;i++) await Promise.resolve();
  assert.ok(release); await app.selectJob('job-2'); release(); await creating;
  assert.match(elements['job-detail'].textContent,/job-2/);
  assert.match(elements.jobs.textContent,/job-1/);
});

test('unit: delayed capabilities cannot permit foreign derived binding to commit',async()=>{
  let release;
  const {app,elements}=harness(async(url,opts)=>{
    if(url.endsWith('/capabilities')) return new Promise(resolve=>{release=()=>resolve(response({...cap,derived_identity:{registered:derived}}));});
    if(url.includes('dataset=registered')) return response({...list,...derived,source_binding:'foreign-source',items:url.includes('/groups?')?[{group_id:'foreign-group'}]:[],related:[],reason:'mapping-unavailable'});
    return api([])(url,opts);
  });
  const loading=app.init();
  for(let i=0;i<20 && !release;i++) await Promise.resolve();
  assert.ok(release); release(); await loading;
  assert.doesNotMatch(elements.groups.textContent,/foreign-group/);
  assert.match(elements['derived-status'].textContent,/binding/);
});

test('unit: advertised identity without selected dataset binding rejects rows',async()=>{
  const {app,elements}=harness(async(url,opts)=>{
    if(url.endsWith('/capabilities')) return response({...cap,derived_identity:{controls:{run_id:'c',source_binding:'c'}}});
    if(url.includes('/groups?')) return response({...list,...derived,items:[{group_id:'unanchored'}]});
    return api([])(url,opts);
  });
  await app.init();
  assert.doesNotMatch(elements.groups.textContent,/unanchored/);
  assert.match(elements['derived-status'].textContent,/capabilities|binding/);
});

test('unit: nonempty registered rows require resolved capabilities identity',async()=>{
  const {app,elements}=harness(async(url,opts)=>url.includes('dataset=registered')
    ? response({...list,...derived,items:url.includes('/groups?')?[{group_id:'untrusted'}]:[],related:[],reason:'mapping-unavailable'})
    : api([])(url,opts));
  await app.init();
  assert.equal(elements.groups.textContent,'');
  assert.match(elements['derived-status'].textContent,/capabilities|binding|identity/i);
});

test('unit: registered rows render with an explicit matching capabilities binding',async()=>{
  const {app,elements}=harness(async(url,opts)=>{
    if(url.endsWith('/capabilities')) return response({...cap,derived_identity:{registered:derived}});
    if(url.includes('/groups?')) return response({...list,...derived,items:[{group_id:'trusted-group'}]});
    return api([])(url,opts);
  });
  await app.init();
  assert.match(elements.groups.textContent,/trusted-group/);
  assert.match(elements['derived-status'].textContent,/Đã nạp dataset registered/);
});

test('unit: capability refresh failure revokes earlier identity and clears all rows',async()=>{
  let failed=false;
  const {app,elements}=harness(async(url,opts)=>{
    if(url.endsWith('/capabilities')) return failed ? response({detail:'unavailable'},503) : response({...cap,derived_identity:{registered:derived}});
    if(url.includes('/groups?')) return response({...list,...derived,items:[{group_id:'previously-trusted'}]});
    return api([])(url,opts);
  });
  await app.init(); assert.match(elements.groups.textContent,/previously-trusted/);
  failed=true; await elements.refresh.dispatch('click');
  for(const id of ['templates','groups','related']) assert.equal(elements[id].textContent,'');
  assert.match(elements['derived-status'].textContent,/capabilities|binding|identity/i);
});

test('unit: empty unavailable responses require dataset and reason without invented identity',async()=>{
  const {app,elements}=harness(async(url,opts)=>url.includes('dataset=registered')
    ? response({...list,dataset:'registered',items:[],related:[],reason:'dependency-unavailable'}) : api([])(url,opts));
  await app.init();
  assert.match(elements['derived-status'].textContent,/Đã nạp dataset registered/);
  assert.match(elements.related.textContent,/dependency-unavailable/);
});

test('unit: missing empty reason clears all three sections',async()=>{
  const {app,elements}=harness(async(url,opts)=>url.includes('dataset=registered')
    ? response({...list,dataset:'registered',items:[],related:[],reason:url.includes('/groups?')?undefined:'mapping-unavailable'})
    : api([])(url,opts));
  await app.init();
  for(const id of ['templates','groups','related']) assert.equal(elements[id].textContent,'');
  assert.match(elements['derived-status'].textContent,/lý do/i);
});

test('unit: dataset change cannot reuse registered binding for nonempty controls',async()=>{
  const {app,elements}=harness(async(url,opts)=>{
    if(url.endsWith('/capabilities')) return response({...cap,derived_identity:{registered:derived}});
    if(url.includes('dataset=controls')) return response({...list,dataset:'controls',run_id:derived.run_id,
      source_binding:derived.source_binding,items:[{group_id:'foreign-control'}],related:[],reason:'mapping-unavailable'});
    return api([])(url,opts);
  });
  await app.init();
  elements.dataset.value='controls'; await app.loadDerived();
  for(const id of ['templates','groups','related']) assert.equal(elements[id].textContent,'');
  assert.match(elements['derived-status'].textContent,/capabilities|binding/i);
});
