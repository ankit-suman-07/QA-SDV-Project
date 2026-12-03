# Step 108 reproducible Beam handoff

December 1, 2026. Branch bayan/feature/v2-beam-analytics, base
52bebe38b626530223d74113e8bdc6735bb7a449. The unchanged pipeline file
SHA-256 is f87930580b88f01009118ad006518c8ac5160b97a710aec6c5ca7252ebc7ac7a.
The analytics revision is
sha256:44c85b2d9b3d0e54a9d76828548fefd64d61d6c8d40120e9f3fcc5427fb81c03.

See the exact PowerShell commands in the
[Beam run guide](../../../../analytics/beam/README.md) and the durable
[synthetic baseline example](../../../../analytics/beam/examples/three-vehicle-baseline/README.md).
A new temporary wheelhouse used the rfc8785 0.1.4 wheel already present
in the local pip HTTP cache. Wheel SHA-256 was
520d690b448ecf0703691c76e1a34a24ddcd4fc5bc41d589cb7c58ec651bcd48.
Pip verified the pinned hash and installed it inside Docker into a fresh
target directory with no index, no dependencies, and networking disabled.
No pre-existing dependency directory was mounted. No network download or
Windows package installation occurred. The download command for a user
without the wheel is documented and was not exercised. Pip printed its
standard root warning inside the disposable container. The install target
was the isolated scratch mount and did not modify image packages.

The runtime probe exited 0 and verified Linux aarch64, Python 3.12.16,
Apache Beam 2.78.0, jsonschema 4.26.0 and pytest 9.1.1. Pip 26.2.2 came
from the same image digest. Verified rfc8785 0.1.4 was imported from the
fresh /scratch/deps target.

The guide's scratch initialization, offline install, two DirectRunner
exports and checksum PowerShell blocks were executed verbatim with a
second fresh scratch directory. All exited 0. Both exports matched the
approved expected JSON and each other byte-for-byte. All 35 CSV values
round-tripped to typed JSON. The four Draft 2020-12 schema definitions and
baseline summary instance passed validation. The durable sample contains
three observed events, 3/3 coverage, one duplicate, one parser reject,
0.75 observed events/s and null unavailable persistence metrics. It is
synthetic, with no sidecars or host paths in the run metadata.

| Artifact | SHA-256 |
|---|---|
| summary.json | 334d3e95fbbaf221b89d4859f7fa294181b8f409c865bf6edacc8248b4202ed7 |
| summary.csv | 855e997e4b8c64042444c0eb200b54e1456f2c9be2322f34689038792a16ffee |
| run-metadata.json | 26217cde85488a96ee1c217a5b2114f58f4f54e60dc838f56e1a2c4fb8ebab3a |

The full pytest command in the guide exited 0 with **237 passed, one
skipped and eight passing subtests**, including the numeric-underflow and
CLI collision regressions. The case-insensitive check skipped on this
case-sensitive test filesystem. Python AST, checksums, Git LF attributes,
and tracked and untracked whitespace checks passed. No live services
were run. Source and sample LF checkout rules preserve the expected bytes
with Windows autocrlf. No wheel or dependency cache is part of the handoff.
