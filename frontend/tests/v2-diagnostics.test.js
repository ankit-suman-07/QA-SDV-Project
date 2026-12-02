import assert from 'node:assert/strict';
import { test } from 'node:test';
import { V2FleetDashboard } from '../js/v2-fleet-model.js';

test('a dispatch in progress remains correlated and blocks duplicate commands', async () => {
  const api = {
    submitAction: async request => ({ ...request, status: 'DISPATCHING' }),
    getHistory: async () => [{ vehicleId: 'vehicle-001', actionId: 'action',
      traceId: 'trace', status: 'DISPATCHING' }],
  };
  const model = new V2FleetDashboard(api, () => {}, () => 'id');
  await model.submit('RESTART_APP');
  assert.equal(model.state.action?.status, 'DISPATCHING');
  assert.equal(model.state.actionActive, true);
  await model.refreshHistory();
  assert.equal(model.state.history?.[0].status, 'DISPATCHING');
});

test('native reads use the authorized backend routes without browser bearer credentials', async t => {
  const { createV2FleetApi } = await import('../js/v2-fleet-api.js');
  const calls = [];
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    calls.push([url, options.headers]);
    return Response.json({ vehicleId: 'vehicle-002' });
  });
  const api = createV2FleetApi('http://localhost:8082/');
  await api.getDiagnosticHealth('vehicle-002');
  await api.getDiagnosticFaults('vehicle-002');
  assert.deepEqual(calls, [
    ['http://localhost:8082/api/v2/diagnostics/vehicles/vehicle-002/health', undefined],
    ['http://localhost:8082/api/v2/diagnostics/vehicles/vehicle-002/faults', undefined],
  ]);
});
