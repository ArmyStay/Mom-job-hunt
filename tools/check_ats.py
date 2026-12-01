#!/usr/bin/env python3
"""Verify ATS board slugs before adding them to config.json.

Usage:
  python tools/check_ats.py                      # checks the "ats" list in config.json
  python tools/check_ats.py greenhouse stripe    # checks one board
"""
import json
import sys
from pathlib import Path

import requests

ENDPOINTS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{}/jobs",
    "lever": "https://api.lever.co/v0/postings/{}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{}",
    "smartrecruiters": "https://api.smartrecruiters.com/v1/companies/{}/postings?limit=1",
    "workable": "https://apply.workable.com/api/v1/accounts/{}/jobs",
}


def check(btype, slug):
    url = ENDPOINTS.get(btype)
    if not url:
        print(f"  ? {btype}/{slug}: unknown type")
        return
    try:
        r = requests.get(url.format(slug), timeout=15)
        if r.status_code == 200:
            print(f"  OK   {btype}/{slug}")
        else:
            print(f"  FAIL {btype}/{slug} (HTTP {r.status_code}) — slug may be wrong")
    except Exception as e:
        print(f"  FAIL {btype}/{slug}: {e}")


def main():
    if len(sys.argv) == 3:
        check(sys.argv[1], sys.argv[2])
        return
    cfg = json.loads((Path(__file__).parent.parent / "config.json").read_text())
    for board in cfg.get("ats", []):
        check(board.get("type"), board.get("slug"))


if __name__ == "__main__":
    main()
