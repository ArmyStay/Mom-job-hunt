"""Answers for ATS application forms.

Three layers, in order:
  1. BANK          — static facts about Sangeetha's profile
  2. cfg["auto_apply"]["qa_overrides"] — anything you want to change without editing code
  3. optional LLM  — job-specific free-text answers (why this company), cached per packet

The one field worth NOT guessing is expected salary. It stays blank until you
fill it in config.json (auto_apply.expected_salary); a blank answer is reported
as an unfilled required field instead of letting the agent invent a number.
"""
import json
import re
from pathlib import Path

BANK = {
    "full_name": "Sangeetha Selvam",
    "first_name": "Sangeetha",
    "last_name": "Selvam",
    "email": "sangeet05@yahoo.com",
    "phone": "+91 9884157840",
    "current_location": "Chennai, Tamil Nadu, India",
    "city": "Chennai",
    "current_company": "CitiBank (until 2024)",
    "years_experience": "22",
    "notice_period": "Immediate",
    "work_authorization": "Yes — Indian citizen, legally authorized to work",
    "sponsorship_required": "No — do not require sponsorship",
    "relocation": "Chennai only, or fully remote (India)",
    "expected_salary": "",  # fill in config.json — never auto-guessed
    "pmp": "Yes — PMP certified",
    "csm": "Yes — Certified Scrum Master",
    "highest_education": "MBA (Systems & Marketing), Madras University",
    "gender": "Female",
    "veteran_status": "Not a veteran",
    "disability_status": "No disability",
    "career_gap": (
        "Planned career break from 2024 to support family responsibilities. "
        "Kept current on Agile delivery and program governance and am now "
        "returning to full-time program management."
    ),
    "linkedin_url": "",
    "how_did_you_hear": "Company careers page",
    # Free-text boxes. Filled per job by the LLM layer (llm.answer_questions);
    # empty here so nothing generic is ever submitted in their place.
    "why_company": "",
    "why_role": "",
    "about_you": "",
}

# Order matters: most specific first. Matched against the resolved label text.
FIELD_MAP = [
    (r"first[\s_-]*name|given[\s_-]*name|forename", "first_name"),
    (r"last[\s_-]*name|surname|family[\s_-]*name", "last_name"),
    (r"middle[\s_-]*name|middle[\s_-]*initial", "__skip__"),
    (r"full[\s_-]*name|candidate[\s_-]*name|your[\s_-]*name|^name$|^name[\s|]", "full_name"),
    (r"e-?mail", "email"),
    (r"phone|mobile|contact[\s_-]*number|telephone", "phone"),
    (r"why.*(want|interested|join).*(work|company|us|role|position)|why\s+this\s+(company|role)|"
     r"what\s+attracts\s+you|reason\s+for\s+(applying|interest)", "why_company"),
    (r"why.*(good|right)\s+fit|why\s+should\s+we|what\s+makes\s+you|"
     r"why\s+are\s+you\s+(a\s+)?(good|best)\s+(fit|candidate)", "why_role"),
    (r"tell\s+us\s+about\s+(yourself|you)|professional\s+summary|"
     r"brief(ly)?\s+(describe|introduce)|about\s+yourself|summary\s+about", "about_you"),
    (r"location|current[\s_-]*(location|city)|where.*(based|located)|^city$|\bcity\b|^address$", "current_location"),
    (r"linkedin|portfolio|personal[\s_-]*website|github", "linkedin_url"),
    (r"current[\s_-]*(company|employer)|present[\s_-]*employer|current[\s_-]*organi[sz]ation", "current_company"),
    (r"years[\s_-]*(of[\s_-]*)?(experience|exp)|\bexperience\b.*year", "years_experience"),
    (r"notice[\s_-]*period|how[\s_-]*soon.*(start|join)|available[\s_-]*to[\s_-]*(start|join)|start[\s_-]*date", "notice_period"),
    (r"sponsor|visa[\s_-]*status|require.*visa", "sponsorship_required"),
    (r"authori[sz]ed.*work|work[\s_-]*permit|right[\s_-]*to[\s_-]*work|work[\s_-]*authori", "work_authorization"),
    (r"relocat", "relocation"),
    (r"expected[\s_-]*(salary|ctc|compensation|pay)|salary[\s_-]*(expectation|requirement)|desired[\s_-]*(salary|pay|ctc)|current[\s_-]*ctc", "expected_salary"),
    (r"highest[\s_-]*(education|qualification)|degree|qualification", "highest_education"),
    (r"\bpmp\b|project[\s_-]*management[\s_-]*professional", "pmp"),
    (r"scrum[\s_-]*master|\bcsm\b", "csm"),
    (r"career[\s_-]*gap|gaps?[\s_-]*(in[\s_-]*)?employment|reason.*(break|gap)|employment[\s_-]*gap|explain.*(gap|break)", "career_gap"),
    (r"gender", "gender"),
    (r"veteran", "veteran_status"),
    (r"disabilit", "disability_status"),
    (r"how[\s_-]*did[\s_-]*you[\s_-]*hear|referral[\s_-]*source|hear[\s_-]*about", "how_did_you_hear"),
]

# Select/radio options are terse ("Yes", "20+ years") while the answers are
# prose ("Chennai only, or fully remote (India)"). Fuzzy ratio fails badly on
# that shape, so each key gets an ordered list of substrings to look for in the
# option text. First hit wins. This runs before any fuzzy matching.
OPTION_PREFS = {
    "relocation": ["yes", "willing", "open to relocat", "only remote", "remote"],
    # Sponsorship options are usually "Yes, I require sponsorship" / "No, I do
    # not require sponsorship" — the "No" prefix must be matched first, or a
    # substring hit on "sponsorship" picks the one that says she needs it.
    "work_authorization": ["yes", "authorized", "citizen", "no -"],
    "sponsorship_required": ["no", "not require", "do not require"],
    "notice_period": ["immediate", "immediately", "asap"],
    "years_experience": ["20+", "16+", "15+", "16-20", "20 or more", "more than 15"],
    "gender": ["female", "woman"],
    "veteran_status": ["not a protected veteran", "not a veteran", "i am not"],
    "disability_status": ["no, i do not have", "no disability", "no, i don't have", "no"],
    "pmp": ["yes"],
    "csm": ["yes"],
    "how_did_you_hear": ["company website", "careers page", "company careers",
                         "job board", "other", "direct"],
    "highest_education": ["mba", "master", "post graduate", "postgraduate"],
}

# Free-text keys resolve even when empty: the caller needs to know *which*
# box is a "why this company" question so it can either fill the LLM answer or
# leave it blank — never drop the cover letter into it by falling through to a
# generic a match.
FREE_TEXT = {"why_company", "why_role", "about_you"}

# Numeric answers ("22") need bucket matching against "16-20", "20+ years".
NUMERIC_BUCKET = re.compile(r"(\d+)\s*(?:-|–|to)\s*(\d+)|(\d+)\s*\+")

# Labels we deliberately leave for the human.
SKIP_LABELS = re.compile(
    r"expected[\s_-]*(salary|ctc)|salary[\s_-]*expectation|desired[\s_-]*(salary|pay)|"
    r"captcha|recaptcha|hcaptcha|password|ssn|social[\s_-]*security|"
    r"date[\s_-]*of[\s_-]*birth|\bdob\b|aadhaar|pan[\s_-]*number",
    re.I,
)


def key_for(label, answers=None):
    """Resolve a label blob to a BANK key (or None)."""
    if not label:
        return None
    label = label.lower()
    if SKIP_LABELS.search(label):
        return None
    for pattern, key in FIELD_MAP:
        if re.search(pattern, label):
            if key == "__skip__":
                return None
            if (key not in FREE_TEXT and answers is not None
                    and not str(answers.get(key) or "").strip()):
                return None
            return key
    return None


def base_answers(cfg):
    a = dict(BANK)
    c = cfg.get("candidate", {})
    for src, dst in [
        ("name", "full_name"), ("email", "email"), ("phone", "phone"),
        ("location", "current_location"), ("linkedin", "linkedin_url"),
        ("notice_period", "notice_period"), ("work_authorization", "work_authorization"),
        ("relocation", "relocation"),
    ]:
        if c.get(src):
            a[dst] = c[src]
    if c.get("name"):
        parts = c["name"].split()
        a["first_name"], a["last_name"] = parts[0], (parts[-1] if len(parts) > 1 else "")
    aa = cfg.get("auto_apply", {})
    if aa.get("expected_salary"):
        a["expected_salary"] = aa["expected_salary"]
    a.update({k: v for k, v in (aa.get("qa_overrides") or {}).items() if v})
    return a


def resolve(cfg, job=None, packet=None, llm_call=None):
    """Full answer dict. Job-specific answers are cached in the packet dir."""
    answers = base_answers(cfg)
    cache = Path(packet) / "answers_resolved.json" if packet else None
    if cache and cache.exists():
        try:
            answers.update(json.loads(cache.read_text()))
            return answers
        except Exception:
            pass
    got_llm = False
    if job is not None and llm_call is not None:
        try:
            extra = llm_call(job)
            if isinstance(extra, dict) and extra:
                answers.update({k: v for k, v in extra.items() if v})
                got_llm = True
        except Exception:
            pass
    # Only cache when the job-specific layer actually ran, otherwise an
    # offline run would pin the generic bank and the LLM answers would never
    # be retried.
    if cache and (got_llm or job is None):
        try:
            cache.write_text(json.dumps(answers, indent=2, ensure_ascii=False))
        except Exception:
            pass
    return answers
