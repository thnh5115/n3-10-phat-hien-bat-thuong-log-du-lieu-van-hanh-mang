// Contract-backed FE validation tests; TestClient is not browser acceptance.
'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { execFileSync } = require('node:child_process');
const vm = require('node:vm');
const path = require('node:path');
const root = path.resolve(__dirname, '../..');
const source = readFileSync(path.join(root, 'poc/frontend/point-rule.js'), 'utf8');
// The caller selects the prepared test environment; do not borrow a checkout venv.
const python = process.env.N310_TEST_PYTHON || 'python';
const script = `import json
from pathlib import Path
from fastapi.testclient import TestClient
import poc.backend.app as app_module
root = Path.cwd().resolve()
assert Path(app_module.__file__).resolve() == root / 'poc' / 'backend' / 'app.py', 'TestClient must import the selected project root'
with TestClient(app_module.create_app(point_rule_controls=True)) as c:
    base='/api/w08/point-rule-v1'
    page=c.get(base+'/anomalies',params={'dataset':'controls','stream':'metric'}); page.raise_for_status()
    item=page.json()['items'][0]
    detail=c.get(base+'/anomalies/'+item['unit_id'],params={'dataset':'controls'}); detail.raise_for_status()
    evidence=c.get(base+'/evidence/'+item['evidence_refs'][0],params={'dataset':'controls'}); evidence.raise_for_status()
    print(json.dumps({'page':page.json(),'item':item,'detail':detail.json(),'evidence':evidence.json()}))`;
const fixture = JSON.parse(execFileSync(python, ['-B', '-c', script], {
  cwd: root, encoding: 'utf8', env: { ...process.env, PYTHONDONTWRITEBYTECODE: '1' }
}));
function context() {
  const elements = new Map();
  const doc = {
    getElementById(id) {
      if (!elements.has(id)) elements.set(id, { addEventListener() {}, replaceChildren() {}, append() {},
        setAttribute() {}, querySelectorAll() { return []; }, dataset: {}, textContent: '' });
      return elements.get(id);
    },
    querySelectorAll() { return []; },
    createElement() { return { append() {}, setAttribute() {}, textContent: '' }; }
  };
  const sandbox = { document: doc, URLSearchParams, AbortController };
  vm.createContext(sandbox);
  vm.runInContext(source.replace(/\}\)\(\);\s*$/, `
    globalThis.__check = { state, validateEnvelope,
      validateDetail: typeof validateDetail === 'function' ? validateDetail : null,
      validateEvidence: typeof validateEvidence === 'function' ? validateEvidence : renderEvidence };
  })();`), sandbox);
  sandbox.__check.state.filters = { dataset: 'controls', stream: 'metric', limit: '20' };
  sandbox.__check.state.run = { id: fixture.page.run_id, recipe: fixture.page.recipe_id,
    version: fixture.page.contract_version, coverage: true };
  return sandbox.__check;
}
function copy(value) { return JSON.parse(JSON.stringify(value)); }
function rejects(mutator) {
  const check = context(), evidence = copy(fixture.evidence);
  mutator(evidence);
  assert.throws(() => check.validateEvidence(evidence, fixture.detail, fixture.item.evidence_refs[0]),
    /bằng chứng|Bằng chứng|khớp/i);
}
test('real TestClient response matches current FE identity binding', () => {
  const check = context();
  assert.doesNotThrow(() => check.validateEnvelope(fixture.page));
  assert.doesNotThrow(() => check.validateDetail(fixture.detail, fixture.item));
  assert.doesNotThrow(() => check.validateEvidence(fixture.evidence, fixture.detail, fixture.item.evidence_refs[0]));
});
test('foreign evidence run is rejected (PR-QA-01)', () => rejects(d => { d.run_id = 'QA-INJECTED-FOREIGN-RUN'; }));
test('missing, mistyped, foreign and unknown evidence identities are rejected', () => {
  for (const key of ['dataset', 'run_id', 'recipe_id', 'contract_version', 'data_mode']) {
    rejects(d => { delete d[key]; });
    rejects(d => { d[key] = null; });
    rejects(d => { d[key] = 'foreign'; });
  }
  rejects(d => { d.extra_identity = 'foreign'; });
  rejects(d => { d.available = false; });
  rejects(d => { d.record.record_id = 'foreign'; });
  rejects(d => { d.record.source_id = 'foreign'; });
  rejects(d => { d.record.quality_flags = 'foreign'; });
  rejects(d => { d.record.private_field = 'secret'; });
});
test('list rejects foreign or unbound item identity before cards render', () => {
  for (const mutate of [
    p => { p.items[0].extra_identity = 'foreign'; },
    p => { delete p.items[0].evidence_refs; },
    p => { p.items[0].record_id = 'foreign'; },
    p => { p.run_id = 'QA-INJECTED-FOREIGN-RUN'; },
    p => { p.recipe_id = 'foreign'; }
  ]) {
    const check = context(), page = copy(fixture.page); mutate(page);
    assert.throws(() => check.validateEnvelope(page), /contract|Run|khớp/i);
  }
});
test('detail must equal selected list item, including ref and metadata shape', () => {
  for (const mutate of [
    d => { d.source_id = 'foreign'; }, d => { d.record_id = 'foreign'; },
    d => { d.evidence_refs = ['w08-foreign']; }, d => { d.recipe_id = 'foreign'; },
    d => { d.run_id = 'foreign'; }, d => { d.evidence_refs = []; },
    d => { d.extra_identity = 'foreign'; }
  ]) {
    const check = context(), detail = copy(fixture.detail); mutate(detail);
    assert.throws(() => check.validateDetail(detail, fixture.item), /chi tiết|Chi tiết|khớp/i);
  }
});
