import { apiRequest } from './api-client.js';

export function createV2FleetApi(baseUrl) {
  const request = (path, options) => apiRequest(baseUrl.replace(/\/+$/, ''), `/api/v2${path}`, options);
  const actions = '/diagnostics/actions';
  const diagnosticRead = (id, resource) => request(
    `/diagnostics/vehicles/${encodeURIComponent(id)}/${resource}`, { allowOneRetry: false });
  return {
    getFleet: () => request('/fleet'),
    getState: id => request(`/vehicles/${encodeURIComponent(id)}/state`),
    submitAction: body => request(actions, { method: 'POST', body, timeoutMs: 6000 }),
    getAction: id => request(`${actions}/${encodeURIComponent(id)}`, { allowOneRetry: false }),
    getHistory: id => diagnosticRead(id, 'actions'),
    getDiagnosticHealth: id => diagnosticRead(id, 'health'),
    getDiagnosticFaults: id => diagnosticRead(id, 'faults'),
  };
}
