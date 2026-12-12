# Software-Defined Vehicle Health Monitoring and Diagnostic System

## Project overview

This platform shows operators which simulated vehicles are healthy, lets them trigger a fault on a selected vehicle, and tracks when that vehicle recovers. It grew from a single-vehicle prototype to a two-vehicle synthetic baseline and then to a live demo with three vehicles in CARLA.

[Prototype demo video](https://www.youtube.com/watch?v=7wSngiLC3co) · [Architecture](#architecture-and-components) · [Local quickstarts](#run-locally)

## See it in action

![Vehicles dashboard showing three vehicles and telemetry for the selected vehicle](docs/images/readme/vehicles-dashboard.png)

*Vehicles dashboard with speed and front LiDAR from CARLA alongside synthetic battery, coolant temperature, coolant pressure, and tire pressure readings.*

In **Diagnostics**, select a vehicle and inject a LiDAR obstruction. Watch that vehicle report a fault while the other two continue reporting their own health. Clear the obstruction, then watch incoming telemetry show recovery. The action history records command completion separately from the vehicle’s observed health and recovery.

### Fleet and Diagnostics preview

![Fleet overview and Diagnostics screens shown side by side](docs/images/readme/fleet-diagnostics-preview.png)

*Fixture-based development preview of the Fleet and Diagnostics views.*

## Team and contributions

| Contributor | Ownership |
|---|---|
| Ankit Suman | Led backend integration and verification, authored Spring Boot APIs and fleet aggregation, developed the dashboard and the observation-to-KUKSA adapter, and coordinated interface contracts, CI, and cross-component integration. |
| Bayan | Owned Velocitas health and recovery logic, individual digital twins and history, native diagnostics, and coordinated Kanto validation. |
| Emmanuel | Owned CARLA vehicles and front LiDAR, observation extraction, fault scenarios, and replay inputs. Ran the joined CARLA demo and recorded runtime evidence. |

[Task ownership and acceptance criteria](docs/13-FINAL-phase-v2-tasks-and-acceptance.md) · [Historical contributor attribution](https://github.com/ankit-suman-07/QA-SDV-Project/blob/e406e36bc38ad6f7abe3e6b5a450e33e3d4643c3/README.md)

## Architecture and components

![Monochrome architecture diagram of the vehicle telemetry, digital twin, and dashboard pipeline](docs/images/readme/architecture.png)

*“CARLA ×3” means three vehicles in the simulation.*

An adapter publishes vehicle observations to per-vehicle KUKSA brokers. Velocitas evaluates health and sends events over MQTT. Ingress validates and persists those events to individual Ditto twins. Spring Boot derives the fleet view from those twins, serves the dashboard, and routes targeted commands back to the selected vehicle’s scenario provider.

| Purpose | Components |
|---|---|
| Simulation and signals | CARLA, synthetic providers, and Eclipse KUKSA |
| Health and event delivery | Eclipse Velocitas, Eclipse Mosquitto, and Python ingress |
| Digital twins and operator controls | Eclipse Ditto, Spring Boot REST APIs, and the browser dashboard |
| Diagnostic reads, lifecycle, and offline analysis | Eclipse uProtocol, Eclipse OpenSOVD, Eclipse Kanto, and Apache Beam |

[Architecture details](docs/09-architecture-diagrams.md) · [V2 interface contracts](docs/v2-interface-contracts.md)

## Run locally

### CARLA-free quickstart with synthetic input

Use Linux with Bash, Docker access, Docker Compose v2 with support for `!override`, JDK 21, and either uv or Python 3.12 with venv. The launcher also uses Git, curl, OpenSSL, `realpath`, and `flock`. Keep the loopback ports listed in the runbook free. First startup may download dependencies, images, or the pinned Ditto 3.8.4 source.

Start from the repository root:

```bash
./run-v2-demo.sh
```

Open [http://localhost:3000/](http://localhost:3000/) after the readiness checks finish. Fleet and Vehicles show three vehicles with synthetic telemetry flowing through the running services. Diagnostics includes the startup inject/clear history, and Performance & Testing shows the run’s Beam summary. Native diagnostic reads require separately prepared services.

Stop the demo from the same checkout:

```bash
./run-v2-demo.sh --stop
```

[Synthetic demo runbook, ports, and scenario commands](scripts/v2_synthetic_demo/README.md) · [General local setup](docs/local-setup.md)

### CARLA quickstart on a prepared host

![Chase camera following one vehicle through a CARLA town](docs/images/readme/carla-chase-view.jpeg)

*Chase view of one vehicle in the three-vehicle CARLA simulation.*

Use a separate checkout of `emmanuel/integration/v2-e2e-demo` at the recorded compatible revision `d1065698ce7aa969c25fd34297975d3ea5083bda`. The launchers live on that revision. They expect a prepared macOS host with Docker Desktop, CARLA 0.9.15 under Wine (Sikarugir), JDK 21, a Python 3.12 environment with the MQTT dependencies, and Ditto 3.8.4 source. The recorded run used an Apple M5 with 16 GiB RAM and 7.7 GiB allocated to Docker.

From the prepared checkout, start the demo:

```bash
bash scripts/v2-e2e-up.sh
```

Open [http://localhost:3000/](http://localhost:3000/) to see the three CARLA-backed vehicles and use Diagnostics to inject and clear a LiDAR obstruction. To stop the demo, run:

```bash
bash scripts/v2-e2e-down.sh
```

[CARLA demo runbook at the recorded revision](https://github.com/ankit-suman-07/QA-SDV-Project/blob/d1065698ce7aa969c25fd34297975d3ea5083bda/evidence/v2/emmanuel/e2e-demo/README.md) · [V2 integration runbook](integration/v2/README.md)

## Verification and limitations

- **Recorded CARLA demo.** Three vehicles supplied live speed and LiDAR, with 5 Hz forwarding and 12 of 15 scenario trials passing. Formal 10 Hz acceptance remains open. The joined run had no native diagnostic or Kanto services, and Beam rejected the CARLA capture. [CARLA runtime evidence](evidence/v2/emmanuel/final-runtime-acceptance/README.md)
- **Synthetic-input runs.** The CARLA-free rehearsal exercised the running KUKSA, Velocitas, MQTT, Ditto, and Spring Boot pipeline with generated observations. [Synthetic rehearsal evidence](evidence/v2/ankit/synthetic-demo/README.md)
- **Fixture previews.** The Fleet and Diagnostics collage uses prepared data to illustrate the interface. The linked runtime records cover live behavior.

[CI and verification records](report_items/verification/README.md) · [Evidence index](evidence/README.md) · [Source of truth](docs/SOURCE-OF-TRUTH.md) · [License](LICENSE)
