"""local-up.sh records a Compose project it starts before `up`, so a start that fails
halfway is still stopped by local-down.sh (review of #82). Stub docker; copied script."""

import os
import shutil
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "local-up.sh"


def stub(path, body):
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(0o755)


def test_a_compose_up_that_fails_halfway_still_records_the_project(tmp_path):
    root = tmp_path / "checkout"
    (root / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, root / "scripts" / "local-up.sh")
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    (runtime / "ditto-local.yaml").write_text("services: {}\n")
    java = tmp_path / "java"
    (java / "bin").mkdir(parents=True)
    stub(java / "bin" / "java", "exit 0\n")
    env_file = tmp_path / ".env.local"
    env_file.write_text("SDV_DITTO_USERNAME=u\nSDV_DITTO_PASSWORD=p\n")
    env_file.chmod(0o600)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    # docker info succeeds, nothing is running (ps -q empty), and `up` fails partway.
    stub(bin_dir / "docker", 'case " $* " in *" up "*) exit 1 ;; esac\nexit 0\n')
    result = subprocess.run(
        ["bash", str(root / "scripts" / "local-up.sh"), "--no-carla"], capture_output=True, text=True,
        timeout=60, env={"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path / "home"),
                         "LOCAL_ENV_FILE": str(env_file), "V1_RUNTIME": str(runtime),
                         "V1_PYTHON": "/bin/sh", "V1_JAVA_HOME": str(java)})
    assert result.returncode != 0                                # the start failed
    assert (root / ".local-run" / "started-ditto").exists()     # but the project is recorded
