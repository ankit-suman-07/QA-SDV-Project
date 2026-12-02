import { V2_VEHICLES } from './v2-fleet-model.js';

const scopes = new Set(['SYNTHETIC_CHECK', 'RECORDED_MQTT']);
const episodeStates = new Set(['COMPLETED', 'LEFT_CENSORED', 'RIGHT_CENSORED', 'BOTH_CENSORED', 'GAP']);
export const beamEvidenceChannels = [
  ['health', 'Health MQTT'], ['healthReceipts', 'Health persistence receipts'],
  ['status', 'Status MQTT'], ['statusReadback', 'Status readback'],
  ['ingressDispositions', 'Ingress dispositions'],
];

const object = value => value && typeof value === 'object' && !Array.isArray(value);
const label = value => typeof value === 'string' && /^\S(?:.*\S)?$/u.test(value);
const count = value => Number.isSafeInteger(value) && value >= 0;
const number = value => Number.isFinite(value) && value >= 0;
const nullable = (value, validate) => value === null || validate(value);
const utc = value => typeof value === 'string'
  && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$/i.test(value)
  && value.endsWith('Z') && Number.isFinite(Date.parse(value));
const digest = (value, pattern) => typeof value === 'string' && pattern.test(value);
const countsByVehicle = value => object(value) && Object.keys(value).length === V2_VEHICLES.length
  && V2_VEHICLES.every(id => nullable(value[id], count));
const coverage = value => object(value) && value.expected === V2_VEHICLES.length
  && count(value.seen) && value.seen <= value.expected;

function episode(value) {
  return object(value) && V2_VEHICLES.includes(value.vehicleId) && label(value.sessionId)
    && Number.isSafeInteger(value.sessionGeneration) && value.sessionGeneration > 0
    && label(value.faultCode) && episodeStates.has(value.state)
    && ['onsetSourceTimestamp', 'completedSourceTimestamp'].every(key => nullable(value[key], utc))
    && ['observedDurationSeconds', 'confirmedDurationSeconds', 'clearToRecoverySeconds']
      .every(key => nullable(value[key], number));
}

export function validateBeamSummary(value) {
  if (!object(value) || value.schemaVersion !== '1.0.0' || !scopes.has(value.scope)
      || !label(value.runId) || !utc(value.windowStart) || !utc(value.windowEnd)
      || !digest(value.captureSha256, /^[0-9a-f]{64}$/)
      || !nullable(value.implementationSha, sha => digest(sha, /^[0-9a-f]{40}$/))
      || !number(value.captureDurationSeconds)) return null;
  if (!object(value.evidence) || !beamEvidenceChannels.every(([key]) =>
    ['CAPTURED', 'NOT_CAPTURED'].includes(value.evidence[key]))) return null;
  if (!['observedHealthByVehicle', 'confirmedHealthByVehicle'].every(key => countsByVehicle(value[key]))
      || !['observedVehicleCoverage', 'confirmedVehicleCoverage'].every(key => nullable(value[key], coverage))
      || !['observedUniqueHealth', 'confirmedUniqueHealth', 'observedUniqueStatus',
        'duplicateHealthDeliveries', 'duplicateStatusDeliveries', 'conflictingDeliveries',
        'ingressRejectedDeliveries'].every(key => nullable(value[key], count))
      || !['analyticsParserRejectedLines', 'analyticsValidationRejectedLines'].every(key => count(value[key]))
      || !['observedUniqueHealthPerSecond', 'acceptedUniqueHealthPerSecond']
        .every(key => nullable(value[key], number))) return null;
  if (!nullable(value.episodes, rows => Array.isArray(rows) && rows.every(episode))
      || !Array.isArray(value.limitations) || !value.limitations.every(label)) return null;
  return value;
}
