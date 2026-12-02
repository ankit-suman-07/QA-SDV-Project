import assert from 'node:assert/strict';
import test from 'node:test';
import { createCarlaView } from '../js/carla-view.js';

const reply = (status, body) => ({ ok: status >= 200 && status < 300, status, json: async () => body });

test('view posts JSON to the demo gateway route for that vehicle', async () => {
  const calls = [];
  const carla = createCarlaView('http://localhost:3000/', async (url, init) => {
    calls.push([url, init.method, init.headers['Content-Type'], init.body]);
    return reply(202, { vehicleId: 'vehicle-002', view: 'requested' });
  });
  assert.deepEqual(await carla.view('vehicle-002'), { vehicleId: 'vehicle-002', view: 'requested' });
  assert.deepEqual(calls, [['http://localhost:3000/carla/view/vehicle-002', 'POST', 'application/json', '{}']]);
});

test('view rejects with the status when the gateway or CARLA refuses', async () => {
  const carla = createCarlaView('http://localhost:3000', async () => reply(502, null));
  await assert.rejects(carla.view('vehicle-001'), /CARLA view failed \(HTTP 502\)/);
  const down = createCarlaView('http://localhost:3000', async () => { throw new TypeError('Failed to fetch'); });
  await assert.rejects(down.view('vehicle-001'), /CARLA view failed \(Failed to fetch\)/);
});

test('fault posts the fault and action for that vehicle', async () => {
  const calls = [];
  const carla = createCarlaView('http://localhost:3000', async (url, init) => {
    calls.push([url, init.method, init.headers['Content-Type'], JSON.parse(init.body)]);
    return reply(202, { vehicleId: 'vehicle-001', fault: 'SENSOR_FAILURE', action: 'INJECT' });
  });
  await carla.fault('vehicle-001', 'SENSOR_FAILURE', 'INJECT');
  assert.deepEqual(calls, [['http://localhost:3000/carla/fault/vehicle-001', 'POST', 'application/json',
    { fault: 'SENSOR_FAILURE', action: 'INJECT' }]]);
  const refused = createCarlaView('http://localhost:3000', async () => reply(400, { error: 'unknown' }));
  await assert.rejects(refused.fault('vehicle-001', 'SOURCE_PAUSE', 'CLEAR'), /CARLA fault failed \(HTTP 400\)/);
});
