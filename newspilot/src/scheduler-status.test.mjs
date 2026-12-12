import assert from 'node:assert/strict';
import test from 'node:test';
import { schedulerStatus } from './data.ts';

const now = Date.parse('2026-12-12T14:20:00Z');
const run = (trigger, status = 'success', started = '2026-12-12T14:15:00Z') =>
  ({ trigger, status, started });
const cloud = run('cloudflare');
const manual = run('workflow_dispatch');
const probe = run('cloudflare_probe');
const dashboard = (runs, settings = {}, extra = {}) =>
  ({ workflow:'active', runs, settings, ...extra });

test('public and private dashboards recognize Cloudflare production without private probe metadata', () => {
  for (const settings of [{enabled:null}, {enabled:true, scheduler:'cloudflare'}]) {
    const status = schedulerStatus(dashboard([manual, probe, cloud], settings), now);
    assert.equal(status.label, 'Healthy');
    assert.equal(status.authority, 'cloudflare');
    assert.equal(status.lastSuccess, cloud.started);
    assert.equal(status.next, '2026-12-12T14:27:00.000Z');
  }
});

test('manual, probe, and skipped runs do not verify the scheduler', () => {
  const status = schedulerStatus(dashboard([manual, probe, run('cloudflare','skipped')]), now);
  assert.equal(status.label, 'Unverified');
  assert.equal(status.lastSuccess, undefined);
});

test('private scheduler authority overrides history, and failed runs retain the last success', () => {
  const native = run('schedule', 'success', '2026-12-12T14:03:00Z');
  const failure = run('cloudflare','failure','2026-12-12T14:16:00Z');
  const cloudStatus = schedulerStatus(dashboard([native,cloud,failure], {scheduler:'cloudflare'}), now);
  assert.equal(cloudStatus.label, 'Attention');
  assert.equal(cloudStatus.lastSuccess, cloud.started);
  const nativeStatus = schedulerStatus(dashboard([cloud,native], {scheduler:'github'}), now);
  assert.equal(nativeStatus.label, 'Healthy');
  assert.equal(nativeStatus.lastSuccess, native.started);
});

test('stale executions and failed dispatches are surfaced, and a publishing pause keeps monitoring', () => {
  assert.equal(schedulerStatus(dashboard([cloud]), now + 30 * 60_000).label, 'Delayed');
  const settings = {enabled:true, scheduler:'cloudflare'};
  assert.equal(schedulerStatus(dashboard([cloud], settings, {
    scheduler:{outcome:'error',slotAt:cloud.started}
  }), now).label, 'Attention');
  const paused = schedulerStatus(dashboard([cloud], {...settings,enabled:false}), now);
  assert.equal(paused.label, 'Paused');
  assert.ok(paused.next);
  const stopped = schedulerStatus(dashboard([cloud], {...settings,emergency:true}), now);
  assert.equal(stopped.label, 'Stopped');
  assert.equal(stopped.next, undefined);
});
