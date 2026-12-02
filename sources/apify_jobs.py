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
    # valig's trio: cheaper than the ones first wired, and all 100% run success.
    # Prices are the FREE-plan store rates from each actor's own title
    # ("$0.4/1K jobs"), not the volume-discounted "from" figure.
    "linkedin": "valig/linkedin-jobs-scraper",
    "indeed": "valig/indeed-jobs-scraper",
    # Naukri is the one that matters: every TCS/Infosys/Wipro/HCLTech/
    # LTIMindtree/Cognizant Chennai PM role is posted here. The ATS boards
    # never carry them (see data/portal_only.csv).
    "naukri": "valig/naukri-jobs-scraper",
}

# Published "from" prices per 1,000 results, used only to pre-check affordability
# before spending anything. Actual cost comes from usageTotalUsd after the run.
# Free-plan store prices per result, from each actor's title:
#   valig/linkedin-jobs-scraper  $0.4/1K  -> 0.0004
#   valig/indeed-jobs-scraper    $0.1/1K  -> 0.0001
#   valig/naukri-jobs-scraper    $0.4/1K  -> 0.0004
# Plus one actor-start fee per run (~$0.02 at default memory).
EST_COST_PER_RESULT = {"linkedin": 0.0004, "indeed": 0.0001, "naukri": 0.0004}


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
    """Build the input payload each actor expects. All three differ."""
    limit = int(cfg.get("apify_result_limit", 50))

    if actor_key == "linkedin":
        # valig/linkedin-jobs-scraper. datePosted uses LinkedIn's r-codes.
        payload = {
            "keywords": query.get("keywords", ""),
            "location": query.get("location", "Chennai, Tamil Nadu, India"),
            "datePosted": query.get("datePosted", "r604800"),
            "limit": limit,
        }
        # Cheap pre-fetch title filtering where the actor supports it.
        if cfg.get("apify_title_include"):
            payload["titleInclude"] = cfg["apify_title_include"]
        return payload

    if actor_key == "naukri":
        # valig/naukri-jobs-scraper.
        #
        # The ONLY documented inputs are: keywords, location, sort, wfhType,
        # jobAge, experience, jobPostType, limit, urlParam. There is no
        # searchUrl field.
        #
        # Three live runs were wasted on that mistake. We were sending
        # {"searchUrl": ..., "sort": "f", "limit": N} — the actor ignored the
        # unknown key and fell back to its own default search, which is why the
        # results came back as Claims Executive / Opt Recruiter / Post Sales
        # Executive in Gurugram, Hyderabad and Kolkata when we had asked for
        # Program Manager in Chennai. Neither the keyword NOR the location was
        # ever transmitted.
        #
        # A search URL can still be supplied, but only through urlParam[], as
        # individual query-string parameters — see search_url_to_params().
        payload = {
            "keywords": query.get("keywords", ""),
            "location": query.get("location", "Chennai"),
            "sort": query.get("sort", "f"),      # r = relevance, f = freshness
            "jobAge": str(query.get("jobAge", "30")),
            "limit": limit,
        }
        # Belt and braces on the keyword. `keywords` is documented and is
        # accepted by the actor, but a run with keywords="Program Manager",
        # location="Chennai" returned Supply Planner, Lead Mechanical Engineer
        # and Api Tester — all in Chennai, so `location` was honoured while the
        # keyword was not. Naukri's own search URL carries both as k= and l=,
        # so send the keyword a second time through urlParam, which the README
        # documents as being passed straight through to the search URL.
        extra = list(query.get("urlParam") or [])
        kw = (query.get("keywords") or "").strip()
        loc = (query.get("location") or "").strip()
        if query.get("keyword_via_urlparam", True) and kw:
            extra.append({"key": "k", "value": kw})
        if query.get("location_via_urlparam", False) and loc:
            extra.append({"key": "l", "value": loc.lower()})
        if extra and not any(p.get("key") == "urlParam" for p in [payload]):
            payload["urlParam"] = extra
        # wfhType: 0 = office, 2 = remote, 3 = hybrid. She will take Chennai
        # office or Remote-India, and hybrid is worth seeing, so all three.
        payload["wfhType"] = [str(x) for x in query.get("wfhType", ["0", "2", "3"])]
        # Company postings only by default: consultants repost the same role at
        # a markup and often hide the employer.
        if query.get("jobPostType"):
            payload["jobPostType"] = [str(x) for x in query["jobPostType"]]
        if query.get("experience") is not None:
            payload["experience"] = int(query["experience"])
        if query.get("urlParam"):
            payload["urlParam"] = query["urlParam"]
        return payload

    # valig/indeed-jobs-scraper. ISO country code, lowercase in their example.
    return {
        "title": query.get("keywords", ""),
        "location": query.get("location", "Chennai"),
        "country": query.get("country", "in"),
        "limit": limit,
        "datePosted": str(query.get("datePosted", "7")),
    }


def _clean(html_or_text):
    """Strip tags from HTML descriptions without pulling in a parser."""
    import re
    if not html_or_text:
        return ""
    text = re.sub(r"<[^>]+>", " ", str(html_or_text))
    return re.sub(r"\s+", " ", text).strip()


def _parse(actor_key, rows, query):
    jobs = []
    for row in rows:
        if actor_key == "linkedin":
            # valig/linkedin-jobs-scraper shape
            title = row.get("title", "")
            company = row.get("companyName", "") or "unknown"
            location = row.get("location", "") or ""
            url = row.get("url", "")
            desc = row.get("description") or ""
            posted = str(row.get("postedDate", "") or "")
            salary = str(row.get("salary") or "")
            apply_type = str(row.get("applyType") or "").upper()
            remote = "remote" in location.lower()
            job_id = str(row.get("id", "") or url)

        elif actor_key == "naukri":
            # valig/naukri-jobs-scraper — nested shape, quite different.
            title = row.get("title", "") or ""
            company_obj = row.get("company") or {}
            company = (company_obj.get("name") if isinstance(company_obj, dict)
                       else str(company_obj)) or "unknown"
            # locations is a list of {label: "Chennai"}; join them all.
            locs = row.get("locations") or []
            labels = [l.get("label", "") for l in locs if isinstance(l, dict)]
            if not labels:
                labels = [str(row.get("location", "") or "")]
            location = ", ".join(x for x in labels if x)
            url = row.get("url", "")
            desc_obj = row.get("description") or {}
            desc = (desc_obj.get("full") if isinstance(desc_obj, dict)
                    else str(desc_obj)) or ""
            desc = _clean(desc)
            # Naukri's createdDate is epoch millis, sometimes a date string.
            created = row.get("createdDate")
            if isinstance(created, (int, float)):
                from datetime import datetime
                posted = datetime.fromtimestamp(created / 1000).strftime("%Y-%m-%d")
            else:
                posted = str(row.get("createdDateText", "") or "")
            sal = row.get("salary") or {}
            salary = sal.get("label", "") if isinstance(sal, dict) else str(sal)
            # wfhType: 0 office, 2 remote, 3 hybrid
            wfh = str(row.get("wfhType", "") or "")
            remote = wfh == "2" or "remote" in location.lower()
            job_id = str(row.get("id", "") or url)
            apply_type = ""

        else:  # indeed
            # valig/indeed-jobs-scraper shape
            title = row.get("title", "") or ""
            employer = row.get("employer") or {}
            company = (employer.get("name") if isinstance(employer, dict)
                       else str(employer)) or "unknown"
            loc = row.get("location") or {}
            if isinstance(loc, dict):
                location = ", ".join(
                    x for x in (loc.get("city"), loc.get("admin1Code"), loc.get("countryName")) if x
                )
            else:
                location = str(loc)
            # jobUrl is the EMPLOYER's own posting (e.g. jobs.citi.com);
            # url is the Indeed interstitial. Prefer the employer.
            url = row.get("jobUrl") or row.get("url", "")
            desc_obj = row.get("description") or {}
            desc = _clean(desc_obj.get("text") if isinstance(desc_obj, dict)
                          else str(desc_obj))
            posted = str(row.get("datePublished", "") or "")[:10]
            pay = row.get("baseSalary") or {}
            if isinstance(pay, dict) and pay.get("min"):
                cur = pay.get("currencyCode", "")
                salary = f"{cur} {pay.get('min')}-{pay.get('max')} {pay.get('unitOfWork','')}".strip()
            else:
                salary = ""
            remote = "remote" in location.lower()
            job_id = str(row.get("key", "") or url)
            apply_type = ""

        # Naukri (and occasionally others) return decorative tiles — "Top
        # companies hiring in Chennai" — with no title AND no link. They are not
        # jobs and must not count against the search, the budget or the digest.
        #
        # Only a missing TITLE is disqualifying. A missing url with a real title
        # is still a real job (some actors omit the link), and dropping those
        # would silently lose roles; the id keeps dedupe working.
        if not title.strip():
            continue

        jobs.append(Job(
            id=job_id, title=title.strip(), company=company.strip(),
            location=location.strip(), remote=remote, url=url,
            description=desc, source=f"apify_{actor_key}", posted_date=posted,
            salary=salary,
        ))
    return jobs


def actor_input_schema(actor_id, token, timeout=30):
    """Fetch the actor's declared input schema. Free — no run is started.

    Returns a dict of {property_name: spec} plus a "_required" list, or None if
    the call fails. Used to catch misspelled inputs before paying for a run.
    """
    try:
        r = requests.get(f"{API}/acts/{actor_id.replace('/', '~')}/input-schema",
                         params={"token": token}, timeout=timeout)
        if r.status_code != 200:
            return None
        schema = r.json().get("data") or {}
    except Exception:
        return None
    props = schema.get("properties")
    if not isinstance(props, dict):
        return None
    props = dict(props)
    props["_required"] = list(schema.get("required") or [])
    return props


def check_payload(actor_id, payload, token, label=""):
    """Warn about payload keys the actor does not accept.

    This exists because of a real, expensive mistake: the Naukri actor was sent
    {"searchUrl": ...}, a field it does not have. Apify silently ignores unknown
    input keys, so the run SUCCEEDED and returned data — just data from the
    actor's own default search. Three paid runs produced generic Chennai job
    feeds (Claims Executive, Opt Recruiter) before anyone suspected the payload.

    Silently-ignored input is the worst kind of bug: it looks like it works.
    Returns (ok, unknown_keys, missing_required).
    """
    props = actor_input_schema(actor_id, token)
    if props is None:
        return True, [], []      # cannot verify; do not block a working run
    known = set(props) - {"_required"}
    unknown = sorted(k for k in payload if k not in known)
    missing = sorted(k for k in props["_required"] if k not in payload)
    if unknown or missing:
        name = label or actor_id
        if unknown:
            print(f"[apify] {name}: actor does NOT accept these input keys: "
                  f"{', '.join(unknown)}")
        if missing:
            print(f"[apify] {name}: missing required input keys: "
                  f"{', '.join(missing)}")
        if unknown:
            print(f"[apify] valid keys are: {', '.join(sorted(known))}")
    return (not unknown and not missing), unknown, missing


def _start_run(actor_id, payload, token):
    """Start an actor run. Returns the run object from Apify."""
    r = requests.post(f"{API}/acts/{actor_id.replace('/', '~')}/runs",
                      params={"token": token}, json=payload, timeout=60)
    if r.status_code == 401:
        raise RuntimeError("401 Unauthorized — the Apify token is wrong or revoked")
    if r.status_code == 402:
        raise RuntimeError("402 Payment Required — the free $5 credit is exhausted")
    if r.status_code == 404:
        raise RuntimeError(f"404 Not Found — actor '{actor_id}' does not exist")
    r.raise_for_status()
    return r.json()["data"]


def _wait(run_id, token, timeout=300):
    """Poll until the run finishes. Returns the final run object, or {} on timeout."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = requests.get(f"{API}/actor-runs/{run_id}", params={"token": token}, timeout=30)
        r.raise_for_status()
        data = r.json()["data"]
        if data["status"] in ("SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"):
            return data
        time.sleep(5)
    print(f"[apify] run {run_id} did not finish within {timeout}s")
    return {}


def _items(dataset_id, token, limit):
    """Fetch the run's dataset items as JSON."""
    r = requests.get(f"{API}/datasets/{dataset_id}/items",
                     params={"token": token, "format": "json", "limit": limit},
                     timeout=60)
    r.raise_for_status()
    return r.json()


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
        # Free guard: verify the actor actually declares these inputs before
        # spending anything. Catches misspelled fields, which Apify otherwise
        # ignores in silence while still reporting the run as SUCCEEDED.
        ok, unknown, _ = check_payload(actor_id, payload, token, label=actor_key)
        if not ok and not config.get("apify_ignore_schema_warnings"):
            print(f"[apify] SKIPPING {actor_key} run: payload contains inputs the "
                  f"actor does not accept. Fix config.json apify_queries.")
            continue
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
        print(f"  [{q.get('actor','linkedin'):8}] {q.get('keywords',''):30} "
              f"{q.get('location','')}")
    searches = cfg.get("apify_queries") or []
    if searches:
        print("\nValidate these against each actor's real input schema "
              "(free, no run):")
        print("  py tools/test_apify.py --schema")
