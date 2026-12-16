# Score-artifact metrics from structured claims

Protected organizer configuration may add `"structured_metrics"` beside
`"structured_claims": "atomic-v1"`. It copies one key of each accepted original
structured claim into a closed `metrics` object in the score artifact, next to
`scores`. Yukon reads `metrics` from that artifact as a result's official metrics,
so a challenge page's `metrics-frontier` tab (for example comparator
`asymptotic-v1`) can show and compare full reviewed bounds without a
challenge-specific export job.

```json
"structured_metrics": {
  "version": "structured-metrics-v1",
  "path": "pir",
  "envelope": {"version": "pir-bounds-v1", "comparator": "asymptotic-v1",
               "scope": "pir-two-server-db-bit-length", "model": "pir-uniform-bit-ram-v1",
               "notation": "big-o"},
  "value": "bound",
  "resources": [{"claim": 1, "key": "storage"}, {"claim": 4, "key": "server_work"}]
}
```

On an accepted, non-simulated dossier whose projection carries scores, `finalize`
writes:

```text
metrics: {<path>: {...envelope, intake_sha256, dossier_sha256,
                   resources: {<key>: {statement, <value>: structured[<value>],
                                       source_sha256, evidence}}}}
```

`statement`, `source_sha256` and `evidence` are the exact accepted structured-claim
records of `pipeline.accepted_structured_claims`; `<value>` is copied byte for byte
from the reviewed structured object. `dossier_sha256` is the sealed dossier written
beside the score, which itself is unchanged by this option: the metrics are a pure
function of it, recomputable with `structured_metrics.metrics(dossier)`.

Rules:

- Requires `structured_claims: atomic-v1`. Keys (`path`, `value`, envelope names,
  resource keys) match `[A-Za-z][A-Za-z0-9_]{0,63}` and avoid `intake_sha256`,
  `dossier_sha256`, `resources`, `constructor`, `prototype`, `__proto__`; `value`
  is not `statement`, `source_sha256` or `evidence`. Envelope values are
  identifiers `[A-Za-z0-9][A-Za-z0-9._:-]{0,159}`; 1–16 envelope fields and 1–16
  resources with distinct claims and keys.
- Rejections, simulations and validity-only projections publish no metrics.
- A mapped claim without a structured object or without `<value>`, or a structured
  object whose key named in `envelope` has a different value, fails finalization;
  no partial envelope or score is written.
- The verifier interprets no domain value. Grammar, canonical form and comparison
  remain the consumer's (for example Yukon's comparator) and the rules' review
  obligations.
