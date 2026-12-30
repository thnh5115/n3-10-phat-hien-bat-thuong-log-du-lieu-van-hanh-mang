// DOM renderer units, not browser acceptance.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
class E {
  constructor(){this.children=[];this._text='';}
  set textContent(v){this._text=String(v);this.children=[];}
  get textContent(){return this._text+this.children.map(c=>c.textContent).join(' ');}
  append(...c){this.children.push(...c);}
  replaceChildren(...c){this._text='';this.children=c;}
  addEventListener(){}
}
function harness(){
  const source=fs.readFileSync(require('node:path').join(__dirname,'../frontend/intake.js'),'utf8');
  const context={document:{getElementById:()=>new E(),createElement:()=>new E()}};
  vm.createContext(context);
  vm.runInContext(source.replace('loadCapabilities().then(() => applyFiltersAndLoad());',
    'globalThis.apiTest={renderV2,renderReceptionDetails};'),context);
  return context.apiTest;
}
const rules={rule_version:'n310-custom-log-b-v2.0',scope:'upload',flagged:1,unflagged:0,unknown:1,partial:1,
  unavailable_reasons:{'window:unknown-or-invalid-timezone':1},config:{thresholds:{failure_count:3}},config_sha256:'abc',
  alerts:[{alerts:[{rule_id:'content-error',observed:'connection refused',comparator:'match',threshold:'pattern',
    reason:'explicit match',rule_version:'n310-custom-log-b-v2.0',evidence_count:1,
    evidence:[{record_id:'id',source_locator:'line:1',message_redacted:'<img src=x> token=[REDACTED]'}]}]}]};
test('v2 renderer shows identity reason evidence and unknown independently',()=>{
  const out=new E();harness().renderV2(out,rules);
  for(const pattern of [/n310-custom-log-b-v2.0/,/content-error/,/unknown-or-invalid-timezone/,/line:1/,/\[REDACTED\]/]) assert.match(out.textContent,pattern);
  assert.match(out.textContent,/<img src=x>/); // text node, never parsed as HTML
});
test('upload reception preserves v1 and v2 summaries together',()=>{
  const out=new E();harness().renderReceptionDetails(out,{counts:{},rule_summary:{method:'rule_only',rule_version:'w08-point-rule-v0.1',scored:2,flagged:0,unflagged:2,not_scoreable:0},rule_v2_summary:rules},'log');
  assert.match(out.textContent,/w08-point-rule-v0.1/);assert.match(out.textContent,/n310-custom-log-b-v2.0/);
});
test('metric or absent v2 is not fabricated',()=>{
  const out=new E();harness().renderV2(out,null);assert.equal(out.textContent,'');
});
