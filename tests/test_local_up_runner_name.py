"""local-up.sh names the fleet runner container exactly as carla-bridge/run-fleet.sh does,
for the default world and for CARLA_HOST/CARLA_PORT overrides (review of #82)."""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def runner_name(**env):
    result = subprocess.run(["bash", str(ROOT / "scripts" / "local-up.sh"), "--print-runner-name"],
                            capture_output=True, text=True, timeout=30,
                            env={"PATH": os.environ["PATH"], "HOME": os.environ["HOME"], **env})
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


@pytest.mark.parametrize("env,expected", [
    ({}, "qa-sdv-carla-runner-host.docker.internal-2000"),
    ({"CARLA_HOST": "192.168.65.254", "CARLA_PORT": "3000"}, "qa-sdv-carla-runner-192.168.65.254-3000"),
    ({"CARLA_HOST": "my host"}, "qa-sdv-carla-runner-my_host-2000"),
])
def test_runner_name_matches_run_fleet(env, expected):
    assert runner_name(**env) == expected
    source = (ROOT / "carla-bridge" / "run-fleet.sh").read_text()
    assert "qa-sdv-carla-runner-$(printf '%s' \"${WORLD}\" | tr -c 'A-Za-z0-9.-' '_')" in source
    assert 'WORLD="${CARLA_HOST:-host.docker.internal}-${CARLA_PORT:-2000}"' in source
