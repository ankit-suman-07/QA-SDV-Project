// Browser component checks using intercepted HTTP and shared fixtures.
import assert from 'node:assert/strict';
import { mkdir, readFile } from 'node:fs/promises';
const { chromium } = await import(process.env.PLAYWRIGHT_MODULE ?? 'playwright-core');
const root = new URL('../', import.meta.url);
const { examples } = JSON.parse(await readFile(new URL(
  '../tests/fixtures/v2/telemetry/vehicle-state-responses.json', root)));
const { samples } = JSON.parse(await readFile(new URL(
  '../tests/fixtures/v2/telemetry/supporting-telemetry.json', root)));
const supporting = Object.entries(samples['vehicle-002']).filter(([key]) => key !== 'schemaVersion');
const recovery = JSON.parse(await readFile(new URL(
  '../tests/fixtures/v2/health-events/recovery-sensor-failure.json', root)));
const legacy = JSON.parse(await readFile(new URL('mocks/normal.json', root)));
const one = { ...examples.availableCarla, telemetry: { ...examples.availableCarla.telemetry, speedKmh: 0 } };
const two = { ...examples.availableSynthetic, lidar: recovery.lidar, healthStatus: recovery.health,
  activeFaults: recovery.faults, recoveryState: recovery.recoveryState,
  recoveryStartedAt: recovery.recoveryStartedAt, sourceSilent: recovery.sourceSilent,
  telemetry: {
    ...examples.availableSynthetic.telemetry,
    ...Object.fromEntries(supporting.map(([key, reading]) => [key, reading.value])),
    provenance: {
      ...examples.availableSynthetic.telemetry.provenance,
      ...Object.fromEntries(supporting.map(([key, reading]) => [key, reading.provenance])),
    },
  } };
const three = { vehicleId: 'vehicle-003', thingId: 'sdv:vehicle-003', availability: 'UNAVAILABLE' };
const origin = 'http://localhost:19086';
const testTime = new Date('2026-01-01T00:00:01.200Z');
const browser = await chromium.launch({
  executablePath: process.env.CHROME_PATH ?? '/usr/bin/google-chrome',
  args: ['--no-sandbox'],
});
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(5000);
  await page.clock.setFixedTime(testTime);
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.addInitScript(() => {
    globalThis.SDV_CONFIG = { API_BASE_URL: location.origin, FLEET_PREVIEW: true };
    if (!location.search.includes('legacy')) globalThis.SDV_CONFIG.V2_API_BASE_URL = '';
  });
  let hold, release, delivered;
  let disconnected = false;
  let mismatched = false;
  await page.route(`${origin}/**`, async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/v2/fleet') return route.fulfill({
      json: { generatedAt: '2026-01-01T00:00:04Z', vehicles: [one, two, three] },
    });
    if (path === '/api/v2/vehicles/vehicle-001/state')
      return route.fulfill({ json: { ...one, availability: 'STALE' } });
    if (path === '/api/v2/vehicles/vehicle-002/state') {
      if (hold) {
        const blocked = hold;
        hold = null;
        await new Promise(resolve => { release = resolve; blocked(); });
        await route.fulfill({ json: two });
        delivered();
        return;
      }
      return route.fulfill({ json: two });
    }
    if (path === '/api/v2/vehicles/vehicle-003/state')
      return route.fulfill(disconnected ? { status: 503, json: {} } : { json: mismatched ? one : three });
    if (path === '/api/vehicles/vehicle-001/state')
      return route.fulfill({ json: { ...legacy.state, sourceTimestamp: testTime.toISOString() } });
    if (path === '/api/vehicles/vehicle-001/health') return route.fulfill({ json: legacy.health });
    if (path.startsWith('/api/')) return route.fulfill({ status: 404, json: {} });
    const type = { html: 'text/html', js: 'text/javascript', css: 'text/css' }[path.split('.').at(-1)];
    if (!type) return route.fulfill({ status: 404 });
    return route.fulfill({ body: await readFile(new URL(path.slice(1), root)), contentType: type });
  });

  const see = (id, value) => page.waitForFunction(({ id, value }) =>
    document.getElementById(id)?.textContent.includes(value), { id, value }, { timeout: 5000 });
  const screenshotDir = process.env.VEHICLES_SCREENSHOTS;
  if (screenshotDir) await mkdir(screenshotDir, { recursive: true });
  const capture = name => screenshotDir && page.screenshot({ path: `${screenshotDir}/${name}.png`, fullPage: true });
  const select = id => page.selectOption('#vehicle-select', id);

  await page.goto(origin + '/vehicle.html');
  const choices = await page.locator('#vehicle-select option').allTextContents();
  assert.deepEqual(choices, ['vehicle-001', 'vehicle-002', 'vehicle-003']);
  await see('metric-speed', '0 km/h');
  await see('provenance-speed', 'CARLA');
  await see('vehicle-status', 'last known');
  await see('metric-battery', 'Unknown');
  await see('sequence', '0');
  const waiting = new Promise(resolve => { hold = resolve; });
  const late = new Promise(resolve => { delivered = resolve; });
  await page.locator('#vehicle-select').focus();
  await select('vehicle-002');
  await waiting;
  await see('vehicle-status', 'Loading');
  await see('metric-speed', 'Unknown');
  await select('vehicle-003');
  await see('vehicle-status', 'Unavailable');
  release();
  await late;
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  assert.equal(await page.locator('#metric-speed').textContent(), 'Unknown');
  assert.equal(await page.locator('#thing-id').textContent(), three.thingId);
  mismatched = true;
  await page.click('#refresh');
  await see('vehicle-status', 'Disconnected');
  assert.equal(await page.locator('#thing-id').textContent(), three.thingId);
  mismatched = false;
  await page.click('#refresh');
  await see('vehicle-status', 'Unavailable');
  await capture('desktop-unavailable');
  disconnected = true;
  await page.click('#refresh');
  await see('vehicle-status', 'Disconnected');
  assert.equal(await page.locator('#metric-lidar').textContent(), 'Unknown');
  disconnected = false;

  await page.locator('#vehicle-select').focus();
  await select('vehicle-002');
  await see('provenance-speed', 'Synthetic');
  for (const [id, value] of [
    ['battery', '79%'], ['temperature', '87 °C'], ['coolant', '197 kPa'], ['tire', '226 kPa'],
  ]) {
    await see(`metric-${id}`, value);
    await see(`provenance-${id}`, 'Synthetic');
  }
  await see('recovery-state', 'Recovering');
  await see('active-faults', recovery.faults[0]);
  await see('sensor-validity', 'Valid');
  await see('last-event', two.lastEventId);
  await see('source-timestamp', two.sourceTimestamp);
  await see('source-age', '1s ago');
  assert.equal(await page.locator('[aria-current=page]').textContent(), 'Vehicles');
  assert.equal(await page.locator('#vehicle-select').evaluate(node => node === document.activeElement), true);
  await capture('desktop-recovering');
  for (const [width, height, name] of [[820, 900, 'tablet-recovering'], [375, 812, 'mobile-recovering']]) {
    await page.setViewportSize({ width, height });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    await capture(name);
  }
  await page.goto(origin + '/vehicle.html?vehicle=vehicle-003');
  assert.equal(await page.locator('#vehicle-select').inputValue(), 'vehicle-003');
  await see('vehicle-status', 'Unavailable');
  await page.goto(origin + '/vehicle.html?legacy');
  assert.deepEqual(await page.locator('#vehicle-select option').allTextContents(), ['vehicle-001']);
  await see('metric-temperature', '89 °C');
  await page.waitForSelector('#telemetry-chart circle');
  await see('vehicle-health', 'Healthy');
  await see('metric-speed', 'Unknown');
  assert.deepEqual(errors, []);
  console.log('Vehicles browser assertions passed (V2 states, late response, responsive layout and V1).');
} finally {
  await browser.close();
}
