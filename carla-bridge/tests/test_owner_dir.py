"""World ownership is host-level: every checkout's run-fleet.sh uses the same owner dir.

Two clones or worktrees of the repo must compete for the same owner file, so the
directory cannot live inside the checkout (review of #76).
"""

import os
import shutil
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "run-fleet.sh"


def owner_dir(checkout, home, **extra):
    bridge = checkout / "carla-bridge"
    bridge.mkdir(parents=True)
    shutil.copy(SCRIPT, bridge / "run-fleet.sh")
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "PRINT_OWNER_DIR": "1", **extra}
    result = subprocess.run(["sh", str(bridge / "run-fleet.sh")], capture_output=True, text=True,
                            env=env, timeout=30)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def test_two_checkouts_share_one_owner_dir_outside_both(tmp_path):
    home = tmp_path / "home"
    a, b = owner_dir(tmp_path / "clone-a", home), owner_dir(tmp_path / "clone-b", home)
    assert a == b and a.startswith(str(home))
    assert "clone-a" not in a and "clone-b" not in b


def test_owner_dir_can_be_overridden(tmp_path):
    chosen = tmp_path / "shared-owners"
    assert owner_dir(tmp_path / "clone", tmp_path / "home", CARLA_OWNER_DIR=str(chosen)) == str(chosen)
