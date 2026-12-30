'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const Filters = require('../frontend/filter-controls.js');

function options(source = 'a', overrides = {}) {
  return { source_id: source, stream: 'log', total: 3,
    values: { severity: [{ value: 'ERROR', count: 1 }, { value: 'INFO', count: 2 }],
      source_id: [{ value: source, count: 3 }], metric_name: [], entity: [] },
    time: { min: '2005-01-01T00:00:00+00:00', max: '2005-01-03T00:00:00+00:00', known: 2, unknown: 1 },
    ...overrides };
}

class E {
  constructor() { this.value = ''; this.children = []; this.listeners = {}; this.disabled = false; }
  get options() { return this.children; }
  replaceChildren(...children) { this.children = children; }
  append(...children) { this.children.push(...children); }
  addEventListener(name, fn) { this.listeners[name] = fn; }
}
function harness(fetcher) {
  const elements = {}, changes = [];
  for (const id of ['severity', 'start', 'end', 'range', 'note']) elements[id] = new E();
  for (const value of ['all', 'hour', 'day', 'week', 'custom']) {
    const option = new E(); option.value = value; elements.range.append(option);
  }
  elements.range.value = 'all';
  const control = Filters.create({ fields: { severity: 'severity' }, start: 'start', end: 'end', range: 'range', note: 'note',
    document: { getElementById: id => elements[id], createElement: () => new E() },
    fetcher, onChange: () => changes.push(true) });
  return { control, elements, changes };
}
const response = data => ({ ok: true, json: async () => data });

test('calendar values serialize in explicit UTC without browser-local timezone inference', () => {
  assert.equal(Filters.utcValue('2026-12-30T09:30'), '2026-12-30T09:30Z');
  assert.equal(Filters.utcValue('2026-12-30T09:30:12.123'), '2026-12-30T09:30:12.123Z');
  assert.equal(Filters.utcValue('2026-12-30T09:30+07:00'), '2026-12-30T09:30+07:00');
  assert.equal(Filters.utcValue('invalid'), 'invalid');
  assert.equal(Filters.utcValue(''), '');
});

test('quick ranges use end of source data and include its latest timestamp', () => {
  const time = options().time;
  const range = Filters.rangeValues(time, 'hour');
  assert.equal(range.start, '2005-01-02T23:00:00.000Z');
  assert.equal(range.end, '2005-01-03T00:00:00.001Z');
  assert.equal(Filters.rangeValues(time, 'week').start, '2005-01-01T00:00:00.000Z');
  assert.deepEqual(Filters.rangeValues(time, 'all'), { start: '', end: '' });
  assert.equal(Filters.rangeValues({ known: 0 }, 'day'), null);
});

test('foreign identities, incomplete time counts, duplicate choices and naive bounds fail validation', () => {
  const binding = { stream: 'log', source_id: 'a' };
  assert.equal(Filters.validOptions(options(), binding), true);
  assert.equal(Filters.validOptions(options('foreign'), binding), false);
  assert.equal(Filters.validOptions(options('a', { total: 4 }), binding), false);
  const duplicate = options(); duplicate.values.severity.push({ value: 'INFO', count: 1 });
  assert.equal(Filters.validOptions(duplicate, binding), false);
  const naive = options(); naive.time.min = '2005-01-01T00:00:00';
  assert.equal(Filters.validOptions(naive, binding), false);
});

test('actual values render with counts; clicking a choice applies filters immediately', async () => {
  const h = harness(async () => response(options()));
  await h.control.load('/api/custom-intake/v1/filter-options?source_id=a', { stream: 'log', source_id: 'a' });
  assert.deepEqual(h.elements.severity.options.map(o => o.value), ['', 'ERROR', 'INFO']);
  assert.equal(h.elements.severity.options[1].textContent, 'ERROR (1)');
  h.elements.severity.value = 'ERROR'; h.elements.severity.listeners.change();
  assert.equal(h.changes.length, 1);
  h.elements.range.value = 'day'; h.elements.range.listeners.change();
  assert.equal(h.changes.length, 2);
  assert.equal(h.elements.end.value, '2005-01-03T00:00:00.001');
  assert.equal(h.elements.start.disabled, true);
  h.elements.range.value = 'custom'; h.elements.range.listeners.change();
  assert.equal(h.elements.start.disabled, false);
  h.control.reset();
  assert.equal(h.elements.severity.value, '');
  assert.equal(h.elements.range.value, 'all');
  assert.equal(h.elements.start.value, '');
});

test('unknown timezone disables calendar and presets while severity stays selectable', async () => {
  const data = options('a', { time: { min: null, max: null, known: 0, unknown: 3 } });
  const h = harness(async () => response(data));
  await h.control.load('/api/custom-intake/v1/filter-options?source_id=a', { source_id: 'a' });
  assert.equal(h.elements.start.disabled, true);
  assert.equal(h.elements.severity.disabled, false);
  assert.equal(h.elements.range.options.find(o => o.value === 'custom').disabled, true);
  assert.match(h.elements.note.textContent, /chưa rõ múi giờ/);
});

test('late metadata from a previous source cannot replace current choices', async () => {
  let finish;
  const h = harness(url => url.endsWith('a') ? new Promise(resolve => { finish = resolve; }) : Promise.resolve(response(options('b'))));
  const pending = h.control.load('/api/filter-options?a', { source_id: 'a' });
  await h.control.load('/api/filter-options?b', { source_id: 'b' });
  finish(response(options('a', { values: { ...options().values, severity: [{ value: 'FOREIGN', count: 3 }] } })));
  assert.equal(await pending, false);
  assert.deepEqual(h.elements.severity.options.map(o => o.value), ['', 'ERROR', 'INFO']);
});

test('failure revokes old metadata instead of supplying invented options', async () => {
  let unavailable = false;
  const h = harness(async () => unavailable ? { ok: false, status: 503 } : response(options()));
  await h.control.load('/api/filter-options?a', { source_id: 'a' });
  h.elements.severity.value = 'ERROR';
  unavailable = true;
  await h.control.load('/api/filter-options?a', { source_id: 'a' });
  assert.deepEqual(h.elements.severity.options.map(o => o.value), ['']);
  assert.equal(h.elements.severity.disabled, true);
  assert.equal(h.elements.start.value, '');
  assert.match(h.elements.note.textContent, /HTTP 503/);
});

test('refresh recomputes quick range from latest data and removes stale bounds if timezone becomes unknown', async () => {
  let data = options();
  const h = harness(async () => response(data));
  await h.control.load('/api/filter-options?a', { source_id: 'a' });
  h.elements.range.value = 'hour'; h.elements.range.listeners.change();
  data = options('a', { time: { ...data.time, max: '2005-01-04T00:00:00+00:00' } });
  await h.control.load('/api/filter-options?a', { source_id: 'a' });
  assert.equal(h.elements.end.value, '2005-01-04T00:00:00.001');
  data = options('a', { time: { min: null, max: null, known: 0, unknown: 3 } });
  await h.control.load('/api/filter-options?a', { source_id: 'a' });
  assert.equal(h.elements.range.value, 'all');
  assert.equal(h.elements.start.value, '');
  assert.equal(h.elements.end.value, '');
});

test('leaving a source cancels its outstanding options request', async () => {
  let finish;
  const h = harness(() => new Promise(resolve => { finish = resolve; }));
  const pending = h.control.load('/api/filter-options?a', { source_id: 'a' });
  h.control.cancel();
  finish(response(options()));
  assert.equal(await pending, false);
  assert.equal(h.elements.severity.options.length, 0);
});
