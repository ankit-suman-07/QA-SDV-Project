// Browser component checks. HTTP is intercepted even when using recorded native response shapes.
import assert from 'node:assert/strict';
import { mkdir, readFile } from 'node:fs/promises';
const { chromium } = await import(process.env.PLAYWRIGHT_MODULE ?? 'playwright-core');
const root = new URL('../', import.meta.url);
const fixture = async path => JSON.parse(await readFile(new URL(`../tests/fixtures/v2/${path}.json`, root)));
const { examples } = await fixture('telemetry/vehicle-state-responses');
const recovery = await fixture('health-events/recovery-sensor-failure');
const recordedDtc = (await readFile(new URL(
  '../evidence/v2/ankit/opensovd-integration/native-responses.jsonl', root), 'utf8'))
  .trim().split('\n').map(line => JSON.parse(line).response)
  .find(reply => reply?.vehicleId === 'vehicle-002' && reply.items?.length);
const sourceTime = recordedDtc.sourceTimestamp;
const state = [
  { ...examples.availableCarla, availability: 'STALE', sourceTimestamp: sourceTime },
  { ...examples.availableSynthetic, healthStatus: recovery.health, activeFaults: recovery.faults,
    recoveryState: recovery.recoveryState, recoveryStartedAt: sourceTime, sourceTimestamp: sourceTime },
  { vehicleId: 'vehicle-003', thingId: 'sdv:vehicle-003', availability: 'UNAVAILABLE' },
];
const [one, two, three] = state.map(row => row.vehicleId);
const origin = 'http://localhost:19087';
const backend = '/api/v2/diagnostics';
const browser = await chromium.launch({
  executablePath: process.env.CHROME_PATH ?? '/usr/bin/google-chrome',
  args: ['--no-sandbox'],
});
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(6000);
  await page.clock.setFixedTime(new Date(Date.parse(sourceTime) + 1200));
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.addInitScript(() => {
    globalThis.SDV_CONFIG = { API_BASE_URL: location.origin, FLEET_PREVIEW: true };
    if (!location.search.includes('legacy')) globalThis.SDV_CONFIG.V2_API_BASE_URL = '';
  });
  const submissions = [];
  const actions = new Map();
  let legacy;
  let releaseDelayedRpc;
  let signalRpcStarted;
  let signalRpcDelivered;
  let useWrongDtcIdentity = false;
  await page.route(`${origin}/**`, async route => {
    const path = new URL(route.request().url()).pathname;
    const json = (body, status = 200) => route.fulfill({ json: body, status });
    if (path === '/api/v2/fleet') return json({
      generatedAt: sourceTime, vehicles: state, totalVehicles: 3,
      availableVehicles: 1, staleVehicles: 1, unavailableVehicles: 1,
      healthyVehicles: 0, warningVehicles: 0, criticalVehicles: 1,
    });
    const vehicle = path.match(/\/api\/v2\/vehicles\/(vehicle-00[123])\/state$/)?.[1];
    if (vehicle) return json(state.find(row => row.vehicleId === vehicle));
    const diagnostic = path.match(/\/diagnostics\/vehicles\/(vehicle-00[123])\/(actions|health|faults)$/);
    if (diagnostic) {
      assert.equal(route.request().headers().authorization, undefined);
      const [, id, resource] = diagnostic;
      if (resource === 'actions') return json([...actions.values()].filter(row => row.vehicleId === id));
      if (resource === 'faults') {
        if (id === two) return json(useWrongDtcIdentity ? { ...recordedDtc, vehicleId: one } : recordedDtc);
        if (id === one) return json({ vehicleId: one, boundary: 'PROJECT_MOCK_NOT_NATIVE_PROTOCOL' });
        return json({ code: 'SERVICE_UNAVAILABLE' }, 503);
      }
      if (id === three) return json({ code: 'TIMEOUT' }, 504);
      const reply = { ...state.find(row => row.vehicleId === id), requestId: `rpc-${id}`, responseId: `reply-${id}` };
      if (id === two && signalRpcStarted) {
        await new Promise(resolve => { releaseDelayedRpc = resolve; signalRpcStarted(); });
        signalRpcStarted = null;
        await json(reply);
        signalRpcDelivered();
        return;
      }
      return json(reply);
    }
    if (path === `${backend}/actions`) {
      assert.equal(route.request().headers().authorization, undefined);
      const request = route.request().postDataJSON();
      submissions.push(request);
      const record = { ...request, status: 'ACCEPTED', requestedAt: sourceTime, updatedAt: sourceTime };
      actions.set(request.actionId, record);
      return json(record, 202);
    }
    if (path.startsWith(`${backend}/actions/`)) return json(actions.get(path.split('/').at(-1)));
    if (path === '/api/v1/diagnostics/actions') {
      legacy = route.request().postDataJSON();
      return json({ ...legacy, status: 'ACCEPTED', actionId: 'legacy-action', requestedAt: sourceTime }, 202);
    }
    if (path.startsWith('/api/v1/diagnostics/actions/'))
      return json({ ...legacy, status: 'COMPLETED', actionId: 'legacy-action', requestedAt: sourceTime });
    if (path.startsWith('/api/')) return json({}, 404);
    const contentType = { html: 'text/html', js: 'text/javascript', css: 'text/css' }[path.split('.').at(-1)];
    if (!contentType) return route.fulfill({ status: 404 });
    return route.fulfill({ body: await readFile(new URL(path.slice(1), root)), contentType });
  });

  const see = (id, value) => page.waitForFunction(({ id, value }) =>
    document.getElementById(id)?.textContent.includes(value), { id, value }, { timeout: 6000 });
  const captureDir = process.env.DIAGNOSTICS_SCREENSHOTS;
  if (captureDir) await mkdir(captureDir, { recursive: true });
  const capture = name => captureDir && page.screenshot({ path: `${captureDir}/${name}.png`, fullPage: true });
  const click = id => page.click(`#v2-${id}`);
  const select = id => page.selectOption('#v2-vehicle', id);
  async function settle(status, uncertain = false) {
    const current = submissions.at(-1);
    actions.set(current.actionId, { ...actions.get(current.actionId), status, executionUncertain: uncertain });
    await click('refresh');
    await see('v2-action-status', status);
  }

  await page.goto(origin + '/diagnostics.html');
  await page.waitForSelector('#v2-vehicle');
  assert.deepEqual(await page.locator('#v2-vehicle option').allTextContents(), [one, two, three]);
  await see('v2-vehicle-status', 'Stale');
  const roster = page.locator('#v2-roster tr').first();
  assert.equal(await roster.locator('td').nth(0).textContent(), 'HEALTHY (last known)');
  assert.equal(await roster.locator('td').nth(1).textContent(), 'STALE');
  assert.equal(await roster.locator('td').nth(1).evaluate(node => getComputedStyle(node).display), 'table-cell');
  await see('v2-health', '(last known)');
  await click('dtc-read');
  await see('v2-dtc-status', 'Project fixture response');
  assert.equal(await page.locator('#v2-dtc-result').isVisible(), false);

  await select(two);
  await see('v2-recovery', 'Recovering');
  await see('v2-active-faults', recovery.faults[0]);
  await see('v2-age', '1s ago');

  await click('inject');
  await see('v2-action-status', 'ACCEPTED');
  assert.deepEqual([submissions[0].vehicleId, submissions[0].action, submissions[0].scenario],
    [two, 'INJECT_SCENARIO', 'LIDAR_OBSTRUCTION']);
  await settle('EXECUTING');
  await settle('FAILED');

  await click('clear');
  await see('v2-action-status', 'ACCEPTED');
  await settle('SUCCEEDED');
  assert.equal(submissions.at(-1).action, 'CLEAR_SCENARIO');
  await see('v2-recovery', 'Recovering');
  await see('v2-history-rows', submissions.at(-1).traceId);
  await see('v2-trace-id', submissions.at(-1).traceId);

  useWrongDtcIdentity = true;
  await click('dtc-read');
  await see('v2-dtc-status', 'identity mismatch');
  useWrongDtcIdentity = false;
  await click('dtc-read');
  await see('v2-dtc-items', recordedDtc.items[0].code);
  await click('rpc-read');
  await see('v2-rpc-request', `rpc-${two}`);
  await capture('desktop-recovering');

  await click('restart');
  await see('v2-confirmation-text', two);
  await select(three);
  assert.equal(await page.locator('#v2-confirmation').isVisible(), false);
  assert.equal(submissions.length, 2);
  await see('v2-vehicle-status', 'Unavailable');
  await see('v2-history-status', 'No recorded actions');
  assert.equal(await page.locator('#v2-rpc-result').isVisible(), false);
  assert.equal(await page.locator('#v2-dtc-result').isVisible(), false);
  await click('rpc-read');
  await see('v2-rpc-status', 'timed out');
  await click('dtc-read');
  await see('v2-dtc-status', 'unavailable');
  await capture('desktop-unavailable');

  await select(two);
  const started = new Promise(resolve => { signalRpcStarted = resolve; });
  const delivered = new Promise(resolve => { signalRpcDelivered = resolve; });
  await click('rpc-read');
  await started;
  await select(three);
  releaseDelayedRpc();
  await delivered;
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  await see('v2-rpc-status', 'No result requested');
  assert.equal(await page.locator('#v2-rpc-result').isVisible(), false);

  await select(two);
  await click('restart');
  await click('confirm');
  await see('v2-action-status', 'ACCEPTED');
  assert.equal(submissions.at(-1).vehicleId, two);
  assert.equal(submissions.at(-1).action, 'RESTART_APP');
  assert.equal(submissions.at(-1).scenario, undefined);
  await settle('TIMED_OUT', true);
  await see('v2-history-rows', 'Outcome unknown');
  for (const [width, height, name] of [[820, 900, 'tablet-timeout'], [375, 812, 'mobile-timeout']]) {
    await page.setViewportSize({ width, height });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    await capture(name);
  }

  await page.goto(origin + '/diagnostics.html?legacy');
  await page.click('#inject-btn');
  await page.click('#dialog-confirm');
  await see('history-body', 'legacy-action');
  assert.deepEqual([legacy.vehicleId, legacy.action, legacy.scenario],
    [one, 'INJECT_SCENARIO', 'COOLING_SYSTEM_FAILURE']);
  assert.deepEqual(errors, []);
  console.log('PASS: Diagnostic actions, native read shapes, selection isolation, responsive layout and V1.');
} finally {
  await browser.close();
}
