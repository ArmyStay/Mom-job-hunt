"""Jooble — free, emailed API key. Covers India. https://jooble.org/api/about"""
import os

import requests

from sources import Job


def fetch(config):
    """Jooble returns 403 for a bad key, a missing key, or a bad request shape.

    Two things had to change after a live run returned 403 on every query:
      1. Their endpoint expects the API key in the URL path (POST /api/<key>)
         rather than only in a header.
      2. The default quota is 100 requests/day, and one call per query would
         burn it in a dozen runs. Queries are batched into a single call.
    """
    key = config.get("jooble_api_key") or ""
    if not key:
        print("[jooble] skipped: no API key (set jooble_api_key in "
              "config.local.json, or the JOOBLE_API_KEY env var)")
        return []

    queries = config.get("queries") or []

    # Queries are written for humans ("Program Manager Chennai"), but Jooble
    # takes the role in `keywords` and the place in `location` separately.
    # Sending the whole string as keywords searches for the literal word
    # "Chennai" in the posting and returns nothing — that was the 0-result run.
    CITY_WORDS = ("chennai", "remote india", "india", "tamil nadu", "remote")

    def split_query(q):
        role, where = q, "Chennai"
        low = q.lower()
        for w in CITY_WORDS:
            if w in low:
                where = "India" if w in ("remote india", "india", "remote") else "Chennai"
                role = q[: low.index(w)]
                break
        role = role.strip(" -,") or q
        return role, where

    # Group roles by place so a Chennai search is never sent with
    # location="India" (or the reverse) — that silently widens or narrows
    # every result.
    by_place = {}
    for q in queries:
        role, where = split_query(q)
        bucket = by_place.setdefault(where, [])
        if role.lower() not in [r.lower() for r in bucket]:
            bucket.append(role)

    if not by_place:
        by_place = {"Chennai": ["Program Manager"]}

    # One call per place keeps both locations correct while staying inside the
    # 100/day quota. Extra places are dropped rather than blowing the budget.
    max_calls = int(config.get("jooble_max_calls_per_run", 2))
    batches = [(where, " OR ".join(roles))
               for where, roles in list(by_place.items())[:max_calls]
               if roles]

    jobs = []
    for where, kw in batches:
        url = f"https://jooble.org/api/{key}"
        try:
            r = requests.post(
                url,
                headers={"Content-Type": "application/json"},
                json={"keywords": kw, "location": where},
                timeout=30,
            )
            if r.status_code == 403:
                print("[jooble] 403 Forbidden. Causes, most common first:\n"
                      "  1. the key is wrong or has a space/newline pasted with it\n"
                      "  2. the daily quota (100/day by default) is used up\n"
                      "  3. the key is not yet activated\n"
                      "  Check the key, then your inbox for a quota warning.")
                continue
            r.raise_for_status()
        except Exception as e:
            print(f"[jooble] query failed ({kw[:40]}): {e}")
            continue

        try:
            data = r.json()
        except Exception:
            print(f"[jooble] non-JSON response for {kw[:40]}")
            continue

        for item in data.get("jobs", []):
            location = item.get("location", "") or ""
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
                    salary=item.get("salary", "") or "",
                )
            )
    print(f"[jooble] fetched {len(jobs)} raw listings ({len(batches)} API call(s))")
    return jobs
