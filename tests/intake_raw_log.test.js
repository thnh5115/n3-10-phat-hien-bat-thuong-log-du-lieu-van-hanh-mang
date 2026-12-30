'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../frontend/intake.js'), 'utf8');
const html = fs.readFileSync(path.join(__dirname, '../frontend/intake.html'), 'utf8');

class Element {
  constructor() { this.value = ''; this.children = []; this.listeners = {}; this._text = ''; this.dataset = {}; }
  set value(value) { this._value = this.isTextarea ? String(value).replace(/\r\n?/g, '\n') : String(value); }
  get value() { return this._value; }
  set textContent(value) { this._text = String(value); this.children = []; }
  get textContent() { return this._text + this.children.map(e => e.textContent).join(' '); }
  addEventListener(name, fn) { this.listeners[name] = fn; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this._text = ''; this.children = children; }
  setAttribute() {}
}
function harness() {
  const elements = {}, requests = [];
  const get = id => {
    if (!elements[id]) { elements[id] = new Element(); elements[id].isTextarea = id === 'upload-content'; }
    return elements[id];
  };
  const context = {
    document: { getElementById: get, createElement: () => new Element(), createDocumentFragment: () => new Element() },
    URLSearchParams, TextEncoder,
    fetch: async (url, options = {}) => {
      requests.push([url, options]);
      const body = url.endsWith('/uploads') ? {
        source_id: 'raw-source', stream: 'log', source_kind: 'SYNTHETIC', detected_log_format: 'bgl',
        counts: { input: 1, accepted: 1, acked: 1, quarantined: 0, duplicates: 0, skipped: 0 },
        quarantine_preview: [],
      } : { sources: [], max_bytes: 2000000, max_rows: 5000,
        indices: { log: 'n310-custom-logs', metric: 'n310-custom-metrics' } };
      return { status: 200, ok: true, json: async () => body };
    },
  };
  vm.createContext(context);
  vm.runInContext(source.replace('loadCapabilities().then(() => applyFiltersAndLoad());',
    'globalThis.check = {state, handleUpload, sampleData, renderReceptionDetails};'), context);
  get('upload-stream').value = 'metric';
  get('upload-format').value = 'csv';
  get('upload-source-id').value = 'raw-source';
  get('upload-source-kind').value = 'SYNTHETIC';
  const choose = file => get('upload-file').listeners.change({ target: { files: [file] } });
  return { get, choose, requests, check: context.check };
}

test('file chooser exposes direct .log support and auto-detected format', () => {
  assert.match(html, /accept="\.log,\.jsonl,\.csv/);
  assert.match(html, /id="upload-format-log" value="log"/);
  assert.match(html, /BGL \/ Zookeeper/);
});

test('selecting uppercase .LOG chooses log stream and submits original text without manual JSONL', async () => {
  const h = harness();
  const raw = 'raw BGL payload\r\n';
  await h.choose({ name: 'BGL_2k.LOG', size: 20, text: async () => raw });
  assert.equal(h.get('upload-format').value, 'log');
  assert.equal(h.get('upload-stream').value, 'log');
  assert.equal(h.get('upload-filename').value, 'BGL_2k.LOG');
  assert.equal(h.get('upload-content').value, raw.replace(/\r\n/g, '\n'));
  await h.check.handleUpload({ preventDefault() {} });
  const sent = JSON.parse(h.requests.find(([url]) => url.endsWith('/uploads'))[1].body);
  assert.equal(sent.format, 'log');
  assert.equal(sent.stream, 'log');
  assert.equal(sent.content, raw);
  assert.match(h.get('upload-summary').textContent, /BGL \(\.log\).*đã tự chuẩn hóa/);
});

test('unsupported extension and oversized file clear old content without reading the file', async () => {
  for (const file of [{ name: 'bad.txt', size: 5 }, { name: 'large.log', size: 2000001 }]) {
    const h = harness();
    h.get('upload-content').value = 'old content';
    await h.choose({ ...file, text: () => { throw new Error('must not read'); } });
    assert.equal(h.get('upload-content').value, '');
    assert.equal(h.get('upload-status').dataset.mode, 'error');
  }
});

test('late file read cannot replace a newer selection', async () => {
  const h = harness();
  let finish;
  const pending = h.choose({ name: 'old.log', size: 10, text: () => new Promise(resolve => { finish = resolve; }) });
  await h.choose({ name: 'new.log', size: 10, text: async () => 'new text' });
  finish('old text');
  await pending;
  assert.equal(h.get('upload-filename').value, 'new.log');
  assert.equal(h.get('upload-content').value, 'new text');
});

test('editing selected text submits the edit rather than the original file', async () => {
  const h = harness();
  await h.choose({ name: 'sample.log', size: 10, text: async () => 'original\r\n' });
  h.get('upload-content').value = 'edited text';
  h.get('upload-content').listeners.input();
  await h.check.handleUpload({ preventDefault() {} });
  const sent = JSON.parse(h.requests.find(([url]) => url.endsWith('/uploads'))[1].body);
  assert.equal(sent.content, 'edited text');
});

test('clear form invalidates an in-progress file read', async () => {
  const h = harness();
  let finish;
  const pending = h.choose({ name: 'old.log', size: 10, text: () => new Promise(resolve => { finish = resolve; }) });
  h.get('clear-form').listeners.click();
  finish('old content');
  await pending;
  assert.equal(h.get('upload-content').value, '');
});

test('switching raw logs to metric clears incompatible input and disables raw format', async () => {
  const h = harness();
  await h.choose({ name: 'sample.log', size: 10, text: async () => 'raw text' });
  h.get('upload-stream').value = 'metric';
  h.get('upload-stream').listeners.change();
  assert.equal(h.get('upload-format').value, 'jsonl');
  assert.equal(h.get('upload-content').value, '');
  assert.equal(h.get('upload-format-log').disabled, true);
  assert.equal(h.get('upload-filename').value, 'sample-metric.jsonl');
});

test('raw sample contains supported Zookeeper lines and is explicitly synthetic', () => {
  const h = harness();
  h.get('upload-stream').value = 'log';
  h.get('upload-format').value = 'log';
  h.get('fill-sample').listeners.click();
  assert.equal(h.get('upload-source-kind').value, 'SYNTHETIC');
  assert.equal(h.get('upload-filename').value, 'sample-log.log');
  assert.equal(h.get('upload-content').value.split('\n').length, 4);
  assert.match(h.get('upload-content').value, /\[main:DemoServer@/);
});
