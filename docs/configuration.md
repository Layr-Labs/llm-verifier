# Configuration and submission contract (v1)

`verifier.json` and its root-relative `rules_path` are organizer-owned. The caller
chooses the protected config path, submission directory and output paths.
Candidates can edit only submission content. Configuration objects reject unknown
keys; candidates cannot choose the provider, model, prompt, runtime, commands,
limits or output locations.

## Organizer config

Required fields:

| Field | Meaning |
| --- | --- |
| `version` | Integer `1` |
| `id` | Unique bounded ASCII challenge identifier |
| `rules_path` | Bounded relative POSIX path to UTF-8 rules, outside submission |
| `review_standard` | Exact label required in every judgment |
| `structured_claims` | Optional `"atomic-v1"`; [exact structured data and reviewer acknowledgment](structured-claims.md), requires atomic acceptance |
| `structured_metrics` | Optional; [copies accepted structured claims into the score artifact's `metrics`](structured-metrics.md), requires `structured_claims`; intake refuses mapped claims it cannot publish, so state the required claim order and `match` labels in the rules |
| `objectives` | 0–8 ordered objects: `name`, `direction` (`+`/`-`), `unit`, `semantics`; optional `score_source` (optionally with a [`count`](authoring.md#counted-scores)), inclusive `score_minimum` / `score_maximum` |
| `allow_unscored` | Whether an accepted entire declared set can remain unscored |
| `policies` | Default `scoring` and `validity` JSON selectors |
| `supported_policies` | For each field, list of `{selector, instructions}` records |
| `provider` | Explicit `model`; optional settings below |
| `judging` | Optional protected profile, inline committee or JSON-file selection; see [judges](judges.md) |
| `limits` | Optional organizer reductions/overrides within hard caps |
| `runtime` | Optional `{image, platform}`; official Python digest, linux/amd64 |
| `checkers` | Optional protected registry; see [checks and numeric score gate](checkers.md) |

Selectors are compared as exact canonical JSON, including `null`. There is no
implicit version upgrade. Both selected policies must be supported even for a
one-field reorg. The full rules and selected policy instructions enter the
effective-config digest. `YUKON_EVALUATION` is a closed object:

```json
{"policies":{"scoring":{"version":"finite-prefix-v1"},"validity":{"version":"scoped-claims-v1"}},"fields":{"scores":true,"validity":false},"admission":null}
```

At least one field must be true. Missing evaluation uses protected defaults and
requests both fields. Omitted/null admission disables accepted-submission
references while allowing normal reference-free work. The only supported non-null
[admission dialect](submission-admission.md) is
`{"version":1,"submissionReferencesEnabled":true|false}` (with a JSON boolean).
Unknown fields, types and versions fail before execution/model work. The exact
received evaluation, including omission versus explicit null, stays bound in
intake; later phases and reorgs do not read live admission settings.

Locally, zero objectives are permitted only with `allow_unscored: true`. Yukon
requires 1–8 objectives, so do not publish a zero-objective manifest. The proof
example reserves a real full-target objective, documents that the lemma does
not earn it, and emits `null` rather than a fabricated number.

## Budgets

All limits are integers, including CPU and seconds. Defaults and hard maxima:

| Limit | Default | Hard maximum |
| --- | ---: | ---: |
| Files / per-file bytes / total submission bytes | 32 / 65,536 / 262,144 | 128 / 262,144 / 1,048,576 |
| Initial runs / follow-up runs | 3 / 3 | 12 / 8 |
| Per-run / initial-round / follow-up-round / total seconds | 20 / 60 / 60 / 60 | 120 / 600 / 600 / 600 |
| Stdout / stderr bytes per run | 65,536 each | 262,144 each |
| Total reserved output bytes | 393,216 | 4,194,304 |
| Memory MiB / CPUs / processes / tmpfs MiB | 256 / 1 / 32 / 16 | 1024 / 4 / 128 / 64 |
| Complete serialized prompt bytes | 2,097,152 | 8,388,608 |
| Total review seconds / generation attempts across both reviews | 180 / 4 without `judging`; 1800 / 24 with `judging` | 3600 / 64 |

With `judging`, the shared reserved completion-token budget defaults to 262,144
and has a hard maximum of 2,097,152. Initial capacity must cover every member,
including conditional defense; see [committee budgets](judges.md#budgets-and-immutable-provenance).

`limits.max_concurrent_calls` is optional: supply an integer from 1 through 64 to
limit active model calls globally across both escalation children. Omission runs
all dependency-ready calls, subject to the shared request/token/time limits. No
default field is inserted into normalized configuration. Capped work queues and
refills each available slot immediately; the cap does not create batch barriers.

Candidate experiments and organizer checks share all run/time/output budgets.
The registry source union independently uses the same file/count/byte caps as the
candidate snapshot; see [checker bundle limits](checkers.md).

Full run slots and both stream capacities are **reserved**, even if a run ends
quickly or prints little. For example, one initial 20-second run leaves two
follow-up slots under the default total 60-second budget, despite the follow-up
count ceiling of three. Initial/follow-up counts and round/whole-evaluation time
and output reservations must all fit. Timeout does not refund its slot. Docker
preflight fits inside each run's allotted time; cleanup has a separate maximum
three-second allowance per run. The round wall timer includes that allowance.
Explicit image pulling is a separately bounded 180-second setup operation.

Oversized files, entries, prompts or dossiers fail rather than being silently
truncated. Directory entries (including empty directories) are capped at four
times `max_files`; path depth is at most 12. Failed runs retain bounded partial
streams with `complete: false` when capture was interrupted. Whole artifacts are
bounded at 16 MiB; JSON nesting is at most 32 and traversal is bounded.

## Provider configuration

Optional `provider.name` selects one entry of a reviewed registry. Each entry fixes
its endpoint and the single environment variable its review process reads; no key,
host, path or variable override is accepted in configuration or CLI arguments.

| `name` | Endpoint | Credential |
| --- | --- | --- |
| `openai` (default when omitted) | `https://api.openai.com/v1/chat/completions` | `OPENAI_API_KEY` |
| `openrouter` | `https://openrouter.ai/api/v1/chat/completions` | `OPENROUTER_API_KEY` |

Omitting `name` is OpenAI, and an explicit `"openai"` normalizes to omission, so
existing configs keep their exact bytes and hashes. Settings that belong to another
provider are rejected rather than ignored. Provenance records the selected name and
endpoint, and review revalidation rejects a judgment whose recorded provider or
endpoint differs from the configuration. Adding a provider is a reviewed code change
to the registry, never organizer configuration.

### OpenAI

Direct OpenAI Chat Completions uses its fixed endpoint above. Required `model` is an
explicit native OpenAI model ID, without an `openai/` prefix. No model is chosen by default. Select and
qualify a model with access to Chat Completions, `max_completion_tokens`, and the
chosen response format. A dated model ID can pin the organizer's selected snapshot;
configured and returned IDs are recorded separately because aliases may resolve to
snapshots. Native fine-tuned IDs with colons are accepted syntactically, but their
schema capabilities still need qualification. `auto`, `default`, lists and
provider-prefixed IDs are rejected. The examples' `SELECT_OPENAI_MODEL` placeholder
is accepted for offline validation/simulation only; `init` and production review
reject it before a network call.

Defaults: `max_completion_tokens: 8192`, `timeout_seconds: 60`, `max_attempts: 2`,
`max_response_bytes: 262144`, `response_format: "json_schema"`. The completion token
cap includes visible output and reasoning tokens; it is not an input-token cap.

A single HTTP attempt may have at most 1800 seconds. Each review phase has a
separate hard wall bound of 1800 seconds across its attempts, even if the
configured aggregate budget is larger. Initial and final reviews together may
use at most 3600 seconds; the defaults remain unchanged. The killable worker
continues to bound DNS, TLS, writes, headers and body reads. For large proofs at
high reasoning effort, organizers should qualify a sufficient explicit timeout
(for example 1200 seconds with one attempt and a 2400-second aggregate budget).
Reasoning models can take several minutes; see the
[OpenAI long-running request guidance](https://developers.openai.com/api/docs/guides/background).
The default mode retains its fixed Chat Completions endpoint and request semantics;
background mode is an explicit organizer opt-in described below.

Exhausted retries report the last safe failure category: `provider_timeout`,
`provider_transport_failed`, `provider_rate_limited`, or `provider_server_error`.
A response-size violation reports `provider_response_limit` without retry.
`provider_attempt_budget` means no attempt was available, rather than hiding
an actual transport timeout. Provider error bodies, headers, credentials and
arbitrary exception text are never included in these diagnostics.

Optional `provider.reasoning_effort` accepts exactly `"none"`, `"minimal"`,
`"low"`, `"medium"`, `"high"`, `"xhigh"` or `"max"`; null and non-string values
are rejected. In the default mode it is sent unchanged as the top-level Chat Completions
`reasoning_effort` field and bound by the existing provider-config hash. When
omitted, no field or local default is added to the normalized config or request,
preserving their previous bytes. Supported efforts depend on the selected model;
qualify that model/effort pair. Unsupported requests fail as infrastructure with
no effort fallback or downgrade. [GPT-6 Astra](https://developers.openai.com/api/docs/models/gpt-6-astra)
and [GPT-6.1 Sol](https://developers.openai.com/api/docs/models/gpt-6.1-sol) support
`low`, `medium`, `high`, `xhigh` and `max`, but not `none` or `minimal`.
Omission does not guarantee high effort. The starter sets no effort; `init` writes
CircuitBreaker's reviewer settings only for `gpt-6-astra`, as the
[authoring guide](authoring.md#what-init-fills-in-and-what-you-fill-in) describes.

See the [OpenAI request reference](https://developers.openai.com/api/reference/python/resources/chat/subresources/completions/methods/create)
and the local reference schema for bounds. Default-mode requests send `n: 1`,
`stream: false`, and `store: false`. It sends no tools, sampling overrides, routing
policy or attribution headers. `store: false` disables stored completions; it does
not establish an account-level zero-retention guarantee or disable abuse monitoring.
Organizers manage those controls with OpenAI separately; see
[OpenAI data controls](https://developers.openai.com/api/docs/guides/your-data).

### OpenRouter

Set `"name": "openrouter"` and a vendor-qualified `model` such as `vendor/model`
(optionally with an OpenRouter variant suffix such as `:nitro`). Unqualified IDs and
OpenRouter's own routers (`openrouter/*`, including `openrouter/auto`) are rejected:
the organizer chooses one model explicitly. Configured and returned model IDs are
recorded separately, as for OpenAI.

Defaults, timeouts, retries, budgets, response parsing and failure categories above
apply unchanged. Requests use the same `messages`, `max_completion_tokens`, `stream: false` and
`response_format` as default-mode OpenAI requests, without `n` or `store`, and add a
fixed routing policy:

```json
{"provider": {"allow_fallbacks": false, "require_parameters": true, "data_collection": "deny", "zdr": true}}
```

`require_parameters` restricts routing to upstreams that support every sent
parameter, so a strict `json_schema` or reasoning setting fails routing rather than
being dropped. `allow_fallbacks: false` keeps each attempt on the first eligible
upstream; the verifier's own bounded retries still apply. Optional OpenRouter-only
settings:

| Field | Default | Meaning |
| --- | --- | --- |
| `zdr` | `true` | Route only to zero-data-retention upstreams |
| `data_collection` | `"deny"` | `"deny"` excludes upstreams that may store or train on data; `"allow"` permits them |
| `upstream` | omitted | One lowercase provider slug sent as `provider.only`, pinning the upstream |

The defaults restrict which models are reachable; an organizer who relaxes them does
so explicitly in protected configuration. Account-level OpenRouter privacy settings
can restrict routing further but are not recorded. `reasoning_effort` is sent as
`reasoning: {"effort": ..., "exclude": true}` and accepts the values above except `"max"`. `background`
is OpenAI-only and rejected. Qualify the selected model, upstream and settings with
a real review before relying on them; OpenRouter IDs and upstream availability can
change independently of this repository.

The review job reads `OPENROUTER_API_KEY`. Provision it in the caller (or the review
environment), refresh both verifier pins and the caller workflow with
`llm-verifier github`, and restart intake, because existing phase artifacts are
source- and configuration-bound.

`json_schema` sends closed per-entrypoint and per-checker variants derived from the validated
input schemas. [OpenAI Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs)
requires every object property to be required and every object to be closed. An
initial review needing request variants with optional properties
fails during **preflight and intake, before execution or the HTTP call**; the organizer must explicitly select
`response_format: "json_object"` for those declarations. The latter includes the
same full schema in review material and applies identical local validation.
There is no silent downgrade, response repair or repeated semantic prompting.
Final/disabled-follow-up schemas omit all unused request variants. Model
support for particular schema keywords still varies; unsupported requests fail
as infrastructure, never fall back to another model or fabricate a judgment.

## Manifest preprocessing and package preflight

`manifest_preprocessor` optionally selects `"curvesmash-v1"` from protected
organizer configuration. It reduces exact claim fractions and derives missing
bounds from finite integer/string enums. It does not supply unknown bounds,
change optional arguments, alter candidate code or exclude files. See the
[adapter rules and audit contract](preprocessing.md).

`llm-verifier preflight --root CHALLENGE --config verifier.json --submission CANDIDATE`
snapshots the selected subtree, applies the configured adapter and exercises
normal manifest, objective, admission and initial/final response-schema checks.
It needs no Docker, model credential or network and writes no files. It prints
original submission/configuration hashes and any transformation audit. Pass
`--evaluation` (or `YUKON_EVALUATION`) for selected policies and admission. Actual
accepted-result resolution, Git checkout authorization, runtime availability and
remote model support still require the corresponding evaluation phases.

`check`, ordinary intake and hosted `workflow-prepare` use the same manifest and
response-schema gates. Errors retain their stable code and include bounded,
escaped field/path names and missing/unexpected keys, without field values.

## Submission

Every bounded regular UTF-8 file in the submission tree is snapshotted and shown
to the judge. Files are inert data until a declared Python entrypoint is executed
inside Docker. `submission.json` requires `version: 1`, `title`, `claims`
(nonempty list of bounded strings, [scored claims](authoring.md#score-sources), or opt-in [structured claim data](structured-claims.md)),
and `experiments` (possibly empty). It may
also declare `checks: [{check, inputs}]`, one payload per registered checker ID;
see [protected checks](checkers.md). All other fields are rejected.
Each experiment has exactly:

```json
{
  "id": "prefix",
  "source": "check.py",
  "purpose": "Check every prefix through N",
  "input_schema": {
    "type": "object",
    "properties": {"n": {"type": "integer", "minimum": 0, "maximum": 100000}},
    "required": ["n"],
    "additionalProperties": false
  },
  "initial_inputs": [{"n": 10}]
}
```

There are at most 16 declarations, with unique IDs. A declaration can have zero
initial inputs and be available for follow-up. `source` must be a snapshotted
`.py` file. Initial inputs and judge-selected inputs use the **same** validator.

The intentionally restricted JSON Schema input dialect supports:

- `object`: explicit `properties`, unique `required` subset and
  `additionalProperties: false`; at most 32 properties.
- `integer` / `number`: required finite `minimum` and `maximum`, within ±1e100;
  booleans do not count as integers/numbers; integer bounds must be integers.
  Integers optionally support `enum` (1–64 distinct integers within the bounds);
  membership is enforced for initial inputs, follow-ups and checker results.
- `string`: required `maxLength` (≤4096), optional `minLength` and string `enum`
  (1–64 unique values within the declared length range).
- `array`: required `items`, `maxItems` (≤128), optional `minItems`.
- `boolean` / `null`: only their `type` field.

The root must be an object. Schema depth is at most 8 and canonical schema/input
size at most 16 KiB. References (including local `$ref`), remote fetching,
conditionals, unions, regexes, defaults, coercion, extra keywords and additional
properties are rejected. Property names are bounded strings. The reference
JSON schemas describe structural shapes; executable validators additionally
check this dialect, limits, source references and semantic bindings.


Malformed HTTP 200 responses report a fixed parser category after
`provider_response_invalid_`: envelope JSON, envelope, choices, unfinished,
output token limit, message, decision JSON, metadata, or usage (underscores
replace spaces). These categories reveal neither response text nor credentials.
In particular, `provider_response_invalid_output_token_limit` means the single
choice ended with `finish_reason: "length"`. It is an infrastructure failure;
no partial decision is accepted and no semantic repair retry is performed.


An organizer may explicitly set provider.background=true to use the fixed
OpenAI Responses endpoint for a long reasoning review. The adapter preserves the
same messages, model/effort, output-token allowance, JSON schema and store=false.
Omission preserves the historical Chat Completions request bytes and endpoint.
The endpoint in sealed provenance must exactly match the selected mode.

Background mode creates one generation, polls only that validated response ID,
and accepts only a completed response with one completed assistant text message.
Refusals, tool output, failure, cancellation, incomplete output and invalid
usage fail without semantic repair. Reasoning items/summaries are not retained.
The normalized decision still passes all existing judgment/score validation.
Per-response bytes remain bounded by max_response_bytes. The killable worker
retains its total deadline; individual HTTP calls have at most 30 seconds.

The generation-attempt budget counts POSTs that start reviews. Each attempt adds
at most 120 GET polls, spaced by 10 seconds, and at most one cancellation plus one
DELETE (123 HTTP calls total including generation). Poll failures retry the same
generation, never trigger a fresh model judgment. Ten seconds of the attempt wall
budget are reserved for best-effort cancellation/deletion; the parent still
kills a stuck worker at the hard deadline. Cleanup failure cannot change an
already obtained judgment. No provider credential or raw error text is logged.

Current OpenAI background documentation allows store=false, while retaining
temporary response state for asynchronous execution/polling (roughly ten minutes).
This differs from a foreground request with no asynchronous state. Organizers
must select this mode explicitly and apply their account-level data controls:
https://developers.openai.com/api/docs/guides/background

## Scientific evidence and prior results

`evidence_policy` is optional in authored config. When omitted, it normalizes to
`acceptance_policy`, which defaults to `atomic-claims-v1`. If supplied, it must
match that policy: `exploratory-v1` is accepted only with an explicit
`acceptance_policy: "exploratory-v1"`; a mismatch is rejected. Challenge prose or
selected instructions cannot override the protected choice. The selected
[mandatory evidence policy](evidence-policy.md) applies to every judgment.

The submission may declare `prior_results` as up to 16 exact
`{submission_id}` records. [Automatic resolution](prior-results.md)
uses the trusted platform context at intake. There is no `prior_imports` config,
candidate URL/file import, owner allowlist or reference-specific credential.
Editable source checks validate selectors without resolving them.

## Judge committees

Optional `judging` resolves bundled or local personas into a bounded review
protocol. Model settings inherit from `provider`, and a member may select a
different registered provider; experiment and inference budgets
are shared. See [judge configuration](judges.md) for JSON examples, default limits,
protected snapshots and per-member provenance. `builtin:math-decomposed-v1` adds
a frozen source-region plan and per-region coverage under the same shared budgets.
Omission retains single review.

## CurveSmash policy, protected rules and selection

`acceptance_policy` defaults to `atomic-claims-v1`. A protected explicit
`exploratory-v1` selects the existing CurveSmash standard: the whole original
claim set must be plausible and not refuted, with material heuristics assessed.
It is not proof or formal certification. The external-evidence requirements,
atomic scope and deterministic score/check gates still apply. Normalized
`evidence_policy` and accepted-result `policy_id` identify that actual standard.
When reusing exploratory results under a stronger standard, prior exploratory
acceptance alone is not proof; the reviewer must require current justification.

`rules_files` optionally names up to sixteen distinct additional protected UTF-8
rule files. Their labeled contents join `rules_path` inside the existing aggregate
131072-character rules bound and effective-configuration hash. They must remain
outside the candidate subtree and cannot be overwritten by hosted score output.

`submission_selector` can contain `path` and `directory`. The inert UTF-8 file at
`path` selects a subtree inside `directory` when the CLI's submission argument is
left at its default. An explicit `--submission` must also remain in that directory.
The selector is protected from candidate placement and score output. `preflight`,
`intake`, `simulate` and hosted preparation resolve it identically; unsafe,
symlinked and cross-track selections fail before snapshotting candidate files.

Opt-in [probabilistic escalation](judges.md#probabilistic-escalation-opt-in) always
runs a primary judge and independently samples an additional review, with
configurable frequency, record-only/override authority and a shared budget.
