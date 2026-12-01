"""Render a resume to a clean, ATS-safe single-column PDF.

ATS parsers read PDF, not the .txt files in packets/ — so the tailored resume
has to become a real PDF before it can be uploaded. This module does that, and
it also fixes the stale CitiBank date: the header and dates are generated from
the packet's tailored text, but any "Present" in a closing date is normalised
to the year in config (candidate.career_end_year, default 2024), because the
original resume.pdf still says "Jun'20 – Present".

Usage:
  python resume_pdf.py packets/<dir>            # from a packet's tailored_resume.txt
  python resume_pdf.py packets/<dir> --source   # ignore LLM text, use resume.txt
  python resume_pdf.py packets/<dir> -o out.pdf
"""
import argparse
import re
from datetime import date
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent

BASE = ParagraphStyle("b", fontName="Helvetica", fontSize=9.4, leading=12.2, spaceAfter=1.5)
H = ParagraphStyle("h", parent=BASE, fontName="Helvetica-Bold", fontSize=10,
                   spaceBefore=7, spaceAfter=2.5, textColor="#111111")
NAME = ParagraphStyle("n", parent=BASE, fontName="Helvetica-Bold", fontSize=15, spaceAfter=1)
SUB = ParagraphStyle("s", parent=BASE, fontSize=9.5, textColor="#333333", spaceAfter=1)
CONTACT = ParagraphStyle("c", parent=BASE, fontSize=8.4, textColor="#444444", spaceAfter=6)

HEADER_WORDS = {
    "SUMMARY", "PROFILE", "PROFILE SUMMARY", "CORE COMPETENCIES",
    "TECHNICAL SKILLS", "EDUCATION", "CERTIFICATIONS", "WORK EXPERIENCE",
    "EXPERIENCE", "PROFESSIONAL EXPERIENCE", "SKILLS", "ACHIEVEMENTS",
    "PROJECTS", "AWARDS",
}

BULLET = re.compile(r"^[-•*·—]\s*")


def _clean(text):
    return escape(re.sub(r"\s+", " ", text).strip())


def normalize_dates(text, end_year):
    """Kill the stale 'Present' so auto-submitted resumes don't claim she is
    still at CitiBank. Only touches open-ended tenure phrases."""
    patterns = [
        r"(?i)\bpresent\b",
        r"(?i)\bcurrent\b(?=\s*[)\-–—|])",
        r"(?i)\btill\s+date\b",
        r"(?i)\bto\s+date\b",
    ]
    for pat in patterns:
        text = re.sub(pat, str(end_year), text)
    return text


def _strip_llm_header(lines, cfg):
    """Drop whatever name/contact block the LLM produced — ours is authoritative."""
    c = cfg["candidate"]
    name_up = c["name"].upper()
    out, started = [], False
    for ln in lines:
        s = ln.strip()
        if not started:
            if s.upper() == name_up or s.upper() in HEADER_WORDS:
                started = True
                if s.upper() in HEADER_WORDS:
                    out.append(ln)  # keep the section heading itself
            continue
        out.append(ln)
    return out if out else lines


def build(resume_text, cfg, out_path, end_year=None):
    c = cfg["candidate"]
    end_year = end_year or c.get("career_end_year", 2024)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    text = normalize_dates(resume_text, end_year)
    lines = _strip_llm_header(text.splitlines(), cfg)

    doc = SimpleDocTemplate(
        str(out_path), pagesize=A4,
        leftMargin=15 * mm, rightMargin=15 * mm,
        topMargin=13 * mm, bottomMargin=13 * mm,
        title=f"{c['name']} — Resume", author=c["name"],
        subject=f"{c.get('headline', 'Program & Delivery Management')}",
    )
    flow = [
        Paragraph(_clean(c["name"]), NAME),
        Paragraph(_clean(c.get("headline", "Program & Delivery Management")), SUB),
        Paragraph(
            _clean(" | ".join(x for x in [c.get("location", ""), c.get("phone", ""),
                                          c.get("email", ""), c.get("linkedin", "")] if x)),
            CONTACT,
        ),
    ]

    for raw in lines:
        s = raw.strip()
        if not s or set(s) <= set("-–—=_"):
            continue
        upper = s.upper().rstrip(":")
        if upper in HEADER_WORDS and len(s) < 60:
            flow.append(Paragraph(_clean(s.rstrip(":")), H))
        elif BULLET.match(s):
            flow.append(Paragraph(f"•  {_clean(BULLET.sub('', s))}", BASE))
        elif re.search(r"\((?:[A-Z][a-z]{2}\s*)?\d{4}\s*[–—-]", s) or " as " in s[:60]:
            # "Company as Title (Mon YYYY – Mon YYYY)" reads as an employer line
            flow.append(Paragraph(f"<b>{_clean(s)}</b>", BASE))
        else:
            flow.append(Paragraph(_clean(s), BASE))

    flow.append(Spacer(1, 4))
    doc.build(flow)
    return out_path


def from_packet(packet_dir, cfg, out_path=None, use_source=False):
    packet_dir = Path(packet_dir)
    if use_source or not (packet_dir / "tailored_resume.txt").exists():
        text = (ROOT / "resume.txt").read_text()
    else:
        text = (packet_dir / "tailored_resume.txt").read_text()
        if len(text.strip()) < 400:  # empty/LLM-failed packet — fall back
            text = (ROOT / "resume.txt").read_text()
    return build(text, cfg, out_path or packet_dir / "resume.pdf")


def main():
    import json

    ap = argparse.ArgumentParser(description="Build an ATS-safe resume PDF")
    ap.add_argument("packet", help="packet directory, e.g. packets/2026-12-01_acme_pm")
    ap.add_argument("-o", "--out", default=None)
    ap.add_argument("--source", action="store_true", help="use resume.txt, ignore LLM text")
    args = ap.parse_args()
    cfg = json.loads((ROOT / "config.json").read_text())
    path = from_packet(args.packet, cfg, args.out, args.source)
    print(f"Wrote {path} ({path.stat().st_size} bytes, {date.today().isoformat()})")


if __name__ == "__main__":
    main()
