"""scripts/local-up.sh reads credentials from a private .env.local safely (--check-env)."""

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "local-up.sh"
GOOD = "SDV_DITTO_USERNAME=alice\nSDV_DITTO_PASSWORD=s3cret-pass\n"


def check(tmp_path, text, mode=0o600):
    env_file = tmp_path / ".env.local"
    env_file.write_text(text)
    env_file.chmod(mode)
    return subprocess.run(["bash", str(SCRIPT), "--check-env"], capture_output=True, text=True,
                          env={**os.environ, "LOCAL_ENV_FILE": str(env_file)}, timeout=30)


def test_valid_private_file_passes_and_values_are_never_printed(tmp_path):
    result = check(tmp_path, "# comment\n\n" + GOOD + "SDV_V1_FLEET_USERNAME=f\nSDV_V1_FLEET_PASSWORD=fp\n")
    assert result.returncode == 0, result.stderr
    assert "s3cret-pass" not in result.stdout + result.stderr


def test_missing_file_is_refused(tmp_path):
    result = subprocess.run(["bash", str(SCRIPT), "--check-env"], capture_output=True, text=True,
                            env={**os.environ, "LOCAL_ENV_FILE": str(tmp_path / "none")}, timeout=30)
    assert result.returncode != 0 and "not found" in result.stderr


@pytest.mark.parametrize("mode", [0o644, 0o640, 0o666])
def test_file_readable_by_others_is_refused(tmp_path, mode):
    result = check(tmp_path, GOOD, mode)
    assert result.returncode != 0 and "chmod 600" in result.stderr


@pytest.mark.parametrize("text, message", [
    (GOOD + "PATH=/tmp\n", "unknown key PATH"),
    ("SDV_DITTO_USERNAME=alice\n", "must be set"),
    (GOOD + "SDV_V1_FLEET_USERNAME=f\n", "together"),
    (GOOD + "not a pair\n", "not KEY=VALUE"),
])
def test_invalid_contents_are_refused(tmp_path, text, message):
    result = check(tmp_path, text)
    assert result.returncode != 0 and message in result.stderr
    assert "s3cret-pass" not in result.stderr


def test_values_are_data_not_code(tmp_path):
    marker = tmp_path / "pwned"
    result = check(tmp_path, f"SDV_DITTO_USERNAME=alice\nSDV_DITTO_PASSWORD=$(touch {marker})\n")
    assert result.returncode == 0 and not marker.exists()


def test_carla_only_needs_no_env_file(tmp_path):
    # --no-v1 --no-carla does nothing but must not demand credentials
    result = subprocess.run(["bash", str(SCRIPT), "--no-v1", "--no-carla"], capture_output=True,
                            text=True, timeout=60,
                            env={**os.environ, "LOCAL_ENV_FILE": str(tmp_path / "none")})
    assert result.returncode == 0, result.stderr
