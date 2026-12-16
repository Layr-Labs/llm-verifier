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
  "resources": [{"claim": 1, "key": "storage", "match": {"resource": "S"}},
                {"claim": 4, "key": "server_work", "match": {"resource": "U"}}]
}
```

On an accepted, non-simulated dossier whose projection requests scores (a tuple, or
`null` for valid unscored work), `finalize`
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

Claim indexes are the candidate's claim order, so the map is also reviewed and,
optionally, pinned:

- When enabled, the protected map is part of the review payload, and the review
  instructions require `valid=true` to attest that every mapped index holds the
  resource its key names; a set out of the required order is rejected.
- A resource's optional `match` (1–8 fields) is checked again in `finalize`: the
  claim's structured object must carry each field with exactly that value, or
  finalization fails (`structured_metrics_resource_mismatch`). With a match on a
  per-claim resource label, a reordered set cannot be published under another
  resource's key even if review missed it.

Rules:

- Requires `structured_claims: atomic-v1`. Keys (`path`, `value`, envelope names,
  resource keys) match `[A-Za-z][A-Za-z0-9_]{0,63}` and avoid `intake_sha256`,
  `dossier_sha256`, `resources`, `constructor`, `prototype`, `__proto__`; `value`
  is not `statement`, `source_sha256` or `evidence`. Envelope values are
  identifiers `[A-Za-z0-9][A-Za-z0-9._:-]{0,159}`; 1–16 envelope fields and 1–16
  resources with distinct claims and keys.
- Rejections, simulations and validity-only projections publish no metrics. Neither
  does an accepted result that is ineligible for a score: a required score check
  unsatisfied (`score_gate.satisfied` false) or a declared score outside its
  protected bounds. Score sources with no declared score (`unavailable`) stay
  eligible, which is what a metrics-only edition uses. Valid
  unscored work (`"scores": null`, with `allow_unscored`) does publish them, so a
  Yukon Pareto page with `useForFrontier` can rank by the metrics alone.
- An accepted set with no structured claim at all (for example research with string
  claims) publishes no metrics and stays valid.
- Otherwise, a mapped claim without a structured object or without `<value>`, or a structured
  object whose key named in `envelope` has a different value, fails finalization;
  no partial envelope or score is written.
- The verifier interprets no domain value. Grammar, canonical form and comparison
  remain the consumer's (for example Yukon's comparator) and the rules' review
  obligations.
