#!/usr/bin/env python3
"""Bridge to the Indian job-board bots (Instahyre, Cutshort, Hirist, Wellfound).

Why a bridge instead of rewriting them: job-apply-bots (MIT) already handles
these sites properly — email/password login where it works, a reused Chrome
session where the site insists on Google sign-in or OTP, screening questions,
screenshot when it can't answer, and a per-site applied-history so nothing is
ever submitted twice. Reimplementing that from here, untested against live
sites, would be strictly worse.

What this adds is the missing half: these bots search by keyword and
experience, not by city. So the Chennai filter lives here, and the screening
answers come from our config rather than a second hand-maintained YAML.

Setup:
  git clone https://github.com/Ashish94312/job-apply-bots   (next to this repo)
  cd job-apply-bots && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
  cp .env.example .env          # INSTAHYRE_EMAIL / INSTAHYRE_PASSWORD
  for b in instahyre cutshort hirist wellfound; do cp $b/config.example.yaml $b/config.yaml; done

Usage:
  python indian_boards.py --status                 # what has it applied to?
  python indian_boards.py --answers                # screening answers from our config
  python indian_boards.py --write-configs          # push our profile into their configs
  python indian_boards.py --import-applied         # mark those jobs applied in our tracker
  python indian_boards.py --run hirist --dry-run   # delegate a run to their bot
"""
import argparse
import json
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BOTS = Path(ROOT.parent / "job-apply-bots")

SITES = ("instahyre", "cutshort", "hirist", "wellfound")

# Their status vocabulary (core.Status) and what it means for our tracker.
APPLIED_STATES = {"applied", "already_applied"}


def find_bots_dir(explicit=None):
    for cand in ([Path(explicit)] if explicit else []) + [BOTS, ROOT / "job-apply-bots"]:
        if cand and (cand / "instahyre").is_dir():
            return cand
    return None


def their_db(bots_dir, site):
    """Their Store lives at data/jobs.db with a jobs(site, job_id, ...) table."""
    for p in (bots_dir / "data" / "jobs.db", bots_dir / site / "data" / "jobs.db"):
        if p.exists():
            return p
    return None


def read_history(bots_dir):
    """All rows across sites: [(site, title, company, url, ts, status)].

    Their Store writes one shared data/jobs.db with a `site` column, so this
    must query each path exactly once. Looping per site read the same file four
    times and quadrupled every row.
    """
    out, seen_paths = [], set()
    for site in SITES:
        db = their_db(bots_dir, site)
        if not db or db in seen_paths:
            continue
        seen_paths.add(db)
        try:
            con = sqlite3.connect(db)
            rows = con.execute(
                "SELECT COALESCE(site, ''), title, company, url, ts, status "
                "FROM jobs ORDER BY ts DESC"
            ).fetchall()
            con.close()
        except Exception as e:
            print(f"could not read {db}: {e}")
            continue
        out.extend(rows)
    # De-dupe on (site, url) in case two DB paths ever overlap.
    uniq, keys = [], set()
    for r in out:
        k = (r[0], r[3])
        if k in keys:
            continue
        keys.add(k)
        uniq.append(r)
    return uniq


def screening_answers(cfg):
    """The answers the Indian bots need, derived from our single source of truth."""
    import answers as A

    bank = A.base_answers(cfg)
    aa = cfg.get("auto_apply", {})
    return {
        "city": "Chennai",
        "current_location": bank["current_location"],
        "expected_salary": aa.get("expected_salary") or bank.get("expected_salary") or "",
        "current_salary": bank.get("current_salary", ""),
        "notice_period": bank["notice_period"],
        "years_experience": bank["years_experience"],
        "relocation": "No — Chennai only, or fully remote",
        "work_authorization": bank["work_authorization"],
        "sponsorship_required": bank.get("sponsorship_required", "No"),
        "career_gap": bank["career_gap"],
        "phone": bank["phone"],
        "email": bank["email"],
        "full_name": bank["full_name"],
        "linkedin": bank.get("linkedin_url", ""),
        "based_in_chennai": "Yes",
    }


def search_keywords(cfg):
    """Reuse our job titles as their search keywords."""
    seen, out = set(), []
    for kw in cfg.get("queries", []):
        base = kw.replace("Chennai", "").replace("Remote India", "").strip().lower()
        if base and base not in seen:
            seen.add(base)
            out.append(base)
    for extra in ("program manager", "delivery manager", "project manager",
                  "delivery head", "program director", "pmo"):
        if extra not in seen:
            seen.add(extra)
            out.append(extra)
    return out


# Minimal YAML writer: avoids a PyYAML dependency for a personal tool.
def _yaml_scalar(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    s = str(v)
    if s == "" or any(c in s for c in ":#[]{}\n'\"") or s.strip() != s:
        return '"' + s.replace('"', '\\"') + '"'
    return s


def write_yaml_block(path, block_key, values, indent=0):
    """Insert/replace a top-level key block in a simple flat YAML file.

    Lists become real YAML sequences. Emitting a Python list repr instead
    (which the first cut did) makes their parser read one giant keyword.
    """
    pad = " " * indent
    lines = path.read_text().splitlines() if path.exists() else []
    out, skip = [], False
    for ln in lines:
        if ln.startswith(pad + block_key + ":") and not ln.startswith(pad + " "):
            skip = True
            continue
        if skip:
            # Keep consuming the block's own indented lines and blanks.
            if ln.startswith(pad + " ") or ln.strip() == "":
                continue
            skip = False
        out.append(ln)

    out.append(f"{pad}{block_key}:")
    for k, v in values.items():
        if isinstance(v, (list, tuple)):
            if not v:
                out.append(f"{pad}  {k}: []")
                continue
            out.append(f"{pad}  {k}:")
            for item in v:
                out.append(f"{pad}    - {_yaml_scalar(item)}")
        else:
            out.append(f"{pad}  {k}: {_yaml_scalar(v)}")
    path.write_text("\n".join(out).rstrip() + "\n")


def write_configs(cfg, bots_dir):
    """Push our Chennai filter and answers into each bot's config.yaml."""
    ans = screening_answers(cfg)
    kws = search_keywords(cfg)
    written = []
    for site in SITES:
        path = bots_dir / site / "config.yaml"
        if not path.exists():
            example = bots_dir / site / "config.example.yaml"
            if not example.exists():
                print(f"[{site}] no config.example.yaml — skipped")
                continue
            path.write_text(example.read_text())
            print(f"[{site}] created config.yaml from the example")

        write_yaml_block(path, "search", {
            "keywords": kws,
            "min_experience": 15,
            "max_experience": 25,
        })
        write_yaml_block(path, "answers", ans)
        write_yaml_block(path, "filters", {
            "must_be_in_chennai_or_remote": True,
            "titles_exclude": ["intern", "trainee", "fresher", "junior"],
        })
        write_yaml_block(path, "limits", {"max_per_run": 3,
                                          "max_per_day": cfg.get("auto_apply", {}).get("submit_daily_cap", 10)})
        written.append(str(path))
    return written


def import_applied(cfg, bots_dir, dry_run=False):
    """Mark their applied jobs in our tracker so we never double-apply."""
    import tracker

    hist = [h for h in read_history(bots_dir) if h[5] in APPLIED_STATES]
    if not hist:
        return 0, 0

    tracker.init_db()
    ours = {r["url"] for r in tracker.list_tracked()}
    matched = 0
    for site, title, company, url, ts, status in hist:
        if not url or url in ours:
            continue
        matched += 1
        if dry_run:
            print(f"  would mark applied: {title[:44]:<46} {company[:20]:<22} [{site}]")
            continue
        try:
            from sources import Job
            j = Job(id=url, title=title or "", company=company or "", location="Chennai",
                    remote=False, url=url, description="", source=site)
            tid = tracker.add_tracked(j, cfg.get("min_score", 60), "")
            tracker.set_status(tid, "applied",
                               notes=f"via {site} bot, {ts}")
        except Exception as e:
            print(f"  [warn] could not record {url}: {e}")
    return matched, len(hist)


def run_bot(bots_dir, site, dry_run=False, extra=()):
    """Delegate a run to their bot in that site's directory."""
    d = bots_dir / site
    py = bots_dir / ".venv" / "bin" / "python"
    if not py.exists():
        py = Path(sys.executable)
    cmd = [str(py), "run.py"] + (["--dry-run"] if dry_run else []) + list(extra)
    print(f"$ (cd {d} && {' '.join(cmd)})")
    return subprocess.call(cmd, cwd=d)


def main():
    ap = argparse.ArgumentParser(description="Bridge to the Indian job-board bots")
    ap.add_argument("--bots-dir", default=None, help="path to a job-apply-bots checkout")
    ap.add_argument("--status", action="store_true", help="show what the bots applied to")
    ap.add_argument("--answers", action="store_true", help="print derived screening answers")
    ap.add_argument("--write-configs", action="store_true", help="write their config.yaml files")
    ap.add_argument("--import-applied", action="store_true", help="mirror applied jobs into our tracker")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--run", choices=SITES, help="delegate a run to one of their bots")
    ap.add_argument("--pass", dest="passthru", nargs=argparse.REMAINDER,
                    help="extra args for their runner, after --")
    args = ap.parse_args()

    cfg = json.loads((ROOT / "config.json").read_text())
    bots = find_bots_dir(args.bots_dir)

    if args.answers:
        print(json.dumps(screening_answers(cfg), indent=2, ensure_ascii=False))
        return 0

    if bots is None:
        print("job-apply-bots not found.")
        print("  git clone https://github.com/Ashish94312/job-apply-bots ../job-apply-bots")
        print("  or pass --bots-dir /path/to/job-apply-bots")
        return 2

    if args.status:
        hist = read_history(bots)
        if not hist:
            print(f"No history yet in {bots}. Run a bot first (--run hirist --dry-run).")
            return 0
        by_site = {}
        for site, *_rest in hist:
            by_site[site] = by_site.get(site, 0) + 1
        print(f"{len(hist)} records across {len(by_site)} site(s): "
              + ", ".join(f"{k}={v}" for k, v in sorted(by_site.items())))
        print()
        print(f"{'WHEN':<18}{'STATUS':<16}{'SITE':<12}{'TITLE':<38}COMPANY")
        shown = 0
        for site, title, company, url, ts, status in hist:
            print(f"{(ts or '')[:16]:<18}{status:<16}{site:<12}{(title or '')[:36]:<38}{company or ''}")
            shown += 1
            if shown >= 40:
                break
        return 0

    if args.write_configs:
        written = write_configs(cfg, bots)
        for w in written:
            print("wrote", w)
        print("\nReview those files once — they are the bots' own settings.")
        return 0

    if args.import_applied:
        matched, total = import_applied(cfg, bots, args.dry_run)
        verb = "would mark" if args.dry_run else "marked"
        print(f"{verb} {matched} of {total} applied record(s) in job_hunt.db")
        return 0

    if args.run:
        return run_bot(bots, args.run, args.dry_run, args.passthru or ())

    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
