# V2 demo: "View vehicle" button (design, approved 2026-12-01)

Demo-only feature on `emmanuel/integration/v2-e2e-demo` (merges after #76/#80/#81/#82;
hidden unless the demo config enables it; not in any contract).

## Intent

While presenting, the person at the dashboard picks a vehicle and wants CARLA's
window to show that car. Today the camera (`SPECTATOR=auto`) moves only when a
vehicle receives an inject or clear.

## Goals / non-goals

- Goal: a **View vehicle** button on the V2 dashboard; clicking it makes CARLA's
  window camera follow the selected vehicle from the next tick (~0.1 s).
- The camera keeps following that vehicle until another View or an inject/clear.
- Non-goal: any change to vehicles, the world, ground truth, health, or Ankit's
  backend action API. Viewing is not a diagnostic action and is not recorded as one.
- Anti-goal: the button appearing in normal (non-demo) dashboard builds.

## Approaches

1. **Button + CARLA view route + gateway route (chosen).** Small, demo-only, no
   contract change.
2. Camera follows the dashboard selection automatically: rejected, the user asked
   for an explicit button.
3. Route through the backend action API: rejected, it would change Ankit's contract
   for a demo-only feature.

## Design

- **CARLA runner (Emmanuel):** each provider port (8191–8193) accepts
  `POST /api/v1/view` (no body needed). `ScenarioControl.request_view()` records the
  request; the runner loop calls `take_view()` before each tick and sets the
  camera target to that vehicle. Reply `202 {"vehicleId": ..., "view": "requested"}`.
- **Demo gateway (Emmanuel):** `POST /carla/view/vehicle-00N` forwards to
  `http://127.0.0.1:819N/api/v1/view`, with the same same-origin, JSON content-type
  and body-size checks as `/api/*`. Unknown vehicles get 404.
- **Dashboard (Ankit's area, demo branch only, listed for his review):** a
  `View vehicle` button beside Inject/Clear, hidden unless
  `SDV_CONFIG.CARLA_VIEW_URL` is set (the demo's runtime copy sets it). It is
  enabled whenever a vehicle is selected (not blocked by an action in progress).
  Result text: "CARLA camera following vehicle-00N" or the error.

## Addendum 2026-12-01: dashboard fault buttons (approved)

Same pattern for the sensor-failure and source-pause cases, which the backend action
contract does not cover yet: `POST /api/v1/fault` on each provider, gateway route
`/carla/fault/vehicle-00N`, four buttons beside View vehicle. The config flag is
renamed `CARLA_DEMO_URL` (it was `CARLA_VIEW_URL` above). Faults map to the existing
timeline actions and are recorded with `trigger: "DASHBOARD"`.

## Left to the builder

Exact status wording and error mapping; test names.
