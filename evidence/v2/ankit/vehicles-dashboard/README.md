# V2 Vehicles dashboard verification

- Date: 2026-12-01. Branch: `ankit/feature/v2-vehicles-ui`.
- Base: `52bebe38b626530223d74113e8bdc6735bb7a449` (origin/main).
- Selection and binding checkpoint: `bd20ef5379f328a50cfefc3ce478491ae8f8550b`.
- Responsive design checkpoint: `51bf83869359a99c8a02ae43de884e9816537293`.
- Final tested frontend revision, including the V1 chart compatibility fix: `f2a93c57416d158c61e90765e6486b00fe0cd368`.
- Tools: Node 24.22.3, Playwright Core 1.56.1, headless Google Chrome 158.0.8127.88 on Linux. Browser requests were intercepted using repository fixtures. V2 used a same-origin API base and enabled the preview label. The fixture clock was fixed at `2026-01-01T00:00:01.200Z`.

## Contract coverage

| UI | Input and behavior |
|---|---|
| Selector and roster | The existing three V2 IDs remain selectable before data arrives. The roster uses the Fleet snapshot and the detail view uses the selected vehicle endpoint. A request failure leaves prior values for that vehicle labeled as last known. |
| Telemetry | `telemetry.speedKmh` in km/h, `lidar.distanceMeters` in m when the sensor is valid, battery in %, coolant temperature in °C, and coolant and front-left tire pressure in kPa. Null, absent and nonnumeric values display Unknown. Zero displays with its unit. |
| Provenance | Per-signal `telemetry.provenance`, including explicit LiDAR provenance when the sensor is invalid. V1 fixture values remain confined to the existing mock mode. |
| Health and time | Health, availability, active faults, recovery, silence and LiDAR validity are independent. Source UTC, age, event ID, session, generation, sequence and frame use the observation fields. Recovery start uses its own UTC field. V2 freshness status comes from backend availability. V1 retains its source-age check and existing state and health endpoints. |
| Response isolation | Request versions discard obsolete responses, and the response identity must match the requested vehicle. Changing selection clears the previous vehicle's data before the next reply. |

## Commands and results

| Command | Result |
|---|---|
| `npm --prefix frontend test` | Exit 0. 12 passed. |
| `PLAYWRIGHT_MODULE=/tmp/sdv-vehicles-browser/node_modules/playwright-core/index.mjs VEHICLES_SCREENSHOTS=evidence/v2/ankit/vehicles-dashboard node frontend/tests/vehicles-browser.mjs` | Exit 0. Three vehicle options, zero and missing values, loading, stale, unavailable, recovery, disconnection, delayed and wrong-identity replies, deep link, selector focus, responsive overflow and legacy state/health and temperature plot. No uncaught page errors. |
| `PLAYWRIGHT_MODULE=/tmp/sdv-vehicles-browser/node_modules/playwright-core/index.mjs node frontend/tests/v2-fleet-browser.mjs` | Exit 0. Existing Fleet V2 and V1 browser smoke checks plus the selected-vehicle details link. |
| `git diff --check` | Exit 0. |

The new browser test first failed on the baseline because Vehicles offered only vehicle-001. A second regression check failed when the upgraded page lacked the V1 temperature plot, then passed once that plot was restored using distinct source samples. Chrome required execution outside the workspace sandbox after Crashpad's socket operation was denied. Playwright was installed from the local npm cache into /tmp.

## Screenshots

- [Desktop recovering, 1440 × 900 viewport](desktop-recovering.png)
- [Tablet recovering, 820 × 900 viewport](tablet-recovering.png)
- [Mobile recovering, 375 × 812 viewport](mobile-recovering.png)
- [Desktop unavailable, 1440 × 900 viewport](desktop-unavailable.png)

Applied [SDV Frontend Design v1.0.0](../../../../skills/sdv-frontend-design/SKILL.md) by mapping values to the API first and adapting the [Vehicles reference](../../../../frontend-design-sample/vehicles.png) with Fleet typography, navigation, palette and roster. The layout keeps the six metric cards on one desktop row, wraps to three or two columns on narrower screens, and stacks the roster and detail sections on mobile. Visual review used progressive refinement and explicit acceptance checks. The first screenshot exposed a misleading fixture age and desktop ISO timestamp wrapping. A fixed test clock and more room for the source-time field corrected both before recapture. The repository's TDD and customized verification skills guided the baseline failure and the focused proof. This is an invocation record for the existing customization, without a new original-versus-customized experiment.

## Limits

V2 currently has no persistence binding for battery, coolant temperature, coolant pressure or front-left tire pressure. Those cards show Unknown until the API supplies values. The individual state endpoint provides no evaluation timestamp, historical trends or fault timeline. The upgraded page uses observation and recovery timestamps and current faults. V1 still plots distinct recent temperature observations in the current page session. Joined CARLA, KUKSA, Velocitas, MQTT, Ditto and Spring Boot acceptance remains a separate live check. The screenshots represent intercepted HTTP fixture data.
