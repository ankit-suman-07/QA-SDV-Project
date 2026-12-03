# V2 Diagnostics dashboard verification

- Date: 2026-12-01. Branch: `ankit/feature/v2-diagnostics-ui`.
- Base: `481fb1f313905f8d12dbef6be22f751c600e2293` (origin/main, including Vehicles #84).
- Checkpoint 1, vehicle state and controls: `17efceb`.
- Checkpoint 2, protected native read adapters and tested backend: `383f875`.
- Checkpoint 3, responsive layout and tested frontend: `345a98faec45d47bfca708672ef1128ca2203c69`.

## Contract and layout

| Section | Authority and behavior |
|---|---|
| Fleet and target | V2 fleet counts and roster come from the fleet response. Selected details come from the individual state response. Availability, health, active faults, recovery and source silence retain independent meanings. Source age uses the original source UTC timestamp. Request versions and response identity prevent selection bleed-through. |
| Scenario and lifecycle controls | Existing authorized action POST and lookup. Inject and clear send LIDAR_OBSTRUCTION. Restart is confirmed for the selected target and carries no scenario. Polling correlates vehicle, action, action ID and trace ID. A timeout can leave the outcome unconfirmed. Action success and observed recovery have independent panels. |
| History | Existing selected-vehicle history endpoint. Retained data is labeled after a read failure. History shows request and update timestamps and both correlation IDs. |
| Native read panels | The existing protected health and faults routes call the configured native bindings. uProtocol presents envelope request and response IDs, health and source identity. OpenSOVD presents the returned DTCs, component, severity and source identity. Reads are explicit and discard replies after a selection change. Project fixture responses never populate the native result panels. |
| Compatibility | V2 is opt-in through `SDV_CONFIG.V2_API_BASE_URL`. Without it, the existing V1 page and cooling-scenario flow remain available at the same URL. |

Applied [SDV Frontend Design v1.0.0](../../../../skills/sdv-frontend-design/SKILL.md) using the [Diagnostics reference](../../../../frontend-design-sample/diagnostics.png). The Fleet and Vehicles typography, chips, roster, count cards and navigation establish the hierarchy. The action and recovery panels sit side by side on desktop and stack on mobile. The reference's sample timeline and countdown were omitted because the available responses contain no complete event timeline or measured recovery progress. Visual refinement after the first capture restored table semantics by placing chips inside the cells. A browser assertion now checks the desktop cell layout. TDD and the customized verification skill supplied the failing API-model expectations and focused proof. This is a record of the existing customization in use.

## Local configuration for native reads

Run the protected Spring action controller on the trusted integration host. Use the existing authorized gateway for browser traffic. The gateway must authenticate the caller, protect action writes, and supply the existing action-service authorization header on its upstream request. Serve the page with a same-origin `V2_API_BASE_URL` when using this deployment. The browser sends no service bearer. Direct uncredentialed calls to the protected endpoints receive HTTP 401.

Set these properties in private Spring configuration alongside the enabled action service, journal and token:

| Property | Value |
|---|---|
| `sdv.v2.actions.native-reads.rpc-executable` | Absolute path to the existing, host-compatible `vehicle-health-rpc` binary. Supply `SDV_DIAG_MQTT_URI`, `SDV_DIAG_MQTT_CA`, `SDV_DIAG_SECRET_DIR` and optionally `SDV_DIAG_DEADLINE_MS` to Spring's process environment. The secret directory should expose the three scoped RPC client secrets to the service account. Start the native responders using the [uProtocol runbook](../../../../docs/v2-uprotocol-health-rpc.md). |
| `sdv.v2.actions.native-reads.open-sovd-runtime` | Absolute path to the private runtime from the [OpenSOVD runbook](../../../../docs/v2-opensovd-faults.md). Spring reads only the selected vehicle's `read-token` for the request. |
| `sdv.v2.actions.native-reads.open-sovd-port` | Port of the existing OpenSOVD HTTP adapter bound to `127.0.0.1`. |

Each native binding is independently enabled by its settings. A configured binding failure returns an error and does not fall back to a fixture. Unconfigured reads keep the existing fixture behavior when a fixture provider is explicitly configured, otherwise they return unavailable.

## Verification

| Boundary | Command and result |
|---|---|
| Frontend unit | `npm --prefix frontend test` · exit 0, 14 passed. New regressions first failed on unsupported DISPATCHING and missing read adapter methods. |
| Spring with process and local HTTP substitutes | From `backend/`, `JAVA_HOME=/home/ankitsuman/.local/share/qa-sdv-v1/runtime/jdk21 bash mvnw -o -q -Dtest=V2NativeReadHttpTest,V2ActionHttpTest,V2ActionTrackerTest test` · exit 0, 9 passed. Covers authorization before provider access, scoped bearer forwarding, selected-vehicle identity rejection, native timeout mapping and existing action/fixture routes. First sandbox attempt could not open the test loopback socket. |
| Browser with intercepted HTTP | Set `PLAYWRIGHT_MODULE` to an installed Playwright Core entry point. Run `DIAGNOSTICS_SCREENSHOTS=evidence/v2/ankit/diagnostics-dashboard node frontend/tests/v2-diagnostics-browser.mjs`, `node frontend/tests/v2-fleet-browser.mjs` and `node frontend/tests/vehicles-browser.mjs` · all exit 0. Chrome 158.0.8127.88, Playwright Core 1.56.1, Node 24.22.3. Diagnostics covers selected commands and history, timeout and failed actions, clear success during recovery, restart confirmation, native read timeout/unavailability, mismatched and late replies, fixture labeling, V1 dispatch, and responsive overflow. |
| Native components | Reused prior [uProtocol evidence](../uprotocol-integration/README.md) and [OpenSOVD evidence](../opensovd-integration/README.md) for the unchanged native service contracts. The browser reused a recorded OpenSOVD response over an intercepted route. The new Spring-to-native bindings were verified with substitutes. |
| Joined live E2E | Pending a configured authorized gateway, native services, and the joined CARLA-backed V2 run. |

`git diff --check origin/main...HEAD` passed. Screenshots show the development preview at [desktop recovering](desktop-recovering.png), [desktop unavailable](desktop-unavailable.png), [tablet timeout](tablet-timeout.png), and [mobile timeout](mobile-timeout.png).
