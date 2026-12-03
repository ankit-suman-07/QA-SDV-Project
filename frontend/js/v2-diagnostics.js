import { CONFIG } from './config.js';
import { createV2FleetApi } from './v2-fleet-api.js';
import { V2FleetDashboard, V2_VEHICLES } from './v2-fleet-model.js';
import { getFreshness, formatRelativeAge } from './freshness.js';

const el = id => document.getElementById(`v2-${id}`);
const unknown = 'Unknown';
const set = (node, value) => {
  const next = String(value ?? unknown);
  if (node.textContent !== next) node.textContent = next;
};
const text = (id, value) => set(el(id), value);
const command = { INJECT_SCENARIO: 'Inject LiDAR obstruction', CLEAR_SCENARIO: 'Clear obstruction', RESTART_APP: 'Restart application' };
const tones = new Map([
  ['AVAILABLE', 'sage'], ['HEALTHY', 'sage'], ['SUCCEEDED', 'sage'],
  ['STALE', 'orange'], ['WARNING', 'orange'], ['TIMED_OUT', 'orange'],
  ['UNAVAILABLE', 'rose'], ['CRITICAL', 'rose'], ['FAILED', 'rose'],
  ['DISPATCHING', 'blue'], ['ACCEPTED', 'blue'], ['EXECUTING', 'blue'],
]);
const chip = (node, value, retained = false) => {
  node.className = `fleet-status-chip fleet-tone--${(!retained && tones.get(value)) || 'lavender'}`;
  set(node, value && retained ? `${value} (last known)` : value);
};

const countFields = [
  ['totalVehicles', 'Vehicles', 'blue'], ['availableVehicles', 'Available', 'sage'],
  ['staleVehicles', 'Stale', 'orange'], ['unavailableVehicles', 'Unavailable', 'rose'],
  ['healthyVehicles', 'Healthy', 'sage'], ['warningVehicles', 'Warning', 'orange'],
  ['criticalVehicles', 'Critical', 'rose'],
];
const counts = countFields.map(([key, title, tone]) => {
  const card = document.createElement('div');
  card.className = `fleet-count fleet-tone--${tone}`;
  const value = document.createElement('strong');
  value.className = 'fleet-count__value';
  card.append(title, value);
  el('counts').append(card);
  return [key, value];
});

function rowFor(table, title, labels) {
  const row = table.insertRow();
  row.setAttribute('role', 'row');
  const heading = document.createElement('th');
  heading.scope = 'row';
  heading.setAttribute('role', 'rowheader');
  heading.textContent = title;
  row.append(heading);
  for (const label of labels) {
    const cell = row.insertCell();
    cell.setAttribute('role', 'cell');
    cell.dataset.label = label;
  }
  return row;
}

const roster = V2_VEHICLES.map(id => {
  const row = rowFor(el('roster'), id, ['Health', 'Availability', 'Thing ID']);
  const health = document.createElement('span');
  const availability = document.createElement('span');
  row.cells[1].append(health);
  row.cells[2].append(availability);
  return { id, row, health, availability, thing: row.cells[3] };
});
const select = el('vehicle');
select.replaceChildren(...V2_VEHICLES.map(id => new Option(id, id)));
select.disabled = false;

let confirmation;
let previousHistory;
let previousHistoryVehicle;
const statusDetail = {
  DISPATCHING: 'Awaiting executor acknowledgement.',
  ACCEPTED: 'Dispatch acknowledged.',
  EXECUTING: 'Executor reports progress.',
  SUCCEEDED: 'Executor completed. Observe vehicle recovery separately.',
  FAILED: 'Execution failed.',
  TIMED_OUT: 'Execution timed out. Outcome may be unknown.',
};

function render(state) {
  const { fleet, fleetError, vehicle, vehicleError, selectedId, action, history, historyError } = state;
  const lastKnown = Boolean(vehicleError) || vehicle?.availability !== 'AVAILABLE';
  el('preview').hidden = !(CONFIG.FLEET_PREVIEW || fleet?.mock === true || vehicle?.mock === true);
  for (const [key, node] of counts) set(node, fleetError ? null : fleet?.[key]);
  for (const { id, row, health, availability, thing } of roster) {
    const entry = fleet?.vehicles.find(item => item.vehicleId === id);
    row.classList.toggle('fleet-roster__selected', id === selectedId);
    if (id === selectedId) row.setAttribute('aria-current', 'true');
    else row.removeAttribute('aria-current');
    chip(health, entry?.healthStatus, Boolean(fleetError) || entry?.availability !== 'AVAILABLE');
    chip(availability, fleetError ? null : entry?.availability);
    set(thing, entry?.thingId);
  }
  text('fleet-status', fleetError ? 'Fleet roster unavailable. Retained health is last known.' : fleet ? '' : 'Loading fleet roster…');
  chip(el('health'), vehicle?.healthStatus, lastKnown);
  chip(el('availability'), vehicleError ? null : vehicle?.availability);
  text('thing', vehicle?.thingId);
  text('vehicle-status', vehicleError ? (vehicle ? 'Disconnected · showing last known observation' : 'Disconnected · no observation')
    : state.vehicleLoading && !vehicle ? 'Loading vehicle…'
      : vehicle?.availability === 'AVAILABLE' ? 'Available · latest backend observation'
        : vehicle?.availability === 'STALE' ? 'Stale · showing last known observation'
          : vehicle?.sourceTimestamp ? 'Unavailable · showing last known observation' : 'Unavailable · no trusted observation');
  text('command-target', `Commands target ${selectedId}.`);
  const age = getFreshness(vehicle?.sourceTimestamp, CONFIG.STALE_AFTER_MS).ageMs;
  text('age', age !== null && age >= 0 ? formatRelativeAge(age) : null);
  text('source', vehicle?.sourceTimestamp);
  text('event', vehicle?.lastEventId);
  text('recovery', vehicle?.recoveryState === 'IN_PROGRESS' ? 'Recovering'
    : vehicle?.recoveryState === 'NONE' ? 'Not in progress' : null);
  text('active-faults', Array.isArray(vehicle?.activeFaults) ? vehicle.activeFaults.join(', ') || 'None' : null);
  text('recovery-start', vehicle?.recoveryStartedAt);
  text('silent', typeof vehicle?.sourceSilent === 'boolean' ? (vehicle.sourceSilent ? 'Yes' : 'No') : null);

  const busy = state.submitting || state.actionActive;
  for (const id of ['inject', 'clear', 'restart', 'confirm']) el(id).disabled = Boolean(busy);
  if (confirmation && (confirmation !== selectedId || busy)) closeConfirmation();
  el('action-status').dataset.tone = state.submitting ? '' : tones.get(action?.status) ?? '';
  text('action-status', state.submitting ? 'Submitting action…'
    : action ? [command[action.action], action.status, statusDetail[action.status], action.outcome,
      action.executionUncertain ? 'Execution unconfirmed.' : null,
      action.lateResult ? `Late result: ${action.lateResult.status}` : null].filter(Boolean).join(' · ')
      : state.pendingActionId ? 'Action result unconfirmed.' : 'No action submitted for this vehicle.');
  text('action-id', action?.actionId ?? state.pendingActionId);
  text('trace-id', action?.traceId ?? model.actions.get(selectedId)?.request.traceId);
  el('action-error').hidden = !state.actionError;
  text('action-error', state.actionError);
  text('history-status', historyError ? `${historyError}${history?.length ? ' Showing the last known history.' : ''}`
    : !history ? 'Loading action history…' : !history.length ? 'No recorded actions.' : '');
  el('history').hidden = !history?.length;
  if (history !== previousHistory || selectedId !== previousHistoryVehicle) {
    previousHistory = history;
    previousHistoryVehicle = selectedId;
    const body = el('history-rows');
    body.replaceChildren();
    for (const entry of [...(history ?? [])].reverse()) {
      const row = rowFor(body, command[entry.action] ?? unknown, ['Status', 'Requested (UTC)', 'Updated (UTC)', 'Action and trace IDs']);
      const [, status, requested, updated, correlation] = row.cells;
      const badge = document.createElement('span');
      chip(badge, entry.status);
      status.append(badge);
      if (entry.executionUncertain) status.append(' · Outcome unknown');
      set(requested, entry.requestedAt);
      set(updated, entry.updatedAt);
      for (const [label, id] of [['Action', entry.actionId], ['Trace', entry.traceId]]) {
        const line = document.createElement('div');
        line.textContent = `${label} ${id}`;
        correlation.append(line);
      }
    }
  }
}

const api = createV2FleetApi(CONFIG.V2_API_BASE_URL);
const model = new V2FleetDashboard(api, render);
function closeConfirmation() {
  confirmation = null;
  el('confirmation').hidden = true;
}
select.addEventListener('change', () => {
  closeConfirmation();
  model.selectVehicle(select.value);
  resetNativeReads();
});
el('inject').addEventListener('click', () => model.submit('INJECT_SCENARIO'));
el('clear').addEventListener('click', () => model.submit('CLEAR_SCENARIO'));
el('restart').addEventListener('click', () => {
  confirmation = model.state.selectedId;
  text('confirmation-text', `Restart the application on ${confirmation}? Telemetry may pause.`);
  el('confirmation').hidden = false;
  el('cancel').focus();
});
el('cancel').addEventListener('click', () => {
  closeConfirmation();
  el('restart').focus();
});
el('confirm').addEventListener('click', () => {
  if (confirmation !== model.state.selectedId) return;
  closeConfirmation();
  model.submit('RESTART_APP');
});

let refreshing = false;
async function refresh() {
  if (refreshing || document.hidden) return;
  refreshing = true;
  try {
    await Promise.all([model.refreshFleet(), model.refreshVehicle(), model.refreshHistory(), model.refreshAction()]);
  } finally {
    refreshing = false;
  }
}
el('refresh').addEventListener('click', refresh);
document.addEventListener('visibilitychange', refresh);
function nativeError(error) {
  switch (error.apiError?.httpStatus) {
    case 401:
    case 403: return 'Authorization required. Open Diagnostics through the authorized gateway.';
    case 408:
    case 504: return 'Diagnostic read timed out.';
    case 0: return 'Disconnected from the diagnostic service.';
    case 503: return 'Diagnostic service or vehicle data unavailable.';
    default: return 'Diagnostic read failed.';
  }
}

const nonblank = value => typeof value === 'string' && value.trim() !== '';
function renderRpc(reply) {
  if (!nonblank(reply.requestId) || !nonblank(reply.responseId) || reply.requestId === reply.responseId) return false;
  text('rpc-health', reply.healthStatus);
  text('rpc-availability', reply.availability);
  text('rpc-request', reply.requestId);
  text('rpc-response', reply.responseId);
  text('rpc-source', reply.sourceTimestamp);
  text('rpc-event', reply.lastEventId);
  return true;
}

function renderDtc(reply) {
  if (!nonblank(reply.componentId) || !Array.isArray(reply.items)
      || reply.items.some(item => !nonblank(item?.code))) return false;
  text('dtc-component', reply.componentId);
  text('dtc-availability', reply.availability);
  text('dtc-source', reply.sourceTimestamp);
  text('dtc-event', reply.lastEventId);
  el('dtc-items').replaceChildren(...reply.items.map(item => {
    const line = document.createElement('li');
    line.textContent = [item.code, item.fault_name ?? item.projectFaultCode, item.projectSeverity]
      .filter(nonblank).join(' · ');
    return line;
  }));
  return true;
}

const nativeReads = [
  { id: 'rpc', read: api.getDiagnosticHealth, renderReply: renderRpc },
  { id: 'dtc', read: api.getDiagnosticFaults, renderReply: renderDtc },
];
function resetNativeReads() {
  for (const { id } of nativeReads) {
    el(`${id}-read`).disabled = false;
    el(`${id}-result`).hidden = true;
    text(`${id}-status`, 'No result requested for this vehicle.');
  }
}

for (const { id, read, renderReply } of nativeReads) {
  const button = el(`${id}-read`);
  button.addEventListener('click', async () => {
    const { selectedId } = model.state;
    const selection = model.selectionVersion;
    const current = () => selection === model.selectionVersion;
    button.disabled = true;
    el(`${id}-result`).hidden = true;
    text(`${id}-status`, 'Reading diagnostic result…');
    try {
      const reply = await read(selectedId);
      if (!current()) return;
      if (reply?.vehicleId !== selectedId) {
        text(`${id}-status`, 'Diagnostic response identity mismatch.');
      } else if (reply.boundary === 'PROJECT_MOCK_NOT_NATIVE_PROTOCOL') {
        text(`${id}-status`, 'Project fixture response · native result unavailable.');
      } else if (reply.boundary || reply.fixtureLabel || !renderReply(reply)) {
        text(`${id}-status`, 'Invalid diagnostic response.');
      } else {
        el(`${id}-result`).hidden = false;
        text(`${id}-status`, [
          id === 'dtc' && !reply.items.length ? 'No trouble codes reported.' : 'Diagnostic read completed.',
          reply.availability === 'STALE' ? 'Last known observation.' : null,
          reply.availability === 'UNAVAILABLE' ? 'No trusted vehicle observation.' : null,
        ].filter(Boolean).join(' '));
      }
    } catch (error) {
      if (current()) text(`${id}-status`, nativeError(error));
    } finally {
      if (current()) button.disabled = false;
    }
  });
}

const requested = new URLSearchParams(location.search).get('vehicle');
select.value = V2_VEHICLES.includes(requested) ? requested : V2_VEHICLES[0];
model.selectVehicle(select.value);
resetNativeReads();
model.refreshFleet();
window.setInterval(refresh, CONFIG.POLL_INTERVAL_MS);
