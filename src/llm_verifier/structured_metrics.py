"""Publish accepted structured claims as score-artifact metrics (opt-in).

A protected organizer mapping copies one key of each accepted original
structured claim into a closed metrics envelope beside the numeric scores, for
example the `metrics.<path>` object a Yukon metrics-frontier page reads. The
verifier interprets no domain value: it copies exact reviewed bytes, binds them
to the intake and dossier, and emits nothing unless the whole claim set was
accepted. Comparison and domain validation remain the consumer's.
"""
import re

from .errors import VerifierError
from .jsonutil import keys
from . import structured_claims

MODE = "structured-metrics-v1"
KEY = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")
LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,159}")
RESERVED = {"intake_sha256", "dossier_sha256", "resources", "constructor", "prototype", "__proto__"}
RECORD_FIELDS = {"statement", "source_sha256", "evidence"}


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
        keys(entry, {"claim", "key"})
        if type(entry["claim"]) is not int or not 0 <= entry["claim"] < 256:
            raise VerifierError("structured_metrics_resources")
        _key(entry["key"], "structured_metrics_resources")
    if (len({e["claim"] for e in resources}) != len(resources)
            or len({e["key"] for e in resources}) != len(resources)):
        raise VerifierError("structured_metrics_duplicate_resource")


def metrics(result):
    """The metrics object for a sealed, already-verified dossier, or None.

    None unless the organizer opted in, the review accepted the whole claim
    set, and the requested projection carries scores. A missing claim, missing
    value or a structured object contradicting the protected envelope fails
    closed instead of publishing a partial envelope.
    """
    data = result["data"]
    config = data["phases"][0]["data"]["effective"]["config"]
    if not enabled(config) or result["simulation"] or not data["judgment"]["valid"]:
        return None
    if data["yukon_projection"].get("scores") is None:
        return None
    spec = config["structured_metrics"]
    accepted = {r["claim"]: r for r in data["accepted_structured_claims"]}
    resources = {}
    for entry in spec["resources"]:
        record = accepted.get(entry["claim"])
        if record is None or spec["value"] not in record["structured"]:
            raise VerifierError("structured_metrics_claim_missing")
        claimed = record["structured"]
        if any(name in claimed and claimed[name] != value for name, value in spec["envelope"].items()):
            raise VerifierError("structured_metrics_envelope_mismatch")
        resources[entry["key"]] = {
            "statement": record["statement"], spec["value"]: claimed[spec["value"]],
            "source_sha256": record["source_sha256"], "evidence": record["evidence"],
        }
    return {spec["path"]: {**spec["envelope"], "intake_sha256": data["phases"][0]["sha256"],
                           "dossier_sha256": result["sha256"], "resources": resources}}
