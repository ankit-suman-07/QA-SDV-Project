// Component smoke using the real static records and an intercepted collector response.
import assert from 'node:assert/strict';
import { mkdir, readFile } from 'node:fs/promises';
const { chromium } = await import(process.env.PLAYWRIGHT_MODULE ?? 'playwright-core');
const root = new URL('../', import.meta.url);
const summary = JSON.parse(await readFile(new URL(
  '../evidence/v2/ankit/performance-dashboard/synthetic-collector-summary.json', root)));
const origin = 'http://localhost:19088';
const browser = await chromium.launch({
  executablePath: process.env.CHROME_PATH ?? '/usr/bin/google-chrome',
  args: ['--no-sandbox'],
});
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.addInitScript(() => {
    const mode = new URLSearchParams(location.search).get('mode');
    if (mode) globalThis.SDV_CONFIG = {
      V2_API_BASE_URL: '', ...(mode === 'pending' ? {} : { V2_MEASUREMENT_SUMMARY_URL: '/collector.json' }),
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
    const type = { html: 'text/html', css: 'text/css', js: 'text/javascript', json: 'application/json' }[path.split('.').at(-1)];
    if (!type) return route.fulfill({ status: 404 });
    return route.fulfill({ body: await readFile(new URL(path.slice(1), root)), contentType: type });
  });

  const see = (id, content) => page.waitForFunction(({ id, content }) =>
    document.getElementById(id)?.textContent.includes(content), { id, content }, { timeout: 6000 });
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
  assert.deepEqual(errors, []);
  console.log('PASS: historical runs, collector provenance, per-boundary coverage, missing data and responsive layout.');
} finally {
  await browser.close();
}
