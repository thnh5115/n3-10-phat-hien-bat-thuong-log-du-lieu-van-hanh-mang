// Unit verification for URL context validation, security bounds, and shared evidence viewer.
'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const Shell = require('../frontend/shell.js');

test('parseExploreContext preserves legacy ?stream=log|metric and defaults to Dữ liệu (records)', () => {
  const def = Shell.parseExploreContext('');
  assert.equal(def.scope, 'w08');
  assert.equal(def.dataset, 'registered');
  assert.equal(def.stream, 'log');
  assert.equal(def.view, 'records');

  const metric = Shell.parseExploreContext('?stream=metric');
  assert.equal(metric.scope, 'w08');
  assert.equal(metric.dataset, 'registered');
  assert.equal(metric.stream, 'metric');
  assert.equal(metric.view, 'records');
  assert.equal(metric.explicitStream, true);
});

test('parseExploreContext accepts valid custom ML and W08 controls contexts', () => {
  const customMl = Shell.parseExploreContext('?scope=custom&source_id=loghub-zookeeper-2k&stream=log&view=analysis');
  assert.equal(customMl.scope, 'custom');
  assert.equal(customMl.sourceId, 'loghub-zookeeper-2k');
  assert.equal(customMl.invalidCustomSource, false);
  assert.equal(customMl.stream, 'log');
  assert.equal(customMl.view, 'analysis');
  assert.equal(customMl.warnings.length, 0);

  const controls = Shell.parseExploreContext('?scope=w08&dataset=controls&stream=metric&view=detections');
  assert.equal(controls.scope, 'w08');
  assert.equal(controls.dataset, 'controls');
  assert.equal(controls.stream, 'metric');
  assert.equal(controls.view, 'detections');
});

test('parseExploreContext blocks custom ML on W08 and rejects path/credential URL injection', () => {
  const w08Ml = Shell.parseExploreContext('?scope=w08&dataset=registered&view=analysis');
  assert.equal(w08Ml.view, 'records');
  assert.ok(w08Ml.warnings.some((w) => /ML/i.test(w)));

  const traversal = Shell.parseExploreContext('?scope=custom&source_id=../../etc/passwd&view=records');
  assert.equal(traversal.scope, 'custom');
  assert.equal(traversal.sourceId, '');
  assert.equal(traversal.invalidCustomSource, true);
  assert.ok(traversal.warnings.length > 0);

  const forbidden = Shell.parseExploreContext('?scope=w08&file_path=C:/secret.json&token=abc');
  assert.equal(forbidden.warnings.length, 2);
});

test('isSafeApiUrl allows only same-origin API routes and blocks external or traversal URLs', () => {
  assert.equal(Shell.isSafeApiUrl('/api/w08/evidence/w08-abc'), true);
  assert.equal(Shell.isSafeApiUrl('/api/schedule/v1/record/lab/rec-123'), true);
  assert.equal(Shell.isSafeApiUrl('/api/custom-intake/v1/records/log/0123456789abcdef'), true);
  assert.equal(Shell.isSafeApiUrl('/anomalies/unit-1'), true);

  assert.equal(Shell.isSafeApiUrl('https://evil.example/api/w08/logs'), false);
  assert.equal(Shell.isSafeApiUrl('//evil.example/api/w08/logs'), false);
  assert.equal(Shell.isSafeApiUrl('javascript:alert(1)'), false);
  assert.equal(Shell.isSafeApiUrl('/api/w08/../private'), false);
  assert.equal(Shell.isSafeApiUrl('/static/app.js'), false);
});

test('buildExploreUrl and parseScheduleContext roundtrip cleanly', () => {
  const url1 = Shell.buildExploreUrl({
    scope: 'custom',
    sourceId: 'my-log-1',
    stream: 'log',
    view: 'analysis',
  });
  assert.equal(url1, '/?scope=custom&source_id=my-log-1&stream=log&view=analysis');

  const url2 = Shell.buildExploreUrl({
    scope: 'w08',
    dataset: 'controls',
    stream: 'metric',
    view: 'analysis', // Must clamp to records, never analysis on W08
  });
  assert.equal(url2, '/?scope=w08&dataset=controls&stream=metric&view=records');

  const sched = Shell.parseScheduleContext('?tab=lab&dataset=evil');
  assert.equal(sched.tab, 'lab');
  assert.equal(sched.dataset, 'registered');
});
