#!/usr/bin/env python3
"""Find which job boards actually post roles in Chennai or remote-India.

The problem this solves: most "curated ATS company lists" on GitHub are US
companies. Adding 50 of them to config.json fills the digest with jobs in
San Francisco that the location filter then throws away — wasted fetches, no
Chennai coverage.

So don't guess. Point this at a list of boards, let it query each one, and keep
only the boards that have at least one role in Chennai or remote-India.

Usage:
  # against the 843-board public list (needs the CSV on disk)
  python tools/pick_boards.py --csv boards.csv --min-india 1

  # against boards already in config.json
  python tools/pick_boards.py --config

  # check specific slugs
  python tools/pick_boards.py --board greenhouse:stripe --board lever:paytm

  # write the result straight into config.json
  python tools/pick_boards.py --csv boards.csv --write

Output is a ranked table plus a ready-to-paste "ats" array.
"""
import argparse
import csv
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
HEADERS = {"User-Agent": "MomJobHunt/1.0 (personal job search)"}

ENDPOINTS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{}/jobs",
    "lever": "https://api.lever.co/v0/postings/{}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{}",
    "workable": "https://apply.workable.com/api/v1/widget/accounts/{}",
    "smartrecruiters": "https://api.smartrecruiters.com/v1/companies/{}/postings",
}

INDIA_HINTS = ("india", "chennai", "tamil nadu", "bengaluru", "bangalore", "hyderabad",
               "mumbai", "pune", "delhi", "gurgaon", "gurugram", "noida", "kochi",
               "coimbatore", "kolkata", "ahmedabad", "trivandrum", "remote - india",
               "india (remote)", "remote, india", "ist", "apac")


def fetch_board(ats, slug, timeout=20):
    """Return list of (title, location) for a board, or None on failure."""
    url = ENDPOINTS.get(ats)
    if not url:
        return None
    try:
        r = requests.get(url.format(slug), headers=HEADERS, timeout=timeout)
        if r.status_code != 200:
            return None
        data = r.json()
    except Exception:
        return None

    out = []
    try:
        if ats == "greenhouse":
            for j in data.get("jobs", []):
                out.append((j.get("title", ""), (j.get("location") or {}).get("name", "")))
        elif ats == "lever":
            for j in data:
                out.append((j.get("text", ""), ((j.get("categories") or {}).get("location") or "")))
        elif ats == "ashby":
            for j in data.get("jobs", []):
                loc = j.get("location", "") or ""
                sec = j.get("secondaryLocations") or []
                loc += " " + " ".join(str(x.get("location", "")) for x in sec if isinstance(x, dict))
                out.append((j.get("title", ""), loc.strip()))
        elif ats == "workable":
            for j in data.get("jobs", []):
                loc = j.get("location", {}) or {}
                bit = " ".join(str(loc.get(k, "")) for k in ("city", "region", "country"))
                out.append((j.get("title", ""), bit.strip()))
        elif ats == "smartrecruiters":
            for j in data.get("content", []):
                loc = j.get("location", {}) or {}
                bit = " ".join(str(loc.get(k, "")) for k in ("city", "country"))
                out.append((j.get("name", ""), bit.strip()))
    except Exception:
        return None
    return out


def is_india(loc):
    return any(h in (loc or "").lower() for h in INDIA_HINTS)


def analyse(ats, slug, title_filter=None):
    jobs = fetch_board(ats, slug)
    if jobs is None:
        return {"ats": ats, "slug": slug, "ok": False, "total": 0, "india": 0, "titles": []}
    india = [(t, l) for t, l in jobs if is_india(l)]
    if title_filter:
        pat = re.compile(title_filter, re.I)
        india_roles = [(t, l) for t, l in india if pat.search(t)]
    else:
        india_roles = india
    return {"ats": ats, "slug": slug, "ok": True, "total": len(jobs),
            "india": len(india), "roles": len(india_roles), "titles": india_roles[:5]}


def main():
    ap = argparse.ArgumentParser(description="Find boards with real Chennai/India roles")
    ap.add_argument("--csv", help="CSV with columns company,ats,slug (e.g. datakit boards.csv)")
    ap.add_argument("--config", action="store_true", help="check boards already in config.json")
    ap.add_argument("--board", action="append", default=[], help="ats:slug, repeatable")
    ap.add_argument("--title", default=r"manager|director|head|lead|vp|program|delivery|project|pmo",
                    help="only count roles whose title matches this regex")
    ap.add_argument("--min-india", type=int, default=1, help="keep boards with at least N India roles")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--write", action="store_true", help="write winners into config.json")
    ap.add_argument("--json-out", default=None)
    args = ap.parse_args()

    boards = []
    if args.board:
        for b in args.board:
            ats, _, slug = b.partition(":")
            if not slug:
                print(f"bad --board {b!r}, want ats:slug", file=sys.stderr)
                continue
            boards.append((ats.lower(), slug))
    if args.csv:
        with open(args.csv, newline="") as f:
            for row in csv.DictReader(f):
                if row.get("board_ok", "True").lower() in ("false", "0"):
                    continue
                boards.append((row["ats"].strip().lower(), row["slug"].strip()))
    if args.config:
        cfg = json.loads((ROOT / "config.json").read_text())
        for b in cfg.get("ats", []):
            boards.append((b["type"].lower(), b["slug"]))

    if not boards:
        print("Nothing to check. Pass --csv, --config, or --board.", file=sys.stderr)
        return 2

    # de-dupe, keep order
    seen, uniq = set(), []
    for b in boards:
        if b not in seen:
            seen.add(b)
            uniq.append(b)

    print(f"Checking {len(uniq)} boards ({args.workers} at a time)…\n")
    results, done = [], 0
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(analyse, a, s, args.title): (a, s) for a, s in uniq}
        for f in as_completed(futs):
            try:
                results.append(f.result())
            except Exception as e:
                a, s = futs[f]
                results.append({"ats": a, "slug": s, "ok": False, "error": str(e)[:80]})
            done += 1
            if done % 25 == 0:
                print(f"  …{done}/{len(uniq)}", file=sys.stderr)
            time.sleep(0.05)

    results.sort(key=lambda r: (-r.get("roles", 0), -r.get("india", 0)))
    reachable = [r for r in results if r["ok"]]
    winners = [r for r in reachable if r.get("roles", 0) >= args.min_india]

    print(f"{len(reachable)}/{len(uniq)} boards reachable")
    print(f"{len(winners)} have >= {args.min_india} Chennai/India role(s) matching {args.title!r}\n")

    print(f"{'ATS':<16}{'SLUG':<26}{'TOTAL':>6}{'INDIA':>7}{'MATCH':>7}")
    print("-" * 62)
    for r in winners[:60]:
        print(f"{r['ats']:<16}{r['slug'][:24]:<26}{r['total']:>6}{r['india']:>7}{r['roles']:>7}")
        for t, l in r.get("titles", [])[:2]:
            print(f"    · {t[:44]:<46} {l[:34]}")

    if winners:
        snippet = [{"type": r["ats"], "slug": r["slug"]} for r in winners]
        if args.json_out:
            Path(args.json_out).write_text(json.dumps(snippet, indent=2))
            print(f"\nWrote {len(snippet)} boards to {args.json_out}")
        if args.write:
            cfgp = ROOT / "config.json"
            cfg = json.loads(cfgp.read_text())
            existing = cfg.get("ats", [])
            have = {(b["type"], b["slug"]) for b in existing}
            added = [b for b in snippet if (b["type"], b["slug"]) not in have]
            cfg["ats"] = existing + added
            cfgp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")
            print(f"Added {len(added)} boards to config.json ({len(cfg['ats'])} total)")

    dead = [r for r in results if not r["ok"]]
    if dead:
        print(f"\n{len(dead)} unreachable (bad slug, or the company left the ATS):")
        for r in dead[:10]:
            print(f"  {r['ats']}:{r['slug']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
