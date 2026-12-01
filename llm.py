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
    gemini_key = (
        cfg.get("gemini_api_key")
        or os.environ.get("GEMINI_API_KEY", "")
        or os.environ.get("GOOGLE_API_KEY", "")
    )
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
    """Offline fallback when no LLM is available."""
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
        "gaps": ["Keyword scoring only — add a Gemini key or Ollama for a proper read of the JD"],
        "recommendation": "maybe" if score >= 60 else "skip",
    }


TAILOR_SYSTEM = """You are a career assistant writing application materials. Use ONLY facts from the resume. Never invent metrics, employers, dates, or skills.
Return ONLY a JSON object:
{"cover_letter": "<150-200 words, first person, specific to this job>",
"resume_tweaks": "<3-5 bullet points rephrasing existing experience to mirror the job description keywords>",
"tailored_resume": "<complete tailored resume text: same facts as the resume, with a tailored summary and bullet emphasis for this job. Do not add any experience, skill, or metric that is not in the resume.>",
"interview_prep": "<likely interview questions for this role, plus talking points and STAR examples drawn only from the resume>",
"outreach_note": "<2-3 line LinkedIn message to a recruiter at this company>"}"""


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
