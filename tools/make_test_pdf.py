"""Build tests/demo_test_report.pdf from tests/demo_test_report.md, with the awkward parts of real papers:
a running header and page numbers on every page, small pages so text runs across page breaks, lines wrapped
mid-sentence, one word hyphenated across a line, a two-column section, and a references section at the end.

    pip install fpdf2          # only needed to rebuild the fixture; the tool itself reads PDFs with pypdf
    python tools/make_test_pdf.py
"""
import pathlib
import warnings

from fpdf import FPDF

warnings.filterwarnings("ignore")
ROOT = pathlib.Path(__file__).resolve().parents[1]
md = (ROOT / "tests/demo_test_report.md").read_text(encoding="utf-8")
blocks = [b.strip() for b in md.split("\n\n") if b.strip()]


class Doc(FPDF):
    def header(self):
        self.set_font("helvetica", "I", 7)
        self.cell(0, 5, "Breast cancer cohort summary - working draft", align="R")
        self.ln(8)

    def footer(self):
        self.set_y(-10)
        self.set_font("helvetica", "", 7)
        self.cell(0, 5, str(self.page_no()), align="C")


pdf = Doc(format=(110, 130))
pdf.set_margins(10, 10, 10)
pdf.set_auto_page_break(True, margin=14)
put = lambda h, t: pdf.multi_cell(0, h, t, new_x="LMARGIN", new_y="NEXT")
pdf.add_page()
half = len(blocks) // 2 + 1
for b in blocks[:half]:
    if b.startswith("#"):
        pdf.set_font("helvetica", "B", 13)
        put(7, b.lstrip("# ").strip())
        pdf.ln(2)
        continue
    pdf.set_font("helvetica", "", 9)
    if b.startswith("Luminal A accounts"):
        # a word broken across two lines with a hyphen, as typesetting does
        head, tail = b.split("RNA subtype call. ", 1)
        put(4.5, head + "RNA sub-\ntype call. " + tail)
    else:
        put(4.5, b)
    pdf.ln(3)

# second half in two columns, like most journal pages
pdf.add_page()
pdf.set_font("helvetica", "", 9)
with pdf.text_columns(ncols=2, gutter=5, text_align="LEFT", line_height=1.1) as cols:
    for b in blocks[half:]:
        cols.write(b + "\n\n")

pdf.add_page()
pdf.set_font("helvetica", "B", 11)
put(6, "References")
pdf.set_font("helvetica", "", 8)
put(4, "1. Cancer Genome Atlas Network. Comprehensive molecular portraits of human breast tumours. "
       "Nature 490, 61-70 (2012).\n2. Ciriello G et al. Comprehensive molecular portraits of invasive "
       "lobular breast cancer. Cell 163, 506-519 (2015).")
out = ROOT / "tests/demo_test_report.pdf"
pdf.output(str(out))
print(out, pdf.page_no(), "pages")
