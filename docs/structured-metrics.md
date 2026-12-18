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
  resource its key names; a set out of the required order, or one whose
  structured objects contradict the envelope, is rejected.
- A resource's optional `match` (1–8 fields) pins the resource at that index: the
  claim's structured object must carry each field with exactly that value
  (`structured_metrics_resource_mismatch`). With a match on a per-claim resource
  label, a reordered set cannot be published under another resource's key even if
  review missed it.

## Admission

Every intake (`preflight`, `check`, `intake`, `simulate` and the hosted workflow)
refuses a submission the map could never publish, before reference resolution,
experiments or model review. Like a declared score outside its bounds, this is an
input refusal (CLI exit 2) naming the claim, for example
`structured_metrics_envelope_mismatch at claims[0]`:

| Code | A mapped claim … |
| --- | --- |
| `structured_metrics_claim_missing` | does not exist, has no structured object, or lacks `<value>` |
| `structured_metrics_envelope_mismatch` | has a structured field named in `envelope` with a different value |
| `structured_metrics_resource_mismatch` | lacks a `match` field or has a different value for it |

A submission with no structured claim at all is admitted: it publishes nothing and
its validity is unaffected. The review instructions say so too: for such a set the
map is not by itself a reason to reject, and the claims are reviewed under the
protected rules as usual. Unmapped claims are not checked against the envelope.
`finalize` repeats the same checks on the accepted records and writes no score,
dossier or accepted results if they fail; for an admitted intake this cannot
happen. Mathematical correspondence (that the claim at an index really is that
resource) is still the reviewer's attestation.

## Guidance for organizers

- **State the required order in the challenge rules.** The map in `verifier.json`
  is not an explanation. List in the rules which claim index holds which resource,
  and the `<value>` and envelope fields every mapped structured object must carry.
  A correct claim set in another order is refused or rejected, never reordered.
  Solvers can check a candidate locally with `llm-verifier preflight`.
- **Use explicit `match` labels.** Ask for a per-claim label (for example
  `"resource": "S"`) in the rules and pin it with `match`. A wrong order is then
  refused at admission with a reason, before any paid review, instead of relying
  on the reviewer to notice.
- **Metrics are optional in the score artifact.** Consumers must accept a score
  without `metrics`: rejections, simulations, validity-only projections,
  score-ineligible results and sets with no structured claim never carry it.
- **Reuse.** Metrics are derived at finalization and are not part of the
  accepted-results bundle, so prior-result reuse neither carries nor transfers
  them. A set rejected for being out of order, or refused at admission, yields no
  accepted result for other submissions to reuse; resubmit it in the required
  order. Results finalized before the opt-in gain metrics only through a later
  score-requesting evaluation (score-only or full), never a validity-only one.
  Changing the map changes the protected configuration, so prior intakes and
  dossiers stay bound to the map they were reviewed under.

## Rules

- Requires `structured_claims: atomic-v1`. Keys (`path`, `value`, envelope names,
  resource keys, `match` names) match `[A-Za-z][A-Za-z0-9_]{0,63}` and avoid
  `intake_sha256`, `dossier_sha256`, `resources`, `constructor`, `prototype`,
  `__proto__`; `value` is not `statement`, `source_sha256` or `evidence`. Envelope
  and `match` values are identifiers `[A-Za-z0-9][A-Za-z0-9._:-]{0,159}`; 1–16
  envelope fields and 1–16 resources. Resource `claim` is 0–31, because a
  submission carries at most 32 claims.
- The [config schema](config.schema.json) states all of the above. Four
  relational rules are enforced only by `llm_verifier.structured_metrics`, because
  standard JSON Schema cannot compare fields: resource claims are distinct,
  resource keys are distinct, no `match` field has the same name as `value`, and a
  `match` field also named in `envelope` has the envelope's value
  (`structured_metrics_match_envelope_conflict`; repeating the same value is
  allowed), since no claim could satisfy both.
- Rejections, simulations and validity-only projections publish no metrics. Neither
  does an accepted result that is ineligible for a score: a required score check
  unsatisfied (`score_gate.satisfied` false) or a declared score outside its
  protected bounds. Score sources with no declared score (`unavailable`) stay
  eligible, which is what a metrics-only edition uses. Valid
  unscored work (`"scores": null`, with `allow_unscored`) does publish them, so a
  Yukon Pareto page with `useForFrontier` can rank by the metrics alone.
- An accepted set with no structured claim at all (for example research with string
  claims) publishes no metrics and stays valid.
- Otherwise, a set the map cannot publish is refused at [admission](#admission);
  no partial envelope or score is ever written.
- The verifier interprets no domain value. Grammar, canonical form and comparison
  remain the consumer's (for example Yukon's comparator) and the rules' review
  obligations.
