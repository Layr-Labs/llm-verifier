# Author a challenge

Install this verifier revision, then create a challenge form:

```sh
llm-verifier init my-challenge --name my-challenge --model OPENAI_MODEL
```

Replace `OPENAI_MODEL` with an explicitly selected native OpenAI model ID; there
is no default. Review processes alone need `OPENAI_API_KEY`. To judge through
OpenRouter instead, add `--provider openrouter` with a `vendor/model` ID; review
processes then need `OPENROUTER_API_KEY`, and the config uses OpenRouter's
zero-retention routing defaults ([provider configuration](configuration.md#openrouter)).

`init` writes the files with `TODO` markers wherever the value depends on the
problem, and prints where they are. Replace every marker, then run:

```sh
llm-verifier check --root my-challenge
```

`check` and `github` refuse the challenge while any of the starter's own placeholders
remains, and name where it is: a file and line, or a field in a JSON file. Your own
notes and participants' text may say TODO; only the starter's placeholders count. For a complete
worked example of a scored proof, see [examples/scored-proof](../examples/scored-proof). Rules contain the
scientific specification; configuration selects objectives, a reviewer or committee and any
checkers. Keep the starting proof in one file. There is no external definition,
controller receipt, copied runner, generated skill, or fixture generator.

`check` also validates the config, candidate snapshot, evidence references, checker
bundles, known-answer cases and the initial/final provider response schemas.
Optional input properties with strict output now fail here and at intake, before
experiments. It executes no code or model. Unrelated authoring
files and caches outside `submission/` are allowed. It validates prior-result
selector syntax locally; authenticated resolution occurs at evaluation intake,
so ordinary editing and `check` need no platform credentials. Keep protected config, rules
checker files, committee files and persona catalogs outside participant-editable paths. Repository access controls
and the organizer's trusted checkout provide authority; this command is not a
repository attestation or a restriction on an authoring agent's permissions.

For a candidate stored outside the starter's `submission/` directory, use the
same protected configuration and exact subtree that hosted evaluation will use:

```sh
llm-verifier preflight --root my-challenge --config verifier.json \
  --submission submissions/candidate
```

This command needs no network or credentials, changes no source files, and checks
provider response-schema construction as well as the package. Python caches
such as `__pycache__/*.pyc` must be excluded from submitted packages. The optional
[CurveSmash adapter](preprocessing.md) is organizer-selected and prints its exact
repairs; participant manifests cannot opt in. A successful preflight enables
evaluation but does not establish the mathematical claim or remote model access.

## What init fills in and what you fill in

`init` fills in the values that have one known answer:

- The review label: `review_standard` becomes `<challenge id>-review-v1`. Raise the
  version when the review rules change.
- Reviewer settings for `gpt-6-astra`: CircuitBreaker's reviewer finished a hosted
  review of its long baseline proof
  ([run](https://github.com/Layr-Labs/circuitbreaker-llm-verifier/actions/runs/39051956398))
  with `"reasoning_effort": "high"`, `"max_completion_tokens": 32768`,
  `"timeout_seconds": 1200`, `"background": true`, `"max_attempts": 1` and
  `"total_review_seconds": 2400`, so `init` writes these for that model. For another
  model, choose and qualify the settings yourself; see
  [provider configuration](configuration.md#provider-configuration). Background mode
  keeps temporary response state at OpenAI for about ten minutes.

You fill in each `TODO`:

- Rules: keep the four sections (problem and model, score, what does not count, and
  submission and review). Write known invalid arguments under "What does not count"
  as rules, not as worked cases.
- Score name: a descriptive snake_case name for the scored quantity, such as
  `gate_coefficient`, not a bare symbol such as `c`.
- Score bounds: an exact `score_minimum` and `score_maximum` whenever the rules fix
  them, for example a known optimum, or a lower limit below which every claim is
  trivially true. Delete a bound line only when the score has no limit in that
  direction. Bounds need a `score_source`; see [score sources](#score-sources).
- Partial results: `allow_unscored` is `false` when every submission must claim a
  score, and `true` only when the rules accept unscored lemmas.
- README: what participants need: the problem, how to submit and how review works.
  Keep the generated preparation checklist and guide pointer in README and AGENTS.
  Give solver-launching agents that pointer in their initial context; an upstream
  skill alone does not ensure discovery. Add challenge-specific instructions
  around the marked blocks. Root `AGENTS.md` discovery depends on the agent client.
  For other launchers, supply the pointer in the instruction surface they actually
  load (for example BB's `.bb/AGENTS.md` or the initial task context); the generator
  does not create or replace these other policy files.
- The starting submission: its exact claim, score and complete proof.
- Legal terms: `challenge-terms.json`; see [legal terms](#legal-terms).

Then pin the verifier: pass the newest commit on `master` to `github`, which writes
the same pin to both workflow callers.

## Score sources

Each objective can select one source. If any objective uses a source, all must.
For a proof-backed objective, select a zero-based entry in `submission.claims`:

```json
"score_source": {"claim": 0}
```

That claim has a statement, exact score, and paths relative to `submission/`:

```json
{
  "statement": "For every positive integer n, 1 + ... + n >= n²/2.",
  "score": {"numerator": "1", "denominator": "2"},
  "evidence": ["proof.md"]
}
```

An objective may add inclusive protected `score_minimum` and `score_maximum`
bounds, for example:

```json
"score_source": {"claim": 0},
"score_minimum": {"numerator": "0", "denominator": "1"}
```

Each bound is a reduced finite rational in the same format as a claim score;
when both are set, the minimum must not exceed the maximum. Out-of-range proof
claims are rejected by `check`, intake and artifact validation, even if a model
would accept them. Comparisons use exact fractions before float projection.
An out-of-range checker result cannot authorize a score. Bounds require
`score_source`; omitting them preserves signed scores for other challenges.
Positive infinity exceeds every finite minimum and maximum, so a finite maximum
excludes it. Unscored string claims remain allowed.

Ordinary unscored claims remain strings. Integers in a rational are canonical
strings of at most 256 characters; the fraction must be reduced with a positive
denominator by default. The optional protected [CurveSmash adapter](preprocessing.md)
can reduce valid claim fractions without changing their value or original bytes;
protected objective bounds still require reduced form. Challenge rules decide
which coefficients and theorems are eligible.
Proofs use the existing submission/file limits, not the 16 KiB checker-input limit.
Do not copy proof text into the manifest or split it into tool-input chunks.

For a computational objective, select a required numeric output field:

```json
"score_source": {"check": "collision", "field": "total_bytes"}
```

The checker must be `required_for_score`; only passing, schema-valid results for
the submission's exact declared inputs qualify. Conflicting canonical retries
make numeric scoring unavailable; diagnostic inputs cannot replace the declared witness.

### Counted scores

When the score is a length that code can count from the entry itself, add `count`
to the claim source. The verifier then counts the entry, and neither the claim's score
nor the reviewer's own count sets the score:

```json
"score_source": {"claim": 0, "count": "words"}
```

The entry is every file in the submission except `submission.json`, so words cannot be
hidden in a second file and the manifest's statement is not counted. The count is the
sum over those files, by the rule for its unit:

| Unit | Count |
| --- | --- |
| `words` | Maximal runs of characters other than white space. White space is U+0009 to U+000D, U+0020, U+0085, U+00A0, U+1680, U+2000 to U+200A, U+2028, U+2029, U+202F, U+205F and U+3000 |
| `characters` | Unicode code points, including spaces and line breaks; a CRLF counts as two |
| `lines` | Line feeds, plus one when a non-empty file does not end with one |
| `bytes` | UTF-8 bytes |

The claim must declare exactly that count as its score. If it does not, `check`, intake
and artifact validation refuse the entry with `score_count_mismatch` before any model
call, as they refuse an out-of-range score. A claim that misstates the count is false,
and a false claim makes the submission invalid, so the score is refused, not corrected.
The score and its record are the verifier's count; the check guarantees the claim equals
it. An unscored claim declares no number and needs no count.

State the unit and its rule in `rules.md`, because a participant must know how to count.
The rule counts what is written, not what is meant: words joined by any character that is
not white space (an underscore, a zero-width space) count as one word, and text in
`submission.json` is not counted at all. The reviewer is told that the count is checked, that
it must not recount it, and that an argument moved into the manifest or words joined to lower
the count do not establish the claim. Say so in `rules.md` too.

### Score availability

Every declared claim must be established exactly as written for `valid: true`.
For bound objectives the model returns `scores: null`. The verifier derives the
complete tuple only when validity is true, all current sources are ready and
every required canonical checker passes. Source digests bind the complete current
snapshot; they are provenance, not claim-acceptance selectors. There is no partial
objective acceptance, partial score record export or inheritance from prior results.

If a bound source is absent, checker outputs conflict, a checker result is outside
objective bounds or a required check is missing/failed, scores and score records
are unavailable. Valid work may remain unscored when `allow_unscored: true`;
otherwise a valid judgment without complete permitted records fails validation.
This is separate from mathematical rejection. Structured claim values outside
protected bounds are rejected earlier by `check`, intake and artifact validation,
as described above. They do not reach this unscored branch.

Every review follows [atomic-claims-v1](evidence-policy.md). Declared claims must
include material assumptions, scope, parameters and nonstandard definitions for
interpretation and reuse. Proof files contain the supporting argument. A narrower
lemma belongs in a separate submission. [Prior submissions](prior-results.md)
supply only their exact declared claims, never current scores or checker passes.

A maximizing proof claim can declare `"score": "positive_infinity"`. If accepted,
its exact record is retained with `unsupported_positive_infinity` projection and
null numeric scores. This complete exact endpoint is permitted even with
`allow_unscored: false`; no finite tuple is fabricated. Yukon does not natively order this endpoint. Finite rationals
project to binary64 and may tie despite different exact values. Scientific review
and any manual promotion must account for those platform limits.

## Custom checker tests

Add ordinary checker files and register them in `verifier.json` as described in
[checkers.md](checkers.md). Put cases in `checker-tests.json`, with at least one
case per registered checker:

```json
[
  {
    "id": "identical-messages",
    "check": "collision",
    "inputs": {"left": "m3", "right": "m3"},
    "expected": {"passed": false}
  }
]
```

`expected` can select meaningful output fields; the complete output must also pass
the production schema. Use independently determined positive and negative cases.
Run `llm-verifier check --root .`, explicitly prepare the digest-pinned image from
`verifier.json`, then run `llm-verifier test-checkers --root .` without model
credentials. Tests use the production Docker runner, limits, snapshot isolation
and cleanup. No image is pulled implicitly. The repository's collision example
contains working cases. Run self-tests when authoring or changing a checker;
the dispatched benchmark runs the submission's checks, not the known-answer
corpus. Keep framework protocol tests upstream; challenge tests should cover
its scientific or computational behavior.

## Legal terms

Every challenge is either **standard**, governed by the shared
[Standard Challenge Terms of Service](https://yukon.org/standard-challenges/terms) and
[Privacy Policy](https://yukon.org/standard-challenges/privacy), or **bespoke**, with its own
documents that Legal reviews before launch. Answer Legal's questions in `challenge-terms.json`;
the answers decide the mode.

Record each of the eight Part A answers of Legal's launch guide under `partA`. All eight
true makes the challenge standard; any false makes it bespoke. You need not write the mode,
but an explicit `"terms": "standard"` or `"bespoke"` must agree with the answers:

| Key | Part A item | Usually |
| --- | --- | --- |
| `executionLocation` | 1. Participants run code on their own machines; Eigen Labs only evaluates through the frozen verifier and participants supply no credentials. | True for llm-verifier: GitHub Actions runners and the OpenAI reviewer under Eigen's account count as Eigen's systems. False if an outside organization takes part in verification. |
| `publication` | 2. Public leaderboard, public submission branches, immutable record. | True (platform-wide). |
| `ipAndPromotion` | 3. Every submission is Apache 2.0 on submission; no other licensing arrangements. | True unless the challenge adds cross-licenses, participant-chosen licenses or publication grants. |
| `dataInventory` | 4. Only the standard data stack receives participant personal information. | True unless a new vendor receives personal information. GitHub Actions verification, AI model providers under Eigen's account and the Hugging Face dataset are part of the standard stack. |
| `coveredData` | 5. Agent traces only through the Yukon CLI's standard opt-out collection. | True unless anything trace-like is collected another way. |
| `rewards` | 6. Only Yukon Points under the unmodified rules, and/or awards run by a declared Third-Party Prize Administrator. | Judge per challenge. |
| `thirdParties` | 7. Partners only promote, verify under the published rules (including operating a verifier or recommending corrections), or fund and administer awards. | Judge per challenge. False if a partner's own rules apply, the challenge is branded as the partner's, the partner wants rights under the ToS, judges winners, or supplies data under its own license. |
| `licensing` | 8. No copyleft or restricted code in `submission/` or starter code; other open-source code is Apache-2.0-compatible and listed; model weights are licensed broadly enough. | Judge per challenge. Copyleft confined to the frozen verifier is allowed. |

For a standard challenge, also fill in the Part B facts: `name`, `website`
(`https://yukon.org/<page-slug>`, with or without `www.`), `requirements` (or `"none"`), `openSourceComponents`
(`[{"name", "license"}]` or `[]`), `verifier`, `prizeAdministrator` (`{"name", "program"}`),
`promoters` (names or `[]`), and `yukonPoints`. Write `"none"` for an absent party.

For a bespoke challenge, keep `name` and `website` and list each failed Part A item with
its reason under `deviations`, for example
`[{"item": "thirdParties", "reason": "The partner judges winners."}]`. Only false answers
may have a deviation. The standard-only fields may be deleted or left as `init` wrote them.

Unfinished answers are a reminder, not an error, so the challenge can be built before
Legal's facts are known. An answer is unfinished while it is `null`, still `init`'s `TODO`
placeholder, missing, or a false Part A item without a deviation. `check` passes and
reports `legal_mode` as `null` with the unfinished answers in `legal_terms_pending`, for
example `["partA.licensing", "name"]`. `github` writes no legal section and leaves
`submission/LICENSE` alone until none are left. Yukon refuses to launch a challenge whose
answers are unfinished. Once they are finished, `check` reports `legal_mode` (`"standard"` or
`"bespoke"`), an empty `legal_terms_pending` and `legal_signoff_required`.

`github` then writes the README section between `llm-verifier:legal:begin` / `end`
markers, the same way as the solver checklist:

- Standard: `## Challenge Terms`, the twelve Part B fields with Legal's labels, and
  `## Submission License`. It also writes the Apache 2.0 text to `submission/LICENSE`.
  The verifier leaves an unchanged copy out of the submission, its limits and review.
  With a `submission_selector`, keep a copy at the root of each candidate folder.
- Bespoke: links to the page's own `/terms` and `/privacy` documents. `github` removes an
  unchanged `submission/LICENSE`, since bespoke submissions may be licensed differently,
  and keeps one you edited.

Switching modes replaces the section. Once `benchmark.json` exists and the answers are
finished, `check` fails with `stale_legal_run_github_command` when the section is missing,
hand-edited or out of date.
In a standard challenge, once `benchmark.json` exists, `check`, `preflight` and evaluation
intake refuse a candidate whose `LICENSE` is changed or missing. In a bespoke challenge, `check` refuses any "Challenge
Terms" heading or `standard-challenges` link in the repository's Markdown. Never edit the
generated section: change `challenge-terms.json` and rerun `github`.

Set the same mode on the challenge page in Yukon Studio's legal section. Legal is notified
of every launch. `check` reports `legal_signoff_required: true` for a bespoke challenge or a
party named in Part B items 8 to 10 (`verifier`, `prizeAdministrator`, `promoters`), and only
the first of those stops for Legal:

- A standard challenge that names an outside party goes ahead. Yukon tells Legal when the
  challenge's terms name the party.
- AGPL or SSPL code in the frozen verifier is an FYI for Legal, not a stop: mention it to
  Legal and carry on.
- A bespoke challenge stops for Legal. Draft its Terms of Service and Privacy Policy in Google
  Docs from Legal's templates, linked in Yukon Studio's legal section and printed by
  `yukon challenge create`, guided by your `deviations`, and share each doc as "Anyone with
  the link" Viewer. Request Legal's review of the drafts from the page's legal section in
  Studio, or with `yukon challenge page request-review` (see `yukon challenge skill`). Legal
  edits them in Google Docs and approves them in Slack. From then on Yukon publishes Legal's
  final text with the page, and Legal's later edits to those docs reach the page at Yukon's
  next deploy. Publish the page as usual and never paste or edit its documents: Yukon replaces
  them with Legal's text.

Existing challenges adopt the file by adding it and rerunning `github`. Without the file,
`check` and `github` behave as before.

## Yukon and GitHub Actions

Once the verifier revision is published and accessible to the caller:

```sh
llm-verifier github --root my-challenge --verifier-revision FULL_40_CHARACTER_COMMIT
```

This writes `benchmark.json`, `.github/workflows/benchmark.yml`, and a short
`.github/workflows/checker-tests.yml` caller for push/PR checker CI. Keep the
benchmark dispatch-only: Yukon dispatches evaluations explicitly, so a
`pull_request` benchmark trigger can evaluate the same submission twice.
Rerun the generator after changing objectives or policies; `check` detects a stale manifest.
Both workflow and source use the same supplied pin. Generated JSON is formatted
for review. Configure reusable-workflow access and the checkout/model credentials
as described in [workflow.md](workflow.md). The benchmark retains separated
execution/review jobs, declares the separate `yukon_accepted_results` input and
grants OIDC permission to its prepare job. No owner source registry, import
allowlist or reference credential is needed. Checker CI uses the shared
`test-checkers.yml`: checkout and wheel preparation occur in one job; structural
validation and production-runner checker cases run in a separate job without
supplied secrets. It needs reusable-workflow access and, for private verifier
checkout, a read-only `VERIFIER_CHECKOUT_TOKEN`, but no model credential.
For local evaluation use the [independent phases](../README.md#independent-phases);
local `yukon run` does not orchestrate them.

`init` also adds a short solver checklist to README and AGENTS, pointing to the
same-install guide and thin skill shipped in the wheel. It does not invent a
revision before one is selected. `github` refreshes these pointers to immutable
links for the supplied repository/commit. It appends the block if absent, replaces
only text between `llm-verifier:solver-guidance:begin` / `end` markers if present,
and preserves all surrounding author prose. Ambiguous or incomplete markers and
unsafe file targets fail rather than overwrite policy text. Other agent-policy
files are untouched. Existing challenges adopt the pointers by explicitly running
`github`; review its workflow/manifest changes as well. See the shared
[solver guide](solving.md) for the preparation and independent critique workflow.

## Public submission admission

Generated tracks initialize version-1 `submissionAdmission` with
`submissionReferencesEnabled: false`; regeneration preserves a valid existing
true/false/null value. `check` validates its shape without enforcing consumption
or resolving references. For imported Pareto tracks, use the existing benchmark
owner PATCH to change future candidates independently of pinned verifier config.
Reimport preserves live admission, and retries/reorgs keep the original candidate
policy. See [submission admission](submission-admission.md) for exact examples.

## Optional judge committees

Use `llm-verifier judges` to inspect bundled profiles. Add `judging` to protected
`verifier.json` to select a preset or a committee file, and explicitly list local
persona/profile catalogs. `check` validates and resolves the same configuration as
intake. No generated runner or copied built-in persona is needed. See the
[judge guide](judges.md) and [complete local-catalog example](../examples/committee).
