#!/usr/bin/env python3
"""
Daily job-match agent for Sangeetha Selvam (Chennai / Remote-India only).

Pipeline: fetch -> filter (title + Chennai/Remote) -> dedupe -> score
(local Ollama LLM, keyword fallback) -> tailor materials -> digest +
apply packets -> tracker.

It NEVER applies on her behalf. For each shortlisted job it prepares a
packet (tailored cover letter, resume tweaks, pre-filled form answers,
checklist) so applying takes ~30 seconds of human clicking. This is
deliberate: LinkedIn/Indeed/Naukri ban automated applying, and VP-level
roles need a tailored application anyway.

Usage:
  python job_agent.py            # full run
  python job_agent.py --dry-run  # fetch + filter only
  python job_agent.py --no-llm   # keyword scoring even if Ollama is up
  python job_agent.py --open     # open top apply links in the browser
"""
import argparse
import json
import os
import re
import smtplib
import sys
import webbrowser
from datetime import date
from email.message import EmailMessage
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))

import tracker
from llm import OllamaClient, keyword_score, score_job, tailor_job
from sources import adzuna, ats, jooble, remote


def log(msg):
    print(f"[{date.today().isoformat()}] {msg}", flush=True)


def load_config():
    with open(ROOT / "config.json") as f:
        cfg = json.load(f)
    for env, key in [
        ("ADZUNA_APP_ID", "adzuna_app_id"),
        ("ADZUNA_APP_KEY", "adzuna_app_key"),
        ("JOOBLE_API_KEY", "jooble_api_key"),
    ]:
        if os.environ.get(env):
            cfg[key] = os.environ[env]
    return cfg


def is_relevant(job, cfg):
    title = (job.title or "").lower()
    if any(re.search(p, title) for p in cfg.get("title_excludes", [])):
        return False
    if not any(re.search(p, title) for p in cfg.get("title_patterns", [])):
        return False
    loc = (job.location or "").lower()
    if job.remote or "remote" in loc:
        return True
    if any(x in loc for x in cfg.get("excluded_cities", [])):
        return False
    if any(a in loc for a in cfg.get("allowed_locations", [])):
        return True
    if not loc.strip():
        return True  # unknown location — let scoring decide
    return False


def slugify(s):
    s = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    return s[:40] or "job"


def build_answers(cfg):
    c = cfg.get("candidate", {})
    return {
        "full_name": c.get("name", ""),
        "email": c.get("email", ""),
        "phone": c.get("phone", ""),
        "current_location": c.get("location", ""),
        "linkedin_url": c.get("linkedin", ""),
        "work_authorization": c.get("work_authorization", ""),
        "notice_period": c.get("notice_period", ""),
        "relocation": c.get("relocation", ""),
        "expected_salary": "",  # she must fill this per job — never guessed
        "visa_sponsorship_required": "No",
        "gender": "Prefer not to say",
        "veteran_status": "No",
        "disability_status": "Prefer not to say",
        "paste_ready": (
            f"Name: {c.get('name', '')}\nEmail: {c.get('email', '')}\n"
            f"Phone: {c.get('phone', '')}\nLocation: {c.get('location', '')}\n"
            f"Notice period: {c.get('notice_period', '')}\n"
            f"Work authorization: {c.get('work_authorization', '')}\n"
            f"Relocation: {c.get('relocation', '')}"
        ),
    }


def write_packet(job, score_info, tailored, cfg, today):
    pdir = ROOT / "packets" / f"{today}_{slugify(job.company)}_{slugify(job.title)}"
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / "job.json").write_text(
        json.dumps(
            {
                "title": job.title,
                "company": job.company,
                "location": job.location,
                "url": job.url,
                "source": job.source,
                "score": score_info.get("score"),
                "fit_reasons": score_info.get("fit_reasons", []),
                "gaps": score_info.get("gaps", []),
            },
            indent=2,
        )
    )
    (pdir / "cover_letter.txt").write_text(
        tailored.get("cover_letter", "") if tailored
        else "LLM unavailable — write a short cover note manually.\n"
    )
    (pdir / "resume_tweaks.txt").write_text(
        tailored.get("resume_tweaks", "") if tailored else "LLM unavailable.\n"
    )
    (pdir / "outreach_note.txt").write_text(
        tailored.get("outreach_note", "") if tailored else ""
    )
    (pdir / "answers.json").write_text(json.dumps(build_answers(cfg), indent=2))
    (pdir / "checklist.md").write_text(
        f"# Apply checklist — {job.title} @ {job.company}\n\n"
        f"1. Open: {job.url}\n"
        "2. Upload tailored resume (apply resume_tweaks.txt to resume.pdf first).\n"
        "3. Paste answers from answers.json (paste_ready block).\n"
        "4. Fill expected salary yourself — do not let any tool guess it.\n"
        "5. Click Submit.\n"
        "6. Mark it: `python tracker.py status <ID> applied` (ID is in the digest).\n"
    )
    return pdir


def write_digest(top, today, total_new, cfg):
    lines = [
        f"# Job digest — {today}",
        "",
        f"{total_new} new relevant jobs scored. Top {len(top)} shown "
        f"(score >= {cfg.get('min_score', 60)}).",
        "",
    ]
    for i, (job, info, tid, pdir) in enumerate(top, 1):
        lines += [
            f"## {i}. {job.title} — {job.company}",
            f"- **Score:** {info.get('score')}/100 ({info.get('recommendation', '')})",
            f"- **Location:** {job.location or 'Not stated'} | **Source:** {job.source}",
            f"- **Apply:** {job.url}",
            f"- **Why:** {'; '.join(info.get('fit_reasons', []))}",
            f"- **Gaps:** {'; '.join(info.get('gaps', []))}",
            f"- **Packet:** `{pdir.relative_to(ROOT)}/` | **Tracker ID:** {tid}",
            "",
        ]
    lines += [
        "---",
        "Sources: Adzuna, Jooble, employer ATS feeds, Remotive "
        "(credit: remotive.com), Jobicy, Arbeitnow, RemoteOK. "
        "This agent never applies — you click Apply with the packet ready.",
        "",
    ]
    dpath = ROOT / "digests" / f"{today}.md"
    dpath.parent.mkdir(exist_ok=True)
    dpath.write_text("\n".join(lines))
    return dpath


def send_email(dpath, cfg):
    em = cfg.get("email_digest", {})
    if not em.get("enabled"):
        return
    msg = EmailMessage()
    msg["Subject"] = f"Job digest — {dpath.stem}"
    msg["From"] = em.get("username", "")
    msg["To"] = em.get("to", "")
    msg.set_content(dpath.read_text())
    with smtplib.SMTP(em.get("smtp_host", "smtp.gmail.com"), int(em.get("smtp_port", 587))) as s:
        s.starttls()
        s.login(em.get("username", ""), em.get("password", ""))
        s.send_message(msg)
    log("Email digest sent.")


def main():
    ap = argparse.ArgumentParser(description="Daily job-match agent")
    ap.add_argument("--dry-run", action="store_true", help="Fetch + filter only")
    ap.add_argument("--no-llm", action="store_true", help="Use keyword scoring")
    ap.add_argument("--open", action="store_true", help="Open top apply links")
    args = ap.parse_args()

    cfg = load_config()
    resume_text = (ROOT / "resume.txt").read_text()
    today = date.today().isoformat()
    tracker.init_db()

    # 1. Fetch
    raw = []
    for name, fn in [
        ("adzuna", adzuna.fetch),
        ("jooble", jooble.fetch),
        ("ats", ats.fetch),
        ("remote", remote.fetch_all),
    ]:
        try:
            raw += fn(cfg)
        except Exception as e:
            log(f"[warn] source {name} failed: {e}")
    log(f"Fetched {len(raw)} raw listings.")

    # 2. Filter
    relevant = [j for j in raw if is_relevant(j, cfg)]
    log(f"{len(relevant)} passed title/location filter.")

    # 3. Dedupe
    new_jobs = [j for j in relevant if not tracker.is_seen(j.dedupe_key)]
    log(f"{len(new_jobs)} are new (not seen before).")

    if args.dry_run:
        for j in new_jobs[:20]:
            print(f"  - {j.title} @ {j.company} ({j.location}) [{j.source}]")
        return

    # 4. Score
    use_llm = cfg.get("use_llm", True) and not args.no_llm
    client = OllamaClient(
        cfg.get("ollama_url", "http://localhost:11434"),
        cfg.get("ollama_model_scoring", "qwen3:8b"),
    )
    llm_up = use_llm and client.available()
    if use_llm and not llm_up:
        log(
            "[warn] Ollama not reachable — falling back to keyword scoring. "
            "Start Ollama and pull the model for better ranking."
        )
    tailor_client = (
        OllamaClient(
            cfg.get("ollama_url", "http://localhost:11434"),
            cfg.get("ollama_model_tailoring", "qwen3:8b"),
        )
        if llm_up
        else None
    )

    scored = []
    for j in new_jobs:
        if llm_up:
            try:
                info = score_job(client, resume_text, j)
            except Exception as e:
                log(f"[warn] LLM scoring failed for {j.title}: {e} — using keyword score")
                info = keyword_score(resume_text, j, cfg)
        else:
            info = keyword_score(resume_text, j, cfg)
        scored.append((j, info))
        tracker.mark_seen(j.dedupe_key, j, info.get("score", 0))

    scored.sort(key=lambda x: x[1].get("score", 0), reverse=True)
    top = [
        x for x in scored if x[1].get("score", 0) >= cfg.get("min_score", 60)
    ][: cfg.get("top_n", 10)]
    log(f"{len(top)} jobs above min_score={cfg.get('min_score', 60)}.")

    # 5. Tailor + packets + tracker
    digest_rows = []
    for rank, (job, info) in enumerate(top, 1):
        tailored = None
        if tailor_client and rank <= cfg.get("tailor_top_n", 5):
            try:
                tailored = tailor_job(tailor_client, resume_text, job)
            except Exception as e:
                log(f"[warn] tailoring failed for {job.title}: {e}")
        pdir = write_packet(job, info, tailored, cfg, today)
        tid = tracker.add_tracked(job, info.get("score", 0), str(pdir.relative_to(ROOT)))
        digest_rows.append((job, info, tid, pdir))

    # 6. Digest (+ optional email)
    dpath = write_digest(digest_rows, today, len(new_jobs), cfg)
    log(f"Digest written: {dpath}")
    try:
        send_email(dpath, cfg)
    except Exception as e:
        log(f"[warn] email digest failed: {e}")

    if args.open:
        for job, *_ in digest_rows[:5]:
            webbrowser.open(job.url)


if __name__ == "__main__":
    main()
