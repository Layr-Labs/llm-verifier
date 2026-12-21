"""Closed organizer configuration and exact Yukon policy selection."""

from pathlib import Path
import re

from .errors import VerifierError
from .files import outside, read_bytes, relative, snapshot_declared, utf8, validate_files
from .input_schema import validate_schema
from .jsonutil import canonical, integer, keys, loads, number, text
from .scoring import validate_sources
from .evidence import POLICY_ID, policy_id
from .preprocessing import validate_adapter
from .structured_claims import validate_config as validate_structured_config
from .structured_metrics import validate_config as validate_structured_metrics

DEFAULT_IMAGE = "python:3.12.12-slim-bookworm@sha256:2986c55feb36e6cae00fa1fefb454283e4b33f35e75ff8bdd123b134130be301"
IMAGE = re.compile(r"(?:docker\.io/library/)?python:[A-Za-z0-9._-]+@sha256:[a-f0-9]{64}\Z")
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")
# default, minimum, hard maximum. Time budgets reserve full allotted slots,
# not observed fast completion, so a judge cannot buy unlimited cheap reruns.
LIMITS = {
    "max_files": (32, 1, 128), "max_file_bytes": (65536, 1, 262144),
    "max_submission_bytes": (262144, 1, 1048576),
    "max_initial_runs": (3, 0, 12), "max_followups": (3, 0, 8),
    "run_seconds": (20, 1, 120), "initial_seconds": (60, 1, 600),
    "followup_seconds": (60, 1, 600), "total_seconds": (60, 1, 600),
    "stdout_bytes": (65536, 64, 262144), "stderr_bytes": (65536, 64, 262144),
    "total_output_bytes": (393216, 128, 4194304),
    "memory_mb": (256, 64, 1024), "cpus": (1, 1, 4),
    "pids": (32, 8, 128), "tmpfs_mb": (16, 1, 64),
    "max_prompt_bytes": (2097152, 1024, 8388608),
    "total_review_seconds": (180, 1, 3600), "total_provider_requests": (4, 1, 64),
    "total_review_tokens": (262144, 128, 2097152),
}
PROVIDER_DEFAULTS = {"max_completion_tokens": 8192, "timeout_seconds": 60, "max_attempts": 2,
                     "max_response_bytes": 262144, "response_format": "json_schema"}
# Provider-specific settings; each is rejected for every other provider.
PROVIDER_SPECIFIC = {"openai": {"background"}, "openrouter": {"zdr", "data_collection", "upstream"}}
OPENROUTER_DEFAULTS = {"zdr": True, "data_collection": "deny"}


def identifier(value):
    if type(value) is not str or not ID.fullmatch(value):
        raise VerifierError("invalid_identifier")


def normalize(raw):
    keys(raw, {"version", "id", "rules_path", "review_standard", "objectives", "allow_unscored", "policies", "supported_policies", "provider"}, {"limits", "runtime", "checkers", "evidence_policy", "manifest_preprocessor", "acceptance_policy", "rules_files", "submission_selector", "judging", "structured_claims", "structured_metrics"})
    if "judging" in raw:
        from .judges import selection
        selection(raw["judging"])
    if type(raw["version"]) is not int or raw["version"] != 1:
        raise VerifierError("unsupported_config_version")
    if raw.get("acceptance_policy", POLICY_ID) not in (POLICY_ID, "exploratory-v1"):
        raise VerifierError("unsupported_acceptance_policy")
    validate_structured_config(raw)
    validate_structured_metrics(raw)
    identifier(raw["id"])
    if "manifest_preprocessor" in raw:
        validate_adapter(raw["manifest_preprocessor"])
    if raw.get("evidence_policy", policy_id(raw)) != policy_id(raw):
        raise VerifierError("mandatory_evidence_policy")
    relative(raw["rules_path"])
    extra_rules = raw.get("rules_files", [])
    if type(extra_rules) is not list or len(extra_rules) > 16:
        raise VerifierError("rules_files_limit")
    for path in extra_rules:
        relative(path)
    if len(set(extra_rules)) != len(extra_rules) or raw["rules_path"] in extra_rules:
        raise VerifierError("duplicate_rules_file")
    if "submission_selector" in raw:
        selector = raw["submission_selector"]
        keys(selector, {"path", "directory"})
        relative(selector["path"])
        relative(selector["directory"])
        outside(Path(selector["path"]), Path(selector["directory"]))
    text(raw["review_standard"], 2000)
    if type(raw["allow_unscored"]) is not bool:
        raise VerifierError("allow_unscored_boolean")
    objectives = raw["objectives"]
    if type(objectives) is not list or len(objectives) > 8:
        raise VerifierError("objective_count")
    names = set()
    for item in objectives:
        keys(item, {"name", "direction", "unit", "semantics"}, {"score_source", "score_minimum", "score_maximum"})
        identifier(item["name"])
        if item["name"] in names or item["direction"] not in ("+", "-"):
            raise VerifierError("objective_identity")
        names.add(item["name"])
        text(item["unit"], 100)
        text(item["semantics"], 4000)
    if not objectives and not raw["allow_unscored"]:
        raise VerifierError("zero_objectives_require_unscored")
    keys(raw["policies"], {"scoring", "validity"})
    keys(raw["supported_policies"], {"scoring", "validity"})
    for field in ("scoring", "validity"):
        options = raw["supported_policies"][field]
        if type(options) is not list or not 1 <= len(options) <= 16:
            raise VerifierError("policy_options")
        selectors = set()
        for option in options:
            keys(option, {"selector", "instructions"})
            encoded = canonical(option["selector"])
            if len(encoded) > 8192 or encoded in selectors:
                raise VerifierError("policy_selector")
            selectors.add(encoded)
            text(option["instructions"], 16000)
        if canonical(raw["policies"][field]) not in selectors:
            raise VerifierError("unsupported_default_policy")
    supplied = raw.get("limits", {})
    keys(supplied, set(), set(LIMITS) | {"max_concurrent_calls"})
    if "judging" not in raw and "total_review_tokens" in supplied:
        raise VerifierError("review_tokens_require_judging")
    limits = {name: supplied.get(name, spec[0]) for name, spec in LIMITS.items()
              if name != "total_review_tokens" or "judging" in raw}
    if "judging" in raw:
        limits["total_provider_requests"] = supplied.get("total_provider_requests", 24)
        limits["total_review_seconds"] = supplied.get("total_review_seconds", 1800)
    for name, (_, low, high) in LIMITS.items():
        if name in limits:
            integer(limits[name], low, high)
    if "max_concurrent_calls" in supplied:
        integer(supplied["max_concurrent_calls"], 1, 64)
        limits["max_concurrent_calls"] = supplied["max_concurrent_calls"]
    checkers = raw.get("checkers", [])
    if type(checkers) is not list or len(checkers) > 16:
        raise VerifierError("checker_count")
    checker_ids, paths = set(), set()
    for checker in checkers:
        keys(checker, {"id", "description", "source", "files", "input_schema", "output_schema", "required_for_score"})
        identifier(checker["id"])
        if checker["id"] in checker_ids:
            raise VerifierError("duplicate_checker_id")
        checker_ids.add(checker["id"])
        text(checker["description"], 4000)
        source = relative(checker["source"])
        bundle = checker["files"]
        if type(bundle) is not list or not 1 <= len(bundle) <= limits["max_files"]:
            raise VerifierError("checker_file_count")
        for path in bundle:
            relative(path)
        if len(set(bundle)) != len(bundle) or source not in bundle or not source.endswith(".py"):
            raise VerifierError("checker_python_entrypoint")
        paths.update(bundle)
        for field in ("input_schema", "output_schema"):
            validate_schema(checker[field])
            if checker[field]["type"] != "object":
                raise VerifierError("checker_schema_root_object_required")
        if type(checker["required_for_score"]) is not bool:
            raise VerifierError("required_for_score_boolean")
        output = checker["output_schema"]
        if checker["required_for_score"] and (
            "passed" not in output["required"] or output["properties"].get("passed") != {"type": "boolean"}
        ):
            raise VerifierError("required_checker_boolean_passed")
    if len(paths) > limits["max_files"]:
        raise VerifierError("checker_registry_file_limit")
    validate_sources(objectives, checkers)
    runtime = raw.get("runtime", {"image": DEFAULT_IMAGE, "platform": "linux/amd64"})
    keys(runtime, {"image", "platform"})
    if type(runtime["image"]) is not str or not IMAGE.fullmatch(runtime["image"]) or runtime["platform"] != "linux/amd64":
        raise VerifierError("pinned_python_runtime_required")
    provider = normalize_provider(raw["provider"])
    return loads(canonical({**raw, "evidence_policy": policy_id(raw), "limits": limits, "runtime": runtime, "provider": provider}))


def normalize_provider(raw):
    keys(raw, {"model"}, set(PROVIDER_DEFAULTS) | {"name", "reasoning_effort"} | set().union(*PROVIDER_SPECIFIC.values()))
    name = raw.get("name", "openai")
    if type(name) is not str or name not in PROVIDER_SPECIFIC:
        raise VerifierError("provider_unsupported")
    if any(key in raw for other, fields in PROVIDER_SPECIFIC.items() if other != name for key in fields):
        raise VerifierError("provider_settings")
    # OpenAI is the omitted default so historical configs keep their exact hashes.
    provider = {k: v for k, v in {**PROVIDER_DEFAULTS, **raw}.items() if k != "name"}
    if name == "openrouter":
        provider = {"name": name, **OPENROUTER_DEFAULTS, **provider}
    # No fallback aliases, list of models or implicitly selected user defaults.
    # OpenRouter IDs are vendor-qualified; its own routers are never selected.
    pattern = r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,199}" if name == "openai" else r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}/[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}"
    if (type(provider["model"]) is not str
            or not re.fullmatch(pattern, provider["model"])
            or provider["model"].lower() in {"auto", "default"}
            or provider["model"].lower().startswith("openrouter/")):
        raise VerifierError("explicit_provider_model_required")
    integer(provider["max_completion_tokens"], 128, 131072)
    integer(provider["timeout_seconds"], 1, 1800)
    integer(provider["max_attempts"], 1, 3)
    integer(provider["max_response_bytes"], 1024, 1048576)
    if provider["response_format"] not in ("json_schema", "json_object"):
        raise VerifierError("provider_settings")
    if "background" in provider and type(provider["background"]) is not bool:
        raise VerifierError("provider_settings")
    if "reasoning_effort" in provider and (
        type(provider["reasoning_effort"]) is not str
        or provider["reasoning_effort"] not in ("none", "minimal", "low", "medium", "high", "xhigh", "max")
        or name == "openrouter" and provider["reasoning_effort"] == "max"
    ):
        raise VerifierError("provider_settings")
    if name == "openrouter" and (
        type(provider["zdr"]) is not bool or provider["data_collection"] not in ("allow", "deny")
        or "upstream" in provider and (type(provider["upstream"]) is not str
                                       or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}(/[a-z0-9][a-z0-9._-]{0,63})?", provider["upstream"]))
    ):
        raise VerifierError("provider_settings")
    return loads(canonical(provider))


def submission_references_enabled(admission):
    """Validate the public admission dialect; absence never enables references."""
    if admission is None:
        return False
    if (type(admission) is not dict or set(admission) != {"version", "submissionReferencesEnabled"}
            or type(admission["version"]) is not int or admission["version"] != 1
            or type(admission["submissionReferencesEnabled"]) is not bool):
        raise VerifierError("unsupported_admission_policy")
    return admission["submissionReferencesEnabled"]


def select_evaluation(config, evaluation=None):
    if evaluation is None:
        evaluation = {"policies": config["policies"], "fields": {"scores": True, "validity": True}}
    keys(evaluation, {"policies", "fields"}, {"admission"})
    keys(evaluation["policies"], {"scoring", "validity"})
    keys(evaluation["fields"], {"scores", "validity"})
    if any(type(v) is not bool for v in evaluation["fields"].values()) or not any(evaluation["fields"].values()):
        raise VerifierError("evaluation_fields")
    submission_references_enabled(evaluation.get("admission"))
    instructions = {}
    for field in ("scoring", "validity"):
        selected = canonical(evaluation["policies"][field])
        match = [p for p in config["supported_policies"][field] if canonical(p["selector"]) == selected]
        if len(match) != 1:
            raise VerifierError("unsupported_selected_policy")
        instructions[field] = match[0]["instructions"]
    return loads(canonical(evaluation)), instructions


def resolve_submission(root, config_path, requested="submission"):
    """Resolve an inert selector; it can only select within the configured directory."""
    root = Path(root)
    config = normalize(loads(read_bytes(root / relative(config_path), 262144)))
    selector = config.get("submission_selector")
    if selector is None:
        return relative(requested)
    selected = (utf8(read_bytes(root / selector["path"], 513)).strip()
                if requested == "submission" else requested)
    selected = relative(selected)
    directory = selector["directory"]
    if selected != directory and not selected.startswith(directory + "/"):
        raise VerifierError("submission_outside_directory")
    return selected


def load_config(root, config_path, submission_path, evaluation=None):
    root = Path(root)
    config_path, submission_path = relative(config_path), relative(submission_path)
    outside(root / config_path, root / submission_path)
    config = normalize(loads(read_bytes(root / config_path, 262144)))
    if "submission_selector" in config:
        outside(root / config["submission_selector"]["path"], root / submission_path)
    outside(root / config["rules_path"], root / submission_path)
    rules = utf8(read_bytes(root / config["rules_path"], 131072))
    for path in config.get("rules_files", []):
        outside(root / path, root / submission_path)
        rules += "\n\nProtected rules file: " + path + "\n" + utf8(read_bytes(root / path, 131072))
    text(rules, 131072)
    evaluation, instructions = select_evaluation(config, evaluation)
    paths = {path for checker in config.get("checkers", []) for path in checker["files"]}
    checker_files = snapshot_declared(root, paths, root / submission_path, config["limits"])
    effective = {"config": config, "rules": rules, "evaluation": evaluation, "policy_instructions": instructions,
                 "checker_files": checker_files}
    if "judging" in config:
        from .judges import load_judging
        effective["judging"] = load_judging(root, config["judging"], root / submission_path,
                                          config["provider"], config["limits"])
    return effective


def verify_effective(effective):
    keys(effective, {"config", "rules", "evaluation", "policy_instructions", "checker_files"}, {"judging"})
    if canonical(normalize(effective["config"])) != canonical(effective["config"]):
        raise VerifierError("noncanonical_config")
    text(effective["rules"], 131072)
    _, instructions = select_evaluation(effective["config"], effective["evaluation"])
    if canonical(instructions) != canonical(effective["policy_instructions"]):
        raise VerifierError("policy_binding")
    paths = {path for checker in effective["config"].get("checkers", []) for path in checker["files"]}
    validate_files(effective["checker_files"], effective["config"]["limits"], empty=True)
    if set(effective["checker_files"]) != paths:
        raise VerifierError("checker_bundle_binding")
    if ("judging" in effective) != ("judging" in effective["config"]):
        raise VerifierError("judge_configuration_required")
    if "judging" in effective:
        from .judges import verify_judging
        verify_judging(effective["judging"], effective["config"]["judging"],
                       effective["config"]["provider"], effective["config"]["limits"])
