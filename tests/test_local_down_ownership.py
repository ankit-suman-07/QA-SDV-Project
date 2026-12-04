"""scripts/local-down.sh stops only what local-up.sh started in this checkout (review of #82).

The script runs from a copy in a temporary tree, against stub docker/pgrep/pkill that log
their arguments, so nothing real is stopped.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "local-down.sh"


def stub(bin_dir, name, body):
    path = bin_dir / name
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(0o755)


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "checkout"
    (root / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, root / "scripts" / "local-down.sh")
    run_dir = root / ".local-run"
    run_dir.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls"
    stub(bin_dir, "docker", f'echo "docker $*" >> "{log}"\n'
         'if [ "$1" = ps ]; then echo qa-sdv-carla-runner-someone-else; fi\nexit 0\n')
    stub(bin_dir, "pgrep", "exit 0\n")                         # CARLA is running
    stub(bin_dir, "pkill", f'echo "pkill $*" >> "{log}"\nexit 0\n')
    procs = []

    def run(*args):
        env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path / "home"),
               "V1_RUNTIME": str(tmp_path / "runtime")}
        result = subprocess.run(["bash", str(root / "scripts" / "local-down.sh"), *args],
                                capture_output=True, text=True, env=env, timeout=60)
        assert result.returncode == 0, result.stderr
        return log.read_text().splitlines() if log.exists() else []

    def spawn(command):
        proc = subprocess.Popen(["bash", "-c", command])
        procs.append(proc)
        return proc

    yield run_dir, run, spawn
    for proc in procs:
        proc.kill()


def calls_stopping(calls):
    return [c for c in calls if " stop" in c or c.startswith("pkill")]


def test_nothing_started_here_means_nothing_is_stopped(tree):
    _, run, _ = tree
    calls = run()
    assert calls_stopping(calls) == []          # no runner, compose project or CARLA stopped


def test_a_reused_pid_running_something_else_is_left_alone(tree):
    run_dir, run, spawn = tree
    other = spawn("sleep 30")
    (run_dir / "ingress.pid").write_text(f"{other.pid} ditto.v1 run\n")
    run()
    assert other.poll() is None                  # still running
    assert not (run_dir / "ingress.pid").exists()


def test_only_recorded_resources_are_stopped(tree):
    run_dir, run, spawn = tree
    ours = spawn("sleep 30; : ditto.v1 run")
    (run_dir / "ingress.pid").write_text(f"{ours.pid} ditto.v1 run\n")
    for marker in ("started-ditto", "started-edge", "started-carla"):
        (run_dir / marker).touch()
    (run_dir / "runner-container").write_text("qa-sdv-carla-runner-host.docker.internal-2000\n")
    calls = run()
    ours.wait(timeout=20)
    assert "docker stop -t 20 qa-sdv-carla-runner-host.docker.internal-2000" in calls
    assert not any("someone-else" in c for c in calls_stopping(calls))
    assert sum(" compose " in c and c.endswith(" stop") for c in calls) == 2
    assert "pkill -f CarlaUE4" in calls and not any("wineserver" in c for c in calls)
    assert not any((run_dir / m).exists() for m in ("started-ditto", "started-edge",
                                                    "started-carla", "runner-container"))


def test_keep_carla_leaves_a_carla_we_started_running(tree):
    run_dir, run, _ = tree
    (run_dir / "started-carla").touch()
    assert not any(c.startswith("pkill") for c in run("--keep-carla"))


def test_the_leftover_note_checks_the_host_level_owner_directory(tmp_path):
    root = tmp_path / "checkout"
    (root / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, root / "scripts" / "local-down.sh")
    (root / ".local-run").mkdir()
    owners = tmp_path / "host owners"                         # CARLA_OWNER_DIR, as run-fleet.sh uses it
    owners.mkdir()
    (owners / "world-42.owner").write_text("{}")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub(bin_dir, "docker", "exit 0\n")
    stub(bin_dir, "pgrep", "exit 1\n")
    result = subprocess.run(["bash", str(root / "scripts" / "local-down.sh")], capture_output=True,
                            text=True, timeout=60,
                            env={"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path / "home"),
                                 "CARLA_OWNER_DIR": str(owners), "V1_RUNTIME": str(tmp_path / "rt")})
    assert result.returncode == 0, result.stderr
    assert "world-42.owner" in result.stdout and str(owners) in result.stdout
