"""LLM layer: Gemini (free tier) primary, Ollama local fallback, keyword last.

Provider priority (config "llm_provider": "auto"):
  1. Gemini — if GEMINI_API_KEY / config key is set (best quality, no setup)
  2. Ollama — if reachable locally (private, offline-capable)
  3. Keyword scoring — always works, no LLM needed

Contact details are stripped from the resume before any cloud call
(see sanitize_resume). The LLM never invents facts — prompts forbid it,
and tailored output is meant to be reviewed before sending.
"""
import json
import os
import re
import time

import requests

SKILL_KEYWORDS = [
    "flexcube", "core banking", "program management", "delivery management",
    "agile", "scrum", "jira", "ms project", "pmp", "stakeholder", "budget",
    "p&l", "risk", "migration", "data warehouse", "business intelligence",
    "teradata", "oracle", "microstrategy", "tableau", "retail banking",
    "fintech", "banking", "sow", "governance", "sdlc", "vendor",
    "cross-functional", "change management", "release management",
    "devops", "cloud", "api",
]


class OllamaClient:
    """Ollama chat client.

    Sends explicit options because the defaults are poor for this workload:
      - num_ctx: Ollama's default context is small; a job description plus
        resume plus output easily exceeds it and gets silently truncated.
      - temperature: scoring/tailoring should be repeatable, not creative.
      - think: hybrid "thinking" models (Qwen3, Gemma 4, DeepSeek-R1) spend
        seconds reasoning before answering. For "score this job 1-100" that is
        wasted time and tokens, so it is off by default and configurable.
    """

    def __init__(self, base_url, model, num_ctx=8192, temperature=0.2,
                 think=None, keep_alive="10m"):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.num_ctx = num_ctx
        self.temperature = temperature
        self.think = think
        self.keep_alive = keep_alive

    def available(self):
        try:
            r = requests.get(f"{self.base_url}/api/tags", timeout=5)
            return r.status_code == 200
        except Exception:
            return False

    def chat(self, system, user, json_mode=False):
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": {
                "num_ctx": self.num_ctx,
                "temperature": self.temperature,
            },
        }
        if json_mode:
            payload["format"] = "json"
        if self.think is not None:
            # Ignored by models without a thinking mode rather than rejected.
            payload["think"] = self.think
        r = requests.post(f"{self.base_url}/api/chat", json=payload, timeout=240)
        r.raise_for_status()
        return r.json()["message"]["content"]


class GeminiClient:
    """Google Gemini via AI Studio free tier. Same chat() interface."""

    def __init__(self, api_key, model="gemini-2.5-flash"):
        self.api_key = api_key
        self.model = model

    def available(self):
        return bool(self.api_key)

    def chat(self, system, user, json_mode=False):
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent"
        )
        body = {
            "system_instruction": {"parts": [{"text": system}]},
            "contents": [{"parts": [{"text": user}]}],
            "generationConfig": {
                "temperature": 0.3,
                "responseMimeType": "application/json" if json_mode else "text/plain",
            },
        }
        headers = {"x-goog-api-key": self.api_key, "Content-Type": "application/json"}
        last_err = None
        for attempt in range(3):
            try:
                r = requests.post(url, headers=headers, json=body, timeout=120)
                if r.status_code == 429:  # free-tier rate limit — back off
                    time.sleep(10 * (attempt + 1))
                    continue
                r.raise_for_status()
                data = r.json()
                return data["candidates"][0]["content"]["parts"][0]["text"]
            except Exception as e:
                last_err = e
                time.sleep(2 * (attempt + 1))
        raise RuntimeError(f"Gemini request failed: {last_err}")


def get_client(cfg):
    """Return (client, provider_name). client is None if only keyword fallback."""
    provider = cfg.get("llm_provider", "auto")
    # Keys arrive already merged from settings.load(), so no env lookups here.
    gemini_key = cfg.get("gemini_api_key") or ""
    if provider in ("auto", "gemini") and gemini_key:
        return GeminiClient(gemini_key, cfg.get("gemini_model", "gemini-2.5-flash")), "gemini"
    if provider in ("auto", "ollama"):
        ollama = OllamaClient(
            cfg.get("ollama_url", "http://localhost:11434"),
            cfg.get("ollama_model_scoring", "gemma4:12b"),
            num_ctx=cfg.get("ollama_num_ctx", 8192),
            temperature=cfg.get("ollama_temperature", 0.2),
            think=cfg.get("ollama_think"),
        )
        if ollama.available():
            return ollama, "ollama"
    return None, "keyword"


def sanitize_resume(text):
    """Mask contact details before sending the resume to a cloud LLM.

    Masks in place rather than dropping lines: the old version deleted the
    whole contact line, which also threw away the city, and it could eat any
    body bullet containing a 10-digit figure. Name and location are kept —
    they are not sensitive and the model needs them for tailoring.
    """
    out = []
    for line in text.splitlines():
        line = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "[email]", line)
        line = re.sub(r"\+\d{1,3}[\s-]?\d{4,5}[\s-]?\d{5}", "[phone]", line)
        line = re.sub(r"\b\d{10}\b", "[phone]", line)
        out.append(line)
    return "\n".join(out)


def _parse_json(text):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if m:
            return json.loads(m.group(0))
        raise


SCORING_SYSTEM = """You are screening jobs for a specific candidate. Read her profile carefully — the earlier version of this prompt did not describe her seniority, and as a result a Core Banking Program Manager role (her single best fit) scored 56/100.

THE CANDIDATE
- 22 years in IT, most recently **Vice President – Program Manager – IT at CitiBank (Jun 2020 – 2024)**.
- PMP and Certified Scrum Master. BA-level educated plus MBA.
- Core strength: **Flexcube core banking implementations** for banks in Brunei, Singapore, and as PM at Citi. Retail/mobile/corporate banking.
- Also deep in **Business Intelligence and data warehousing** (MicroStrategy, Tableau, Business Objects, Teradata) at Citi, Fidelity, TE Connectivity, Overstock, Ford.
- Managed teams up to 24, P&L and budgets, vendor governance, onsite in USA, Singapore, Malaysia, UK, Brunei for 13+ years.
- Based in Chennai. Will ONLY accept a Chennai office role or a Remote (India) role.

HOW TO SCORE (0-100)
- 85-100: Program/Delivery leadership in banking, financial services or a GCC, at or near VP/Director/Head level.
- 70-84: Program or Delivery Manager, senior level, any domain.
- 55-69: Adjacent leadership (PMO, BI manager, transition, engagement manager) or a strong PM role with a small stretch.
- 40-54: Mid-level Project Manager, or a domain she has never worked in.
- Below 40: individual contributor, hands-on coding, or a junior title.

RULES THAT PREVIOUSLY PRODUCED WRONG SCORES
- She is NOT a Business Analyst, QA, developer, tester, recruiter or support person. Those roles score below 40 no matter how well the keywords match.
- A role asking for 10-20 years of experience is a FIT, not a stretch. Do not mark long tenure as over-qualification.
- The 2024-2026 career break is NOT a gap to penalise, and is not a reason to lower the score.
- Do not penalise her for lacking a LinkedIn profile or a current employer.
- "Head of", "VP", "Director", "Delivery Head" titles are appropriate for her, not aspirational.

LOCATION
- If the role is on-site in a city other than Chennai (and not Remote-India), set location_ok=false and score below 40.
- "Chennai, Bengaluru" or other multi-city listings that INCLUDE Chennai are acceptable.
- Remote roles must be remote in India; remote-US/EMEA is not acceptable.

Do not invent facts. Base everything on the resume and job description supplied.
Return ONLY a JSON object: {"score": <int>, "location_ok": <bool>, "fit_reasons": [<short strings>], "gaps": [<short strings>], "recommendation": "apply"|"maybe"|"skip"}"""


def score_job(client, resume_text, job):
    user = (
        f"RESUME:\n{resume_text[:6000]}\n\n"
        f"JOB TITLE: {job.title}\nCOMPANY: {job.company}\nLOCATION: {job.location}\n"
        f"DESCRIPTION:\n{(job.description or '')[:4000]}"
    )
    data = _parse_json(client.chat(SCORING_SYSTEM, user, json_mode=True))
    return {
        "score": int(data.get("score", 0)),
        "location_ok": bool(data.get("location_ok", True)),
        "fit_reasons": data.get("fit_reasons", []) or [],
        "gaps": data.get("gaps", []) or [],
        "recommendation": data.get("recommendation", ""),
    }


def keyword_score(resume_text, job, cfg):
    """Offline fallback when no LLM is available.

    Rewritten because the previous version scored a Core Banking Program Manager
    role — her single best fit — at 56/100, below the 60 threshold, so it never
    reached her digest. The causes were concrete:

      1. Skills were counted as a fraction of a 33-item keyword list, so breadth
         matched by luck rather than relevance.
      2. Seniority was additive (base 30 for "vice president"), not decisive.
      3. Roles she must never be offered — Business Analyst, QA, recruiter,
         developer — scored 33-40 purely on keyword overlap.
      4. Nothing rewarded her actual differentiators: core banking, Flexcube,
         P&L, governance, GCC.
    """
    text = f"{job.title} {job.description or ''}".lower()
    title = (job.title or "").lower()

    def has(*words):
        return any(w in text for w in words)

    # ── hard gates: roles she must never receive ─────────────────────────────
    DISQUALIFYING = (
        "business analyst", "data analyst", "qa ", "test lead", "test engineer",
        "developer", "software engineer", "programmer", "recruiter", "talent acquisition",
        "sales executive", "support engineer", "helpdesk", "service desk",
        "architect", "administrator", "accountant", "claims executive",
        "backend executive", "chat &", "chat and", "process associate",
        "data entry", "customer care", "telecaller", "bpo", "voice process",
    )
    # "Executive" is a junior grade in Indian job boards: Claims Executive,
    # Post Sales Executive, Chat & Backend Executive. A genuine leadership title
    # never ends in it, so treat a trailing "executive" as disqualifying while
    # leaving "Chief Executive" and "Account Executive" alone.
    if re.search(r"(?<!chief )(?<!account )\bexecutive\b", title):
        return {
            "score": 12, "location_ok": True, "fit_reasons": [],
            "gaps": ["Junior-grade role (executive level), below her level"],
            "recommendation": "skip",
        }
    if any(d in title for d in DISQUALIFYING):
        return {
            "score": 12,
            "location_ok": True,
            "fit_reasons": [],
            "gaps": ["Individual-contributor role, below her level"],
            "recommendation": "skip",
        }

    # ── seniority: the dominant term, not a tiebreaker ───────────────────────
    if any(k in title for k in ("vice president", "vp ", "vp,", "head of", "head -",
                                "delivery head", "director")):
        base = 78
    elif any(k in title for k in ("program manager", "programme manager",
                                  "delivery manager", "engagement manager",
                                  "transition manager", "service delivery")):
        base = 70
    elif "senior" in title and "manager" in title:
        base = 66
    elif "project manager" in title:
        base = 60
    elif any(k in title for k in ("pmo", "program management office", "scrum master",
                                  "agile coach", "practice manager", "bi manager",
                                  "business intelligence manager", "analytics manager")):
        # Adjacent leadership: a step sideways from her core, not a top match.
        # Deliberately kept out of "apply" territory so these sit below the
        # Program/Delivery roles in the digest rather than competing with them.
        base = 44
    elif "manager" in title:
        base = 48
    else:
        # No leadership signal in the title at all: Supply Planner, Mechanical
        # Engineer, and similar. Keyword overlap must not lift these into the
        # digest, so domain and skills are not added.
        return {
            "score": 20,
            "location_ok": True,
            "fit_reasons": [],
            "gaps": ["Title carries no program/delivery leadership signal"],
            "recommendation": "skip",
        }

    # ── domain: her differentiators, weighted ────────────────────────────────
    domain = 0
    if has("core banking", "flexcube"):
        domain += 10
    elif has("banking", "bfsi", "financial services", "fintech", "capital markets"):
        domain += 7
    if has("data warehouse", "business intelligence", "analytics", "etl"):
        domain += 3
    if has("gcc", "captive", "global capability"):
        domain += 3
    domain = min(12, domain)

    # ── skills: only ones she genuinely has, capped ──────────────────────────
    OWNED = ("program management", "delivery management", "project management",
             "pmp", "scrum", "agile", "stakeholder", "budget", "governance",
             "migration", "p&l", "vendor", "change management", "risk",
             "sdlc", "compliance", "regulatory", "jira", "ms project",
             "tableau", "microstrategy", "teradata", "transformation")
    hits = [k for k in OWNED if k in text]
    skills = min(10, len(hits) * 2)

    # ── location ─────────────────────────────────────────────────────────────
    loc = (job.location or "").lower()
    if job.remote or "chennai" in loc:
        loc_pts = 10
    elif any(c in loc for c in ("india", "tamil nadu")):
        loc_pts = 4
    else:
        loc_pts = 0

    score = max(0, min(100, base + domain + skills + loc_pts))
    rec = "apply" if score >= 75 else ("maybe" if score >= 60 else "skip")
    return {
        "score": score,
        "location_ok": loc_pts > 0,
        "fit_reasons": hits[:5],
        "gaps": [],
        "recommendation": rec,
    }

# ---------------------------------------------------------------------------
# Tailoring. This prompt was referenced but never defined, so every call raised
# NameError, job_agent logged a warning and wrote "LLM unavailable — write a
# short cover note manually" into all five files of every packet. Every packet
# ever produced was empty. See tools/selftest.py test_tailor_prompt.
# ---------------------------------------------------------------------------
TAILOR_SYSTEM = """You prepare application material for a specific job, for a
candidate whose resume is supplied below.

THE ONE RULE: you may only reorganise, select, emphasise and re-word facts that
are already in the resume. You may NOT add an employer, a job title, a date, a
metric, a certification, a tool, or a language that is not written there. If the
job asks for something the resume does not contain, leave it out — a gap is
survivable, an invented claim destroys the application when an interviewer asks
about it.

The candidate has been on a career break since 2024. Never apologise for it,
never call it a gap, and never invent work during it.

Return ONLY a JSON object with exactly these keys:
{
  "cover_letter": "<150-220 words. First person. Name one concrete thing this
     company or role does that connects to a specific achievement in the resume,
     then two or three of her strongest true qualifications for THIS role. No
     'I am writing to apply', no flattery, no adjectives she has not earned.>",
  "resume_tweaks": "<a short bullet list of edits she could make to her own
     resume for this role: what to move up, what to cut, which true experience
     to lead with. Address her, not the employer.>",
  "tailored_resume": "<her resume, reordered and re-emphasised for this job.
     Keep every employer, every date and every title exactly as given. Rewrite
     the summary and reorder the bullets so the most relevant come first. Do not
     invent and do not drop real history. Plain text, no markdown fences.>",
  "interview_prep": "<6-8 likely interview questions for this specific role,
     each with a one-line answer drawing on her real experience. Include one on
     explaining the career break confidently.>",
  "outreach_note": "<3 sentences, for a LinkedIn message to the hiring manager.
     Specific to the role, no pitch, no buzzwords.>"
}"""


def tailor_job(client, resume_text, job):
    user = (
        f"RESUME:\n{resume_text[:6000]}\n\n"
        f"JOB TITLE: {job.title}\nCOMPANY: {job.company}\nLOCATION: {job.location}\n"
        f"DESCRIPTION:\n{(job.description or '')[:4000]}"
    )
    data = _parse_json(client.chat(TAILOR_SYSTEM, user, json_mode=True))
    # All five keys must come back — write_packet() writes each to its own file,
    # and the earlier version silently dropped tailored_resume/interview_prep.
    keys = ("cover_letter", "resume_tweaks", "tailored_resume",
            "interview_prep", "outreach_note")
    return {k: data.get(k, "") for k in keys}


# ---------------------------------------------------------------------------
# Job-specific answers for ATS free-text questions ("why this company?").
# Field answers only — not resume claims. The prompt is fenced the same way as
# scoring/tailoring so the model cannot invent experience.
# ---------------------------------------------------------------------------
ANSWERS_SYSTEM = """You are filling in short free-text questions on a job
application form. Answer in first person as the candidate, using ONLY facts
present in the resume below. Never invent employers, dates, metrics, or skills.
Keep each answer 1-3 sentences, warm and specific, no cliches, no flattery.
Return ONLY a JSON object with these keys (omit a key if the form would not
plausibly ask it):
{"why_company": "<why this company/role, tied to something concrete in the job description>",
"why_role": "<why this candidate is a fit for this specific role>",
"about_you": "<2-3 sentence professional summary tailored to this job>",
"career_gap": "<one confident, positive sentence explaining the 2024-2026 break>"}"""


def answer_questions(client, resume_text, job):
    """Short free-text form answers. Returns dict; {} on any failure."""
    user = (
        f"RESUME:\n{resume_text[:6000]}\n\n"
        f"JOB TITLE: {job.title}\nCOMPANY: {job.company}\n"
        f"LOCATION: {job.location}\n"
        f"DESCRIPTION:\n{(job.description or '')[:3500]}"
    )
    data = _parse_json(client.chat(ANSWERS_SYSTEM, user, json_mode=True))
    keys = ("why_company", "why_role", "about_you", "career_gap")
    out = {k: (data.get(k) or "").strip() for k in keys}
    return {k: v for k, v in out.items() if v}
