# Shared LLM verifier

`llm_verifier` is an installable Python 3.11+ package and `llm-verifier` CLI for
organizer-defined mathematical challenges. It snapshots a submission, captures
bounded computational evidence in Docker, asks a reviewer on a registered provider (OpenAI or OpenRouter) or a configured committee for a
judgment or one optional follow-up batch, and writes one Yukon result plus an
inspectable dossier. The core has no GitHub or database dependency.

Version 0.8.2 runs every dependency-ready judge call concurrently by default, with an optional global `limits.max_concurrent_calls` cap and rolling slot refill. It includes opt-in [probabilistic escalation](docs/judges.md#probabilistic-escalation-opt-in): independent primary and sampled reviews, record-only or override authority, shared budgets, and explicit checkpoint resume. Independent committee reviewers and selected escalation children share a bounded parallel scheduler; judgment semantics and challenge defaults stay unchanged.

Version 0.7.1 fixes selected planner schema bounds and retains separate, bounded
[review failure diagnostics](docs/review-failures.md).

Version 0.7 adds [challenge-owned judge committees](docs/judges.md), reusable
personas, local catalogs and bounded source-region review. It retains atomic acceptance of the original declared claim set, automatic
submission-ID references and the mandatory
[scientific evidence policy](docs/evidence-policy.md), retaining editable challenge
starters, shared checker tests and deterministic scores from current proof claims
and protected checker outputs. It is an LLM assessment, not formal certification or an
authoritative benchmark. The examples and scripted results demonstrate
plumbing, not mathematical reliability. The source repository is
`Layr-Labs/llm-verifier`. Publishing source does not validate
hosted execution. This feature has not been qualified through live model calls
or a hosted challenge evaluation.

Every review applies the [shared external-evidence policy](docs/external-evidence.md).

## Install and try offline

From this checkout:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/llm-verifier --help
.venv/bin/llm-verifier simulate --root examples/proof \
  --script examples/proof/simulation.json --out .work/proof-simulation.json
.venv/bin/llm-verifier simulate --root examples/computation \
  --script examples/computation/simulation.json --out .work/computation-simulation.json
```

There are **no runtime Python dependencies**. Builds pin `setuptools==75.8.0` and
`wheel==0.45.1`; installation may download those build tools. With repository
access, Git-pinned installation is also possible once the reviewed commit is
published:

```sh
# TEMPLATE: use the reviewed full 40-character commit, not a branch/tag.
python3 -m pip install 'llm-verifier @ git+https://github.com/Layr-Labs/llm-verifier.git@FULL_40_CHARACTER_COMMIT'
```

Simulation never calls a model or executes submitted Python. Its scripted
provider and execution results are visibly marked, and it writes a
`simulation_only: true, publishable: false` envelope. It cannot write a
Yukon-compatible top-level score; ordinary finalization rejects any simulated
phase. Injecting a custom provider, runner or provider transport also marks
its artifacts as simulation. Production workflow inputs cannot select simulation.

## Create a challenge

```sh
llm-verifier init my-challenge --name my-challenge --model OPENAI_MODEL
```

`init` writes a form: the rules, configuration and starting submission, with a
`TODO:` marker wherever the value depends on the problem. Replace every marker,
then run `llm-verifier check --root my-challenge`, which refuses any starter
placeholder that remains and names where it is. The [authoring guide](docs/authoring.md)
covers proof files, deterministic scores, checker tests and the optional pinned
Yukon/Actions caller.
For agents, start with the shared [challenge-authoring skill](skills/llm-verifier-challenge/SKILL.md).
The [atomic decision contract](docs/atomic-claims.md) also applies without references.
Solvers can cite exact accepted prior results through the
[automatic reference workflow](docs/prior-results.md), with no owner import setup.
For candidate preparation, use the shared [solver guide](docs/solving.md) and thin
[solver skill](skills/llm-verifier-solver/SKILL.md). Generated participant README
and AGENTS files carry a short checklist and same-revision discovery pointers;
`github` refreshes them to the supplied immutable pin while preserving author prose.

Before uploading a candidate package, run the credential-free check on its exact subtree:

```sh
llm-verifier preflight --root /path/to/challenge --submission submission
```

This checks package limits, manifest semantics and provider response-schema
construction without executing code or calling a model. Organizers can opt into
the narrow [CurveSmash manifest adapter](docs/preprocessing.md); ordinary challenge
requirements remain unchanged when it is omitted.

## Judge configuration

Omitting `judging` preserves the single reviewer. To select the bundled committee,
add `"judging": {"profile": "builtin:math-committee-v1"}` to `verifier.json`.
Run `llm-verifier judges` to list personas and profiles. Challenges can add local
persona catalogs, supply a committee JSON file, and override member model settings.
See the [judge guide](docs/judges.md) and [offline example](examples/committee).

For HashSmash's six-role committee structure and review focus, select:

```json
{"judging": {"profile": "builtin:hashsmash-v1"}}
```

It provides evaluability, cryptanalysis, cost and experiment reviewers, followed
by defense and adjudication, all inheriting `provider` settings. See the
[HashSmash preset](docs/judges.md#hashsmash-preset) for role overrides and the
boundary between committee configuration and challenge-specific scoring policy.

For a whole-proof reviewer plus workers assigned to a frozen source-region plan:

```json
{"judging": {"profile": "builtin:math-decomposed-v1"}}
```

Whole-proof review starts alongside the planner. Region reviewers start as soon
as the plan is validated, sharing one optional concurrency cap and inference
budget with the other calls. Every region must report complete coverage before
adjudication. See [decomposed review](docs/judges.md#decomposed-mathematical-review)
and the [offline example](examples/decomposed). External retrieval and acceptance
semantics are unchanged.

## Independent phases

Keep protected rules/configuration outside `submission/`; keep all `.work/`
outputs outside candidate-editable paths. For a configured challenge root:

```sh
llm-verifier intake --root /path/to/challenge --out .work/intake.json
llm-verifier prepare-runtime --intake .work/intake.json
llm-verifier experiments --intake .work/intake.json --out .work/initial.json
```

These commands need no model credential. `prepare-runtime` explicitly pulls the
organizer's digest-pinned image when the selected phase can execute work; execution
uses `--pull=never`. An empty initial plan needs no Docker service, even when
checkers are registered for potential follow-up. Docker execution is
Linux/amd64 through `/var/run/docker.sock`; there is no host execution fallback.

The organizer must replace the examples' `SELECT_OPENAI_MODEL` placeholder with
an explicit accessible model ID in `provider.model` and authorize any paid use:
a native OpenAI ID (no `openai/` prefix) by default, or a `vendor/model` ID with
`"name": "openrouter"` (see [provider configuration](docs/configuration.md#provider-configuration)).
The placeholder works only for offline validation/simulation. A separate review
process/job receives the selected provider's key (`OPENAI_API_KEY` or
`OPENROUTER_API_KEY`) in its environment:

```sh
# Credentialed REVIEW job; never execute candidates in this job.
llm-verifier review-initial --intake .work/intake.json \
  --initial .work/initial.json --out .work/review.json
```

If `.data.decision.kind` is `followup`, transfer artifacts to a fresh,
credential-free execution job, then review in a separate credentialed job:

```sh
# Credential-free execution job (fresh worker):
llm-verifier prepare-runtime --phase followup --intake .work/intake.json
llm-verifier followup --intake .work/intake.json --initial .work/initial.json \
  --initial-review .work/review.json --out .work/followup.json
# Separate credentialed REVIEW job:
llm-verifier review-final --intake .work/intake.json --initial .work/initial.json \
  --initial-review .work/review.json --followup .work/followup.json \
  --out .work/final-review.json
```

Finalization has no model credential and executes no candidate code:

```sh
# Direct initial judgment (including proof-only):
llm-verifier finalize --intake .work/intake.json --initial .work/initial.json \
  --initial-review .work/review.json --score .work/score.json --dossier .work/dossier.json \
  --results .work/accepted-results.json
# If and only if a follow-up was requested, add:
# --followup .work/followup.json --final-review .work/final-review.json
```

There is deliberately no combined execute-with-secrets command. Artifacts can be
passed to library functions in `config`, `artifacts`, and `pipeline` instead of
using the CLI. Every consuming phase validates config, snapshot, implementation
and previous-stage bindings. Set `LLMV_EXPECTED_INTAKE` or `--expected-intake` to
the independently trusted intake digest when transferring artifacts; the hosted
workflow always does this. Hashes detect changes and cross-evaluation replay;
**they do not authenticate candidate-supplied artifacts**. Only organizer-produced
artifacts from the current trusted run may be consumed.

## Challenge configuration and examples

- [Region-reviewed lemma](examples/decomposed): source-bound planning, per-region
  coverage, and scripted defense/adjudication.
- [Committee-reviewed lemma](examples/committee): a bundled profile, protected
  local persona catalog, and scripted defense/adjudication.
- [Proof-only lemma](examples/proof): accepts a relevant two-variable lemma with
  `scores: null`. It reserves one genuine full-target objective to fit Yukon's
  1–8 objective contract, but awards no artificial score to the lemma.
- [Scored proof](examples/scored-proof): a complete challenge that `init` and a filled
  form produce. The score comes from the claim, with both bounds, the four rules
  sections and a participant README.
- [Computation-backed identity](examples/computation): the same implementation
  checks submitted finite experiments and permits one bounded follow-up batch.
- [Toy truncated-hash collision](examples/collision): a protected checker verifies
  the declared pair before numeric scoring; a separate lemma needs no witness.
  [Checker registry and score gate](docs/checkers.md) explain the exact guarantees.
- [Configuration and input dialect](docs/configuration.md), with reference
  [config](docs/config.schema.json) and [submission](docs/submission.schema.json)
  schemas. Python validators also enforce cross-field and budget constraints.
- [Artifact, provider and execution contracts](docs/contracts.md).
- [Reusable workflow and caller template](docs/workflow.md).

The example manifests use one-track schema v2. Their `setupCommand` and
`benchmarkCommand` are phase descriptors: intake and finalization. **Local
`yukon run` is unsupported.** Yukon invokes setup immediately before
benchmark, without a pause for execution/review. Setup creates a new intake
identity, so precomputing review artifacts does not make `yukon run` work.
Use the independent `llm-verifier` phases above directly for local evaluation.
The computation manifest's finalization descriptor expects its demonstrated
follow-up files; for a direct judgment omit those flags using the CLI. The hosted
reusable workflow orchestrates all phases and handles both branches automatically.

## Yukon output and failure semantics

`YUKON_EVALUATION` supplies exact `policies`, boolean `fields.scores` and
`fields.validity`, plus optional `admission`. The dispatch input
`yukon_evaluation` is passed through unchanged. Unsupported policy selectors and
non-null admission policies fail explicitly. Only requested result fields are
written. Valid unscored work has an explicit `scores: null`; a scored tuple has
one finite number per objective. Score-only review still checks legitimate
claims; an invalid score-only assessment fails execution instead of replacing
retained validity. See the contract document for details.

A completed invalid judgment exits **0**, with `valid: false` and a reason when
validity was requested. Malformed data, unavailable Docker, provider errors,
insufficient infrastructure budgets or artifact mismatches exit **2**. The CLI
clears its requested stage output before work; finalization clears stale score
dossier, accepted-result and receipt files **before reading any artifact**, and writes the score only
after complete chain validation. Failed experiments remain explicit evidence;
they never automatically become acceptance. When required score checks are
configured, missing or failed checks forbid every non-null tuple; unscored
judgments remain subject to `allow_unscored`. Missing/failed follow-up stages
cannot be finalized.

## Verification and scope

```sh
PYTHONPATH=src python3 -m unittest discover -v
# Explicitly prepare the pinned image first; no model calls are involved:
llm-verifier intake --root examples/computation --out .work/docker-intake.json
llm-verifier prepare-runtime --intake .work/docker-intake.json
LLMV_DOCKER_INTEGRATION=1 PYTHONPATH=src python3 -m unittest tests.test_runner.DockerIntegration tests.test_checks.CheckerDockerIntegration -v
# If actionlint is installed:
actionlint .github/workflows/verify.yml
```

The default suite skips the separately gated real Docker tests. See
[validation record](docs/validation.md) for tests actually run. Scope is Python
standard-library programs, single or committee review (optionally decomposed into
source regions), and one optional batch of experiments/checks. Sage, Lean,
native-language toolchains, full HashSmash-specific paired scoring, challenge-specific
admission dialects, formal/benchmark certification, package registry distribution
and a hosted service are deferred. Public release, hosted deployment and license
selection remain outside the internal source publication scope.

Accepted-submission references require explicit, original-candidate
[submission admission](docs/submission-admission.md). Missing/null defaults off.
The existing owner API updates future candidates per Pareto track without changing
the pinned verifier or starting a reorg; retries retain the original policy.

## Retained-result score derivation

For protected historical score-only jobs, [score-derivation-v1](docs/score-derivation.md) reviews a new structured representation against authenticated retained full claims. It preserves original validity and policy, uses an explicitly bounded single reviewer, and emits separate provenance rather than a new accepted claim. The opt-in workflow, plan format, exact source citations, receipt-only delivery and offline harness are documented separately; ordinary review and prior-result reuse are unchanged.
