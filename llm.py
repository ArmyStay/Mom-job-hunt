"""Local LLM via Ollama: job scoring + application tailoring.

If Ollama is not running, keyword_score() is used as a fallback so the
pipeline still produces a digest. The LLM never invents facts — prompts
forbid it, and tailored output is meant to be reviewed before sending.
"""
import json
import re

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
    def __init__(self, base_url, model):
        self.base_url = base_url.rstrip("/")
        self.model = model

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
        }
        if json_mode:
            payload["format"] = "json"
        r = requests.post(f"{self.base_url}/api/chat", json=payload, timeout=240)
        r.raise_for_status()
        return r.json()["message"]["content"]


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


SCORING_SYSTEM = """You are a career assistant. Score how well a job fits the candidate.
Candidate: senior Program/Delivery Manager, 22 years experience, PMP + CSM, Flexcube Core Banking, BI/Analytics, Agile/Scrum, Jira, MS Project. Based in Chennai. She will ONLY accept Chennai office or Remote (India) roles.
Rules:
- Score 0-100. 80+ = strong fit. 60-79 = good fit. 40-59 = stretch. Below 40 = poor fit.
- If the role is on-site in a city other than Chennai (and not remote), set location_ok=false and score below 40.
- Judge on title seniority, domain (banking/fintech preferred), skills overlap, and location.
- Do not invent facts. Base everything on the resume and job description given.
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
    """Offline fallback when Ollama is unavailable."""
    text = f"{job.title} {job.description or ''}".lower()
    resume_l = resume_text.lower()
    hits = [s for s in SKILL_KEYWORDS if s in text and s in resume_l]
    overlap = len(hits) / len(SKILL_KEYWORDS)
    title = (job.title or "").lower()
    if any(k in title for k in ["vice president", "director", "head of", "head -"]):
        base = 30
    elif any(k in title for k in ["program manager", "delivery manager", "delivery head"]):
        base = 28
    elif "senior" in title:
        base = 25
    elif "project manager" in title:
        base = 20
    else:
        base = 12
    domain = 10 if any(
        k in text for k in ["banking", "fintech", "flexcube", "core banking", "financial services"]
    ) else 0
    loc = (job.location or "").lower()
    loc_bonus = 10 if (job.remote or "chennai" in loc or "remote" in loc) else 0
    score = max(0, min(100, int(base + overlap * 40 + domain + loc_bonus)))
    return {
        "score": score,
        "location_ok": True,
        "fit_reasons": [
            f"Keyword overlap: {', '.join(hits[:8])}" if hits else "Limited keyword overlap"
        ],
        "gaps": ["Keyword scoring only — start Ollama for a proper read of the JD"],
        "recommendation": "maybe" if score >= 60 else "skip",
    }


TAILOR_SYSTEM = """You are a career assistant writing application materials. Use ONLY facts from the resume. Never invent metrics, employers, dates, or skills.
Return ONLY a JSON object: {"cover_letter": "<150-200 words, first person, specific to this job>", "resume_tweaks": "<3-5 bullet points rephrasing existing experience to mirror the job description keywords>", "outreach_note": "<2-3 line LinkedIn message to a recruiter at this company>"}"""


def tailor_job(client, resume_text, job):
    user = (
        f"RESUME:\n{resume_text[:6000]}\n\n"
        f"JOB TITLE: {job.title}\nCOMPANY: {job.company}\nLOCATION: {job.location}\n"
        f"DESCRIPTION:\n{(job.description or '')[:4000]}"
    )
    data = _parse_json(client.chat(TAILOR_SYSTEM, user, json_mode=True))
    return {
        "cover_letter": data.get("cover_letter", ""),
        "resume_tweaks": data.get("resume_tweaks", ""),
        "outreach_note": data.get("outreach_note", ""),
    }
