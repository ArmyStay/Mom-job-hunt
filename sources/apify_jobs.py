"""LinkedIn and Indeed job search via Apify actors.

Why this source
---------------
Naukri, LinkedIn and Indeed are where Chennai PM roles actually live, and none
of them allows direct scraping from the user's own account without risking a
ban. Apify runs the scraping on their infrastructure, so nothing touches the
user's LinkedIn or Indeed account.

The free plan is **$5 of usage per month, no credit card**, which resets monthly
and simply pauses when exhausted — no overdraft, no auto-upgrade. That passes
the no-card rule that ruled out Adzuna.

Cost, from the actors' own pricing pages:
  * curious_coder/linkedin-jobs-scraper  — from $1.00 / 1,000 results
  * misceres/indeed-scraper              — from $3.00 / 1,000 listings
Plus Apify compute (~$0.20/CU). Dollar spend is read back from the run's
`usageTotalUsd`, so the budget tracker uses real numbers rather than guesses.

Both input schemas were read from the actors' own pages, not inferred.
"""
import json
import os
import time

from datetime import date
from pathlib import Path

import requests

try:
    from sources import Job
except ImportError:  # run directly: python sources/apify_jobs.py
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from sources import Job

ROOT = Path(__file__).resolve().parent.parent
USAGE_FILE = ROOT / "apify_usage.json"
API = "https://api.apify.com/v2"

DEFAULT_ACTORS = {
    "linkedin": "curious_coder/linkedin-jobs-scraper",
    "indeed": "misceres/indeed-scraper",
}

# Published "from" prices per 1,000 results, used only to pre-check affordability
# before spending anything. Actual cost comes from usageTotalUsd after the run.
EST_COST_PER_RESULT = {"linkedin": 0.001, "indeed": 0.003}


# ── budget ───────────────────────────────────────────────────────────────────

def _load(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _month_key():
    return date.today().strftime("%Y-%m")


def spent_usd():
    return _load(USAGE_FILE, {}).get(_month_key(), {}).get("usd", 0.0)


def remaining_usd(cfg):
    return max(0.0, float(cfg.get("apify_monthly_budget_usd", 5.0)) - spent_usd())


def record_spend(usd, actor, results):
    state = _load(USAGE_FILE, {})
    month = state.setdefault(_month_key(), {"usd": 0.0, "runs": [], "results": 0})
    month["usd"] = round(month.get("usd", 0.0) + float(usd or 0.0), 4)
    month["results"] = month.get("results", 0) + results
    month["runs"].append({"actor": actor, "usd": round(float(usd or 0.0), 4),
                          "results": results, "at": time.time()})
    _save(USAGE_FILE, state)


def _save(path, data):
    Path(path).write_text(json.dumps(data, indent=2), encoding="utf-8")


# ── actor runs ───────────────────────────────────────────────────────────────

def _actor_input(actor_key, query, cfg):
    """Build the input payload each actor expects. Schemas differ completely."""
    limit = int(cfg.get("apify_result_limit", 50))
    if actor_key == "linkedin":
        payload = {
            "keywords": query.get("keywords", ""),
            "location": query.get("location", "Chennai, Tamil Nadu, India"),
            "limitPerSource": limit,
            # Company details are a second request per job — pure cost, no value
            # for matching. Off by default.
            "scrapeCompany": bool(cfg.get("apify_linkedin_company_details", False)),
            "autoConvertToAiSearch": True,
        }
        if query.get("datePosted"):
            payload["datePosted"] = query["datePosted"]
        return payload

    # indeed
    return {
        "position": query.get("keywords", ""),
        "location": query.get("location", "Chennai"),
        "country": query.get("country", "IN"),
        "maxItemsPerSearch": limit,
        "saveOnlyUniqueItems": True,
        "parseCompanyDetails": False,
    }


def _start_run(actor_id, payload, token):
    r = requests.post(f"{API}/acts/{actor_id.replace('/', '~')}/runs",
                      params={"token": token}, json=payload, timeout=60)
    if r.status_code == 401:
        raise RuntimeError("401 Unauthorized — the Apify token is wrong or revoked")
    if r.status_code == 402:
        raise RuntimeError("402 Payment Required — the free $5 credit is exhausted")
    r.raise_for_status()
    return r.json()["data"]


def _wait(run_id, token, timeout=300):
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = requests.get(f"{API}/actor-runs/{run_id}", params={"token": token}, timeout=30)
        r.raise_for_status()
        data = r.json()["data"]
        if data["status"] in ("SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"):
            return data
        time.sleep(5)
    return {}


def _items(dataset_id, token, limit):
    r = requests.get(f"{API}/datasets/{dataset_id}/items",
                     params={"token": token, "format": "json", "limit": limit},
                     timeout=60)
    r.raise_for_status()
    return r.json()


def _parse(actor_key, rows, query):
    jobs = []
    for row in rows:
        if actor_key == "linkedin":
            title = row.get("title", "")
            company = row.get("companyName", "") or "unknown"
            location = row.get("location", "") or ""
            url = row.get("link", "")
            desc = row.get("descriptionText") or ""
            posted = str(row.get("postedAt", "") or "")
            salary = ", ".join(row.get("salaryInfo") or []) if isinstance(row.get("salaryInfo"), list) else str(row.get("salaryInfo") or "")
            workplace = " ".join(row.get("workplaceTypes") or []) if isinstance(row.get("workplaceTypes"), list) else ""
            remote = "remote" in workplace.lower() or "remote" in location.lower()
            job_id = str(row.get("id", "") or url)
        else:  # indeed
            title = row.get("positionName", "")
            company = row.get("company", "") or "unknown"
            location = row.get("location", "") or ""
            # Indeed's scraper resolves the employer's own apply link — prefer it
            # so a role points at the company rather than an Indeed interstitial.
            url = row.get("externalApplyLink") or row.get("url", "")
            desc = row.get("description", "") or ""
            posted = str(row.get("postedAt", "") or "")
            salary = str(row.get("salary") or "")
            jt = " ".join(row.get("jobType") or []) if isinstance(row.get("jobType"), list) else ""
            remote = "remote" in location.lower() or "remote" in jt.lower()
            job_id = str(row.get("id", "") or url)

        jobs.append(Job(
            id=job_id, title=title.strip(), company=company.strip(),
            location=location.strip(), remote=remote, url=url,
            description=desc, source=f"apify_{actor_key}", posted_date=posted,
            salary=salary,
        ))
    return jobs


def fetch(config):
    token = config.get("apify_token") or os.environ.get("APIFY_TOKEN", "")
    if not token:
        print("[apify] skipped: no token (set apify_token in config.local.json "
              "or the APIFY_TOKEN env var)")
        return []

    queries = config.get("apify_queries") or []
    if not queries:
        print("[apify] skipped: no apify_queries configured")
        return []

    actors = dict(DEFAULT_ACTORS)
    actors.update(config.get("apify_actors") or {})
    limit = int(config.get("apify_result_limit", 50))
    max_runs = int(config.get("apify_max_runs_per_pipeline_run", 2))

    jobs, runs_done, spent_this_run = [], 0, 0.0

    for query in queries:
        if runs_done >= max_runs:
            break
        actor_key = query.get("actor", "linkedin")
        actor_id = actors.get(actor_key)
        if not actor_id:
            print(f"[apify] unknown actor '{actor_key}'")
            continue

        # Pre-check affordability from published per-result prices. Better to
        # skip a run than to hit a hard 402 halfway through the month.
        estimate = EST_COST_PER_RESULT.get(actor_key, 0.003) * limit + 0.05
        left = remaining_usd(config)
        if estimate > left:
            print(f"[apify] skipped {actor_key}/{query.get('keywords','')[:30]}: "
                  f"estimated ${estimate:.2f} exceeds ${left:.2f} remaining this month")
            continue

        payload = _actor_input(actor_key, query, config)
        try:
            run = _start_run(actor_id, payload, token)
        except RuntimeError as e:
            print(f"[apify] {e}")
            break
        except Exception as e:
            print(f"[apify] could not start {actor_key}: {e}")
            continue

        final = _wait(run["id"], token, timeout=int(config.get("apify_run_timeout", 300)))
        if final.get("status") != "SUCCEEDED":
            print(f"[apify] {actor_key} run {final.get('status', 'TIMEOUT')} — skipping")
            continue

        rows = _items(run["defaultDatasetId"], token, limit)
        batch = _parse(actor_key, rows, query)
        jobs.extend(batch)

        cost = float(final.get("usageTotalUsd") or 0.0)
        record_spend(cost, actor_id, len(batch))
        spent_this_run += cost
        runs_done += 1
        print(f"[apify] {actor_key}: {len(batch)} jobs, ${cost:.3f}")

    print(f"[apify] {len(jobs)} listings from {runs_done} run(s), "
          f"${spent_this_run:.3f} spent, ${remaining_usd(config):.2f} left this month")
    return jobs


# ── CLI ──────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(ROOT))
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    local = ROOT / "config.local.json"
    if local.exists():
        cfg.update(json.loads(local.read_text(encoding="utf-8")))

    budget = float(cfg.get("apify_monthly_budget_usd", 5.0))
    used = spent_usd()
    limit = int(cfg.get("apify_result_limit", 50))
    print(f"Apify budget for {_month_key()}: ${used:.2f} of ${budget:.2f} used "
          f"(${budget - used:.2f} left)")
    print(f"Per run: {cfg.get('apify_max_runs_per_pipeline_run', 2)} actor run(s) "
          f"x {limit} results")
    print(f"Estimated cost per pipeline run: "
          f"${EST_COST_PER_RESULT['linkedin'] * limit * int(cfg.get('apify_max_runs_per_pipeline_run', 2)) + 0.1:.2f}")
    print(f"Runs affordable at that rate: "
          f"{int((budget - used) / max(0.01, EST_COST_PER_RESULT['linkedin'] * limit * int(cfg.get('apify_max_runs_per_pipeline_run', 2)) + 0.1))}")
    month = _load(USAGE_FILE, {}).get(_month_key(), {})
    if month.get("runs"):
        print("\nRuns this month:")
        for r in month["runs"]:
            print(f"  ${r['usd']:.3f}  {r['results']:3} results  {r['actor']}")
    print("\nConfigured searches:")
    for q in cfg.get("apify_queries") or []:
        print(f"  [{q.get('actor','linkedin'):8}] {q.get('keywords',''):34} "
              f"{q.get('location','')}")
