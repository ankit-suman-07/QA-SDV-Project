# Three-vehicle baseline example

These are actual Apache Beam DirectRunner exports from the checked-in
**synthetic** four-second baseline. They contain no live MQTT or CARLA
measurements. The summary uses schema 1.0.0. It records three observed
health events out of three vehicles, one duplicate and one parser reject.
The observed unique health rate is 0.75 events/s. Persistence-confirmed
and ingress rejection metrics are null because those channels were
unavailable.

- [JSON summary](summary.json)
- [Typed CSV projection](summary.csv)
- [Run metadata](run-metadata.json)
- [Companion analytics details](analytics-details.json)
- [SHA-256 checksums](SHA256SUMS)

Run the [PowerShell baseline procedure](../../README.md#run-the-synthetic-baseline)
with the pinned offline SDK and hash-checked wheel. The run metadata records
the analytics content revision separately from capture provenance and its
SHA-256. With the same analytics source contents, verify both exports and
the checked-in files from the repository root:

```powershell
$beamReference = 'analytics/beam/examples/three-vehicle-baseline'
Get-Content (Join-Path $beamReference 'SHA256SUMS') | ForEach-Object {
    $beamHash, $beamName = $_ -split '\s+', 2
    foreach ($beamFolder in @($beamReference, (Join-Path $beamTemp 'baseline'), (Join-Path $beamTemp 'baseline-repeat'))) {
        $beamActual = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $beamFolder $beamName)).Hash
        if ($beamActual -ine $beamHash) { throw "Beam example checksum mismatch for $beamName" }
    }
}
```
