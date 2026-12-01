"""Jooble — free, emailed API key. Covers India. https://jooble.org/api/about"""
import os

import requests

from sources import Job


def fetch(config):
    key = config.get("jooble_api_key") or os.environ.get("JOOBLE_API_KEY", "")
    if not key:
        print("[jooble] skipped: no API key")
        return []
    jobs = []
    for q in config.get("queries", []):
        loc = "India" if "remote" in q.lower() else "Chennai"
        try:
            r = requests.post(
                "https://jooble.org/api/",
                headers={"X-Api-Key": key, "Content-Type": "application/json"},
                json={"keywords": q, "location": loc},
                timeout=30,
            )
            r.raise_for_status()
        except Exception as e:
            print(f"[jooble] query failed ({q}): {e}")
            continue
        for item in r.json().get("jobs", []):
            location = item.get("location", "")
            jobs.append(
                Job(
                    id=str(item.get("id", "")),
                    title=item.get("title", ""),
                    company=item.get("company", ""),
                    location=location,
                    remote="remote" in location.lower(),
                    url=item.get("link", ""),
                    description=item.get("snippet", ""),
                    source="jooble",
                    posted_date=item.get("updated", ""),
                )
            )
    print(f"[jooble] fetched {len(jobs)} raw listings")
    return jobs
