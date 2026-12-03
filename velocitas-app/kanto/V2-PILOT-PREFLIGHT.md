# V2 Kanto pilot preflight

Prepared December 2, 2026 on main `f52271e72a21b844b333adae697af0ea92bb228d`.

The pilot uses `vehicle-002`, which is registered in the V2 contract and has a
dedicated producer ACL. It also reuses the vehicle identity exercised in the
historical V1 Kanto pilot. This selection is for static planning. Confirm the
actual pilot vehicle with the integration owners before any deployment.

The default Velocitas Docker command, `python3 src/main.py`, runs the V1 app.
The V2 acceptance image must instead already start the repository-root
`python -m scripts.v2_dev.c5_acceptance producer` launcher with the required
code and dependencies. No suitable approved image digest or Kanto-specific
V2 runtime binding was established here. The producer consumes the adapter's
per-vehicle MQTT observation companion after the corresponding KUKSA writes.
The KUKSA address in this plan belongs to the adapter handoff, not a direct
KUKSA connection configured on the producer.

## Offline use

Copy [v2-pilot-config.example.json](v2-pilot-config.example.json) to a private
location and fill in reviewed bindings. Use a separate **bare** vehicle-keyed
session map for `--sessions`, as required by the C5 launcher. The checked-in
synthetic test fixture wraps that map under `sessions`. Its IDs are for tests.
Run from the repository root:

```sh
python -B velocitas-app/kanto/v2_pilot_preflight.py --config "$PILOT_CONFIG" --sessions "$APPROVED_SESSIONS"
python -B -m pytest -p no:cacheprovider -q velocitas-app/app/tests/test_v2_kanto_preflight.py velocitas-app/app/tests/test_kanto_pilot.py velocitas-app/app/tests/test_kanto_deployment.py
```

The checked-in template intentionally fails until the required bindings are
supplied. A valid static plan prints a descriptor candidate and separate
binding references. Every plan reports `deploymentReady: false`. The output
envelope is an offline review artifact. The validator never resolves DNS,
starts a process, reads credentials, mounts files, or opens an outbox. Its
ownership checks validate declarations and cannot attest live publisher
state. Write any populated plan outside Git.

## Prerequisites for the joint run

- **Bayan:** Verify the V2 image digest and actual launcher on the selected
  Linux Kanto host. Confirm supported CA and authorization-map mounts, runtime
  password injection from the approved secret reference, and the persistent
  per-vehicle outbox binding. Verify the selected Docker producer is inactive
  before Kanto starts. Keep peers on their existing routes. Preserve the
  approved session and its outbox across managed restarts.
- **Ankit:** Supply the session approval and distinct generation-1 vehicle
  mappings, adapter-to-KUKSA endpoints, broker TLS trust and per-vehicle
  credentials, scoped Ditto configuration, and any approved tunnel. The
  checked-in loopback broker example is insufficient for a remote host.
- **Emmanuel:** Supply the real CARLA source, matching actor and LiDAR mapping,
  clock evidence, and targeted suppression/restoration with ground truth.

Use the [V2 acceptance runbook](../../scripts/v2_acceptance/README.md) to capture
fresh source, Kanto start/stop results, MQTT and real twin correlation, peer
continuity and independent upstream restoration. The existing V1 runtime
record is historical evidence for synthetic inputs. There is no new V2-05
acceptance evidence from this preflight.

## Static verification

Used the repository test-driven development and V2 Ankit
verification-before-completion guidance. The first test run failed to import
the new renderer before it existed. The next run exposed the fixture's
outer wrapper. Tests now use the bare session map required by the launcher.

The focused pytest command above exited 0 with **158 passed and 20 passing
subtests**, including the existing V1 Kanto suites. The synthetic V2 plan
passed. Tests rejected missing/unpinned images, an incorrect entrypoint,
missing endpoints or TLS/secret references, malformed ports, mismatched
vehicle/session identities, conflicting publisher declarations, reused
sessions, and placeholder bindings presented as approved.
