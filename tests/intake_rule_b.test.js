// DOM/fetch unit harness; this is not real-browser or live-OpenSearch QA.
'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const frontend = path.resolve(__dirname, '../frontend');
const source = readFileSync(path.join(frontend, 'intake.js'), 'utf8');
const html = readFileSync(path.join(frontend, 'intake.html'), 'utf8');

class Element {
  constructor(tag = 'div') {
    this.tag = tag; this.children = []; this.listeners = {}; this.dataset = {};
    this.value = ''; this.checked = false; this.hidden = false; this.disabled = false; this._text = '';
  }
  set textContent(v) { this._text = String(v); this.children = []; }
  get textContent() { return this._text + this.children.map(e => e.textContent).join(' '); }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this._text = ''; this.children = [...children]; }
  addEventListener(name, fn) { this.listeners[name] = fn; }
  setAttribute() {}
}

const summary = () => ({
  scope: 'upload', method: 'rule_only', rule_version: 'w08-point-rule-v0.1',
  input: 8, scored: 4, not_scoreable: 4, flagged: 2, unflagged: 2,
  alerts: [
    { source_locator: 'line:3', severity: 'ERROR', message_redacted: '<img src=x onerror=alert(1)> token=[REDACTED]' },
    { source_locator: 'line:4', severity: 'CRITICAL', message_redacted: 'Service unavailable' },
  ], alerts_truncated: false,
});

function harness({ uploadStatus = 200, rules = summary(), failCapabilities = false } = {}) {
  const elements = Object.fromEntries([...html.matchAll(/\bid="([^"]+)"/g)].map(m => [m[1], new Element()]));
  const requests = [];
  const response = (data, status = 200) => ({ ok: status < 400, status, json: async () => data });
  const sandbox = {
    URLSearchParams, AbortController, TextEncoder,
    document: {
      getElementById(id) { assert.ok(elements[id], `Missing HTML id: ${id}`); return elements[id]; },
      querySelectorAll() { return []; },
      createElement: tag => new Element(tag),
      createDocumentFragment: () => new Element('fragment'),
    },
    fetch: async (url, options = {}) => {
      requests.push([url, options]);
      if (url.endsWith('/uploads')) return response(uploadStatus === 200 ? {
        storage_backend: 'LOCAL_SQLITE', index: 'n310-custom-logs', source_id: 'uploaded-source', source_kind: 'SYNTHETIC',
        file_sha256: 'abc', counts: { input: 8, accepted: 8, acked: 8, quarantined: 0, duplicates: 0, skipped: 0 },
        rule_summary: rules, quarantine_preview: [],
      } : { detail: 'Storage unavailable' }, uploadStatus);
      if (url.endsWith('/capabilities')) return response(failCapabilities ? { detail: 'Storage unavailable' } : {
        storage_backend: 'LOCAL_SQLITE', indices: { log: 'n310-custom-logs', metric: 'n310-custom-metrics' },
        max_bytes: 2000000, max_rows: 5000, sources: [],
      }, failCapabilities ? 503 : 200);
      return response({ items: [], total: 0, has_more: false, storage_backend: 'LOCAL_SQLITE', index: 'n310-custom-logs' });
    },
  };
  vm.createContext(sandbox);
  const init = 'loadCapabilities().then(() => applyFiltersAndLoad());';
  assert.ok(source.includes(init));
  vm.runInContext(source.replace(init, 'globalThis.check = {handleUpload, renderUploadRules, ruleLabel, state};'), sandbox);
  for (const [id, value] of Object.entries({
    'upload-stream': 'log', 'upload-format': 'jsonl', 'upload-source-id': 'uploaded-source',
    'upload-source-kind': 'SYNTHETIC', 'upload-filename': 'logs.jsonl', 'upload-content': '{"message":"demo"}',
  })) elements[id].value = value;
  return { elements, requests, check: sandbox.check };
}

test('upload immediately renders B totals and sanitized alert text without a second analysis request', async () => {
  const { elements, check, requests } = harness();
  await check.handleUpload({ preventDefault() {} });
  assert.equal(elements['upload-summary'].hidden, false);
  assert.match(elements['upload-summary'].textContent, /Kết quả luật B/);
  assert.match(elements['upload-summary'].textContent, /w08-point-rule-v0.1/);
  assert.match(elements['upload-summary'].textContent, /4 \/ 4/);
  assert.match(elements['upload-summary'].textContent, /2 \/ 2/);
  assert.match(elements['upload-summary'].textContent, /ERROR.*<img src=x onerror=alert\(1\)>/);
  assert.match(elements['upload-summary'].textContent, /unknown-severity/);
  assert.match(elements['upload-status'].textContent, /2 cảnh báo, 4 không đánh giá được/);
  assert.ok(!requests.some(([url]) => url.includes('analyze-ml')));
  assert.equal(elements['upload-submit'].disabled, false);
});

test('unknown/missing severity never gets a normal or green result label', () => {
  const { check } = harness();
  assert.match(check.ruleLabel({ flagged: null, scoreable: false }), /Không đánh giá được/);
  assert.match(check.ruleLabel({ flagged: false, scoreable: true }), /Đã xét, không có cờ/);
  assert.match(check.ruleLabel({ flagged: true, scoreable: true }), /Cảnh báo/);
});

test('zero flags preserves unknown count and does not claim normality', () => {
  const { check } = harness();
  const target = new Element();
  check.renderUploadRules(target, { ...summary(), scored: 0, not_scoreable: 8, flagged: 0, unflagged: 0, alerts: [] }, 'log');
  assert.match(target.textContent, /8 bản ghi không đánh giá được/);
  assert.match(target.textContent, /không kết luận mọi bản ghi bình thường/);
});

test('bounded alert preview states truncation and shows whole-batch count', () => {
  const { check } = harness();
  const target = new Element();
  const rules = { ...summary(), flagged: 55, alerts: Array(50).fill(summary().alerts[0]), alerts_truncated: true };
  check.renderUploadRules(target, rules, 'log');
  assert.match(target.textContent, /50\/55 cảnh báo/);
  assert.match(target.textContent, /xem thêm/);
});

test('failed next upload hides previous alert summary and restores submit control', async () => {
  const { check, elements } = harness({ uploadStatus: 503 });
  elements['upload-summary'].hidden = false;
  elements['upload-summary'].textContent = 'Old alerts';
  await check.handleUpload({ preventDefault() {} });
  assert.equal(elements['upload-summary'].hidden, true);
  assert.match(elements['upload-status'].textContent, /Tải lên thất bại.*503/);
  assert.equal(elements['upload-submit'].disabled, false);
});

test('ACKed upload alert summary is visible even if subsequent capability refresh fails', async () => {
  const { check, elements } = harness({ failCapabilities: true });
  await check.handleUpload({ preventDefault() {} });
  assert.equal(elements['upload-summary'].hidden, false);
  assert.match(elements['upload-summary'].textContent, /Kết quả luật B/);
  assert.match(elements['capability-status'].textContent, /Không kết nối được/);
});

test('metric and absent-summary responses do not get mislabeled as successful B results', () => {
  const { check } = harness();
  const target = new Element();
  check.renderUploadRules(target, { ...summary(), method: 'custom_preview_rule_only', rule_version: null }, 'metric');
  assert.match(target.textContent, /Kết quả rule metric/);
  assert.doesNotMatch(target.textContent, /Kết quả luật B/);
  target.replaceChildren();
  check.renderUploadRules(target, null, 'log');
  assert.match(target.textContent, /Chưa có kết quả chấm luật/);
});
