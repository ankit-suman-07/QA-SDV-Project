"""Provision a fresh private configuration for three isolated native providers."""

import argparse
import json
import os
from pathlib import Path
from secrets import token_hex
import shutil
import subprocess

from service import VEHICLES


def prepare(extracted_handoff, runtime, first_port):
    if not 1024 <= first_port <= 65530:
        raise ValueError("provide six consecutive unprivileged ports")
    runtime = runtime.resolve()
    tracked_parent = subprocess.run(
        ["git", "-C", str(runtime.parent), "rev-parse", "--is-inside-work-tree"],
        capture_output=True, check=False, text=True,
    )
    if tracked_parent.stdout.strip() == "true":
        raise ValueError("the runtime must be outside Git")
    if any(char in str(runtime) for char in "\r\n'"):
        raise ValueError("the runtime path contains unsupported characters")
    subprocess.run(["sha256sum", "--quiet", "-c", "SHA256SUMS.txt"],
                   check=True, cwd=extracted_handoff)
    runtime.mkdir(mode=0o700)
    data = runtime / "odx"
    shutil.copytree(extracted_handoff / "opensovd/runtime/odx", data)
    license_dir = extracted_handoff / "opensovd/upstream-reference"
    for filename in ("LICENSE", "NOTICE"):
        shutil.copyfile(license_dir / filename, data / filename)

    instance = "sdv-sovd-" + token_hex(6)
    routes = {}
    for index, vehicle in enumerate(VEHICLES):
        cda_port = first_port + 2 * index
        ecu_port = cda_port + 1
        routes[vehicle] = {"cda": cda_port, "ecu": ecu_port}
        directory = runtime / vehicle
        directory.mkdir()
        secret = token_hex(32)
        (directory / "read-token").write_text(token_hex(32) + "\n")
        (directory / "cda-secret").write_text(secret + "\n")
        auth = directory / "cda.env"
        auth.write_text("SDV_CDA_CLIENT_ID=sdv-diagnostic-bridge\n"
                        f"SDV_CDA_CLIENT_SECRET={secret}\n"
                        f"SDV_CDA_SIGNING_KEY={token_hex(32)}\n")
        (directory / "compose.env").write_text(
            f"COMPOSE_PROJECT_NAME={instance}-{vehicle[-3:]}\n"
            f"SDV_SOVD_UID={os.getuid()}\n"
            f"SDV_SOVD_GID={os.getgid()}\n"
            f"SDV_SOVD_CDA_PORT={cda_port}\n"
            f"SDV_SOVD_ECU_PORT={ecu_port}\n"
            f"SDV_SOVD_MDD_DIR='{data}'\n"
            f"SDV_SOVD_AUTH_FILE='{auth}'\n"
        )
    (runtime / "routes.json").write_text(json.dumps(routes, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--handoff", type=Path, required=True, help="locally extracted verified archive")
    parser.add_argument("--runtime", type=Path, required=True, help="fresh directory outside Git")
    parser.add_argument("--first-port", type=int, default=20100)
    args = parser.parse_args()
    os.umask(0o077)
    prepare(args.handoff.resolve(), args.runtime, args.first_port)


if __name__ == "__main__":
    main()
