"""Group guard: never judge a claim about a subgroup with numbers from the whole cohort.

A claim like "TP53 is mutated in about a third of stage III tumors" is about stage III tumors only. If the check that
ran counted all tumors (because it has no way to narrow to stage III), its number answers a different question, and
"supported" or "contradicted" would be a false verdict. This guard finds the groups a claim restricts itself to, looks
for each one in what the check actually counted (its population, summary and sub-check labels), and when a group was
not applied it turns the verdict into insufficient evidence, keeps the whole-cohort number as context only, and says
which group couldn't be applied and what would be needed.

    from auditor.group_guard import apply_group_guard
    res = apply_group_guard(sentence_text, res)
"""
from __future__ import annotations

import re

from .checks import Result

ROMAN = r"(?:iv|i{1,3}|[1-4])[abc]?"
# where a claim names the group a number is taken within: "of / in / among / from ... tumors|patients|..."
NOUN = r"(?:tumou?rs?|cases|samples|cancers?|carcinomas?|patients|women|men|individuals|people|group|subgroup|cohort|disease)"
GROUP_PHRASE = re.compile(r"\b(?:of|in|among|from|for|within|across|amongst)\s+(?P<g>[^.;:]{0,80}?\b" + NOUN + r"\b"
                          r"(?:\s+(?:with|who|whose|that|aged|over|under|older|younger|above|below|from|in|on|treated|"
                          r"receiving|at)\b[^.;:]{0,50})?)", re.I)

# (plain name, how a claim names the group, how a check that applied it describes it)
GROUPS = [
    ("stage {0}", r"\bstage\s+(" + ROMAN + r")\b", r"\bstage\b"),
    ("grade {0}", r"\bgrade\s+([1-3]|i{1,3})\b", r"\bgrade\b"),
    ("lobular tumors", r"\blobular\b", r"\blobular\b"),
    ("ductal tumors", r"\bductal\b", r"\bductal\b"),
    ("{0} tumors", r"\b(mucinous|medullary|metaplastic|inflammatory)\b", r"\b(mucinous|medullary|metaplastic|inflammatory)\b"),
    ("metastatic disease", r"\bmetasta\w*", r"\bmetasta\w*"),
    ("{0}menopausal patients", r"\b(pre|peri|post)-?menopausal\b", r"menopaus"),
    ("{0} patients", r"\b(black|white|asian|african[- ]american|hispanic|latina?|latinx|caucasian|indigenous)\b",
     r"\b(race|ethnic|black|white|asian|african|hispanic|latin|caucasian)\w*"),
    ("male patients", r"\b(male|men)\b", r"\b(gender|sex|male)\b"),
    ("node-{0} tumors", r"\b(?:lymph[- ])?node[- ](positive|negative)\b", r"\bnode|lymph"),
    ("patients {0}", r"\b((?:aged\s+)?(?:over|under|above|below|older than|younger than|at least|less than)\s+\d{2}"
                     r"(?:\s+years?)?(?:\s+(?:old|of age))?|aged\s+\d{2}\s*(?:-|to|–)\s*\d{2}|\d{2}\s+(?:and|or)\s+"
                     r"(?:older|younger|over|under|above|below))", r"\bage\w*\b|\byears?\b"),
    ("{0} tumors", r"\b(luminal(?:[- ]?[ab])?|basal(?:[- ]?like)?|her2[- ]?enriched|normal[- ]like|claudin[- ]low)\b",
     r"luminal|lum[ab]|basal|her2[- ]?enriched|normal|claudin|pam50"),
    ("triple-negative tumors", r"\b(triple[- ]negative|tnbc)\b", r"triple[- ]negative"),
    ("hormone receptor-{0} tumors", r"\b(?:hormone[- ]receptor|hr)\s*[- ]?(positive|negative|\+|-)(?![\w])",
     r"hormone receptor|\bhr[- ]?(positive|negative)"),
    ("{0}-{1} tumors", r"\b(er|pr|her2|estrogen[- ]receptor|progesterone[- ]receptor)\s*[- ]?(positive|negative|\+|-)(?![\w])",
     r"\b(er|pr|her2)[- ](positive|negative)|estrogen|progesterone|receptor"),
    ("{0}-mutant tumors", r"\b([A-Z][A-Z0-9]{1,9})[- ](?:mutant|mutated|wild[- ]type)\b", r"mutat|wild"),
    ("treated patients", r"\b(treated with|who received|receiving|on (?:adjuvant|neoadjuvant)|after (?:chemo|surgery)|"
                         r"chemotherapy|radiotherapy|tamoxifen|trastuzumab|endocrine therapy)\b", r"treat|therap|drug"),
]
DEFAULT = re.compile(r"^\s*(?:all\s+|the\s+)?(?:primary\s+)?(?:breast\s+)?" + NOUN + r"\s*$", re.I)


def _found(text: str) -> list[tuple[str, str]]:
    """(plain name, how a check that applied it describes it) for each subgroup the claim restricts its number to."""
    found: list[tuple[str, str]] = []
    for m in GROUP_PHRASE.finditer(text):
        g = m.group("g")
        if DEFAULT.match(g):
            continue
        for name, pat, applied in GROUPS:
            for gm in re.finditer(pat, g, 0 if "mutant" in name else re.I):
                parts = [(x or "").upper() if re.fullmatch(r"er|pr|her2|hr|tnbc|i{1,3}v?|iv|[1-4][abc]?|i{1,3}[abc]|iv[abc]",
                                                          x or "", re.I) else (x or "").lower() for x in gm.groups()]
                label = name.format(*(parts or [gm.group(0)])).replace("-+", "-positive").replace("--", "-negative")
                if label not in [f[0] for f in found]:
                    found.append((label, applied))
    return found


def claim_groups(text: str) -> list[str]:
    """The subgroups a claim restricts its number to, in plain words ("stage III tumors", "patients over 60")."""
    return [label for label, _ in _found(text)]


def missing_groups(text: str, res: Result) -> list[str]:
    """Subgroups the claim names that the check did not apply."""
    applied = " ".join([res.population or "", res.summary or ""] + [sc.label for sc in res.subchecks])
    return [label for label, pat in _found(text) if not re.search(pat, applied, re.I)]


def apply_group_guard(text: str, res: Result) -> Result:
    if res.verdict not in ("supported", "contradicted"):
        return res
    miss = missing_groups(text, res)
    if not miss:
        return res
    groups = ", ".join(miss)
    counted = res.population or "the whole cohort"
    for sc in res.subchecks:
        sc.ok = None                                  # still shown, but only as context
    res.limitation = (f"The claim is about {groups} only, but this check counted {counted}. Its number answers a "
                      f"different question, so it is shown for context and not used to judge the claim. "
                      + res.limitation).strip()
    res.summary = (f"Can't check for {groups}: the tool could not narrow its count to that group. "
                   f"Context only (not this group): {res.summary}")
    res.needed = (f"A count restricted to {groups}: a check that filters on the field recording it, "
                  f"or a reviewer counting by hand.")
    res.verdict, res.correct_value, res.confidence = "insufficient_evidence", None, "low"
    return res
