"""Legal terms: the author's Part A answers and Part B facts, and the README section they render."""

import os
from pathlib import Path
import re

from .errors import VerifierError, error_context
from .files import APACHE_LICENSE_BYTES, APACHE_LICENSE_SHA256, read_bytes, read_json
from .jsonutil import keys, sha

TERMS = "challenge-terms.json"
LICENSE = "submission/LICENSE"
LICENSE_TEXT = Path(__file__).parent / "templates" / "LICENSE-2.0.txt"
BEGIN = "<!-- llm-verifier:legal:begin -->"
END = "<!-- llm-verifier:legal:end -->"
STANDARD_TERMS = "https://yukon.org/standard-challenges/terms"
STANDARD_PRIVACY = "https://yukon.org/standard-challenges/privacy"
WEBSITE = re.compile(r"https://yukon\.org/[a-z][a-z0-9]*(?:-[a-z0-9]+)*\Z")
# Part A of Legal's Standard Challenge Launch Guide, items 1 to 8 in order.
PART_A = ("executionLocation", "publication", "ipAndPromotion", "dataInventory",
          "coveredData", "rewards", "thirdParties", "licensing")
STANDARD_FIELDS = {"partA", "requirements", "openSourceComponents", "verifier",
                   "prizeAdministrator", "promoters", "yukonPoints"}
# Legal asked for the component list in both the Challenge Terms and the Submission License section.
COMPONENTS_UNDER_LICENSE = True
SUBMISSION_LICENSE = (
    "All submissions to this challenge, including submissions that are not promoted or that fail "
    "verification, are licensed under the [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0) "
    f"upon submission, as provided in the [Terms of Service]({STANDARD_TERMS}). This applies to submissions "
    "on every branch of this repository, including those promoted to the main branch. This license covers "
    "participants' contributions only. It does not cover the challenge harness, verifier, starter code, or "
    "other materials provided by Eigen Labs. Third-party components listed in the Challenge Terms remain "
    "under their own licenses.")


def _value(ok, field):
    if not ok:
        raise VerifierError("invalid_challenge_terms: " + field)


def _line(value, maximum=400):
    # One line: values render inside a Markdown list, and a comment could forge our block markers.
    return (type(value) is str and value.strip() != "" and len(value) <= maximum
            and not any(c in value for c in "\x00\r\n") and "<!--" not in value)


def _none(value):
    return type(value) is str and value.strip().lower() == "none"


def _named(items, fields, field, limit):
    _value(type(items) is list and len(items) <= limit, field)
    for index, item in enumerate(items):
        with error_context(field, index):
            keys(item, fields)
        for name in fields:
            _value(_line(item[name]), f"{field}.{index}.{name}")


def _part_a(answers):
    with error_context("partA"):
        keys(answers, set(PART_A))
    for item in PART_A:
        _value(type(answers[item]) is bool, "partA." + item)


def load_terms(root):
    """The validated terms, or None for a challenge that has not adopted the file."""
    path = Path(root) / TERMS
    if not os.path.lexists(path):
        return None
    terms = read_json(path)
    if type(terms) is not dict or terms.get("terms") not in ("standard", "bespoke"):
        raise VerifierError("challenge_terms_undecided")
    standard = terms["terms"] == "standard"
    with error_context("challenge_terms"):
        keys(terms, {"terms", "name", "website", *(STANDARD_FIELDS if standard else {"deviations"})},
             {"deviations"} if standard else STANDARD_FIELDS)
    _value(_line(terms["name"], 160), "name")
    _value(type(terms["website"]) is str and WEBSITE.fullmatch(terms["website"]) is not None
           and len(terms["website"]) <= 96, "website")
    if "partA" in terms:
        _part_a(terms["partA"])
    if "requirements" in terms:
        _value(_line(terms["requirements"], 1000), "requirements")
    if "openSourceComponents" in terms:
        _named(terms["openSourceComponents"], ("name", "license"), "openSourceComponents", 64)
    if "verifier" in terms:
        _value(_line(terms["verifier"]), "verifier")
    if "prizeAdministrator" in terms:
        prize = terms["prizeAdministrator"]
        if not _none(prize):
            _named([prize], ("name", "program"), "prizeAdministrator", 1)
    if "promoters" in terms:
        promoters = terms["promoters"]
        _value(type(promoters) is list and len(promoters) <= 32 and all(_line(p) for p in promoters), "promoters")
    if "yukonPoints" in terms:
        _value(type(terms["yukonPoints"]) is bool, "yukonPoints")
    deviations = terms.get("deviations", [])
    if standard:
        _value(deviations == [], "deviations")
        for item in PART_A:
            if not terms["partA"][item]:
                raise VerifierError("standard_terms_require_part_a: " + item)
        return terms
    if type(deviations) is not list or not deviations:
        raise VerifierError("bespoke_terms_require_deviations")
    _named(deviations, ("item", "reason"), "deviations", len(PART_A))
    failed = [d["item"] for d in deviations]
    _value(all(item in PART_A for item in failed) and len(set(failed)) == len(failed), "deviations")
    if "partA" in terms:
        _value(set(failed) == {item for item in PART_A if not terms["partA"][item]}, "deviations")
    return terms


def signoff_required(terms):
    """Legal must sign off before launch: bespoke documents, or a party named in Part B items 8 to 10."""
    if terms["terms"] == "bespoke":
        return True
    return (not _none(terms["verifier"]) or not _none(terms["prizeAdministrator"])
            or bool(terms["promoters"]))


def legal_block(terms, config):
    """The README section `github` writes between our markers."""
    if terms["terms"] == "bespoke":
        site = terms["website"]
        body = ("## Terms of Service and Privacy Policy\n\n"
                f"- [Terms of Service]({site}/terms)\n- [Privacy Policy]({site}/privacy)")
        return f"{BEGIN}\n{body}\n{END}"
    rules = " and ".join(f"[{p}]({p})" for p in [config["rules_path"], *config.get("rules_files", [])])
    limits = config["limits"]
    components = [f"{c['name']} ({c['license']})" for c in terms["openSourceComponents"]]
    prize = terms["prizeAdministrator"]
    rewards = [f"Yukon Points under the Points Reward Rules: {'yes' if terms['yukonPoints'] else 'no'}"]
    if not _none(prize):
        rewards.append("third-party awards per item 9")
    elif not terms["yukonPoints"]:
        rewards = ["none"]
    # Labels are Part B of Legal's launch guide, word for word.
    fields = [
        ("Challenge name", terms["name"]),
        ("Challenge website", terms["website"]),
        ('Minimum hardware/software requirements (or "none")', terms["requirements"]),
        ("Modifiable surface (files participants may edit)", "`submission/`"),
        ("Evaluation, scoring and promotion rules (how submissions are checked, what the score is, "
         "what promotes to main)", "see " + rules),
        ("Submission limits and challenge-specific submission rules (additive only; may not modify the ToS)",
         f"at most {limits['max_files']} files, {limits['max_file_bytes']} bytes per file and "
         f"{limits['max_submission_bytes']} bytes in total; challenge-specific submission rules are in {rules}"),
        ('Third-party open-source components in the repository (license manifest, or "none")',
         "; ".join(components) or "none"),
        ('Third-Party Verifier (name, or "none")', "none" if _none(terms["verifier"]) else terms["verifier"]),
        ('Third-Party Prize Administrator (name and award program, or "none")',
         "none" if _none(prize) else f"{prize['name']} ({prize['program']})"),
        ('Third party Sponsor/Promoters (names, or "none")', ", ".join(terms["promoters"]) or "none"),
        ('Rewards (Yukon Points under the Points Reward Rules: yes/no; third-party awards per item 9; or "none")',
         "; ".join(rewards)),
        ("Governing Terms of Service and Privacy Policy",
         f"[Terms of Service]({STANDARD_TERMS}) and [Privacy Policy]({STANDARD_PRIVACY})"),
    ]
    lines = ["## Challenge Terms", "", "(incorporated into the Yukon Standard Challenges Terms of Service)", ""]
    lines += [f"{n}. {label}: {value}" for n, (label, value) in enumerate(fields, 1)]
    lines += ["", "## Submission License", "", SUBMISSION_LICENSE]
    if COMPONENTS_UNDER_LICENSE and components:
        lines += ["", "Third-party open-source components in the repository:", ""]
        lines += [f"- {c}" for c in components]
    return "\n".join([BEGIN, *lines, END])


def standard_terms(root):
    """Whether the challenge declares the standard documents; a challenge without the file does not."""
    path = Path(root) / TERMS
    terms = read_json(path) if os.path.lexists(path) else None
    return type(terms) is dict and terms.get("terms") == "standard"


def is_license_notice(path):
    """An unchanged copy of the Apache 2.0 text; a larger or different file is not one."""
    return (os.path.lexists(path) and os.lstat(path).st_size == APACHE_LICENSE_BYTES
            and sha(read_bytes(path, APACHE_LICENSE_BYTES)) == APACHE_LICENSE_SHA256)


def require_submission_license(root, candidate):
    """A standard challenge's candidate keeps the Apache 2.0 text in its LICENSE byte for byte.

    Enforced once `github` has written the notice with benchmark.json, as hosted evaluation always has.
    Returns whether the challenge is standard: only then do snapshots leave that notice out.
    """
    if not standard_terms(root):
        return False
    if not os.path.lexists(Path(root) / "benchmark.json"):
        return True
    path = Path(candidate) / "LICENSE"
    if not os.path.lexists(path):
        raise VerifierError("submission_license_missing")
    if not is_license_notice(path):
        raise VerifierError("submission_license_modified")
    return True
