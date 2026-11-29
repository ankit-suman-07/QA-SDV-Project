from copy import deepcopy
import json

import pytest

from ditto.mqtt_ingress import EventError
from ditto.v1_writer import DittoConfig, DittoError
from c5_probe_transport import ProbeThingTransport
from test_c5_ditto_store import C5HealthStore, DittoHTTP, TARGET, TOPIC, event_at, send


BASE = "http://127.0.0.1:28081"
RUN = "0d52248ae3514e1ab0e307bffbdadf99"


@pytest.fixture
def probe():
    http = DittoHTTP()
    transport = ProbeThingTransport(base_url=BASE, vehicle_id=TARGET, run_id=RUN, request=http)
    suffix = transport.thing_id.split(":", 1)[1]
    original = deepcopy(http.twins)
    http.twins[suffix] = dict(deepcopy(http.twins[TARGET]), thingId=transport.thing_id)
    http.revisions[suffix] = 0

    def verify_isolation():
        assert all(http.twins[vehicle] == original[vehicle] for vehicle in original)
        assert all(path.startswith(f"/api/2/things/{transport.thing_id}/")
                   or path == f"/api/2/things/{transport.thing_id}" for _, path, _ in http.calls)

    yield http, transport, suffix
    verify_isolation()


def adapter(request, *, sessions=None):
    return C5HealthStore(DittoConfig(BASE, "fixture", "fixture"),
                         initial_sessions=sessions or {TARGET: "session-1"},
                         max_observations=3, request=request)


def test_production_mapping_is_default_before_and_after_opt_in(probe):
    _, mapped, _ = probe
    for _ in range(2):
        http = DittoHTTP()
        send(adapter(http))
        assert http.calls[0][1] == f"/api/2/things/sdv:{TARGET}"
        assert http.twins[TARGET]["features"]["v2"]["properties"]["vehicleId"] == TARGET
        if _ == 0:
            send(adapter(mapped))


def test_disposable_target_keeps_application_identity_and_restart_retries(probe):
    http, mapped, suffix = probe
    first = send(adapter(mapped))
    assert send(adapter(mapped)) == first
    with pytest.raises(EventError, match="^EVENT_ID_CONFLICT$"):
        send(adapter(mapped), simulationSeconds=101)
    props = http.twins[suffix]["features"]["v2"]["properties"]
    assert props["vehicleId"] == first.envelope["vehicleId"] == TARGET
    assert props["_ingress"]["latest"]["fingerprint"] == first.sha256
    assert sum(method == "PUT" for method, _, _ in http.calls) == 1


def test_mapped_conditional_write_and_412_use_authoritative_etags(probe):
    http, mapped, suffix = probe
    send(adapter(mapped))
    http.before_put.append(lambda: (send(adapter(mapped), 1), 412)[1])
    send(adapter(mapped), 2)
    writes = [hdr for method, _, hdr in http.calls if method == "PUT"]
    assert writes[0]["If-None-Match"] == "*"
    assert [hdr["If-Match"] for hdr in writes[1:]] == [
        '"feature-revision-1"', '"feature-revision-1"', '"feature-revision-2"',
    ]
    assert http.twins[suffix]["features"]["v2"]["properties"]["_ingress"]["observationCount"] == 3


def test_unauthorized_and_unmapped_vehicles_make_no_request(probe):
    http, mapped, _ = probe
    writer = adapter(mapped, sessions={TARGET: "session-1", "vehicle-001": "session-1"})
    with pytest.raises(EventError, match="^UNKNOWN_VEHICLE$"):
        writer.persist_health("sdv/vehicle-004/v2/health",
                              json.dumps(event_at(0, vehicleId="vehicle-004")).encode())
    with pytest.raises(DittoError, match="^C5_PROBE_TARGET_FORBIDDEN$"):
        writer.persist_health("sdv/vehicle-001/v2/health",
                              json.dumps(event_at(0, vehicleId="vehicle-001")).encode())
    assert http.calls == []


@pytest.mark.parametrize("method,path,redirects", [
    ("PUT", "/api/2/things/sdv:vehicle-001/features/v2", False),
    ("PUT", f"/api/2/things/sdv:{TARGET}/attributes/vehicleId", False),
    ("GET", f"/api/2/things/sdv:{TARGET}", True),
    ("DELETE", f"/api/2/things/sdv:{TARGET}", False),
    ("GET", f"/api/2/things/sdv:{TARGET}?fields=features", False),
])
def test_transport_fails_closed_for_unexpected_routes(probe, method, path, redirects):
    http, mapped, _ = probe
    with pytest.raises(DittoError, match="^C5_PROBE_TARGET_FORBIDDEN$"):
        mapped(method, BASE + path, allow_redirects=redirects)
    assert http.calls == []


def test_mismatched_physical_response_identity_is_rejected():
    http = DittoHTTP()
    calls = []

    def wrong_identity(method, url, **kwargs):
        calls.append((method, url))
        return http.response(200, http.twins[TARGET])

    mapped = ProbeThingTransport(base_url=BASE, vehicle_id=TARGET, run_id=RUN, request=wrong_identity)
    with pytest.raises(DittoError, match="^TWIN_IDENTITY$"):
        send(adapter(mapped))
    assert calls == [("GET", f"{BASE}/api/2/things/{mapped.thing_id}")]


@pytest.mark.parametrize("changes", [
    {"base_url": "https://production.invalid:443"},
    {"base_url": "http://127.0.0.1"},
    {"base_url": BASE + "/proxy"},
    {"run_id": "vehicle-001"},
    {"vehicle_id": "vehicle-004"},
])
def test_probe_requires_explicit_safe_configuration(changes):
    options = dict(base_url=BASE, vehicle_id=TARGET, run_id=RUN, request=DittoHTTP())
    with pytest.raises(ValueError):
        ProbeThingTransport(**(options | changes))
