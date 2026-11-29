"""Explicit loopback transport for a single disposable C5 probe Thing."""

from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import UUID

from ditto.mqtt_ingress import EventError, V2_VEHICLES, decode_json, encode_json
from ditto.v1_writer import DittoError


class ProbeThingTransport:
    """Route the adapter's fixed logical Thing to one run-owned physical Thing.

    Provision the physical Thing create-only with a run-specific policy
    before using this transport. Requests keep their original auth, bodies,
    preconditions and status codes.
    """

    def __init__(self, *, base_url, vehicle_id, run_id, request):
        parsed = urlsplit(base_url)
        if (parsed.scheme not in ("http", "https")
                or parsed.hostname not in ("127.0.0.1", "::1")
                or parsed.port is None or parsed.path not in ("", "/")
                or parsed.username is not None or parsed.password is not None
                or parsed.query or parsed.fragment):
            raise ValueError("C5 probe requires an explicit loopback gateway origin and port")
        if vehicle_id not in V2_VEHICLES:
            raise ValueError("C5 probe requires an allowed application vehicle")
        if not isinstance(run_id, str) or UUID(hex=run_id, version=4).hex != run_id:
            raise ValueError("C5 probe requires a canonical UUID4 hex run ID")

        self.thing_id = f"sdv:c5-live-probe-{run_id}"
        self._logical_id = f"sdv:{vehicle_id}"
        base = base_url.rstrip("/") + "/api/2/things/"
        self._logical = base + self._logical_id
        self._physical = base + self.thing_id
        self._request = request
        self._routes = {
            ("GET", self._logical): "",
            ("GET", self._logical + "/features/v2/properties"): "/features/v2/properties",
            ("PUT", self._logical + "/features/v2"): "/features/v2",
            ("PUT", self._logical + "/features/v2/properties"): "/features/v2/properties",
        }

    def __call__(self, method, url, **kwargs):
        route = (method, url)
        if route not in self._routes or kwargs.get("allow_redirects") is not False:
            raise DittoError("C5_PROBE_TARGET_FORBIDDEN")
        suffix = self._routes[route]
        response = self._request(method, self._physical + suffix, **kwargs)
        if suffix or method != "GET" or response.status_code != 200:
            return response

        # Verify the real response target before adapting only its resource ID
        # for the adapter's existing logical identity check.
        try:
            thing = decode_json(response.content, max_bytes=1024 * 1024)
        except EventError as error:
            raise DittoError("INVALID_DITTO_JSON") from error
        if not isinstance(thing, dict) or thing.get("thingId") != self.thing_id:
            raise DittoError("TWIN_IDENTITY")
        return SimpleNamespace(
            status_code=response.status_code,
            content=encode_json(dict(thing, thingId=self._logical_id)),
            headers=response.headers,
        )
