// Component smoke using the real static records and an intercepted collector response.
import assert from 'node:assert/strict';
import { mkdir, readFile } from 'node:fs/promises';
const { chromium } = await import(process.env.PLAYWRIGHT_MODULE ?? 'playwright-core');
const root = new URL('../', import.meta.url);
const summary = JSON.parse(await readFile(new URL(
  '../evidence/v2/ankit/performance-dashboard/synthetic-collector-summary.json', root)));
const beamBaseline = process.env.BEAM_BASELINE_PATH && await readFile(process.env.BEAM_BASELINE_PATH);
const beamRecovery = process.env.BEAM_RECOVERY_PATH && await readFile(process.env.BEAM_RECOVERY_PATH);
assert.equal(Boolean(beamBaseline), Boolean(beamRecovery), 'Supply both generated Beam summaries');
const origin = 'http://localhost:19088';
const browser = await chromium.launch({
  executablePath: process.env.CHROME_PATH ?? '/usr/bin/google-chrome',
  args: ['--no-sandbox'],
});
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const errors = [];
  page.on('pageerror', error => errors.push(error.stack));
  await page.addInitScript(() => {
    const mode = new URLSearchParams(location.search).get('mode');
    if (mode) globalThis.SDV_CONFIG = {
      V2_API_BASE_URL: '', ...(mode === 'pending' ? {} : { V2_MEASUREMENT_SUMMARY_URL: '/collector.json' }),
      ...(mode.startsWith('beam') ? { V2_BEAM_SUMMARY_URL: `/${mode}.json` } : {}),
    };
  });
  let requestedSummary = 0;
  let fail = false;
  await page.route(`${origin}/**`, async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/collector.json') {
      requestedSummary += 1;
      return route.fulfill(fail ? { status: 503, json: {} } : { json: summary });
    }
    if (path.startsWith('/beam-')) {
      assert.equal(route.request().method(), 'GET');
      if (path === '/beam-missing.json') return route.fulfill({ status: 404 });
      if (path === '/beam-invalid.json') return route.fulfill({ body: '{invalid JSON', contentType: 'application/json' });
      if (path === '/beam-unsupported.json') return route.fulfill({ json: {
        ...JSON.parse(beamBaseline), schemaVersion: '2.0.0',
      } });
      return route.fulfill({
        body: path === '/beam-baseline.json' ? beamBaseline : beamRecovery,
        contentType: 'application/json',
      });
    }
    const type = { html: 'text/html', css: 'text/css', js: 'text/javascript', json: 'application/json' }[path.split('.').at(-1)];
    if (!type) return route.fulfill({ status: 404 });
    return route.fulfill({ body: await readFile(new URL(path.slice(1), root)), contentType: type });
  });

  const see = async (id, content) => {
    try {
      await page.waitForFunction(({ id, content }) =>
        document.getElementById(id)?.textContent.includes(content), { id, content }, { timeout: 6000 });
    } catch (error) {
      const actual = await page.locator(`#${id}`).allTextContents();
      throw new Error(`Expected #${id} to include ${content}. Actual: ${actual}. Page errors: ${errors}`, { cause: error });
    }
  };
  const screenshots = process.env.PERFORMANCE_SCREENSHOTS;
  if (screenshots) await mkdir(screenshots, { recursive: true });
  const capture = name => screenshots && page.screenshot({ path: `${screenshots}/${name}.png`, fullPage: true });

  await page.goto(origin + '/performance.html');
  await see('measurement-provenance', 'Historical evidence');
  assert.equal(await page.locator('#stage-select').inputValue(), 'v1');
  await see('summary-avg-latency', '150.2 ms');
  await see('summary-p95-latency', '235.0 ms');
  await see('summary-throughput', '2.85');
  await see('summary-success-rate', '100');
  await see('backend-test-note', 'Unverified');
  await see('python-test-note', 'Verified in source run');
  await see('comparison-rows', '12.075 s');
  await see('comparison-rows', '4.138 s');
  await see('resource-rows', '7.75%');
  assert.equal(await page.locator('#experiment-table-body tr').count(), 3);
  assert.equal(await page.locator('#legacy-latency-chart .performance-bar').count(), 3);
  await page.selectOption('#run-select', '5');
  await see('summary-avg-latency', '317.0 ms');
  assert.equal(await page.locator('[aria-current=page]').textContent(), 'Performance');
  assert.deepEqual(await page.locator('nav a').allTextContents(), ['Fleet', 'Vehicles', 'Diagnostics', 'Performance']);
  await capture('desktop-historical');

  await page.goto(origin + '/performance.html?mode=pending');
  await see('measurement-provenance', 'V2 measurements pending');
  await see('beam-status', 'Pending');
  await see('summary-detection', 'Pending');
  assert.equal(await page.locator('#coverage-chart meter').count(), 0);
  assert.equal(requestedSummary, 0);

  await page.goto(origin + '/performance.html?mode=synthetic');
  await see('measurement-provenance', 'Synthetic verification');
  await see('summary-avg-latency', 'Unknown');
  await see('summary-p95-latency', 'Unknown');
  await see('summary-detection', '1.000 s');
  await see('summary-recovery', '3.000 s');
  await see('summary-timeouts', '1');
  await see('measurement-sha', summary.implementationSha);
  await see('resource-rows', 'test-backend');
  await page.selectOption('#coverage-select', 'companion');
  await see('coverage-chart', '33.33% · 1/3');
  await page.selectOption('#coverage-select', 'api');
  await see('coverage-chart', '0% · 0/3');
  assert.equal(await page.locator('#coverage-chart meter').count(), 1);
  await page.selectOption('#coverage-select', 'twin');
  await see('coverage-chart', '33.33% · 1/3');
  await see('run-rows', 'Source to Confirmed Ditto writes');
  await capture('desktop-synthetic');

  await page.selectOption('#run-select', 'trial-2');
  await see('run-status', 'TIMED_OUT');
  assert.equal(await page.locator('#coverage-chart meter').count(), 0);
  await see('coverage-chart', 'Unknown');

  for (const [width, height, name] of [[820, 900, 'tablet-timeout'], [375, 812, 'mobile-timeout']]) {
    await page.setViewportSize({ width, height });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    await capture(name);
  }
  fail = true;
  await page.goto(origin + '/performance.html?mode=synthetic');
  await see('measurement-status', 'unavailable or invalid');
  await see('summary-detection', 'Pending');
  if (beamBaseline) {
    const beamScreenshots = process.env.BEAM_SCREENSHOTS;
    if (beamScreenshots) await mkdir(beamScreenshots, { recursive: true });
    const captureBeam = name => beamScreenshots && page.locator('#beam-panel').screenshot({
      path: `${beamScreenshots}/${name}.png`,
    });
    const fits = () => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);

    await page.setViewportSize({ width: 1440, height: 900 });
    fail = false;
    await page.goto(origin + '/performance.html?mode=beam-baseline');
    await see('beam-status', 'Synthetic capture');
    await see('beam-observed-rate', '0.75 events/s');
    await see('beam-confirmed-rate', 'Unknown');
    await see('beam-observed-coverage', '3 / 3');
    await see('beam-confirmed-chart', 'Unknown');
    await see('beam-deliveries', 'Duplicate health deliveries1');
    await see('beam-deliveries', 'Beam parser rejects1');
    await see('beam-deliveries', 'Beam validation rejects (includes conflicts)0');
    await see('beam-episode-status', 'No fault episodes found');
    await see('summary-detection', '1.000 s');
    assert.equal(await page.locator('#beam-confirmed-chart .performance-bar').count(), 0);
    await captureBeam('desktop-synthetic-baseline');
    await page.selectOption('#stage-select', 'v1');
    assert.equal(await page.locator('#beam-panel').isVisible(), false);
    await see('summary-avg-latency', '150.2 ms');

    await page.goto(origin + '/performance.html?mode=beam-recovery');
    await see('beam-status', 'Synthetic capture');
    const recovery = JSON.parse(beamRecovery);
    await see('beam-confirmed-coverage', `${recovery.confirmedVehicleCoverage.seen} / 3`);
    await see('beam-confirmed-rate', 'events/s');
    await see('beam-deliveries', `Persistence-confirmed unique health${recovery.confirmedUniqueHealth}`);
    await see('beam-episodes', 'LIDAR_OBSTRUCTION');
    await see('beam-episodes', '2.1 s');
    await see('beam-episodes', 'Unknown');
    await page.locator('#beam-panel summary').click();
    await see('beam-evidence', recovery.captureSha256);
    await see('beam-evidence', recovery.windowEnd);
    assert.equal(await fits(), true);
    await captureBeam('desktop-synthetic-recovery');
    for (const width of [820, 375]) {
      await page.setViewportSize({ width, height: 812 });
      assert.equal(await fits(), true);
    }
    await captureBeam('mobile-synthetic-recovery');

    for (const mode of ['beam-missing', 'beam-invalid', 'beam-unsupported']) {
      await page.goto(origin + '/performance.html?mode=' + mode);
      await see('beam-status', 'unavailable, malformed or unsupported');
      assert.equal(await page.locator('#beam-results').isVisible(), false);
      await see('summary-detection', '1.000 s');
      assert.equal(await fits(), true);
    }
    console.log('PASS: generated Beam summaries, provenance, missing data, and desktop/tablet/mobile layout.');
  }
  assert.deepEqual(errors, []);
  console.log('PASS: historical runs, collector provenance, per-boundary coverage, missing data and responsive layout.');
} finally {
  await browser.close();
}
