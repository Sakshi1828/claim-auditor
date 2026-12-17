"""PDF reports: read the text layer, keep every claim word for word, and give the same verdicts as the text version.

  python tests/test_pdf.py
Uses tests/demo_test_report.pdf (built from tests/demo_test_report.md by tools/make_test_pdf.py, with a running header,
page numbers, a hyphenated line break, a sentence running over a page break, a two-column page and a references
section). Also checks the error messages for files that aren't PDFs, image-only PDFs, and the command line and the
app's /api/pdf route.
"""
import base64
import io
import json
import pathlib
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from auditor.audit import run_audit  # noqa: E402
from auditor.pdftext import PdfError, pdf_to_text  # noqa: E402
from auditor.release import Release  # noqa: E402

CH = ROOT.parent / "oncosys-hackathon-challenge"
PDF = HERE / "demo_test_report.pdf"
MD = HERE / "demo_test_report.md"
bad = 0


def check(name, ok, detail=""):
    global bad
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + (f"  ({detail})" if not ok and detail else ""))
    bad += not ok


def paragraphs(text):
    return [p.strip().lstrip("# ").strip() for p in text.split("\n\n") if p.strip()]


# 1. the text comes back paragraph for paragraph
text, info = pdf_to_text(PDF.read_bytes())
want = paragraphs(MD.read_text(encoding="utf-8"))
got = paragraphs(text)
check("same paragraphs as the text version, word for word", got == want,
      next((f"first difference: {g!r} vs {w!r}" for g, w in zip(got, want) if g != w), f"{len(got)} vs {len(want)}"))
check("read all pages", info["pages"] == 4, str(info["pages"]))
check("running header dropped", "working draft" not in text)
check("page numbers dropped", not any(p.strip().isdigit() for p in text.split("\n")))
check("references section left out", info["references_dropped"] and "Nature 490" not in text)
check("hyphen at a line break joined", "RNA subtype call. Basal" in text and "sub- type" not in text)
check("real hyphens kept", "ER-positive" in text and "ER-alpha" in text)

# hyphens at a line end: typesetting break or a real hyphenated word?
from auditor.pdftext import _join  # noqa: E402
for cur, line, vocab, want_text, why in [
        ("in basal-", "like tumors", set(), "in basal-like tumors", "common compound kept"),
        ("are ER-", "positive", set(), "are ER-positive", "acronym hyphen kept"),
        ("are HER2-", "enriched", set(), "are HER2-enriched", "hyphen after a number kept"),
        ("was contin-", "ued", set(), "was continued", "word broken by typesetting joined"),
        ("RNA sub-", "type call", {"subtype"}, "RNA subtype call", "joined: the document writes 'subtype'"),
        ("well-", "known", {"well-known"}, "well-known", "kept: the document writes 'well-known'")]:
    got_text = _join(cur, line, frozenset(vocab))
    check(f"line-end hyphen: {why}", got_text == want_text, got_text)

# 2. same verdicts as the text version
release = Release(CH / "data/tcga-brca/raw", CH / "data/tcga-brca/slide_manifest.csv")
a_md = run_audit(MD.read_text(encoding="utf-8"), release)
a_pdf = run_audit(text, release)
v = lambda a: [(i["claim_text"], i["tool_verdict"]) for i in a["items"]]
check("same claims and verdicts as the text version", v(a_md) == v(a_pdf),
      f"{len(v(a_md))} vs {len(v(a_pdf))} items")
check("at least 15 claims found in the PDF", sum(i["tool_verdict"] != "not_a_claim" for i in a_pdf["items"]) >= 15)

# 3. clear messages for files that can't be read
for name, data, part in [("not a PDF", b"hello, this is text", "not a PDF")]:
    try:
        pdf_to_text(data)
        check(f"refuses {name}", False, "no error")
    except PdfError as e:
        check(f"refuses {name} with a clear message", part in str(e), str(e))
from pypdf import PdfWriter  # noqa: E402
w = PdfWriter()
w.add_blank_page(width=300, height=400)
buf = io.BytesIO()
w.write(buf)
try:
    pdf_to_text(buf.getvalue())
    check("refuses an image-only PDF", False, "no error")
except PdfError as e:
    check("refuses an image-only (scanned) PDF and says why", "scan" in str(e) and "OCR" in str(e), str(e))

# 4. command line takes a .pdf (written to a temporary folder: the command line also writes summaries next to it)
import tempfile  # noqa: E402
with tempfile.TemporaryDirectory() as tmp:
    out = pathlib.Path(tmp) / "audit.json"
    r = subprocess.run([sys.executable, str(ROOT / "audit_report.py"), str(PDF), "--out", str(out)],
                       capture_output=True, text=True, cwd=ROOT.parent)
    check("command line audits a .pdf", r.returncode == 0, (r.stdout + r.stderr)[-300:])
    if out.exists():
        shared = json.loads(out.read_text(encoding="utf-8"))
        check("command line output has one finding per claim", len(shared["findings"]) ==
              sum(i["tool_verdict"] != "not_a_claim" for i in a_md["items"]))
r = subprocess.run([sys.executable, str(ROOT / "audit_report.py"), str(HERE / "no_such_report.pdf")],
                   capture_output=True, text=True, cwd=ROOT.parent)
check("command line: missing PDF exits with code 2", r.returncode == 2, str(r.returncode))

# 5. the app's /api/pdf route
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
app = subprocess.Popen([sys.executable, str(ROOT / "app.py"), "--port", str(port), "--no-browser"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=ROOT.parent)
try:
    def post(payload):
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/pdf", json.dumps(payload).encode(),
                                     {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())
    for _ in range(60):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/config", timeout=2)
            break
        except Exception:
            time.sleep(0.5)
    code, body = post({"data": base64.b64encode(PDF.read_bytes()).decode()})
    check("app reads an uploaded PDF", code == 200 and paragraphs(body.get("text", "")) == want, str(body)[:200])
    code, body = post({"data": base64.b64encode(b"not a pdf").decode()})
    check("app explains a bad upload", code == 400 and "not a PDF" in body.get("error", ""), str(body)[:200])
finally:
    app.terminate()

print("\nALL PASSED" if not bad else f"\n{bad} FAILED")
sys.exit(1 if bad else 0)
