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
# The bare domain redirects to www, so authors may paste either form.
WEBSITE = re.compile(r"https://(?:www\.)?yukon\.org/[a-z][a-z0-9]*(?:-[a-z0-9]+)*\Z")
# Part A of Legal's Standard Challenge Launch Guide, items 1 to 8 in order.
PART_A = ("executionLocation", "publication", "ipAndPromotion", "dataInventory",
          "coveredData", "rewards", "thirdParties", "licensing")
SUBMISSION_LICENSE = (
    "All submissions to this challenge, including submissions that are not promoted or that fail "
    "verification, are licensed under the [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0) "
    f"upon submission, as provided in the [Terms of Service]({STANDARD_TERMS}). This applies to submissions "
    "on every branch of this repository, including those promoted to the main branch. This license covers "
    "participants' contributions only. It does not cover the challenge harness, verifier, starter code, or "
    "other materials provided by Eigen Labs. Third-party components listed in Section 7 of the Challenge "
    "Terms remain under their own licenses.")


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


def _todo(value):
    # The starter's placeholders: "TODO" and "TODO: ...".
    return type(value) is str and value.startswith("TODO")


def _prize(value):
    if not _none(value):
        _named([value], ("name", "program"), "prizeAdministrator", 1)


# Part B facts a standard challenge must give; a bespoke challenge may leave them out.
STANDARD_FACTS = (
    ("requirements", lambda v: _value(_line(v, 1000), "requirements")),
    ("openSourceComponents", lambda v: _named(v, ("name", "license"), "openSourceComponents", 64)),
    ("verifier", lambda v: _value(_line(v), "verifier")),
    ("prizeAdministrator", _prize),
    ("promoters", lambda v: _value(type(v) is list and len(v) <= 32 and all(_line(p) for p in v), "promoters")),
    ("yukonPoints", lambda v: _value(type(v) is bool, "yukonPoints")),
)


def load_terms(root):
    """The validated terms, or None for a challenge that has not adopted the file.

    Part A decides the mode: standard when all eight answers are true, bespoke otherwise. An explicit
    `terms` must agree. Unfinished answers (null, a TODO placeholder, a missing field, a false item
    without a deviation) are listed in `pending`, and `terms` is None until none are left. Whatever is
    filled in is validated as before, so a contradiction still fails.
    """
    path = Path(root) / TERMS
    if not os.path.lexists(path):
        return None
    terms = read_json(path)
    _value(type(terms) is dict, "challenge_terms")
    with error_context("challenge_terms"):
        keys(terms, set(), {"terms", "name", "website", "deviations", "partA", *dict(STANDARD_FACTS)})
    declared = terms.get("terms", "TODO")
    _value(declared in ("standard", "bespoke", "TODO"), "terms")
    pending = []

    def fact(field, valid, needed=True):
        value = terms.get(field)
        if value is None or _todo(value):
            if needed:
                pending.append(field)
        else:
            valid(value)

    answers = terms.get("partA")
    if answers is None or _todo(answers):
        answers = {}
        if declared != "bespoke":  # a bespoke form written before Part A was recorded may omit it
            pending.append("partA")
    else:
        _value(type(answers) is dict and set(answers) <= set(PART_A), "partA")
        for item in PART_A:
            if answers.get(item) is None:
                pending.append("partA." + item)
            else:
                _value(type(answers[item]) is bool, "partA." + item)
    failed = [item for item in PART_A if answers.get(item) is False]
    if declared == "standard" and failed:
        raise VerifierError("standard_terms_require_part_a: " + failed[0])
    if len(answers) == len(PART_A) and None not in answers.values():
        mode = "bespoke" if failed else "standard"
        _value(declared in ("TODO", mode), "terms")
    else:
        mode = "bespoke" if declared == "bespoke" and not answers else None
    fact("name", lambda v: _value(_line(v, 160), "name"))
    fact("website", lambda v: _value(type(v) is str and WEBSITE.fullmatch(v) is not None and len(v) <= 96, "website"))
    for field, valid in STANDARD_FACTS:
        fact(field, valid, needed=mode != "bespoke")
    deviations = terms.get("deviations", [])
    _named(deviations, ("item", "reason"), "deviations", len(PART_A))
    listed = [d["item"] for d in deviations]
    # A deviation for an item Part A answers true contradicts it.
    _value(set(listed) <= set(PART_A) and len(set(listed)) == len(listed)
           and not any(answers.get(item) is True for item in listed), "deviations")
    pending += ["deviations." + item for item in failed if item not in listed]
    if mode == "bespoke" and not answers and not listed:
        pending.append("deviations")
    terms["terms"] = None if pending else mode
    terms["pending"] = pending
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
    return "\n".join([BEGIN, *lines, END])


def standard_terms(root):
    """Whether the challenge uses the standard documents: a complete standard form. Without the file,
    or while the form is unfinished, it does not, so no LICENSE is required or left out of snapshots."""
    path = Path(root) / TERMS
    if not os.path.lexists(path):
        return False
    try:
        return load_terms(root)["terms"] == "standard"
    except VerifierError:
        # A form check would refuse. An explicit mode keeps its earlier reading; without one the mode
        # is unknown, so fail closed rather than drop the LICENSE rule a standard README promises.
        terms = read_json(path)
        if type(terms) is not dict or terms.get("terms", "TODO") == "TODO":
            raise
        return terms["terms"] == "standard"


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
