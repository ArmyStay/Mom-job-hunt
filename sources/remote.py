"""Remote-only boards, no API key needed: Remotive, Jobicy, Arbeitnow, RemoteOK.

Note: Remotive asks for <= 4 calls/day and a credit link back (included in
the digest). Arbeitnow asks for a link back too. Arbeitnow leans Europe —
the location filter handles that.
"""
import re

import requests

from sources import Job

HEADERS = {"User-Agent": "MomJobHunt/1.0 (personal job search)"}


def _strip_html(s):
    if not s:
        return ""
    s = re.sub(r"<script.*?</script>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<style.*?</style>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _is_remote(loc):
    return "remote" in (loc or "").lower()


def fetch_remotive():
    r = requests.get("https://remotive.com/api/remote-jobs", headers=HEADERS, timeout=30)
    r.raise_for_status()
    jobs = []
    for j in r.json().get("jobs", []):
        loc = j.get("candidate_required_location", "") or "Remote"
        jobs.append(
            Job(
                id=str(j.get("id", "")),
                title=j.get("title", ""),
                company=j.get("company", ""),
                location=loc,
                remote=True,
                url=j.get("url", ""),
                description=_strip_html(j.get("description", "")),
                source="remotive",
                posted_date=j.get("publication_date", ""),
            )
        )
    return jobs


def fetch_jobicy():
    data = None
    for url in [
        "https://jobicy.com/api/v2/remote-jobs?count=50&geo=india",
        "https://jobicy.com/api/v2/remote-jobs?count=50",
    ]:
        try:
            r = requests.get(url, headers=HEADERS, timeout=30)
            if r.status_code == 200:
                data = r.json()
                break
        except Exception:
            continue
    if not data:
        return []
    jobs = []
    for j in data.get("jobs", []):
        loc = j.get("jobPosition", "") or j.get("location", "") or "Remote"
        jobs.append(
            Job(
                id=str(j.get("id", "")),
                title=j.get("title", ""),
                company=j.get("companyName", ""),
                location=loc,
                remote=True,
                url=j.get("url", ""),
                description=_strip_html(j.get("description", "")),
                source="jobicy",
                posted_date=j.get("pubDate", ""),
            )
        )
    return jobs


def fetch_arbeitnow():
    r = requests.get("https://www.arbeitnow.com/api/job-board-api", headers=HEADERS, timeout=30)
    r.raise_for_status()
    jobs = []
    for j in r.json().get("data", []):
        loc = j.get("location", "")
        jobs.append(
            Job(
                id=j.get("slug", ""),
                title=j.get("title", ""),
                company=j.get("company_name", ""),
                location=loc,
                remote=_is_remote(loc),
                url=j.get("url", ""),
                description=_strip_html(j.get("description", "")),
                source="arbeitnow",
                posted_date=j.get("created_at", ""),
            )
        )
    return jobs


def fetch_remoteok():
    r = requests.get("https://remoteok.com/api", headers=HEADERS, timeout=30)
    r.raise_for_status()
    jobs = []
    for j in r.json():
        if not isinstance(j, dict) or "position" not in j:
            continue
        loc = j.get("location", "") or "Remote"
        jobs.append(
            Job(
                id=str(j.get("id", "")),
                title=j.get("position", ""),
                company=j.get("company", ""),
                location=loc,
                remote=True,
                url=j.get("url", ""),
                description=_strip_html(j.get("description", "")),
                source="remoteok",
                posted_date=j.get("date", ""),
            )
        )
    return jobs


def fetch_all(config=None):
    jobs = []
    for name, fn in [
        ("remotive", fetch_remotive),
        ("jobicy", fetch_jobicy),
        ("arbeitnow", fetch_arbeitnow),
        ("remoteok", fetch_remoteok),
    ]:
        try:
            got = fn()
            print(f"[remote] {name}: {len(got)} listings")
            jobs += got
        except Exception as e:
            print(f"[remote] {name} failed: {e}")
    return jobs
