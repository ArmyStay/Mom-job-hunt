#!/usr/bin/env python3
"""
Daily job-match agent for Sangeetha Selvam (Chennai / Remote-India only).

Pipeline: fetch -> filter (title + Chennai/Remote) -> cross-source dedupe ->
seen-db dedupe -> score (Gemini -> Ollama -> keyword, throttled + capped) ->
watchlist boost -> tailor (cover letter, tailored resume, interview prep,
outreach note) -> digest + apply packets -> tracker -> Pages publish ->
weekly email (on configured weekday only).

It NEVER applies on her behalf. For each shortlisted job it prepares a
packet so applying takes ~30 seconds of human clicking. This is deliberate:
LinkedIn/Indeed/Naukri ban automated applying, and VP-level roles need a
tailored application anyway.

Usage:
  python job_agent.py            # full run
  python job_agent.py --dry-run  # fetch + filter only
  python job_agent.py --no-llm   # keyword scoring even if an LLM is available
  python job_agent.py --open     # open top apply links in the browser
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import webbrowser
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))

import notify
import pages
import tracker
from llm import OllamaClient, get_client, keyword_score, sanitize_resume, score_job, tailor_job
from sources import apify_jobs, ats, google_jobs, jooble, remote

# Direct employer feeds win over aggregators when the same job appears twice.
SOURCE_PRIORITY = {
    "greenhouse": 0, "lever": 0, "ashby": 0, "smartrecruiters": 0, "workable": 0,
    "adzuna": 1, "jooble": 1,
    # Google Jobs aggregates Naukri/LinkedIn/Indeed and reaches the portal-only
    # IT-services firms, which is strictly more valuable than Jooble.
    "google_jobs": 1,
    # Employer ATS links resolve better than aggregator ones; Apify's Indeed
    # actor already returns the employer's own apply URL.
    "apify_linkedin": 1, "apify_indeed": 1,
    "remotive": 2, "jobicy": 2, "arbeitnow": 2, "remoteok": 2,
}

USAGE_FILE = ROOT / "llm_usage.json"


def log(msg):
    print(f"[{date.today().isoformat()}] {msg}", flush=True)


def load_config():
    """config.json + config.local.json + env vars. See settings.py."""
    import settings
    return settings.load(ROOT)


# A remote role must be remote *in India*. Remotive/Jobicy/RemoteOK are global
# boards, and the old code returned True for any "remote" before ever looking at
# the country — so US/EMEA-remote roles flooded the digest.
INDIA_HINTS = ("india", "chennai", "tamil nadu", "ist", "apac", "asia", "anywhere")


def is_relevant(job, cfg):
    title = (job.title or "").lower()
    if any(re.search(p, title) for p in cfg.get("title_excludes", [])):
        return False

    # Roles she must never be shown. Naukri's feeds are full of these and they
    # used to pass whenever the title happened to contain a pattern word.
    if any(re.search(p, title) for p in cfg.get("title_hard_excludes", [])):
        return False

    if not any(re.search(p, title) for p in cfg.get("title_patterns", [])):
        return False
    loc = (job.location or "").lower()

    # "hybrid" and bare "remote" were in allowed_locations, which let "US -
    # Hybrid" and "London - Hybrid" through. Hybrid is a working pattern, not a
    # place; the place still has to be Chennai. This is a hard rule, so a
    # whitelist entry must never be able to bypass it.
    WORK_MODE_WORDS = ("hybrid", "remote", "wfh", "work from home", "onsite", "on-site")

    # An empty location is unknown, not acceptable. A live run let ~20 OpenAI
    # roles through because Ashby returned no location at all.
    if not loc.strip():
        return False

    # Naukri and LinkedIn frequently list one role across several cities
    # ("Hyderabad, Pune, Chennai"). Treating any excluded city as fatal threw
    # those away even though the role is open in Chennai — which is what she
    # needs. So: a genuinely Chennai-listed role wins over other cities on the
    # same posting, and exclusion only applies when Chennai is NOT offered.
    offers_chennai = any(x in loc for x in cfg.get("chennai_aliases", ["chennai"]))
    has_excluded = any(x in loc for x in cfg.get("excluded_cities", []))

    if has_excluded and not offers_chennai:
        return False

    if job.remote or "remote" in loc or "wfh" in loc or "work from home" in loc:
        # A location that says *only* "remote" carries no geography, so it is
        # allowed (scoring decides). Anything with a country/region attached
        # must be India-adjacent, or it is a US/EMEA role leaking through.
        stripped = re.sub(r"\b(remote|fully|wfh|work from home|anywhere)\b", "",
                          loc).strip(" ,;/-()")
        if not stripped:
            return True
        return any(h in loc for h in INDIA_HINTS)
    # Strip work-mode words before testing against the allow-list, so
    # "US - Hybrid" cannot match on "hybrid".
    place = loc
    for w in WORK_MODE_WORDS:
        place = place.replace(w, " ")

    if any(a in place for a in cfg.get("allowed_locations", [])):
        return True
    return False


def dedupe_jobs(jobs):
    """Same job on Adzuna + ATS should only appear once (ATS version wins)."""
    jobs = sorted(jobs, key=lambda j: SOURCE_PRIORITY.get(j.source, 3))
    seen, out = set(), []
    for j in jobs:
        key = (
            re.sub(r"\s+", " ", (j.title or "").lower().strip()),
            re.sub(r"\s+", " ", (j.company or "").lower().strip()),
        )
        if key in seen:
            continue
        seen.add(key)
        out.append(j)
    return out


def apply_watchlist(info, job, cfg):
    """+10 for target companies (banks/GCCs in Chennai). Edit in config.json."""
    wl = [w.lower() for w in cfg.get("watchlist", [])]
    if wl and any(w in (job.company or "").lower() for w in wl):
        info["score"] = min(100, info.get("score", 0) + 10)
        info["fit_reasons"] = list(info.get("fit_reasons", [])) + ["Watchlist company"]
    return info


def followup_reminders():
    """Applied 7+ days ago with no status change — nudge to follow up."""
    cutoff = (date.today() - timedelta(days=7)).isoformat()
    rows = tracker.list_tracked("applied")
    return [r for r in rows if r["applied_date"] and r["applied_date"] < cutoff]


def load_llm_usage():
    try:
        return json.loads(USAGE_FILE.read_text())
    except Exception:
        return {}


def note_llm_call(usage, today):
    usage[today] = usage.get(today, 0) + 1
    USAGE_FILE.write_text(json.dumps(usage))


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


def build_followup_email(job):
    return (
        f"Subject: Following up — {job.title} application\n\n"
        "Dear Hiring Manager,\n\n"
        f"I applied for the {job.title} role at {job.company} recently and wanted "
        "to reiterate my interest. With 22 years in program/delivery management, "
        "including Flexcube core banking implementations across Singapore, Brunei, "
        "Malaysia and Indonesia, I believe I can contribute immediately to your "
        "team in Chennai.\n\n"
        "Happy to discuss further at your convenience.\n\n"
        "Best regards,\nSangeetha Selvam\n+91 9884157840 | sangeet05@yahoo.com\n"
    )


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
    (pdir / "tailored_resume.txt").write_text(
        tailored.get("tailored_resume", "") if tailored else "LLM unavailable.\n"
    )
    (pdir / "interview_prep.txt").write_text(
        tailored.get("interview_prep", "") if tailored else "LLM unavailable.\n"
    )
    (pdir / "outreach_note.txt").write_text(
        tailored.get("outreach_note", "") if tailored else ""
    )
    (pdir / "followup_email.txt").write_text(build_followup_email(job))
    # ATS portals need a PDF, not the .txt above. Built from the tailored text
    # when present, otherwise from resume.txt; stale "Present" dates are
    # normalised to career_end_year inside resume_pdf.
    try:
        import resume_pdf
        resume_pdf.from_packet(pdir, cfg)
    except Exception as e:
        log(f"[warn] resume PDF build failed for {job.title}: {e}")
    (pdir / "answers.json").write_text(json.dumps(build_answers(cfg), indent=2))
    (pdir / "checklist.md").write_text(
        f"# Apply checklist — {job.title} @ {job.company}\n\n"
        f"1. Open: {job.url}\n"
        "2. Upload resume.pdf (generated per packet — review tailored_resume.txt first).\n"
        "3. Paste answers from answers.json (paste_ready block).\n"
        "4. Fill expected salary yourself — do not let any tool guess it.\n"
        "5. Click Submit.\n"
        "6. Mark it: `python tracker.py status <ID> applied` (ID is in the digest).\n"
        "7. If no reply in 7 days, send followup_email.txt.\n"
    )
    return pdir


def write_digest(top, today, total_new, cfg, followups):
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
        ]
        if job.salary:
            lines.append(f"- **Salary:** {job.salary}")
        lines += [
            f"- **Apply:** {job.url}",
            f"- **Why:** {'; '.join(info.get('fit_reasons', []))}",
            f"- **Gaps:** {'; '.join(info.get('gaps', []))}",
            f"- **Packet:** `{pdir.relative_to(ROOT)}/` | **Tracker ID:** {tid}",
            "",
        ]
    if followups:
        lines += ["## Follow up", ""]
        for r in followups:
            lines.append(f"- #{r['id']} {r['title']} @ {r['company']} (applied {r['applied_date']})")
        lines.append("")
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


def build_weekly_summary(cfg):
    since = (date.today() - timedelta(days=7)).isoformat()
    rows = [
        r for r in tracker.list_tracked()
        if (r["created"] or "")[:10] >= since and r["score"] >= cfg.get("min_score", 60)
    ]
    rows.sort(key=lambda r: r["score"], reverse=True)
    lines = [
        f"Weekly job summary — {date.today().isoformat()}",
        "",
        f"{len(rows)} matches this week (score >= {cfg.get('min_score', 60)}).",
        "",
    ]
    for i, r in enumerate(rows[:10], 1):
        lines += [f"{i}. {r['title']} @ {r['company']} — {r['score']}/100", r["url"], ""]
    followups = followup_reminders()
    if followups:
        lines.append(f"Follow up ({len(followups)}):")
        for r in followups:
            lines.append(f"- {r['title']} @ {r['company']} (applied {r['applied_date']})")
        lines.append("")
    lines.append("Full details + apply packets on the laptop. Latest digest also on the Pages link.")
    return "\n".join(lines)


def publish_pages(digest_path, today, cfg):
    if not cfg.get("pages", {}).get("enabled"):
        return
    pages.publish(digest_path, today, ROOT)
    try:
        subprocess.run(["git", "add", "docs"], cwd=ROOT, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", f"digest {today}"], cwd=ROOT, check=True, capture_output=True)
        subprocess.run(["git", "push", "origin", "HEAD"], cwd=ROOT, check=True, capture_output=True)
        log("Pages published.")
    except subprocess.CalledProcessError as e:
        log(f"[warn] Pages publish failed: {e.stderr.decode()[:300]}")


def main():
    ap = argparse.ArgumentParser(description="Daily job-match agent")
    ap.add_argument("--dry-run", action="store_true", help="Fetch + filter only")
    ap.add_argument("--no-llm", action="store_true", help="Use keyword scoring")
    ap.add_argument("--open", action="store_true", help="Open top apply links")
    args = ap.parse_args()

    cfg = load_config()
    resume_text = (ROOT / "resume.txt").read_text()
    llm_resume = sanitize_resume(resume_text)  # no phone/email to cloud LLMs
    today = date.today().isoformat()
    tracker.init_db()

    # 1. Fetch
    raw = []
    for name, fn in [
        # Adzuna is deliberately absent: it needs a credit card to go past a
        # 25-call trial. Add it back here if that ever changes.
        ("jooble", jooble.fetch),
        ("apify", apify_jobs.fetch),
        ("google_jobs", google_jobs.fetch),
        ("ats", ats.fetch),
        ("remote", remote.fetch_all),
    ]:
        try:
            raw += fn(cfg)
        except Exception as e:
            log(f"[warn] source {name} failed: {e}")
    log(f"Fetched {len(raw)} raw listings.")

    # 2. Filter + cross-source dedupe
    relevant = dedupe_jobs([j for j in raw if is_relevant(j, cfg)])
    log(f"{len(relevant)} passed title/location filter (after dedupe).")

    # 3. Seen-db dedupe
    new_jobs = [j for j in relevant if not tracker.is_seen(j.dedupe_key)]
    log(f"{len(new_jobs)} are new (not seen before).")

    if args.dry_run:
        for j in new_jobs[:20]:
            print(f"  - {j.title} @ {j.company} ({j.location}) [{j.source}]")
        return

    # 4. Score (Gemini -> Ollama -> keyword), throttled + daily-capped so
    #    free-tier rate limits can't bite; falls back to keyword when capped.
    if args.no_llm:
        score_client, provider = None, "keyword"
    else:
        score_client, provider = get_client(cfg)
    log(f"Scoring provider: {provider}")
    if provider == "ollama" and cfg.get("ollama_model_tailoring"):
        tailor_client = OllamaClient(
            cfg.get("ollama_url", "http://localhost:11434"),
            cfg["ollama_model_tailoring"],
            num_ctx=cfg.get("ollama_num_ctx", 8192),
            temperature=cfg.get("ollama_temperature", 0.3),
            think=cfg.get("ollama_think"),
        )
    else:
        tailor_client = score_client

    usage = load_llm_usage()
    max_calls = cfg.get("max_llm_calls_per_day", 60)
    delay = cfg.get("llm_delay_seconds", 1.5)

    def can_call(client):
        return client is not None and usage.get(today, 0) < max_calls

    scored = []
    for j in new_jobs:
        if can_call(score_client):
            try:
                info = score_job(score_client, llm_resume, j)
                note_llm_call(usage, today)
                time.sleep(delay)
            except Exception as e:
                log(f"[warn] LLM scoring failed for {j.title}: {e} — using keyword score")
                info = keyword_score(resume_text, j, cfg)
        else:
            info = keyword_score(resume_text, j, cfg)
        info = apply_watchlist(info, j, cfg)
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
        if can_call(tailor_client) and rank <= cfg.get("tailor_top_n", 5):
            try:
                tailored = tailor_job(tailor_client, llm_resume, job)
                note_llm_call(usage, today)
                time.sleep(delay)
            except Exception as e:
                log(f"[warn] tailoring failed for {job.title}: {e}")
        pdir = write_packet(job, info, tailored, cfg, today)
        tid = tracker.add_tracked(job, info.get("score", 0), str(pdir.relative_to(ROOT)))
        # Quality control. A generated packet is only useful if it is true, and
        # a prompt asking a model not to invent things is a request, not a
        # guarantee. Check the output against facts.json before she sees it.
        try:
            import quality
            rep = quality.review_packet(pdir, quality.load_facts())
            if rep["problems"]:
                log(f"[qc] {job.title} @ {job.company}: "
                    f"{len(rep['problems'])} issue(s) — see quality.py")
                for msg in rep["problems"][:6]:
                    log(f"[qc]   {msg}")
                with open(pdir / "qc_report.txt", "w", encoding="utf-8") as fh:
                    fh.write(quality.format_report(rep, verbose=True) + "\n")
                # Flagged packets are still written and still tracked — she may
                # want the role — but the digest is told not to present the
                # material as ready.
                info = dict(info, qc_failed=True, qc_issues=rep["problems"][:6])
        except Exception as e:
            log(f"[warn] quality check failed for {job.title}: {e}")
        digest_rows.append((job, info, tid, pdir))

    # 6. Digest + Pages publish + weekly email (weekday only)
    followups = followup_reminders()
    dpath = write_digest(digest_rows, today, len(new_jobs), cfg, followups)
    log(f"Digest written: {dpath}")
    try:
        publish_pages(dpath, today, cfg)
    except Exception as e:
        log(f"[warn] pages publish failed: {e}")

    # 7. Email. Daily by default: sending only on Mondays meant that on six
    #    days out of seven a perfect match sat in a file on the laptop and she
    #    never heard about it. An empty digest is not sent — "nothing today" is
    #    not worth an unread badge, and the weekly summary still goes out on
    #    its configured day so she always gets one message a week.
    em = cfg.get("email_digest", {})
    if em.get("enabled"):
        weekday = em.get("weekday", "monday").lower()
        is_weekly_day = date.today().strftime("%A").lower() == weekday
        want_daily = em.get("frequency", "daily").lower() == "daily"
        try:
            if digest_rows and want_daily:
                subject, html = notify.build_digest_html(
                    digest_rows, today, len(new_jobs), followups, cfg)
                text = notify.build_digest_text(
                    digest_rows, today, len(new_jobs), followups, cfg)
                notify.send_email(f"{subject} — {today}", text, cfg, html=html)
                log(f"Daily digest emailed ({len(digest_rows)} role(s)).")
            elif is_weekly_day:
                notify.send_email(f"Weekly job summary — {today}",
                                  build_weekly_summary(cfg), cfg)
                log("Weekly summary emailed.")
            elif digest_rows:
                log("Email not sent: frequency is not daily and today is not "
                    f"{weekday}.")
            else:
                log("Email not sent: nothing new above the score threshold.")
        except Exception as e:
            log(f"[warn] email failed: {e}")

    # 8. Read her one-tap replies from the last digest and update the tracker.
    #    Runs automatically so she never has to open a terminal, which was the
    #    whole reason the tracker went unused.
    if em.get("enabled") and em.get("check_replies", True):
        try:
            import importlib
            inbox = importlib.import_module("tools.inbox")
            actions = inbox.fetch_actions(cfg, unread_only=True)
            known = {r["id"]: r for r in tracker.list_tracked()}
            for _verb, tid, status, _subj, _addr in actions:
                if tid in known and known[tid]["status"] != status:
                    tracker.set_status(tid, status, notes="via one-tap email")
                    log(f"Reply: #{tid} {known[tid]['title'][:40]} -> {status}")
        except Exception as e:
            log(f"[warn] reply check failed: {e}")

    if args.open:
        for job, *_ in digest_rows[:5]:
            webbrowser.open(job.url)


if __name__ == "__main__":
    main()
