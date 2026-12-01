"""Adzuna — the key India source. Free App ID + App Key from developer.adzuna.com."""
import os

import requests

from sources import Job


def fetch(config):
    app_id = config.get("adzuna_app_id") or os.environ.get("ADZUNA_APP_ID", "")
    app_key = config.get("adzuna_app_key") or os.environ.get("ADZUNA_APP_KEY", "")
    if not app_id or not app_key:
        print("[adzuna] skipped: no API keys (set in config.json or env vars)")
        return []
    jobs = []
    for q in config.get("queries", []):
        where = "India" if "remote" in q.lower() else "Chennai"
        try:
            r = requests.get(
                "https://api.adzuna.com/v1/api/jobs/in/search/1",
                params={
                    "app_id": app_id,
                    "app_key": app_key,
                    "what": q,
                    "where": where,
                    "results_per_page": 20,
                    "sort_by": "date",
                },
                timeout=30,
            )
            r.raise_for_status()
        except Exception as e:
            print(f"[adzuna] query failed ({q}): {e}")
            continue
        for item in r.json().get("results", []):
            loc = ((item.get("location") or {}).get("display_name") or "")
            jobs.append(
                Job(
                    id=str(item.get("id", "")),
                    title=item.get("title", ""),
                    company=((item.get("company") or {}).get("display_name") or ""),
                    location=loc,
                    remote="remote" in loc.lower(),
                    url=item.get("redirect_url", ""),
                    description=item.get("description", ""),
                    source="adzuna",
                    posted_date=item.get("created", ""),
                    salary=f"{item.get('salary_min', '')}-{item.get('salary_max', '')}".strip("-"),
                )
            )
    print(f"[adzuna] fetched {len(jobs)} raw listings")
    return jobs
