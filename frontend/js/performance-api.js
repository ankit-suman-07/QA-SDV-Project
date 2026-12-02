import { apiRequest } from './api-client.js';
import { validateBeamSummary } from './beam-summary.js';

export const coverageBoundaries = [
  ['companion', 'Companion MQTT'],
  ['health', 'Health MQTT'],
  ['twin', 'Confirmed Ditto writes'],
  ['api', 'API observations'],
  ['browser', 'Browser observations'],
];

export function coverage(stage, vehicleId) {
  const counts = vehicleId ? stage?.byVehicle?.[vehicleId] : stage;
  const { matchingUnique, eligibleSourceUnique } = counts ?? {};
  if (!Number.isSafeInteger(matchingUnique) || !Number.isSafeInteger(eligibleSourceUnique)
      || eligibleSourceUnique <= 0 || matchingUnique < 0 || matchingUnique > eligibleSourceUnique) return null;
  return 100 * matchingUnique / eligibleSourceUnique;
}

const object = value => value && typeof value === 'object' && !Array.isArray(value);
const outcomes = new Set(['PASS', 'FAILED', 'TIMED_OUT']);

export function validateMeasurementSummary(summary) {
  if (!summary || !['SYNTHETIC_CHECK', 'JOINED_CARLA'].includes(summary.scope)
      || typeof summary.implementationSha !== 'string' || !/^[0-9a-f]{40}$/.test(summary.implementationSha)
      || !Number.isFinite(summary.clockUncertaintyMs) || summary.clockUncertaintyMs < 0
      || !Array.isArray(summary.trials) || summary.trials.length < 1 || summary.trials.length > 20
      || !object(summary.trialMedianDistributionsMilliseconds) || !object(summary.trialOutcomes)) return null;
  const ids = new Set();
  for (const trial of summary.trials) {
    if (!object(trial) || typeof trial.id !== 'string' || !trial.id.trim() || ids.has(trial.id)
        || !outcomes.has(trial.status) || !object(trial.stages) || !object(trial.timingsMilliseconds)
        || !object(trial.resources) || !Array.isArray(trial.clockConflicts)) return null;
    ids.add(trial.id);
  }
  return summary;
}

export function createPerformanceApi(summaryUrl, beamUrl) {
  return {
    getResults: () => apiRequest('', 'mocks/performance.json', { allowOneRetry: false }),
    getHistorical: () => apiRequest('', 'mocks/performance-history.json', { allowOneRetry: false }),
    async getBeamSummary() {
      if (typeof beamUrl !== 'string' || !beamUrl.trim()) return null;
      const url = new URL(beamUrl, globalThis.location?.href ?? 'http://localhost/');
      if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) {
        throw new Error('Invalid Beam summary URL');
      }
      const value = validateBeamSummary(await apiRequest('', beamUrl.trim(), { allowOneRetry: false }));
      if (!value) throw new Error('Unsupported Beam summary');
      return value;
    },
    async getMeasurementSummary() {
      if (typeof summaryUrl !== 'string' || !summaryUrl.trim()) return null;
      const summary = validateMeasurementSummary(await apiRequest('', summaryUrl, { allowOneRetry: false }));
      if (!summary) throw new Error('Unsupported V2 measurement summary');
      return summary;
    },
  };
}
