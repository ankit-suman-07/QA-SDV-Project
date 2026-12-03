import { beamEvidenceChannels } from './beam-summary.js';
import { CONFIG } from './config.js';
import { coverage, coverageBoundaries, createPerformanceApi } from './performance-api.js';
import { formatLatencyCard, formatLatencyTable, formatSuccessRate, formatThroughputCard, formatThroughputTable } from './units.js';
import { V2_VEHICLES } from './v2-fleet-model.js';

const el = id => document.getElementById(id);
const unknown = 'Unknown';
const pending = 'Pending';
const text = (id, value) => { el(id).textContent = value ?? unknown; };
const fmt = (value, formatter) => Number.isFinite(value) ? formatter(value) : unknown;
const seconds = value => fmt(value, value => `${(value / 1000).toFixed(3)} s`);
const percent = value => fmt(value, value => `${Number(value.toFixed(2))}%`);
const bytes = value => fmt(value, value => value >= 1024 ** 3
  ? `${(value / 1024 ** 3).toFixed(2)} GiB`
  : value >= 1024 ** 2 ? `${(value / 1024 ** 2).toFixed(2)} MiB` : `${value.toLocaleString()} B`);
const sampleCount = distribution => Number.isSafeInteger(distribution?.n) && distribution.n > 0 ? distribution.n : null;
const median = distribution => sampleCount(distribution) && Number.isFinite(distribution.median) ? distribution.median : null;
const summaryUrl = CONFIG.V2_MEASUREMENT_SUMMARY_URL;
const beamUrl = CONFIG.V2_BEAM_SUMMARY_URL;
const api = createPerformanceApi(summaryUrl, beamUrl);
const stageSelect = el('stage-select');
const runSelect = el('run-select');
const coverageSelect = el('coverage-select');
if (typeof CONFIG.V2_API_BASE_URL === 'string' || summaryUrl || beamUrl) stageSelect.value = 'v2';
coverageSelect.replaceChildren(...coverageBoundaries.map(([key, label]) => new Option(label, key)));
coverageSelect.value = 'health';

const timingRows = [
  ['groundTruthToFaultSourceMs', 'Fault detection (ground truth to fault source)'],
  ['groundTruthClearToRecoveredSourceMs', 'Recovery (ground-truth clear to recovered source)'],
  ['healthyWindowToRecoveredSourceMs', 'Observed healthy window'],
  ...coverageBoundaries.map(([key, label]) => [`sourceTo${key[0].toUpperCase()}${key.slice(1)}Ms`, `Source to ${label}`]),
];
const cardFields = [
  ['summary-avg-latency', 'Average latency', 'blue'],
  ['summary-p95-latency', 'P95 latency', 'blue'],
  ['summary-throughput', 'Throughput', 'sage'],
  ['summary-success-rate', 'Success rate', 'sage'],
  ['summary-detection', 'Detection median', 'orange'],
  ['summary-recovery', 'Recovery median', 'orange'],
  ['summary-coverage', 'Update coverage', 'lavender'],
  ['summary-timeouts', 'Trial timeouts', 'rose'],
];
function cards(container, fields) {
  for (const [id, title, tone] of fields) {
    const card = document.createElement('div');
    const label = document.createElement('dt');
    const value = document.createElement('dd');
    card.className = `fleet-tone--${tone}`;
    label.textContent = title;
    value.id = id;
    value.textContent = unknown;
    card.append(label, value);
    el(container).append(card);
  }
}
cards('performance-metrics', cardFields);
cards('beam-metrics', [
  ['beam-observed-rate', 'Observed MQTT throughput', 'blue'],
  ['beam-confirmed-rate', 'Ditto-confirmed throughput', 'sage'],
  ['beam-observed-coverage', 'Observed vehicle coverage', 'blue'],
  ['beam-confirmed-coverage', 'Confirmed vehicle coverage', 'sage'],
]);

function table(id, rows, labels) {
  const fragment = document.createDocumentFragment();
  for (const [heading, ...values] of rows) {
    const row = document.createElement('tr');
    row.setAttribute('role', 'row');
    const header = document.createElement('th');
    header.scope = 'row';
    header.setAttribute('role', 'rowheader');
    header.textContent = heading;
    row.append(header);
    for (const [index, value] of values.entries()) {
      const cell = row.insertCell();
      cell.setAttribute('role', 'cell');
      cell.dataset.label = labels[index];
      cell.textContent = value ?? unknown;
    }
    fragment.append(row);
  }
  el(id).replaceChildren(fragment);
}

const barMax = values => Math.max(1, ...values.map(([, value]) => Number.isFinite(value) ? value : 0));

function bars(id, values, format, max = barMax(values)) {
  el(id).replaceChildren(...values.map(([label, value]) => {
    const row = document.createElement('div');
    const caption = document.createElement('span');
    const result = document.createElement('strong');
    const track = document.createElement('span');
    caption.textContent = label;
    result.textContent = format(value);
    if (Number.isFinite(value) && value >= 0) {
      track.className = 'performance-bar';
      const fill = document.createElement('span');
      fill.style.width = `${100 * value / max}%`;
      track.append(fill);
    }
    track.setAttribute('aria-hidden', 'true');
    row.append(caption, track, result);
    return row;
  }));
}

const beamDeliveryFields = [
  ['observedUniqueHealth', 'Observed unique MQTT health'],
  ['confirmedUniqueHealth', 'Persistence-confirmed unique health'],
  ['observedUniqueStatus', 'Observed unique MQTT status'],
  ['duplicateHealthDeliveries', 'Duplicate health deliveries'],
  ['duplicateStatusDeliveries', 'Duplicate status deliveries'],
  ['analyticsParserRejectedLines', 'Beam parser rejects'],
  ['analyticsValidationRejectedLines', 'Beam validation rejects (includes conflicts)'],
  ['conflictingDeliveries', 'Conflicting deliveries'],
  ['ingressRejectedDeliveries', 'Ingress rejects'],
];
const beamCount = value => fmt(value, number => number.toLocaleString());
const beamRate = value => fmt(value, number => `${number.toLocaleString(undefined, {
  maximumSignificantDigits: 6,
})} events/s`);
const beamSeconds = value => fmt(value, number => `${number} s`);
const beamCoverage = value => value ? `${value.seen} / ${value.expected}` : unknown;
const beamLimitations = {
  SYNTHETIC_ONLY: 'Synthetic inputs only.',
  HEALTH_PERSISTENCE_UNAVAILABLE: 'Health persistence evidence unavailable.',
  STATUS_UNAVAILABLE: 'Status MQTT evidence unavailable.',
  STATUS_PERSISTENCE_UNAVAILABLE: 'Status persistence evidence unavailable.',
  INGRESS_DISPOSITIONS_UNAVAILABLE: 'Ingress dispositions unavailable.',
  FAULT_EPISODES_UNAVAILABLE: 'Fault episode history unavailable.',
};
let beamRequested = false;

async function renderBeam() {
  const visible = stageSelect.value === 'v2';
  el('beam-panel').hidden = !visible;
  if (!visible || beamRequested) return;
  beamRequested = true;
  text('beam-status', 'Loading Beam summary…');
  let beam;
  try {
    beam = await api.getBeamSummary();
  } catch {
    text('beam-status', 'Beam summary unavailable, malformed or unsupported.');
    return;
  }
  if (!beam) {
    text('beam-status', 'Pending configuration of a Beam summary URL.');
    return;
  }

  text('beam-status', beam.scope === 'SYNTHETIC_CHECK' ? 'Synthetic capture' : 'Recorded MQTT capture');
  text('beam-observed-rate', beamRate(beam.observedUniqueHealthPerSecond));
  text('beam-confirmed-rate', beamRate(beam.acceptedUniqueHealthPerSecond));
  text('beam-observed-coverage', beamCoverage(beam.observedVehicleCoverage));
  text('beam-confirmed-coverage', beamCoverage(beam.confirmedVehicleCoverage));
  const observed = V2_VEHICLES.map(id => [id, beam.observedHealthByVehicle[id]]);
  const confirmed = V2_VEHICLES.map(id => [id, beam.confirmedHealthByVehicle[id]]);
  const max = barMax([...observed, ...confirmed]);
  bars('beam-observed-chart', observed, beamCount, max);
  bars('beam-confirmed-chart', confirmed, beamCount, max);
  table('beam-deliveries', beamDeliveryFields.map(([key, label]) => [label, beamCount(beam[key])]), ['Count']);

  const episodes = beam.episodes ?? [];
  el('beam-episode-table').hidden = episodes.length === 0;
  el('beam-episode-status').hidden = episodes.length > 0;
  text('beam-episode-status', beam.episodes === null ? 'Unknown · episode history unavailable.'
    : 'No fault episodes found in this capture.');
  table('beam-episodes', episodes.map(row => [
    `${row.vehicleId} · ${row.faultCode}`, `${row.sessionId} · generation ${row.sessionGeneration}`,
    row.state.replaceAll('_', ' '),
    `${row.onsetSourceTimestamp ?? unknown} → ${row.completedSourceTimestamp ?? unknown}`,
    beamSeconds(row.observedDurationSeconds), beamSeconds(row.confirmedDurationSeconds),
    beamSeconds(row.clearToRecoverySeconds),
  ]), ['Session', 'State', 'Source endpoints', 'Observed', 'Confirmed', 'Clear to recovery']);

  for (const [label, value] of [
    ['Run', beam.runId], ['Schema', beam.schemaVersion], ['Capture start (UTC)', beam.windowStart],
    ['Capture end (UTC, exclusive)', beam.windowEnd],
    ['Capture duration', beamSeconds(beam.captureDurationSeconds)], ['Capture SHA-256', beam.captureSha256],
    ['Capture implementation SHA', beam.implementationSha],
    ...beamEvidenceChannels.map(([key, label]) => [
      label, beam.evidence[key] === 'CAPTURED' ? 'Captured' : 'Not captured',
    ]),
  ]) {
    const group = document.createElement('div');
    const term = document.createElement('dt');
    const definition = document.createElement('dd');
    term.textContent = label;
    definition.textContent = value ?? unknown;
    group.append(term, definition);
    el('beam-evidence').append(group);
  }
  for (const limitation of beam.limitations) {
    const item = document.createElement('li');
    item.textContent = Object.hasOwn(beamLimitations, limitation) ? beamLimitations[limitation] : limitation;
    el('beam-limitations').append(item);
  }
  el('beam-results').hidden = false;
}

let legacy, history, summary;
let loading = true;
let summaryError = false;
const repoEvidence = el('evidence-link').href.split('/docs/findings/')[0];
const stageEvidence = el('evidence-link').href;
const measurementProcedure = 'evidence/v2/ankit/measurements-comparison/README.md';
const settledValue = result => result.status === 'fulfilled' ? result.value : null;

function legacyRows() {
  return Array.isArray(legacy?.experiments) ? [...legacy.experiments]
    .filter(run => Number.isFinite(run?.intervalSeconds) && run.intervalSeconds > 0)
    .sort((a, b) => b.intervalSeconds - a.intervalSeconds) : [];
}

function selectRuns() {
  const stage = stageSelect.value;
  const options = stage === 'v2' ? summary?.trials.map(trial => [trial.id, trial.id]) ?? []
    : stage === 'v1' ? legacyRows().map(run => [String(run.intervalSeconds), `${run.intervalSeconds} s publication interval`]) : [];
  runSelect.replaceChildren(...(options.length ? options.map(([id, title]) => new Option(title, id))
    : [new Option(stage === 'mvp' ? 'Historical campaign' : loading ? 'Loading…' : 'Pending', '')]));
  runSelect.disabled = !options.length;
  if (stage === 'v1' && options.length) runSelect.value = options.at(-1)[0];
}

function renderCoverage(trial, v2Stage) {
  const boundary = coverageSelect.value;
  const capture = trial?.stages[boundary];
  coverageSelect.disabled = !v2Stage;
  el('coverage-chart').replaceChildren(...V2_VEHICLES.map(vehicleId => {
    const row = document.createElement('div');
    const label = document.createElement('dt');
    const graph = document.createElement('dd');
    const value = document.createElement('dd');
    const ratio = coverage(capture, vehicleId);
    const counts = capture?.byVehicle?.[vehicleId];
    label.textContent = vehicleId;
    value.textContent = ratio === null ? (v2Stage && !trial ? pending : unknown)
      : `${percent(ratio)} · ${counts.matchingUnique}/${counts.eligibleSourceUnique}`;
    if (ratio !== null) {
      const meter = document.createElement('meter');
      meter.max = 100;
      meter.value = ratio;
      meter.setAttribute('aria-hidden', 'true');
      graph.append(meter);
    }
    row.append(label, graph, value);
    return row;
  }));
}

function renderComparison() {
  const v2Timings = summary?.trialMedianDistributionsMilliseconds;
  const mvp = history?.mvp;
  const v1 = history?.v1;
  bars('stage-chart', [
    ['MVP inject', mvp?.injectMs], ['MVP clear', mvp?.clearMs],
    ['V1 inject', v1?.injectMs], ['V1 clear', v1?.clearMs],
  ], seconds);
  table('comparison-rows', [
    ['MVP', 'Historical · command to MQTT', seconds(mvp?.injectMs), seconds(mvp?.clearMs)],
    ['V1', 'Historical · command to MQTT', seconds(v1?.injectMs), seconds(v1?.clearMs)],
    ['V1', 'Historical · command to Ditto observation', seconds(v1?.twinInjectMs), seconds(v1?.twinClearMs)],
    ['V2', summary?.scope === 'SYNTHETIC_CHECK' ? 'Synthetic · ground truth to source'
      : summary ? 'Live CARLA capture · ground truth to source' : 'Joined CARLA measurement pending',
    summary ? seconds(median(v2Timings?.groundTruthToFaultSourceMs)) : pending,
    summary ? seconds(median(v2Timings?.groundTruthClearToRecoveredSourceMs)) : pending],
  ], ['Measurement boundary', 'Inject or detection', 'Clear or recovery']);
}

function renderLegacy() {
  const experiments = legacyRows();
  text('legacy-status', experiments.length ? `Historical · ${legacy.source ?? 'publication-interval experiment fixture'}`
    : 'Historical experiment records unavailable.');
  bars('legacy-latency-chart', experiments.map(run => [`${run.intervalSeconds} s`, run.averageLatencyMs]), formatLegacyLatency);
  bars('legacy-throughput-chart', experiments.map(run => [`${run.intervalSeconds} s`, run.throughputMessagesPerSecond]), formatLegacyThroughput);
  table('experiment-table-body', experiments.map(run => [
    `${run.intervalSeconds} s`, run.messageCount, fmt(run.averageLatencyMs, formatLatencyTable),
    fmt(run.p95LatencyMs, formatLatencyTable), fmt(run.throughputMessagesPerSecond, formatThroughputTable),
    fmt(run.successRatePercent, formatSuccessRate),
  ]), ['Messages', 'Average', 'P95', 'Throughput', 'Success']);
  for (const key of ['backend', 'python']) {
    const test = legacy?.testSummary?.[key];
    const known = Number.isSafeInteger(test?.passed) && Number.isSafeInteger(test?.total);
    text(`${key}-test-count`, known ? `${test.passed}/${test.total}` : unknown);
    text(`${key}-test-note`, known ? test.verified === true ? 'Verified in source run' : 'Unverified in source fixture' : '');
  }
}

const formatLegacyLatency = value => fmt(value, formatLatencyCard);
const formatLegacyThroughput = value => fmt(value, formatThroughputCard);

function render() {
  const stage = stageSelect.value;
  const v2 = stage === 'v2';
  const experiment = stage === 'v1' ? legacyRows().find(run => String(run.intervalSeconds) === runSelect.value) : null;
  const trial = v2 ? summary?.trials.find(trial => trial.id === runSelect.value) : null;
  const campaign = history?.[stage];
  const timings = trial?.timingsMilliseconds;
  const hasEvidence = v2 ? Boolean(trial) : Boolean(campaign || experiment);
  const boundary = coverageSelect.value;
  const match = coverage(trial?.stages[boundary]);

  text('measurement-provenance', loading ? 'Loading evidence' : v2
    ? summary?.scope === 'SYNTHETIC_CHECK' ? 'Synthetic verification'
      : summary ? 'Live CARLA capture · recorded' : 'V2 measurements pending'
    : hasEvidence ? 'Historical evidence' : 'Historical evidence unavailable');
  text('measurement-status', loading ? 'Loading measurement sources…' : v2
    ? summaryError ? 'Configured V2 measurement summary unavailable or invalid.'
      : trial ? 'V2 acceptance collector output.' : 'Joined V2 measurements pending.'
    : hasEvidence ? 'Recorded runs with distinct measurement boundaries.' : 'Historical source unavailable.');
  text('perf-source', v2 ? (trial ? 'V2 acceptance measurement collector' : pending)
    : experiment ? legacy.source : campaign?.evidence);
  text('measurement-sha', v2 ? summary?.implementationSha : null);
  text('clock-uncertainty', v2 ? fmt(summary?.clockUncertaintyMs, value => `${value} ms`) : null);
  const evidencePath = v2 ? measurementProcedure : experiment ? 'experiments/results/experiment-summary.csv'
    : campaign ? (stage === 'mvp' ? 'evidence/v1/mvp-timings-20261108T010116457743Z.csv'
      : 'evidence/v1/verification-20261115T024001Z/statistics.json') : null;
  el('evidence-link').href = evidencePath ? `${repoEvidence}/${evidencePath}` : stageEvidence;

  text('summary-avg-latency', formatLegacyLatency(experiment?.averageLatencyMs));
  text('summary-p95-latency', formatLegacyLatency(experiment?.p95LatencyMs));
  text('summary-throughput', formatLegacyThroughput(experiment?.throughputMessagesPerSecond));
  text('summary-success-rate', fmt(experiment?.successRatePercent, formatSuccessRate));
  text('summary-detection', v2 && !trial ? pending : seconds(median(timings?.groundTruthToFaultSourceMs)));
  text('summary-recovery', v2 && !trial ? pending : seconds(median(timings?.groundTruthClearToRecoveredSourceMs)));
  text('summary-coverage', v2 && !trial ? pending : percent(match));
  text('summary-timeouts', v2 ? (summary ? summary.trials.filter(run => run.status === 'TIMED_OUT').length : pending) : unknown);
  renderCoverage(trial, v2);

  text('run-status', trial ? [
    `${trial.id} · ${trial.status}`, trial.reason, `${trial.clockConflicts.length} clock conflicts excluded`,
  ].filter(Boolean).join(' · ') : experiment ? `Historical pipeline experiment · ${experiment.intervalSeconds} s publication interval`
    : v2 ? 'No V2 trial selected.' : 'Historical command-to-observation campaign.');
  const details = v2 ? timingRows.map(([key, title]) => [
    title, trial ? seconds(median(timings?.[key])) : pending, trial ? timings?.[key]?.n : null,
  ]) : experiment ? [
    ['Average latency', formatLegacyLatency(experiment.averageLatencyMs), experiment.messageCount],
    ['P95 latency', formatLegacyLatency(experiment.p95LatencyMs), experiment.messageCount],
    ['Throughput', formatLegacyThroughput(experiment.throughputMessagesPerSecond), experiment.messageCount],
    ['Success rate', fmt(experiment.successRatePercent, formatSuccessRate), experiment.messageCount],
  ] : [
    ['Command to observed MQTT fault (median)', seconds(campaign?.injectMs), campaign?.sampleCount],
    ['Command to observed MQTT recovery (median)', seconds(campaign?.clearMs), campaign?.sampleCount],
  ];
  table('run-rows', details, ['Result', 'Samples']);
  const observed = trial ? Object.entries(trial.resources).map(([target, usage]) => [
    target, percent(median(usage?.cpuPercent)), bytes(median(usage?.memoryBytes)), sampleCount(usage?.cpuPercent),
  ]) : [];
  const resource = stage === 'v1' ? campaign?.resource : null;
  if (resource) observed.push([
    'V1 Ditto connectivity container (historical)', percent(resource.cpuPercentMedian),
    `${resource.memoryMiBMin}–${resource.memoryMiBMax} MiB observed range`, resource.sampleCount,
  ]);
  table('resource-rows', observed.length ? observed : [
    ['No resource samples', v2 && !trial ? pending : unknown, v2 && !trial ? pending : unknown, unknown],
  ], ['CPU median', 'Memory', 'Samples']);
}

stageSelect.addEventListener('change', () => { selectRuns(); render(); void renderBeam(); });
runSelect.addEventListener('change', render);
coverageSelect.addEventListener('change', render);
selectRuns();
render();
void renderBeam();
const [legacyResult, historyResult, summaryResult] = await Promise.allSettled([
  api.getResults(), api.getHistorical(), api.getMeasurementSummary(),
]);
legacy = settledValue(legacyResult);
history = settledValue(historyResult);
summary = settledValue(summaryResult);
summaryError = summaryResult.status === 'rejected';
loading = false;
selectRuns();
renderComparison();
renderLegacy();
render();
