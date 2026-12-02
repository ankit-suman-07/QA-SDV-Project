"""Test-first CLI output path collision checks on disposable synthetic inputs."""

import csv
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import pytest


BASELINE = Path(__file__).parent / "fixtures" / "v2" / "beam" / "three-vehicle-baseline"
OUTPUT_NAMES = ("summary.json", "summary.csv", "run-metadata.json", "analytics-details.json")


@pytest.fixture
def cli_files(tmp_path):
    inputs = {
        "manifest": tmp_path / "manifest.json",
        "capture": tmp_path / "capture.jsonl",
        "sidecar": tmp_path / "provenance.txt",
    }
    for name, fixture_name in (("manifest", "manifest.json"), ("capture", "capture.jsonl")):
        inputs[name].write_bytes((BASELINE / fixture_name).read_bytes())
    inputs["sidecar"].write_bytes(b"Synthetic CLI regression sidecar.\n")
    output = tmp_path / "out"
    output.mkdir()
    return inputs, output


def run_cli(cwd, inputs, output, overrides=None):
    paths = {**inputs, **(overrides or {})}
    sidecar_hash = hashlib.sha256(inputs["sidecar"].read_bytes()).hexdigest()
    repo_root = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    pythonpath = env.get("PYTHONPATH")
    env["PYTHONPATH"] = os.pathsep.join((str(repo_root), pythonpath)) if pythonpath else str(repo_root)
    return subprocess.run(
        [
            sys.executable, "-B", "-m", "analytics.beam.pipeline",
            "--manifest", str(paths["manifest"]),
            "--capture", str(paths["capture"]),
            "--output-dir", str(output),
            "--sidecar", "synthetic-provenance", str(paths["sidecar"]), sidecar_hash,
        ],
        cwd=cwd, env=env, capture_output=True, text=True, timeout=90, check=False,
    )


def artifact_hashes(paths):
    return {name: hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
            for name, path in paths.items()}


@pytest.mark.parametrize(("artifact", "filename", "alias"), [
    ("manifest", "summary.json", "relative-dot"),
    ("capture", "summary.csv", "relative-parent"),
    ("sidecar", "run-metadata.json", "direct"),
    ("sidecar", "analytics-details.json", "direct"),
    ("manifest", "summary.json", "symlink"),
    ("capture", "summary.csv", "hardlink"),
    ("sidecar", "run-metadata.json", "case-insensitive"),
])
def test_cli_rejects_output_paths_that_alias_input_artifacts(tmp_path, cli_files, artifact, filename, alias):
    inputs, output = cli_files
    outputs = {name: output / name for name in OUTPUT_NAMES}
    target = outputs[filename]
    overrides = {}
    if alias in {"relative-dot", "relative-parent", "direct", "case-insensitive"}:
        destination = target.with_name(target.name.upper()) if alias == "case-insensitive" else target
        inputs[artifact].replace(destination)
        inputs[artifact] = destination
        if alias == "case-insensitive" and not target.exists():
            pytest.skip("Temporary filesystem is case-sensitive")
        if alias == "relative-dot":
            overrides[artifact] = f"out/./{filename}"
        elif alias == "relative-parent":
            (tmp_path / "hop").mkdir()
            overrides[artifact] = f"hop/../out/{filename}"
    else:
        try:
            if alias == "symlink":
                target.symlink_to(inputs[artifact])
            else:
                os.link(inputs[artifact], target)
        except (NotImplementedError, OSError) as error:
            pytest.skip(f"{alias} unavailable on temporary filesystem: {error}")

    # Leave one other destination absent and prefill the other. A late check
    # must neither create a new output nor truncate an existing one.
    preexisting = next(path for path in outputs.values() if path != target)
    preexisting.write_bytes(b"Previous output bytes.\n")
    original_inputs = {name: path.read_bytes() for name, path in inputs.items()}
    before_inputs = artifact_hashes(inputs)
    before_outputs = artifact_hashes(outputs)
    assert before_outputs[filename] == before_inputs[artifact]
    try:
        result = run_cli(tmp_path, inputs, output, overrides)
        actual = {
            "rejected": result.returncode != 0,
            "collision_error": bool(re.search(r"collision|collid|alias", result.stderr, re.I)),
            "input_hashes": artifact_hashes(inputs),
            "output_hashes": artifact_hashes(outputs),
        }
    finally:
        for name, path in inputs.items():
            if not path.exists() or path.read_bytes() != original_inputs[name]:
                path.write_bytes(original_inputs[name])

    assert actual == {
        "rejected": True,
        "collision_error": True,
        "input_hashes": before_inputs,
        "output_hashes": before_outputs,
    }, (
        f"CLI exit {result.returncode}, stderr={result.stderr!r}; "
        f"colliding input {artifact}: {before_inputs[artifact]} -> {actual['input_hashes'][artifact]}"
    )


def test_cli_exports_to_distinct_paths_and_reuses_output_directory(tmp_path, cli_files):
    inputs, output = cli_files
    before = artifact_hashes(inputs)
    first = run_cli(tmp_path, inputs, output)
    assert first.returncode == 0, first.stderr
    outputs = {name: output / name for name in OUTPUT_NAMES}
    first_exports = artifact_hashes(outputs)
    assert all(first_exports.values())
    summary = json.loads(outputs["summary.json"].read_bytes())
    assert summary == json.loads((BASELINE / "expected-summary.json").read_bytes())
    reconstructed = {}
    with outputs["summary.csv"].open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            *parts, leaf = row["field"].split(".")
            node = reconstructed
            for part in parts:
                node = node.setdefault(part, {})
            node[leaf] = json.loads(row["value"])
    assert reconstructed == summary
    metadata = json.loads(outputs["run-metadata.json"].read_bytes())
    assert metadata["sidecars"]["synthetic-provenance"]["sha256"] == before["sidecar"]

    second = run_cli(tmp_path, inputs, output)
    assert second.returncode == 0, second.stderr
    assert artifact_hashes(outputs) == first_exports
    assert artifact_hashes(inputs) == before
