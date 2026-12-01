"""Google Jobs via SerpApi — reaches TCS, Infosys, Wipro, Naukri, LinkedIn.

Why this source exists
----------------------
The Indian IT-services firms (TCS, Infosys, Wipro, HCLTech, LTIMindtree) do not
publish Greenhouse/Lever/Ashby boards — see data/portal_only.csv. Google Jobs
indexes those postings anyway, because it aggregates Naukri, LinkedIn, Indeed,
Foundit and the companies' own career portals.

The catch is the quota: the free plan is **100 searches per month, 20 per hour**,
no credit card. A naive one-search-per-query-per-day run would need ~360/month
and die in ten days. So every design choice here is about spending searches
where they earn results:

  * A hard monthly + hourly budget, persisted in `serpapi_usage.json`, so runs
    cannot silently overspend. Set `serpapi_monthly_budget` in config.json.
  * Query rotation: only `min(remaining, per-run cap)` queries are searched per
    run, cycling through the full list over several days. Every role still gets
    covered, without repeating all of them daily.
  * Cache by query with a TTL (`serpapi_cache_hours`). Re-running twice in an
    afternoon costs nothing.
  * Cached searches on SerpApi's side are free; we do not rely on that, but it
    means a retry is cheaper than it looks.

Budget is deliberately 100 by default, matching the free plan. If you upgrade,
raise `serpapi_monthly_budget` and the extra allowance is used automatically.
"""
import json
import os
import time

from datetime import date, datetime
from pathlib import Path

import requests

try:
    from sources import Job
except ImportError:  # run directly: python sources/google_jobs.py
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from sources import Job

ROOT = Path(__file__).resolve().parent.parent
USAGE_FILE = ROOT / "serpapi_usage.json"
CACHE_FILE = ROOT / "serpapi_cache.json"

ENDPOINT = "https://serpapi.com/search"


# ── budget accounting ────────────────────────────────────────────────────────

def _load(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _save(path, data):
    Path(path).write_text(json.dumps(data, indent=2), encoding="utf-8")


def _month_key():
    return date.today().strftime("%Y-%m")


def usage_state():
    """Current spend this month plus the last-hour count."""
    state = _load(USAGE_FILE, {})
    month = state.get(_month_key(), {"used": 0, "by_query": {}})
    now = time.time()
    recent = [t for t in state.get("recent_calls", []) if now - t < 3600]
    return state, month, recent


def remaining_budget(cfg, month=None):
    total = int(cfg.get("serpapi_monthly_budget", 100))
    month = month if month is not None else _month_key()
    used = _load(USAGE_FILE, {}).get(month, {}).get("used", 0)
    return max(0, total - used)


def record_call(query):
    state = _load(USAGE_FILE, {})
    month = state.setdefault(_month_key(), {"used": 0, "by_query": {}})
    month["used"] += 1
    month["by_query"][query] = month["by_query"].get(query, 0) + 1
    now = time.time()
    state["recent_calls"] = [t for t in state.get("recent_calls", []) if now - t < 3600] + [now]
    _save(USAGE_FILE, state)


def plan_queries(cfg):
    """Which queries to spend searches on this run, cheapest-first.

    Rotation is by least-recently-searched, so coverage evens out across days
    instead of hammering the first few entries every time.
    """
    queries = cfg.get("serpapi_queries") or []
    if not queries:
        return []

    hourly_cap = int(cfg.get("serpapi_hourly_cap", 20))
    per_run = int(cfg.get("serpapi_searches_per_run", 3))
    _, month, recent = usage_state()

    room_hour = max(0, hourly_cap - len(recent))
    room_month = remaining_budget(cfg)
    n = min(per_run, room_hour, room_month, len(queries))
    if n <= 0:
        return []

    last_used = month.get("by_query", {})
    # Never-searched queries first, then the least recently searched.
    ordered = sorted(queries, key=lambda q: (last_used.get(q, 0), queries.index(q)))
    return ordered[:n]


# ── fetching ─────────────────────────────────────────────────────────────────

def _cached(query, cfg, cache):
    ttl_hours = float(cfg.get("serpapi_cache_hours", 12))
    entry = cache.get(query)
    if not entry:
        return None
    age = time.time() - entry.get("at", 0)
    if age > ttl_hours * 3600:
        return None
    return entry.get("jobs")


def _parse(data, query, cfg):
    jobs = []
    for item in data.get("jobs_results", []) or []:
        # Google Jobs returns the employer under company_name, but the aggregator
        # it came from lives in via / apply_options. Only the employer is useful
        # for dedupe, so fall back to the detected extension.
        company = (item.get("company_name") or "").strip()
        if not company:
            ext = (item.get("detected_extensions") or {})
            company = ext.get("company") or "unknown"

        location = (item.get("location") or "").strip()
        # "via LinkedIn" style strings are a source, not a place.
        for opt in item.get("apply_options") or []:
            if opt.get("title", "").lower().startswith("via "):
                location = location or ""

        ext = item.get("detected_extensions") or {}
        schedule = str(ext.get("schedule_type", "") or "")
        work_from_home = bool(ext.get("work_from_home"))
        remote = work_from_home or "remote" in schedule.lower() or "remote" in location.lower()

        # Prefer a direct apply link over the Google interstitial.
        url = ""
        options = item.get("apply_options") or []
        if options:
            # Prefer the employer's own site over LinkedIn/Naukri when present.
            direct = [o for o in options
                      if not any(a in (o.get("link") or "").lower()
                                 for a in ("linkedin", "naukri", "indeed", "foundit",
                                           "glassdoor", "google.com"))]
            url = (direct[0] if direct else options[0]).get("link", "")
        url = url or item.get("share_link", "")

        desc = item.get("description", "") or ""
        # Google Jobs descriptions are truncated; append the highlights so the
        # scorer sees the skill words instead of a cut-off paragraph.
        highlights = item.get("job_highlights") or []
        for group in highlights:
            for it in group.get("items", []) or []:
                desc += " " + str(it)

        jobs.append(Job(
            id=str(item.get("job_id", "") or url or f"{company}|{item.get('title','')}"),
            title=(item.get("title") or "").strip(),
            company=company,
            location=location,
            remote=remote,
            url=url,
            description=desc,
            source="google_jobs",
            posted_date=str(ext.get("posted_at", "") or ""),
            salary=str(ext.get("salary", "") or ""),
        ))
    return jobs


def fetch(config):
    key = config.get("serpapi_key") or os.environ.get("SERPAPI_KEY", "")
    if not key:
        print("[google_jobs] skipped: no key (set serpapi_key in config.local.json "
              "or the SERPAPI_KEY env var)")
        return []

    queries = plan_queries(config)
    if not queries:
        left = remaining_budget(config)
        print(f"[google_jobs] skipped: no search budget left "
              f"({left} of {config.get('serpapi_monthly_budget', 100)} this month)")
        return []

    cache = _load(CACHE_FILE, {})
    jobs = []
    used = 0
    for query in queries:
        cached = _cached(query, config, cache)
        if cached is not None:
            jobs.extend(Job(**j) if isinstance(j, dict) else j for j in cached)
            print(f"[google_jobs] cache hit: {query}")
            continue

        try:
            r = requests.get(ENDPOINT, params={
                "engine": "google_jobs",
                "q": query,
                "gl": config.get("serpapi_gl", "in"),
                "hl": "en",
                "api_key": key,
            }, timeout=40)
            if r.status_code == 401:
                print("[google_jobs] 401 Unauthorized — the API key is wrong or revoked")
                break
            if r.status_code == 429:
                print("[google_jobs] 429 — hourly or monthly quota hit; stopping this run")
                break
            r.raise_for_status()
            data = r.json()
        except Exception as e:
            print(f"[google_jobs] query failed ({query}): {e}")
            continue

        record_call(query)
        used += 1

        if data.get("error"):
            print(f"[google_jobs] {query}: {data['error']}")
            continue

        batch = _parse(data, query, config)
        cache[query] = {"at": time.time(),
                        "jobs": [j.__dict__ for j in batch]}
        jobs.extend(batch)

    if used:
        _save(CACHE_FILE, cache)

    left = remaining_budget(config)
    print(f"[google_jobs] {len(jobs)} listings from {len(queries)} query(ies), "
          f"{used} search(es) spent, {left} left this month")
    return jobs


# ── CLI ──────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(ROOT))
    import json as _json

    cfg = _json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    local = ROOT / "config.local.json"
    if local.exists():
        cfg.update(_json.loads(local.read_text(encoding="utf-8")))

    _, month, recent = usage_state()
    budget = int(cfg.get("serpapi_monthly_budget", 100))
    used = month.get("used", 0)
    print(f"SerpApi budget for {_month_key()}: {used} of {budget} searches used "
          f"({budget - used} left)")
    print(f"Last hour: {len(recent)} of {cfg.get('serpapi_hourly_cap', 20)} allowed")
    print(f"Daily run uses {cfg.get('serpapi_searches_per_run', 3)}; "
          f"days of budget remaining at that rate: "
          f"{(budget - used) // max(1, int(cfg.get('serpapi_searches_per_run', 3)))}")
    if month.get("by_query"):
        print("\nSearches spent per query this month:")
        for q, n in sorted(month["by_query"].items(), key=lambda x: -x[1]):
            print(f"  {n:3}  {q}")
    nxt = plan_queries(cfg)
    print("\nNext run will search:")
    for q in nxt or ["(nothing — budget exhausted)"]:
        print(f"  - {q}")
