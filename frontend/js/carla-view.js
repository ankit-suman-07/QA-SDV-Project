// Demo only: CARLA controls through the demo gateway, not the backend action API.
//   view(vehicleId)                POST /carla/view/<id>   window camera follows the vehicle
//   fault(vehicleId, fault, action) POST /carla/fault/<id> SENSOR_FAILURE | SOURCE_PAUSE, INJECT | CLEAR
// Not diagnostic actions: they are not tracked in the backend's action history.
export function createCarlaView(baseUrl, fetchImpl = globalThis.fetch.bind(globalThis)) {
  const base = baseUrl.replace(/\/+$/, '');
  async function post(kind, vehicleId, body) {
    let response;
    try {
      response = await fetchImpl(`${base}/carla/${kind}/${encodeURIComponent(vehicleId)}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      });
    } catch (error) {
      throw new Error(`CARLA ${kind} failed (${error.message})`);
    }
    if (!response.ok) throw new Error(`CARLA ${kind} failed (HTTP ${response.status})`);
    return response.json();
  }
  return {
    view: vehicleId => post('view', vehicleId, {}),
    fault: (vehicleId, fault, action) => post('fault', vehicleId, { fault, action }),
  };
}
