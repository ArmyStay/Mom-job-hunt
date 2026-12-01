#!/usr/bin/env python3
"""Add Indian company boards to config.json from a CSV.

The big IT-services firms (TCS, Infosys, Wipro, HCLTech, LTIMindtree...) are
NOT on Greenhouse/Lever/Ashby — see data/portal_only.csv. Their hiring runs on
custom portals and Workday, which cannot be read through a free public API.
They are listed in that file so the gap is documented rather than forgotten.

What this adds are the Indian companies that DO publish a public board —
product companies, SaaS, fintech, and the Chennai ones especially.

    python tools/add_indian_boards.py                    # report only
    python tools/add_indian_boards.py --chennai          # only Chennai HQs
    python tools/add_indian_boards.py --write            # add to config.json
    python tools/add_indian_boards.py --write --tier all # everything

Boards are NOT verified here (the sandbox has no network to the ATS APIs).
Slugs come from career-ops-india's curated list; run `python tools/check_ats.py`
afterwards to confirm which ones actually respond and have Chennai roles.
"""
import argparse
import csv
import json
import sys

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CSV_PATH = ROOT / "data" / "indian_boards.csv"


def load_rows(path=CSV_PATH):
    if not path.exists():
        raise SystemExit(f"missing {path}")
    with open(path, newline="", encoding="utf-8") as f:
        return [r for r in csv.DictReader(f) if r.get("slug", "").strip()]


def _board_ok(btype, slug):
    """True if the board's public API returns JSON. Same endpoints as check_ats."""
    try:
        import requests
    except ImportError:
        return True
    url = {
        "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{}/jobs",
        "lever": "https://api.lever.co/v0/postings/{}?mode=json",
        "ashby": "https://api.ashbyhq.com/posting-api/job-board/{}",
        "smartrecruiters": "https://api.smartrecruiters.com/v1/companies/{}/postings?limit=1",
        "workable": "https://apply.workable.com/api/v1/accounts/{}/jobs",
    }.get(btype)
    if not url:
        print(f"  ? {btype}/{slug}: unknown ATS type")
        return False
    try:
        r = requests.get(url.format(slug), timeout=12)
        if r.status_code != 200:
            print(f"  dead  {btype}/{slug} (HTTP {r.status_code})")
            return False
        print(f"  ok    {btype}/{slug}")
        return True
    except Exception as e:
        print(f"  dead  {btype}/{slug} ({type(e).__name__})")
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="update config.json")
    ap.add_argument("--chennai", action="store_true", help="only Chennai HQ companies")
    ap.add_argument("--csv", default=str(CSV_PATH))
    ap.add_argument("--no-verify", action="store_true",
                    help="skip the reachability check (offline)")
    args = ap.parse_args()

    rows = load_rows(Path(args.csv))
    cfg_path = ROOT / "config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    existing = {(b["type"], b["slug"].lower()) for b in cfg.get("ats", [])}

    selected = [r for r in rows if not args.chennai or r["hq"].strip().lower() == "chennai"]

    new, skipped = [], []
    for r in selected:
        ats = r["ats"].strip().lower()
        slug = r["slug"].strip()
        if (ats, slug.lower()) in existing:
            skipped.append(f"{r['company']} (already configured)")
            continue
        new.append({"type": ats, "slug": slug})
        existing.add((ats, slug.lower()))

    print(f"{len(rows)} Indian boards in {Path(args.csv).name}"
          f"{' (Chennai only)' if args.chennai else ''}")
    print(f"{len(new)} new, {len(skipped)} already configured\n")

    from collections import Counter
    print("by ATS:", dict(Counter(n["type"] for n in new)), "\n")
    for n in new:
        row = next(r for r in selected if r["slug"] == n["slug"])
        print(f"  {row['company'][:26]:28} {n['type']:11} {n['slug']:22} {row['hq']}")

    if skipped:
        print("\nalready there:")
        for s in skipped:
            print(f"  {s}")

    portal = ROOT / "data" / "portal_only.csv"
    if portal.exists():
        with open(portal, newline="", encoding="utf-8") as f:
            portal_rows = list(csv.DictReader(f))
        print(f"\nNOT addable — {len(portal_rows)} companies hire on custom portals/Workday:")
        print("  " + ", ".join(r["company"] for r in portal_rows))
        print("  These need the Indian job boards (Naukri/Hirist/Cutshort) or a")
        print("  browser bot, not an API. See data/portal_only.csv.")

    if not args.write:
        print("\nNothing written. Re-run with --write to update config.json.")
        return

    # Verify before writing. A slug that does not resolve is silently skipped by
    # the fetcher, so adding 57 unverified boards would look like success while
    # half of them contribute nothing.
    if not args.no_verify:
        print("\nVerifying each board (Ctrl-C to stop and write unverified)...")
        try:
            new = [b for b in new if _board_ok(b["type"], b["slug"])]
        except KeyboardInterrupt:
            print("\n  stopped — writing without full verification")

    cfg["ats"] = cfg.get("ats", []) + new
    cfg_path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nWrote {len(new)} boards. config.json now has {len(cfg['ats'])} total.")
    print("Verify them:  python tools/check_ats.py")


if __name__ == "__main__":
    sys.exit(main())
