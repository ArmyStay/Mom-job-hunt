#!/usr/bin/env python3
"""Verify the Apify token and do one deliberately tiny paid run.

    python tools/test_apify.py              # check the token only (free)
    python tools/test_apify.py --schema     # validate every query, free
    python tools/test_apify.py --run        # one Naukri run, 5 results

The --run step COSTS MONEY (a few tenths of a cent) because Apify charges per
result. Nothing runs without the flag.

--schema is free and needs no run: it fetches each actor's declared input schema
and checks that every key we send is one the actor actually accepts. This exists
because the Naukri payload once carried a "searchUrl" field the actor does not
have. Apify ignores unknown input keys without complaint, so the run SUCCEEDED
and returned real jobs — just from the actor's default search instead of ours.
Three paid runs were spent on generic feeds before that was caught.

Why Naukri for the test: it is the actor that matters most (it is the only
source carrying TCS, Infosys, Wipro, HCLTech, LTIMindtree and Cognizant Chennai
roles) and it is the least familiar payload shape, so if the parser works here
it works everywhere.
"""
import json
import sys

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import sources.apify_jobs as ap


def main():
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    local = ROOT / "config.local.json"
    if local.exists():
        cfg.update(json.loads(local.read_text(encoding="utf-8")))

    token = cfg.get("apify_token", "")
    if not token:
        print("No apify_token found.\n")
        print("Add it to config.local.json in the repo root:\n")
        print('  { "apify_token": "apify_api_..." }')
        print("\nGet it from https://console.apify.com/settings/integrations")
        print("(Settings -> Integrations -> Personal API tokens)")
        return 1

    print(f"Token found: {token[:12]}...{token[-4:]}  ({len(token)} chars)")
    if not token.startswith("apify_api_"):
        print("  warning: tokens normally start with 'apify_api_'")

    # Free check: who am I, and how much credit is left.
    import requests
    try:
        r = requests.get(f"{ap.API}/users/me", params={"token": token}, timeout=30)
    except Exception as e:
        print(f"\nCould not reach Apify: {e}")
        return 1

    if r.status_code == 401:
        print("\n401 Unauthorized — the token is wrong, revoked, or has a stray")
        print("space/newline. Copy it again from Settings -> Integrations.")
        return 1
    if r.status_code != 200:
        print(f"\nApify returned HTTP {r.status_code}: {r.text[:200]}")
        return 1

    me = r.json().get("data", {})
    plan = (me.get("plan") or {}).get("id", "unknown")
    print(f"Authenticated as: {me.get('username', '?')}  (plan: {plan})")

    # Real remaining credit lives on the monthly usage record.
    try:
        u = requests.get(f"{ap.API}/users/me/usage/monthly",
                         params={"token": token, "date": ap._month_key()}, timeout=30)
        if u.status_code == 200:
            used = u.json().get("data", {}).get("totalUsageCreditsUsdAfterVolumeDiscount", 0)
            print(f"Apify usage this month: ${float(used):.2f}")
    except Exception:
        pass

    left = ap.remaining_usd(cfg)
    print(f"Budget tracked locally: ${left:.2f} of "
          f"${cfg.get('apify_monthly_budget_usd', 5.0):.2f} left")

    if "--run" not in sys.argv:
        print("\nToken is good. Nothing was charged.")
        print("To confirm the Naukri parser on real data:")
        print(f"  python tools/test_apify.py --run")
        print(f"\nThat spends roughly ${ap.EST_COST_PER_RESULT['naukri'] * 5 + 0.02:.3f} "
              f"(5 results + actor start fee).")
        return 0

    # ── free payload validation, no run started ──────────────────────────────
    if "--schema" in sys.argv:
        print("\n" + "=" * 60)
        print("VALIDATING CONFIGURED QUERIES AGAINST ACTOR INPUT SCHEMAS")
        print("(free — no actor run is started)")
        print("=" * 60)
        actors = dict(ap.DEFAULT_ACTORS)
        actors.update(cfg.get("apify_actors") or {})
        bad = 0
        for q in cfg.get("apify_queries") or []:
            key = q.get("actor", "linkedin")
            actor_id = actors.get(key)
            if not actor_id:
                print(f"  unknown actor '{key}'")
                bad += 1
                continue
            payload = ap._actor_input(key, q, cfg)
            ok, unknown, missing = ap.check_payload(
                actor_id, payload, token,
                label=f"{key}: {q.get('keywords', '')[:28]}")
            if ok:
                print(f"  ok   [{key:8}] {q.get('keywords', '')[:30]:32} "
                      f"-> {', '.join(sorted(payload))}")
            else:
                bad += 1
        print(f"\n{len(cfg.get('apify_queries') or []) - bad} of "
              f"{len(cfg.get('apify_queries') or [])} queries are valid.")
        if bad:
            print("Fix the queries above before running --run, or the actor will")
            print("silently ignore the bad keys and return its default search.")
        return 0 if bad == 0 else 1

    print("\n" + "=" * 60)
    print("RUNNING ONE NAUKRI SEARCH — 5 results, will cost ~$0.02")
    print("=" * 60)

    # Documented inputs only: keywords, location, sort, wfhType, jobAge, limit.
    # There is no searchUrl field on this actor — see sources/apify_jobs.py.
    query = {
        "actor": "naukri",
        "keywords": "Program Manager",
        "location": "Chennai",
        "sort": "f",
        "jobAge": "30",
        "wfhType": ["0", "2", "3"],
        "jobPostType": ["1"],
    }
    payload = ap._actor_input("naukri", query, cfg)
    print("Payload being sent:")
    for k, v in payload.items():
        print(f"  {k:12} {v}")

    test_cfg = dict(cfg)
    test_cfg.update({
        "apify_result_limit": 5,
        "apify_max_runs_per_pipeline_run": 1,
        "apify_queries": [query],
        "apify_monthly_budget_usd": 5.0,
        "apify_cache_hours": 0,   # do not let an old test result mask a failure
    })

    jobs = ap.fetch(test_cfg)
    print()
    if not jobs:
        print("No jobs came back. Possible causes, most likely first:")
        print("  1. the free credit is already spent (check the usage line above)")
        print("  2. Naukri returned nothing for that search — try location 'India'")
        print("  3. the actor changed its output shape — paste this to me")
        return 1

    print(f"Parsed {len(jobs)} job(s). Here is exactly what the pipeline will see:\n")
    for j in jobs:
        print(f"  {j.title}")
        print(f"    company : {j.company}")
        print(f"    location: {j.location}   remote={j.remote}")
        print(f"    salary  : {j.salary or '-'}")
        print(f"    posted  : {j.posted_date or '-'}")
        print(f"    url     : {j.url[:70]}")
        print(f"    desc    : {len(j.description)} chars")

    print("\nChecking these against the Chennai/Remote-India filter:")
    import re
    import job_agent
    passed = 0
    for j in jobs:
        ok = job_agent.is_relevant(j, cfg)
        passed += ok
        if ok:
            reason = ""
        else:
            tl = (j.title or "").lower()
            if not any(re.search(p_, tl) for p_ in cfg.get("title_patterns", [])):
                reason = "<- title not in title_patterns"
            else:
                reason = "<- location rejected"
        print(f"  {'PASS  ' if ok else 'reject'} {j.title[:38]:40} {j.location[:26]:28} {reason}")

    relevance = passed / len(jobs) if jobs else 0

    # Did the search actually honour our keyword? If none of the returned
    # titles contains a word of it, the actor ignored the input and served its
    # own default feed — the exact failure mode this tool exists to catch.
    want = [w.lower() for w in query["keywords"].split() if len(w) > 3]
    if want:
        honoured = sum(
            1 for j in jobs
            if any(w in (j.title or "").lower() for w in want))
        print(f"\nKeyword check: {honoured} of {len(jobs)} titles contain a word "
              f"from {query['keywords']!r}.")
        if honoured == 0:
            print("  -> the actor IGNORED the keyword and returned its own default")
            print("     search. Do not spend more runs; report this.")
            return 1

    print(f"\n{passed} of {len(jobs)} would reach the digest ({relevance:.0%}).")
    if relevance < 0.5:
        print("\nLow relevance. Read the titles above before changing any filter:")
        print("  - on-target titles but rejected -> the filter is too narrow")
        print("  - off-target titles returned    -> the SEARCH is wrong, not the")
        print("    filter. The keyword reached the actor but Naukri's own index is")
        print("    ranking loosely; try a narrower keyword or location 'India'.")
    print("\nIf the payload, titles and locations above all look right, run:")
    print("  py job_agent.py --dry-run")
    return 0


if __name__ == "__main__":
    sys.exit(main())
