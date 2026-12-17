"""Group guard: a claim about a subgroup must never be judged with numbers from the whole cohort.

  python tests/test_groups.py
Before the guard, "TP53 is mutated in about a third of stage III tumors" came back SUPPORTED: the checker ignored
"stage III" and counted all tumors. Each claim below names a group; the expected verdict is either
  "judged"  - the tool can narrow to that group, so it gives supported or contradicted, or
  "cannot"  - it can't narrow to it, so it must say insufficient evidence and name the group.
Claims where the group is what's being measured ("Stage IIA accounts for a third of tumors") must still be judged.
"""
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from auditor.audit import run_audit  # noqa: E402
from auditor.group_guard import claim_groups  # noqa: E402
from auditor.release import Release  # noqa: E402

CH = ROOT.parent / "oncosys-hackathon-challenge"
bad = 0


def check(name, ok, detail=""):
    global bad
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + (f"  ({detail})" if not ok and detail else ""))
    bad += not ok


CASES = [
    # groups the tool CAN narrow to: still judged
    ("MYC is amplified in nearly half of basal-like tumors.", "judged", None),
    ("MYC is amplified in nearly half of basal tumours.", "judged", None),
    ("TP53 is mutated in about 80% of triple-negative tumors.", "judged", None),
    ("TP53 is mutated in about 80% of TNBC tumors.", "judged", None),
    ("PIK3CA is mutated in about 45% of ER-positive tumors.", "judged", None),
    ("ER-alpha protein is higher in ER-positive tumors than in ER-negative tumors.", "judged", None),
    # no group, or the group is what is measured: still judged
    ("TP53 is mutated in about a third of tumors.", "judged", None),
    ("About 77% of primary tumors with a definite result were ER-positive.", "judged", None),
    ("Luminal A accounts for about 50% of primary tumors with an RNA subtype call.", "judged", None),
    ("Stage IIA accounts for about a third of tumors with a recorded stage.", "judged", None),
    ("Patients older than 65 make up about 29% of the cohort.", "judged", None),
    ("The median age at diagnosis was 58 years.", "judged", None),
    ("About 14% of patients with survival data died.", "judged", None),
    # groups the tool can't narrow to: must not be judged, and must say which group
    ("TP53 is mutated in about a third of stage III tumors.", "cannot", "stage III"),
    ("TP53 is mutated in about a third of lobular tumors.", "cannot", "lobular"),
    ("TP53 is mutated in about a third of metastatic tumors.", "cannot", "metastatic"),
    ("TP53 is mutated in about a third of male breast cancers.", "cannot", "male"),
    ("TP53 is mutated in about a third of postmenopausal patients.", "cannot", "postmenopausal"),
    ("TP53 is mutated in about a third of tumors from Black patients.", "cannot", "black"),
    ("TP53 is mutated in about a third of tumors from patients under 50.", "cannot", "under 50"),
    ("PIK3CA is mutated in about 45% of HR+ tumors.", "cannot", "hormone receptor"),
    ("PIK3CA is mutated in about 45% of hormone receptor-positive tumors.", "cannot", "hormone receptor"),
    ("PIK3CA is mutated in about 45% of luminal tumors.", "cannot", "luminal"),
    ("About 77% of primary tumors from white patients were ER-positive.", "cannot", "white"),
    ("About 77% of primary tumors in women over 60 were ER-positive.", "cannot", "over 60"),
    ("Luminal A accounts for about 50% of node-positive tumors with an RNA subtype call.", "cannot", "node-positive"),
    ("The median age at diagnosis was 58 years among patients with lobular carcinoma.", "cannot", "lobular"),
    ("The median age at diagnosis was 58 years in the triple-negative group.", "cannot", "triple-negative"),
    ("About 14% of stage I patients with survival data died.", "cannot", "stage I"),
]

release = Release(CH / "data/tcga-brca/raw", CH / "data/tcga-brca/slide_manifest.csv")
audit = run_audit("\n\n".join(c for c, _, _ in CASES), release)
by_text = {it["claim_text"]: it for it in audit["items"]}
for claim, want, group in CASES:
    it = by_text.get(claim)
    if it is None:
        check(claim, False, "not found as a claim")
        continue
    v = it["tool_verdict"]
    if want == "judged":
        check(f"judged: {claim}", v in ("supported", "contradicted"), v)
    else:
        r = it["result"]
        named = group.lower() in (r["summary"] + r["limitation"]).lower()
        check(f"can't check, names '{group}': {claim}", v == "insufficient_evidence" and named and not r["correct_value"],
              f"{v}: {r['summary'][:120]}")

# the whole-cohort number stays visible, but only as context
it = by_text["TP53 is mutated in about a third of stage III tumors."]
check("whole-cohort number kept as context, not used to judge",
      it["result"]["subchecks"] and all(sc["ok"] is None for sc in it["result"]["subchecks"])
      and "Context only" in it["result"]["summary"])
check("plain group words found", claim_groups("TP53 is mutated in about a third of stage III tumors.") == ["stage III"])

print("\nALL PASSED" if not bad else f"\n{bad} FAILED")
sys.exit(1 if bad else 0)
