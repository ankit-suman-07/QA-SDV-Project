import { CONFIG } from './config.js';
import { createHttpVehicleApi, createMockVehicleApi, loadFixture } from './vehicle-api.js';
import { createV2FleetApi } from './v2-fleet-api.js';
import { FleetDashboard } from './fleet-model.js';
import { V2_VEHICLES } from './v2-fleet-model.js';
import { getFreshness, formatRelativeAge } from './freshness.js';
import { renderStatusBadge } from './status-mapping.js';
import { formatOneDecimal } from './units.js';

const v2 = typeof CONFIG.V2_API_BASE_URL === 'string';
const mock = !v2 && CONFIG.USE_MOCK_API;
const ids = v2 ? V2_VEHICLES : [CONFIG.VEHICLE_ID];
const element = id => document.getElementById(id);
const unknown = 'Unknown';
const text = (id, value = unknown) => {
  const node = element(id);
  const next = String(value ?? unknown);
  if (node.textContent !== next) node.textContent = next;
};
const label = (value, labels) => Object.hasOwn(labels, value) ? labels[value] : unknown;
const healthLabels = { HEALTHY: 'Healthy', WARNING: 'Warning', CRITICAL: 'Critical' };
const availabilityLabels = { AVAILABLE: 'Available', STALE: 'Stale', UNAVAILABLE: 'Unavailable' };
const availabilityTone = { AVAILABLE: 'CONNECTED', STALE: 'STALE', UNAVAILABLE: 'FAILED' };
const recoveryLabels = { NONE: 'Not started', IN_PROGRESS: 'Recovering' };
const provenanceLabels = { CARLA: 'CARLA', SYNTHETIC: 'Synthetic' };
const booleanLabel = (value, yes, no) => value === true ? yes : value === false ? no : unknown;
const metrics = [
  { id: 'speed', title: 'Speed', field: 'speedKmh', unit: 'km/h', tone: 'blue' },
  { id: 'battery', title: 'Battery level', field: 'batteryPercent', unit: '%', tone: 'sage' },
  { id: 'temperature', title: 'Coolant temperature', field: 'coolantTemperatureCelsius', unit: '°C', tone: 'orange' },
  { id: 'tire', title: 'Front-left tire pressure', field: 'frontLeftTirePressureKpa', unit: 'kPa', tone: 'lavender' },
  { id: 'lidar', title: 'Front LiDAR', field: 'lidar', unit: 'm', tone: 'rose' },
  { id: 'coolant', title: 'Coolant pressure', field: 'coolantPressureKpa', unit: 'kPa', tone: 'lavender' },
];

function metricMarkup({ id, title, tone }) {
  return `<div class="vehicle-metric fleet-tone--${tone}">
    <dt>${title}</dt>
    <dd id="metric-${id}">Unknown</dd>
    <dd class="vehicle-metric__source">Provenance <span id="provenance-${id}">Unknown</span></dd>
  </div>`;
}

function status(node, tone, message) {
  if (node.dataset.status === `${tone}:${message}`) return;
  node.dataset.status = `${tone}:${message}`;
  const badge = renderStatusBadge(tone, message);
  badge.removeAttribute('role');
  node.replaceChildren(badge);
}

function renderHealth(node, health, lastKnown) {
  const title = label(health, healthLabels);
  status(node, lastKnown || title === unknown ? null : health,
    lastKnown && title !== unknown ? `${title} (last known)` : title);
}

function renderAvailability(node, availability) {
  const title = label(availability, availabilityLabels);
  status(node, title === unknown ? null : availabilityTone[availability], title);
}

const legacyApi = createHttpVehicleApi();
async function readLegacy(id) {
  const fixtureName = element('fixture-select').value;
  const fixture = mock ? await loadFixture(fixtureName) : null;
  const api = mock ? createMockVehicleApi({
    fixture, simulateDisconnected: element('disconnect-toggle').checked,
  }) : legacyApi;
  const [state, health] = await Promise.all([api.getState(id), api.getHealth(id)]);
  if (state?.vehicleId !== id || health?.vehicleId !== id) throw new Error('Vehicle response identity mismatch');
  const telemetry = {
    coolantTemperatureCelsius: state.temperatureCelsius,
    coolantPressureKpa: state.coolantPressureKpa,
  };
  if (mock) {
    telemetry.speedKmh = fixture.mockOnly?.speedKph;
    telemetry.batteryPercent = fixture.mockOnly?.batteryPercent;
    telemetry.frontLeftTirePressureKpa = Number.isFinite(fixture.mockOnly?.tirePressurePsi)
      ? fixture.mockOnly.tirePressurePsi * 6.894757293 : null;
    telemetry.provenance = Object.fromEntries(
      Object.keys(telemetry).map(field => [field, 'SYNTHETIC']));
  }
  return { ...state, healthStatus: health.healthStatus, activeFaults: fixture?.activeFaults, telemetry };
}

const api = v2 ? createV2FleetApi(CONFIG.V2_API_BASE_URL) : { getState: readLegacy };
const model = new FleetDashboard(api, null, render);
const select = element('vehicle-select');
select.replaceChildren(...ids.map(id => new Option(id, id)));
select.disabled = ids.length === 1;
element('vehicle-metrics').innerHTML = metrics.map(metricMarkup).join('');
element('fixture-controls').hidden = !mock;
element('vehicle-roster').hidden = !v2;
element('legacy-trend').hidden = v2;

const rows = new Map();
if (v2) for (const id of ids) {
  const row = element('vehicle-rows').insertRow();
  row.setAttribute('role', 'row');
  const identity = document.createElement('th');
  identity.scope = 'row';
  identity.setAttribute('role', 'rowheader');
  identity.textContent = id;
  row.append(identity);
  for (const title of ['Health', 'Availability', 'Thing ID']) {
    const cell = row.insertCell();
    cell.dataset.label = title;
    cell.setAttribute('role', 'cell');
  }
  rows.set(id, row);
}

const trend = new Map();
const trendWindowMs = 30_000;

function renderLegacyTrend(vehicle, ageMs, lastKnown) {
  const time = Date.parse(vehicle?.sourceTimestamp);
  const value = vehicle?.telemetry?.coolantTemperatureCelsius;
  const cutoff = Date.now() - trendWindowMs;
  if (!lastKnown && ageMs !== null && ageMs >= 0 && Number.isFinite(value)) trend.set(time, value);
  for (const time of trend.keys()) if (time < cutoff) trend.delete(time);
  const samples = [...trend].sort(([a], [b]) => a - b);
  const keys = samples.map(([, value]) => value);
  const low = Math.min(0, ...keys);
  const high = Math.max(150, ...keys);
  const points = samples.map(([time, value]) => [
    Math.round(8 + 544 * (time - cutoff) / trendWindowMs),
    Math.round(112 - 104 * (value - low) / (high - low)),
  ]);
  // Coordinates derive only from finite source timestamps and temperatures.
  element('telemetry-chart').innerHTML = points.length ? `
    <line x1="8" y1="112" x2="552" y2="112" stroke="var(--fleet-line)" />
    <polyline points="${points.map(point => point.join(',')).join(' ')}"
      fill="none" stroke="#42694d" stroke-width="2" />
    ${points.map(([x, y]) => `<circle cx="${x}" cy="${y}" r="3" fill="#42694d" />`).join('')}
  ` : '';
  text('trend-status', points.length ? `${points.length} · observed in the last 30 seconds`
    : 'Waiting for a fresh temperature sample.');
}

function render({ selectedId, vehicle, vehicleLoading, vehicleError, fleet, fleetError }) {
  const freshness = getFreshness(vehicle?.sourceTimestamp, CONFIG.STALE_AFTER_MS);
  const availability = vehicle?.availability;
  const lastKnown = Boolean(vehicleError) || ['STALE', 'UNAVAILABLE'].includes(availability)
    || (!v2 && freshness.state === 'stale');
  text('vehicle-status', vehicleError ? (vehicle ? 'Disconnected · showing last known data' : 'Disconnected · no vehicle data')
    : vehicleLoading && !vehicle ? 'Loading vehicle…'
      : availability === 'UNAVAILABLE' ? (vehicle?.sourceTimestamp ? 'Unavailable · showing last known data' : 'Unavailable · no trusted observation')
        : lastKnown ? 'Stale · showing last known data'
          : availability === 'AVAILABLE' ? 'Available · latest backend observation'
            : vehicle?.sourceTimestamp ? 'Connected · source observation received' : 'Source freshness unknown');
  element('preview-label').hidden = !(mock || CONFIG.FLEET_PREVIEW || vehicle?.mock === true || fleet?.mock === true);
  if (!v2) renderLegacyTrend(vehicle, freshness.ageMs, lastKnown);
  text('thing-id', vehicle?.thingId);
  renderHealth(element('vehicle-health'), vehicle?.healthStatus, lastKnown);
  renderAvailability(element('vehicle-availability'), vehicleError ? null : availability);

  for (const { id, field, unit } of metrics) {
    const value = field === 'lidar'
      ? (vehicle?.lidar?.sensorAvailable === true ? vehicle.lidar.distanceMeters : null)
      : vehicle?.telemetry?.[field];
    const present = Number.isFinite(value);
    const formatted = present ? formatOneDecimal(value).replace(/\.0$/, '') : unknown;
    text(`metric-${id}`, present ? `${formatted}${unit === '%' ? '' : ' '}${unit}` : unknown);
    text(`provenance-${id}`, label(vehicle?.telemetry?.provenance?.[field], provenanceLabels));
  }

  const fields = {
    'active-faults': Array.isArray(vehicle?.activeFaults) ? vehicle.activeFaults.join(', ') || 'None' : null,
    'recovery-state': label(vehicle?.recoveryState, recoveryLabels),
    'recovery-start': vehicle?.recoveryStartedAt,
    'source-silent': booleanLabel(vehicle?.sourceSilent, 'Yes', 'No'),
    'sensor-validity': booleanLabel(vehicle?.lidar?.sensorAvailable, 'Valid', 'Invalid'),
    'source-timestamp': vehicle?.sourceTimestamp,
    'source-age': freshness.ageMs >= 0 && freshness.ageMs !== null ? formatRelativeAge(freshness.ageMs) : null,
    'last-event': vehicle?.lastEventId,
    'session-id': vehicle?.sessionId,
    generation: vehicle?.sessionGeneration,
    sequence: vehicle?.sequence,
    frame: vehicle?.frame,
  };
  for (const [id, value] of Object.entries(fields)) text(id, value);

  for (const [id, row] of rows) {
    const entry = fleet?.vehicles.find(item => item?.vehicleId === id);
    const [ , health, available, thing ] = row.cells;
    const selected = id === selectedId;
    row.classList.toggle('fleet-roster__selected', selected);
    if (selected) row.setAttribute('aria-current', 'true');
    else row.removeAttribute('aria-current');
    renderHealth(health, entry?.healthStatus, Boolean(fleetError) || entry?.availability !== 'AVAILABLE');
    renderAvailability(available, fleetError ? null : entry?.availability);
    thing.textContent = entry?.thingId ?? unknown;
  }
  if (v2) {
    element('roster-status').hidden = Boolean(fleet && !fleetError);
    text('roster-status', fleetError ? 'Fleet roster request failed' : 'Loading fleet roster…');
  }
}

const initial = new URLSearchParams(location.search).get('vehicle');
function choose(id) {
  if (!ids.includes(id)) return;
  select.value = id;
  return model.selectVehicle(id);
}

function refresh() {
  if (document.hidden) return;
  if (!model.state.vehicleLoading) model.refreshVehicle();
  if (v2 && !model.state.fleetLoading) model.refreshFleet();
}

select.addEventListener('change', () => choose(select.value));
element('refresh').addEventListener('click', refresh);
element('fixture-select').addEventListener('change', () => {
  trend.clear();
  choose(select.value);
});
element('disconnect-toggle').addEventListener('change', () => choose(select.value));
document.addEventListener('visibilitychange', refresh);
choose(ids.includes(initial) ? initial : ids[0]);
if (v2) model.refreshFleet();
window.setInterval(refresh, CONFIG.POLL_INTERVAL_MS);
