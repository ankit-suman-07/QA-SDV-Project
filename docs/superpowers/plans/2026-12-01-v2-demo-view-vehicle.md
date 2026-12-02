# V2 demo View vehicle button Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A dashboard button that makes CARLA's window camera follow the selected vehicle.

**Architecture:** CARLA provider route → runner camera target; demo gateway forwards a same-origin POST; dashboard button shown only when the demo config enables it.

**Tech Stack:** Python 3 stdlib (runner, gateway, pytest), browser ES modules (node --test).

**Spec:** docs/superpowers/specs/2026-12-01-v2-demo-view-vehicle-design.md

## Global Constraints

- Demo-only feature (labelled as such); no change to backend, contracts or ground truth.
- Gateway keeps loopback binding, same-origin, JSON content-type and 64 KiB checks.

## Review Focus

- Cross-origin POST to `/carla/view/...` must get 403 (same as `/api/*`).
- Unknown vehicle id (`vehicle-004`, `../`) must get 404, never a request elsewhere.
- CARLA provider down: gateway returns 502, dashboard shows the error.
- View on a provider must not change `active`, pending changes or records.
- Button absent when `CARLA_VIEW_URL` is unset.

### Task 1: CARLA view route

**Files:** `carla-bridge/src/scenario_control.py`, `carla-bridge/src/scenario_provider.py`, `carla-bridge/src/fleet_runner.py`; tests in `carla-bridge/tests/`.

- [ ] Tests: `test_view_request_is_taken_once` (`request_view()` then `take_view()` → True, then False; `active()` unchanged); `test_provider_view_route_returns_202` (POST `/api/v1/view` → 202 `{"vehicleId","view":"requested"}`, and `take_view()` True); `test_provider_other_post_paths_still_404`.
- [ ] Run, see them fail; implement; run carla-bridge tests.
- [ ] Runner: before each tick, for each control with `take_view()`, set `scenario_world.last_target = vid`.

### Task 2: Gateway route

**Files:** `scripts/v2_e2e_gateway.py`, `tests/test_v2_e2e_gateway.py`.

- [ ] Tests: `view_target("/carla/view/vehicle-002")` → `http://127.0.0.1:8192/api/v1/view`; `vehicle-004` / traversal → None; cross-origin POST to the view path → 403.
- [ ] Implement `view_target(path, base_port=8190)`; `do_POST` routes `/carla/view/` through the same checks.

### Task 3: Dashboard button

**Files:** `frontend/js/carla-view.js` (new), `frontend/js/config.js`, `frontend/js/fleet-dashboard.js`, `frontend/index.html`, `frontend/tests/carla-view.test.js`, `scripts/v2-e2e-up.sh`.

- [ ] Tests: `createCarlaView(base, fetch).view('vehicle-002')` POSTs `${base}/carla/view/vehicle-002` with JSON `{}`; non-2xx rejects with the server's error.
- [ ] Button `#view-vehicle` hidden unless `CONFIG.CARLA_VIEW_URL`; up.sh sets `CARLA_VIEW_URL`.

### Task 4: Live check, review, evidence

- [ ] Run demo, click View vehicle for each vehicle in the in-app browser, confirm in CARLA; stop demo and close CARLA.
- [ ] qa-sdv-reviewer; evidence README updated; commit (user pushes).
