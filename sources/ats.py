"""Employer career-page feeds (ATS public JSON, no API key needed).

Greenhouse, Lever, Ashby, SmartRecruiters. This is where banks, fintechs and
GCCs hiring directly show up — add every Chennai employer you can find under
"ats" in config.json. Verify slugs with: python tools/check_ats.py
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


def fetch_greenhouse(slug):
    url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"
    r = requests.get(url, headers=HEADERS, timeout=20)
    r.raise_for_status()
    jobs = []
    for j in r.json().get("jobs", []):
        loc = (j.get("location") or {}).get("name", "")
        jobs.append(
            Job(
                id=str(j.get("id", "")),
                title=j.get("title", ""),
                company=slug,
                location=loc,
                remote=_is_remote(loc),
                url=j.get("absolute_url", ""),
                description=_strip_html(j.get("content", "")),
                source="greenhouse",
                posted_date=j.get("updated_at", ""),
            )
        )
    return jobs


def fetch_lever(slug):
    url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
    r = requests.get(url, headers=HEADERS, timeout=20)
    r.raise_for_status()
    jobs = []
    for j in r.json():
        cats = j.get("categories") or {}
        loc = cats.get("location", "")
        jobs.append(
            Job(
                id=str(j.get("id", "")),
                title=j.get("text", ""),
                company=slug,
                location=loc,
                remote=_is_remote(loc),
                url=j.get("hostedUrl", ""),
                description=j.get("descriptionPlain", "") or _strip_html(j.get("description", "")),
                source="lever",
                posted_date=str(j.get("createdAt", "")),
            )
        )
    return jobs


def fetch_ashby(slug):
    url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
    r = requests.get(url, headers=HEADERS, timeout=20)
    r.raise_for_status()
    jobs = []
    for j in r.json().get("jobs", []):
        # Ashby uses several field names depending on the board's age, and many
        # boards return none of them — which is how ~20 OpenAI roles reached the
        # digest with a blank location. Try them all.
        loc = (j.get("locationName") or j.get("location")
               or (j.get("address") or {}).get("postalAddress", {}).get("addressLocality")
               or "")
        if isinstance(loc, dict):
            loc = loc.get("name", "") or ""
        loc = str(loc)
        # Add secondary locations so "Remote - India" is not missed when the
        # primary is a US office.
        for sec in (j.get("secondaryLocations") or []):
            if isinstance(sec, dict):
                extra = sec.get("location") or sec.get("name") or ""
                if extra and str(extra).lower() not in loc.lower():
                    loc = f"{loc}; {extra}".strip("; ")
        jobs.append(
            Job(
                id=str(j.get("id", "")),
                title=j.get("title", ""),
                company=slug,
                location=loc,
                remote=_is_remote(loc),
                url=j.get("jobUrl", ""),
                description=_strip_html(j.get("descriptionHtml", "")),
                source="ashby",
                posted_date=j.get("publishedAt", ""),
                salary=j.get("compensationTierSummary", ""),
            )
        )
    return jobs


def fetch_smartrecruiters(slug):
    url = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=100"
    r = requests.get(url, headers=HEADERS, timeout=20)
    r.raise_for_status()
    jobs = []
    for j in r.json().get("content", []):
        locd = j.get("location") or {}
        loc = ", ".join(
            [locd.get("city", ""), locd.get("region", ""), locd.get("country", "")]
        ).strip(", ")
        desc = ""
        try:
            d = requests.get(
                f"https://api.smartrecruiters.com/v1/companies/{slug}/postings/{j.get('id', '')}",
                headers=HEADERS,
                timeout=20,
            )
            if d.status_code == 200:
                desc = _strip_html(
                    (d.json().get("jobAd") or {}).get("sections", {}).get("jobDescription", "")
                )
        except Exception:
            pass
        jobs.append(
            Job(
                id=str(j.get("id", "")),
                title=j.get("name", ""),
                company=slug,
                location=loc,
                remote=_is_remote(loc),
                url=j.get("ref", ""),
                description=desc,
                source="smartrecruiters",
                posted_date=j.get("releasedDate", ""),
            )
        )
    return jobs


def fetch_workable(account):
    url = f"https://apply.workable.com/api/v1/accounts/{account}/jobs"
    r = requests.get(url, headers=HEADERS, timeout=20)
    r.raise_for_status()
    jobs = []
    for j in r.json().get("jobs", []):
        loc = ((j.get("location") or {}).get("location_str") or "")
        jobs.append(
            Job(
                id=str(j.get("id", "")),
                title=j.get("title", ""),
                company=account,
                location=loc,
                remote=_is_remote(loc) or j.get("workplace") == "remote",
                url=j.get("url", ""),
                description=_strip_html(j.get("description", "")),
                source="workable",
                posted_date=j.get("created_at", ""),
            )
        )
    return jobs


FETCHERS = {
    "greenhouse": fetch_greenhouse,
    "lever": fetch_lever,
    "ashby": fetch_ashby,
    "smartrecruiters": fetch_smartrecruiters,
    "workable": fetch_workable,
}


def fetch(config):
    jobs = []
    for board in config.get("ats", []):
        btype = board.get("type")
        slug = board.get("slug")
        fn = FETCHERS.get(btype)
        if not fn or not slug:
            print(f"[ats] skipped invalid board: {board}")
            continue
        try:
            got = fn(slug)
            print(f"[ats] {btype}/{slug}: {len(got)} listings")
            jobs += got
        except Exception as e:
            print(f"[ats] {btype}/{slug} failed: {e} (wrong slug? run tools/check_ats.py)")
    return jobs
