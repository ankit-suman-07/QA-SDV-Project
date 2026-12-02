"""run-fleet.sh passes a sessions file whose path has spaces as one docker argument.

On macOS the runtime lives under "~/Library/Application Support", and the unquoted
mount split there ("invalid reference format"). A stub docker records the argv.
"""

import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "run-fleet.sh"


def test_sessions_path_with_spaces_is_one_mount_argument(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    argv_log = tmp_path / "docker-argv"
    (bin_dir / "docker").write_text(
        "#!/bin/sh\n"
        f'if [ "$1" = run ]; then for a in "$@"; do printf "%s\\n" "$a"; done > "{argv_log}"; fi\n'
        "[ \"$1\" = container ] && exit 1\n"  # no runner container exists
        "exit 0\n")
    (bin_dir / "docker").chmod(0o755)
    sessions_dir = tmp_path / "Application Support" / "runtime"
    sessions_dir.mkdir(parents=True)
    sessions = sessions_dir / "sessions.json"
    sessions.write_text("{}")
    env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path / "home"),
           "SESSIONS_FILE": str(sessions), "RUNNER_STATE": str(tmp_path / "state")}
    result = subprocess.run(["sh", str(SCRIPT), str(tmp_path / "out")], capture_output=True,
                            text=True, env=env, timeout=60)
    assert argv_log.exists(), result.stderr
    args = argv_log.read_text().splitlines()
    assert f"{sessions}:/sessions.json:ro" in args
    assert args[args.index(f"{sessions}:/sessions.json:ro") - 1] == "-v"
