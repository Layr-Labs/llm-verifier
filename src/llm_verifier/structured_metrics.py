"""Publish accepted structured claims as score-artifact metrics (opt-in).

A protected organizer mapping copies one key of each accepted original
structured claim into a closed metrics envelope beside the numeric scores, for
example the `metrics.<path>` object a Yukon metrics-frontier page reads. The
verifier interprets no domain value: it copies exact reviewed bytes, binds them
to the intake and dossier, and emits nothing unless the whole claim set was
accepted. Comparison and domain validation remain the consumer's.
"""
import re

from .errors import VerifierError, error_context
from .jsonutil import keys
from . import structured_claims

MODE = "structured-metrics-v1"
KEY = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")
LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,159}")
RESERVED = {"intake_sha256", "dossier_sha256", "resources", "constructor", "prototype", "__proto__"}
RECORD_FIELDS = {"statement", "source_sha256", "evidence"}
MAX_CLAIM = 31  # submission.json carries at most 32 claims

REVIEW_INSTRUCTIONS = """MANDATORY STRUCTURED METRICS MAP structured-metrics-v1.
The requirements of this structured metrics map apply only when at least one
original claim carries a structured object. If none does, this map publishes
nothing and is not by itself a reason to reject; review the claims under the
protected rules as usual.
Otherwise, the protected structured_metrics map publishes the accepted structured
value of each listed original claim index under the listed metric key, with any
listed match fields and the protected envelope. valid=true additionally attests
that EVERY mapped claim index is the claim for the resource its key names, so its
value is published under the right key. If a mapped claim index holds a different
resource, the claims are out of the order this map requires, a mapped claim lacks
the value or match fields, or a mapped claim's structured object gives any
envelope field a value other than the protected envelope's, reject the original
claim set. Never re-map, reorder or repair claims to fit the map.
"""


def _key(value, code):
    if type(value) is not str or not KEY.fullmatch(value) or value in RESERVED:
        raise VerifierError(code)


def enabled(config):
    return "structured_metrics" in config


def validate_config(config):
    if not enabled(config):
        return
    if not structured_claims.enabled(config):
        raise VerifierError("structured_metrics_require_structured_claims")
    spec = config["structured_metrics"]
    keys(spec, {"version", "path", "envelope", "value", "resources"})
    if spec["version"] != MODE:
        raise VerifierError("unsupported_structured_metrics")
    _key(spec["path"], "structured_metrics_path")
    _key(spec["value"], "structured_metrics_value")
    if spec["value"] in RECORD_FIELDS:
        raise VerifierError("structured_metrics_value")
    envelope = spec["envelope"]
    if type(envelope) is not dict or not 1 <= len(envelope) <= 16:
        raise VerifierError("structured_metrics_envelope")
    for name, value in envelope.items():
        _key(name, "structured_metrics_envelope")
        if type(value) is not str or not LABEL.fullmatch(value):
            raise VerifierError("structured_metrics_envelope")
    resources = spec["resources"]
    if type(resources) is not list or not 1 <= len(resources) <= 16:
        raise VerifierError("structured_metrics_resources")
    for entry in resources:
        keys(entry, {"claim", "key"}, {"match"})
        if type(entry["claim"]) is not int or not 0 <= entry["claim"] <= MAX_CLAIM:
            raise VerifierError("structured_metrics_resources")
        _key(entry["key"], "structured_metrics_resources")
        match = entry.get("match", {})
        if type(match) is not dict or ("match" in entry and not 1 <= len(match) <= 8):
            raise VerifierError("structured_metrics_match")
        for name, value in match.items():
            _key(name, "structured_metrics_match")
            if name == spec["value"] or type(value) is not str or not LABEL.fullmatch(value):
                raise VerifierError("structured_metrics_match")
            # No claim could satisfy both; the same value in both is redundant but fine.
            if name in envelope and envelope[name] != value:
                raise VerifierError("structured_metrics_match_envelope_conflict")
    if (len({e["claim"] for e in resources}) != len(resources)
            or len({e["key"] for e in resources}) != len(resources)):
        raise VerifierError("structured_metrics_duplicate_resource")


def check_claims(spec, structured):
    """Refuse claims the protected map can never publish.

    `structured` maps each original claim index carrying a structured object to
    that object. Admission checks the declared claims and finalization the
    accepted ones, with the same rules. A set with no structured claim at all
    has nothing to publish and is not refused.
    """
    if not structured:
        return
    for entry in spec["resources"]:
        with error_context("claims", entry["claim"]):
            claimed = structured.get(entry["claim"])
            if claimed is None or spec["value"] not in claimed:
                raise VerifierError("structured_metrics_claim_missing")
            if any(name in claimed and claimed[name] != value for name, value in spec["envelope"].items()):
                raise VerifierError("structured_metrics_envelope_mismatch")
            # The claim index is the candidate's order: a protected match pins which
            # resource each index must carry, so a reordered set cannot be published
            # under another resource's key.
            if any(claimed.get(name) != value for name, value in entry.get("match", {}).items()):
                raise VerifierError("structured_metrics_resource_mismatch")


def validate_claims(config, claims):
    """Admission: refuse before any experiment or review, like score bounds."""
    if enabled(config):
        check_claims(config["structured_metrics"], {
            index: claim["structured"] for index, claim in enumerate(claims)
            if type(claim) is dict and "structured" in claim})


def metrics(result):
    """The metrics object for a sealed, already-verified dossier, or None.

    None unless the organizer opted in, the review accepted the whole claim
    set, and the requested projection carries a scores field (a tuple or null). A missing claim, missing
    value or a structured object contradicting the protected envelope or match
    fails closed instead of publishing a partial envelope. Admission already
    refuses such sets; this is the backstop.
    """
    data = result["data"]
    config = data["phases"][0]["data"]["effective"]["config"]
    if not enabled(config) or result["simulation"] or not data["judgment"]["valid"]:
        return None
    # A validity-only projection omits "scores"; a valid unscored one carries
    # scores: null and still publishes, so a challenge can rank by metrics alone.
    if "scores" not in data["yukon_projection"]:
        return None
    # A valid unscored projection can also mean "accepted, but not eligible for a
    # score": a required score check unsatisfied, or a declared score outside its
    # bounds. Metrics must not let such a result rank where scores could not.
    gate = data.get("score_gate", {})
    if not gate.get("satisfied", True):
        return None
    if any(b["status"] not in ("ready", "unavailable") for b in gate.get("bindings", [])):
        return None
    spec = config["structured_metrics"]
    accepted = {r["claim"]: r for r in data["accepted_structured_claims"]}
    # Accepted research with no structured claim at all has nothing to publish and
    # stays a valid result; a set that maps some claims but not others fails closed.
    if not accepted:
        return None
    check_claims(spec, {claim: record["structured"] for claim, record in accepted.items()})
    resources = {}
    for entry in spec["resources"]:
        record = accepted[entry["claim"]]
        resources[entry["key"]] = {
            "statement": record["statement"], spec["value"]: record["structured"][spec["value"]],
            "source_sha256": record["source_sha256"], "evidence": record["evidence"],
        }
    return {spec["path"]: {**spec["envelope"], "intake_sha256": data["phases"][0]["sha256"],
                           "dossier_sha256": result["sha256"], "resources": resources}}
