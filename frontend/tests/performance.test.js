import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createPerformanceApi, coverage, validateMeasurementSummary } from '../js/performance-api.js';

const counts = { matchingUnique: 0, eligibleSourceUnique: 3 };
const trial = {
  id: 'trial-1', status: 'PASS', sourceUnique: 3,
  stages: { health: { ...counts, byVehicle: { 'vehicle-001': counts } }, twin: { status: 'NOT_CAPTURED' } },
  timingsMilliseconds: {}, resources: {}, clockConflicts: [],
};
const summary = {
  scope: 'SYNTHETIC_CHECK', implementationSha: 'a'.repeat(40), clockUncertaintyMs: 0,
  trials: [trial], trialOutcomes: { PASS: 1, FAILED: 0, TIMED_OUT: 0 },
  trialMedianDistributionsMilliseconds: {},
};

test('coverage distinguishes measured zero, omitted capture and empty denominator', () => {
  assert.equal(coverage(trial.stages.health, 'vehicle-001'), 0);
  assert.equal(coverage(trial.stages.twin, 'vehicle-001'), null);
  assert.equal(coverage({ matchingUnique: 0, eligibleSourceUnique: 0 }), null);
  assert.equal(coverage({ matchingUnique: 5, eligibleSourceUnique: 3 }), null);
});

test('collector scope and explicit stage values survive validation without an inferred P95', () => {
  assert.equal(validateMeasurementSummary(summary).scope, 'SYNTHETIC_CHECK');
  assert.equal(validateMeasurementSummary({ ...summary, scope: 'LIVE' }), null);
  assert.equal(validateMeasurementSummary({ ...summary, trials: [trial, trial] }), null);
  assert.equal(validateMeasurementSummary(summary).trials[0].timingsMilliseconds.p95, undefined);
});

test('configured collector failure is exposed and absent configuration makes no request', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({}, { status: 503 }));
  assert.equal(await createPerformanceApi().getMeasurementSummary(), null);
  assert.equal(fetch.mock.callCount(), 0);
  await assert.rejects(createPerformanceApi('/reports/v2.json').getMeasurementSummary());
  assert.equal(fetch.mock.callCount(), 1);
  assert.equal(fetch.mock.calls[0].arguments[0], '/reports/v2.json');
});

test('Beam summary validation preserves capture boundaries and rejects malformed values', async () => {
  const { readFile } = await import('node:fs/promises');
  const { validateBeamSummary } = await import('../js/beam-summary.js');
  const beam = JSON.parse(await readFile(new URL(
    '../../analytics/beam/examples/three-vehicle-baseline/summary.json', import.meta.url)));
  assert.equal(validateBeamSummary(beam), beam);
  assert.equal(beam.confirmedHealthByVehicle['vehicle-001'], null);
  assert.equal(beam.analyticsValidationRejectedLines, 0);
  for (const invalid of [
    null, { ...beam, schemaVersion: '2.0.0' }, { ...beam, captureSha256: 'invalid' },
    { ...beam, observedHealthByVehicle: { 'vehicle-001': 1 } },
    { ...beam, confirmedVehicleCoverage: { seen: 4, expected: 3 } },
    { ...beam, duplicateHealthDeliveries: -1 },
    { ...beam, episodes: [{}] },
  ]) assert.equal(validateBeamSummary(invalid), null);
});

test('unconfigured Beam loading returns null and invalid schemes reject before fetch', async () => {
  assert.equal(await createPerformanceApi().getBeamSummary(), null);
  await assert.rejects(createPerformanceApi(undefined, 'file:///summary.json').getBeamSummary(),
    /Invalid Beam summary URL/);
});
