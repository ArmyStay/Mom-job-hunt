#!/usr/bin/env python3
"""Verify the Apify token and do one deliberately tiny paid run.

    python tools/test_apify.py              # check the token only (free)
    python tools/test_apify.py --run        # one Naukri run, 5 results

The --run step COSTS MONEY (a few tenths of a cent) because Apify charges per
result. Nothing runs without the flag.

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

    print("\n" + "=" * 60)
    print("RUNNING ONE NAUKRI SEARCH — 5 results, will cost ~$0.02")
    print("=" * 60)

    # A real Naukri search URL. The keyword-only mode was tested live and
    # returned a general Chennai feed — the keyword was ignored. A search URL
    # carries the filters Naukri actually honours.
    NAUKRI_URL = ("https://www.naukri.com/program-manager-jobs-in-chennai"
                  "?k=program%20manager&l=chennai&jobAge=30")

    query = {"actor": "naukri", "searchUrl": NAUKRI_URL}
    if "--keywords" in sys.argv:
        # Compare modes: this is the variant that failed the first time.
        query = {"actor": "naukri", "keywords": "Program Manager",
                 "location": "Chennai", "jobAge": "30", "wfhType": ["0", "2", "3"]}
        print("MODE: keyword search (the one that returned a general feed)")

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
    print(f"\n{passed} of {len(jobs)} would reach the digest ({relevance:.0%}).")
    if relevance < 0.4:
        print("\nThat is low. It means the SEARCH is not returning Program Manager")
        print("roles, not that the filter is too strict. Check the titles above:")
        print("  - mostly Supply Planner / Mechanical Engineer / accountant titles")
        print("    -> Naukri is returning a general city feed; the keyword is ignored")
        print("  - mostly on-target titles but rejected")
        print("    -> the filter needs widening instead")
        print("\nRe-run with --keywords to compare the two search modes.")
    print("\nIf the fields above look right, you are set up. Run:")
    print("  py job_agent.py --dry-run")
    return 0


if __name__ == "__main__":
    sys.exit(main())
