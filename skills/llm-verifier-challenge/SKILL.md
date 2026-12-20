---
name: llm-verifier-challenge
description: Author challenges with llm-verifier, including rules, baseline submissions, score sources and protected checkers. Use when creating, rebuilding or changing a challenge, rather than solving an existing challenge.
---

# Author an llm-verifier challenge

Read the [authoring guide](../../docs/authoring.md) from the same verifier revision
as the CLI. If this skill is installed separately, obtain `docs/authoring.md` from
`Layr-Labs/llm-verifier` at the selected revision. Use that guide for schemas and format details.

Use the task's specification, challenge name, reviewer model and verifier revision.
Resolve ambiguities affecting scope, eligibility or score meaning before encoding them.

- For a new directory, run `llm-verifier init DIRECTORY --name NAME --model OPENAI_MODEL`
  (or `--provider openrouter --model vendor/model` to judge through OpenRouter).
  It writes a form: replace every `TODO` marker it reports.
- Edit ordinary files. Keep scientific rules in `rules.md`, store each proof once,
  and reference its files from the claim. Use `score_source` for each scoring objective.
- Minimize review surface: add code, tests and prose only for a concrete challenge
  requirement. Reuse the shared runner and keep generic protocol tests upstream.
  Custom checkers need compact, independently determined positive and negative cases.
- Follow the guide's "What init fills in and what you fill in" for each `TODO`.
- Supply participants and solver-launching agents with the same-revision
  [solver guide](../../docs/solving.md). Preserve the generated README/AGENTS
  discovery blocks and add challenge-specific submission instructions around them.
- Answer the legal terms in `challenge-terms.json` with the guide's "Legal terms" Part A
  walkthrough: all eight answers true makes the challenge standard, any false makes it
  bespoke with each failed item and its reason. Unanswered items are a reminder
  (`legal_terms_pending`), not an error, but Yukon will not launch the challenge until they
  are answered. Never hand-edit the generated legal README section.
  Set the same mode on the Yukon page. A standard challenge that names a party in Part B
  items 8–10 goes ahead even though `check` reports `legal_signoff_required: true`; Yukon
  notifies Legal. AGPL/SSPL code in the frozen verifier is an FYI to Legal, not a stop.
  A bespoke challenge stops for Legal: draft its Terms of Service and Privacy Policy in Google
  Docs from Legal's templates (linked in Yukon Studio's legal section and printed by
  `yukon challenge create`), guided by the recorded deviations, then request Legal's review of
  the drafts in Studio or with `yukon challenge page request-review` (see
  `yukon challenge skill`). Once Legal approves them in Slack, Yukon publishes Legal's final
  text with the page, and Legal's later edits at Yukon's next deploy. Publish the page as usual;
  never paste or edit its documents, since Yukon replaces them with Legal's text.
- Run `llm-verifier check --root DIRECTORY`. For custom checkers, prepare the configured
  pinned Docker image and run `llm-verifier test-checkers --root DIRECTORY` without
  model credentials.
- When hosted integration is needed, run `llm-verifier github --root DIRECTORY --verifier-revision FULL_COMMIT` using the same verifier pin, then rerun `check`.

Report the challenge files, validation results and remaining qualification briefly.
Static and checker validation do not establish mathematical acceptance. Report missing
framework capabilities explicitly.
