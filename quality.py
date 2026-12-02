"""Quality control for generated application material.

Why this exists
---------------
`tailor_job()` referenced `TAILOR_SYSTEM`, which was never defined. Every call
raised `NameError`, `job_agent.main()` caught it, logged a warning, and wrote
"LLM unavailable — write a short cover note manually" into all five files of
every packet. Nothing in the test suite noticed, because nothing ever asked
"is the output any good?".

A prompt that says "never invent facts" is a request, not a guarantee. This
module checks the output against `facts.json` — a hand-verified sheet taken from
`resume.txt` — and reports what it finds. It never asks the generator whether
the generator was honest.

    python quality.py packets/2026-12-01_citibank_core-banking-pm
    python quality.py --all
    python quality.py --all --strict   # exit 1 if any packet fails
"""
import argparse
import json
import re
import sys

from pathlib import Path

ROOT = Path(__file__).resolve().parent

# Documents that make factual claims about her. resume_tweaks is advice to her,
# so it is held to a different standard (see _ADVISORY).
CLAIMING = ("cover_letter", "tailored_resume", "outreach_note", "interview_prep")
_ADVISORY = ("resume_tweaks",)


def load_facts(path=None):
    p = Path(path) if path else ROOT / "facts.json"
    return json.loads(p.read_text(encoding="utf-8"))


def _text_of(path):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _present(needle, haystack):
    """Case-insensitive whole-ish-word search.

    Substring matching gives false positives that matter here: "SAS" inside
    "SASKATCHEWAN" would be a false positive, and "R" would match everything.
    Require a word boundary on each side when the needle is short.
    """
    n = needle.strip()
    if not n:
        return False
    if len(n) <= 3:
        return re.search(rf"(?<![A-Za-z]){re.escape(n)}(?![A-Za-z])",
                         haystack, re.IGNORECASE) is not None
    return n.lower() in haystack.lower()


def invented_claims(text, facts):
    """Skills and technologies named in the text that are not hers.

    Returns a list of (phrase, sentence) so the report can show the context
    rather than just shouting a word.
    """
    hits = []
    for phrase in facts.get("facts_false", []):
        if not _present(phrase, text):
            continue
        # Quote the sentence so a human can judge it in context. Some entries
        # are legitimate in a negative sentence ("no AWS experience"), so the
        # reviewer needs to see the sentence, not the word.
        sentence = ""
        for chunk in re.split(r"(?<=[.!?\n])", text):
            if _present(phrase, chunk):
                sentence = chunk.strip()[:220]
                break
        hits.append((phrase, sentence))
    return hits


def unknown_employers(text, facts):
    """Company names presented as employers, excluding ones she worked for.

    Deliberately cautious: this only flags a company when it appears in a line
    that also carries employment language, so naming a target employer in a
    cover letter ("I would like to join Infosys") is not a false alarm.
    """
    known = {(e.get("name") or "").lower() for e in facts.get("employers", [])}
    candidates = set()
    # Names are hard to find generically, so look for the specific failure that
    # matters: a well-known employer that is NOT on her record, sitting next to
    # a date range or a job-title word.
    WATCH = ["infosys", "tcs", "wipro", "hcltech", "hcl tech", "cognizant",
             "accenture", "capgemini", "mindtree", "ltimindtree", "deloitte",
             "google", "amazon", "microsoft", "oracle", "sap", "ibm"]
    for company in WATCH:
        if company in known:
            continue
        for line in text.splitlines():
            low = line.lower()
            if company not in low:
                continue
            employment = re.search(
                r"(19|20)\d{2}\s*[-–—to]+\s*((19|20)\d{2}|present)", low)
            if employment:
                candidates.add((company, line.strip()[:160]))
    return sorted(candidates)


def break_handling(text):
    """Sentences mentioning the career break. She must never be diminished."""
    WORDS = ("career break", "break", "gap", "sabbatical", "since 2024",
             "2024 onward", "time off", "hiatus")
    BAD = ("sorry", "apolog", "unfortunately", "regrettably", "setback",
           "unable to", "no experience during", "lacked", "weakness",
           "had to stop", "forced to", "lost", "nothing to show")
    out = []
    for sentence in re.split(r"(?<=[.!?\n])", text):
        low = sentence.lower()
        if any(w in low for w in WORDS) and any(b in low for b in BAD):
            out.append(sentence.strip()[:220])
    return out


def employer_integrity(text, facts):
    """Employers and dates must survive tailoring unchanged."""
    problems = []
    for emp in facts.get("employers", []):
        name = (emp.get("name") or "").strip()
        if not name:
            continue
        if not _present(name, text):
            problems.append(f"missing employer: {name}")
    # Year spans that appear in the resume should not be rewritten.
    for emp in facts.get("employers", []):
        frm, to = emp.get("from"), emp.get("to")
        if frm and to and _present(str(emp.get("name") or ""), text):
            # Accept the pair in either order or as a range.
            pair = f"{frm}"
            if pair not in text:
                problems.append(f"missing start year for {emp.get('name')}: {frm}")
    return problems


def specificity(text, job_title="", company=""):
    """Is the cover letter about this job, or about her in general?

    A generic letter is the most common failure and the least visible: it reads
    fine and applies to any employer. Check for the company name and for
    role-relevant vocabulary.
    """
    low = text.lower()
    checks = {}
    if company:
        checks["names the company"] = company.lower() in low
    if job_title:
        words = [w for w in re.findall(r"[a-z]{4,}", job_title.lower())
                 if w not in ("manager", "senior", "lead", "with", "role")]
        checks["mentions the role"] = any(w in low for w in words) if words else True
    checks["not an empty stub"] = len(text.split()) > 40
    checks["no placeholder text"] = not re.search(
        r"LLM unavailable|write a short cover note|\[.*?insert.*?\]|TBD|lorem ipsum",
        low)
    return checks


def review_packet(pdir, facts):
    """Full QC report for one packet. Returns a dict; 'ok' is the verdict."""
    pdir = Path(pdir)
    meta = {}
    jf = pdir / "job.json"
    if jf.exists():
        try:
            meta = json.loads(jf.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            meta = {}
    title = meta.get("title", "")
    company = meta.get("company", "")

    problems, warnings = [], []
    docs = {}
    for name in CLAIMING + _ADVISORY:
        p = pdir / f"{name}.txt"
        if not p.exists():
            problems.append(f"{name}.txt missing")
            continue
        text = _text_of(p)
        docs[name] = text
        if not text.strip():
            problems.append(f"{name}.txt is empty")
            continue
        if "LLM unavailable" in text:
            problems.append(f"{name}.txt is a placeholder, not real output")

    for name in CLAIMING:
        text = docs.get(name, "")
        if not text:
            continue
        for phrase, sentence in invented_claims(text, facts):
            problems.append(f"{name}: unverified claim '{phrase}' — \"{sentence}\"")
        for company_name, line in unknown_employers(text, facts):
            problems.append(f"{name}: employer '{company_name}' not on her record — \"{line}\"")
        for sentence in break_handling(text):
            problems.append(f"{name}: career break framed badly — \"{sentence}\"")

    # Her history must survive the re-write.
    tailored = docs.get("tailored_resume", "")
    if tailored:
        for miss in employer_integrity(tailored, facts):
            problems.append(f"tailored_resume: {miss}")

    letter = docs.get("cover_letter", "")
    spec = specificity(letter, title, company) if letter else {}
    for check, passed in spec.items():
        if not passed:
            warnings.append(f"cover_letter: {check}")

    return {
        "packet": str(pdir),
        "title": title,
        "company": company,
        "ok": not problems,
        "problems": problems,
        "warnings": warnings,
        "specificity": spec,
        "words": {k: len(v.split()) for k, v in docs.items()},
    }


def format_report(rep, verbose=False):
    head = f"{rep['company'] or '?'} — {rep['title'] or '?'}"
    status = "PASS" if rep["ok"] else "FAIL"
    lines = [f"[{status}] {head}"]
    if verbose:
        w = rep.get("words") or {}
        if w:
            lines.append("       " + ", ".join(f"{k} {v}w" for k, v in w.items()))
    for p in rep["problems"]:
        lines.append(f"   ! {p}")
    for w in rep["warnings"]:
        lines.append(f"   ~ {w}")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="Check generated material against her real resume")
    ap.add_argument("packet", nargs="?", help="one packet directory")
    ap.add_argument("--all", action="store_true", help="every packet in packets/")
    ap.add_argument("--strict", action="store_true", help="exit 1 if anything fails")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    facts = load_facts()
    pdirs = []
    if args.all:
        base = ROOT / "packets"
        pdirs = sorted(p for p in base.iterdir() if p.is_dir()) if base.exists() else []
    elif args.packet:
        pdirs = [Path(args.packet)]
    else:
        ap.error("give a packet directory, or --all")

    if not pdirs:
        print("No packets found. Run the agent first, or check the path.")
        return 0

    reports = [review_packet(p, facts) for p in pdirs]
    for rep in reports:
        print(format_report(rep, verbose=args.verbose))
        print()
    failed = sum(1 for r in reports if not r["ok"])
    print(f"{len(reports) - failed} passed, {failed} failed.")
    if not any(r["problems"] or r["warnings"] for r in reports):
        print("Nothing flagged. Note this is a floor, not a guarantee: it catches")
        print("invented facts and generic letters, not mediocre writing.")
    return 1 if (args.strict and failed) else 0


if __name__ == "__main__":
    sys.exit(main())
