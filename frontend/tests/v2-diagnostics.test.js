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
