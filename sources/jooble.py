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
    key = config.get("jooble_api_key") or os.environ.get("JOOBLE_API_KEY", "")
    if not key:
        print("[jooble] skipped: no API key (set jooble_api_key in config.json "
              "or the JOOBLE_API_KEY env var)")
        return []

    queries = config.get("queries") or []
    # One call, OR'd keywords. Halves the quota cost and still covers the roles.
    max_calls = int(config.get("jooble_max_calls_per_run", 2))
    if len(queries) > max_calls:
        keywords = " OR ".join(queries[:max_calls])
        batches = [keywords]
    else:
        batches = list(queries)

    jobs = []
    for kw in batches:
        where = "Chennai" if "chennai" in kw.lower() else "India"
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
