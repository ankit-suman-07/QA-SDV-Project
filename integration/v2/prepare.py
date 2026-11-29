"""Generate the C5 launcher manifest and provision isolated Ditto identities."""

import argparse
import base64
import json
import os
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import (HTTPRedirectHandler, ProxyHandler, Request, build_opener)

# Keep the documented direct-script invocation usable from any working directory.
if __package__ in (None, "") and __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.v2_dev.contract import VEHICLES
from scripts.v2_dev.observation_mapping import manifest_sessions
WRITER = "c5-ditto"
READER = "c5-backend"


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def validate_sessions(sessions):
    if type(sessions) is not dict or sessions.keys() != set(VEHICLES):
        raise ValueError("Expected all three registered vehicle IDs")
    for entry in sessions.values():
        if type(entry) is not dict or entry.keys() != {"sessionId", "sessionGeneration"}:
            raise ValueError("Expected only sessionId and sessionGeneration")
        session = entry["sessionId"]
        if (type(session) is not str or not session or session.strip() != session
                or any(0xD800 <= ord(c) <= 0xDFFF for c in session)):
            raise ValueError("Expected a nonblank, unpadded Unicode session ID")
        if type(entry["sessionGeneration"]) is not int or entry["sessionGeneration"] != 1:
            raise ValueError("Initial C5 requires integer generation 1")
    if len(json.dumps(sessions, ensure_ascii=False).encode()) > 65536:
        raise ValueError("Session manifest exceeds the C5 size limit")
    return sessions


def sessions_from_carla(manifest):
    if not isinstance(manifest, dict) or manifest.get("provenance") != "CARLA":
        raise ValueError("Expected a live CARLA manifest")
    return validate_sessions({
        vehicle: {"sessionId": session_id, "sessionGeneration": generation}
        for vehicle, (generation, session_id) in manifest_sessions(manifest).items()
    })


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def ditto_request(port, password, user=WRITER):
    if not 1024 <= port <= 65535 or port == 8080:
        raise ValueError("Use a dedicated, unprivileged loopback port")
    opener = build_opener(ProxyHandler({}), NoRedirect())
    authorization = base64.b64encode(f"{user}:{password}".encode()).decode()

    def request(method, path, *, payload=None, conditions=None):
        headers = {"Authorization": f"Basic {authorization}", **(conditions or {})}
        data = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload).encode()
        request = Request(f"http://127.0.0.1:{port}/api/2/{path}", data,
                          headers=headers, method=method)
        try:
            with opener.open(request, timeout=10) as response:
                return response.status, response.headers, response.read(1048577)
        except HTTPError as error:
            with error:
                return error.code, error.headers, b""

    return request


def entry(user, resources):
    return {
        "importable": "never",
        "subjects": {f"nginx:{user}": {"type": "isolated V2 integration user"}},
        "resources": {name: {"grant": grants, "revoke": []}
                      for name, grants in resources.items()},
    }


def provision(request):
    create = {"If-None-Match": "*"}
    resources = []
    for vehicle in VEHICLES:
        policy_id = f"sdv:{vehicle}-c5-policy"
        policy = {
            "entries": {
                "writer": entry(WRITER, {"thing:/": ["READ", "WRITE"], "policy:/": ["READ", "WRITE"]}),
                "backend": entry(READER, {"thing:/": ["READ"]}),
            },
        }
        thing = {"thingId": f"sdv:{vehicle}", "policyId": policy_id,
                 "attributes": {"vehicleId": vehicle}}
        resources += [(f"policies/{policy_id}", policy), (f"things/sdv:{vehicle}", thing)]
    for path, _ in resources:
        status, _, _ = request("GET", path)
        if status != 404:
            raise RuntimeError(f"Expected absent {path}, got HTTP {status}")
    for path, payload in resources:
        status, _, _ = request("PUT", path, payload=payload, conditions=create)
        if status != 201:
            raise RuntimeError(f"Creation failed for {path}: HTTP {status}")
        status, _, raw = request("GET", path)
        if status != 200:
            raise RuntimeError(f"Readback failed for {path}: HTTP {status}")
        value = json.loads(raw)
        if (any(value.get(key) != expected for key, expected in payload.items())
                or value.get("features")):
            raise RuntimeError(f"Unexpected initial state for {path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    manifest = commands.add_parser("manifest")
    manifest.add_argument("carla_manifest", type=Path)
    manifest.add_argument("destination", type=Path)
    manifest.add_argument("--approval-reference", required=True)
    ditto = commands.add_parser("provision-ditto")
    ditto.add_argument("--port", type=int, default=18084)
    args = parser.parse_args()
    if args.command == "manifest":
        if not args.approval_reference.strip():
            parser.error("Supply a recorded run approval")
        source = json.loads(args.carla_manifest.read_text(), object_pairs_hook=unique_object)
        sessions = sessions_from_carla(source)
        with args.destination.open("x", encoding="utf-8") as output:
            json.dump(sessions, output, indent=2, ensure_ascii=False)
            output.write("\n")
    else:
        provision(ditto_request(args.port, os.environ["SDV_DITTO_PASSWORD"]))
        print("Provisioned and read back three fresh Things and policies")


if __name__ == "__main__":
    main()
