#!/usr/bin/env python3
"""EXPERIMENTAL: open an ATS apply page and pre-fill basic fields.

A human reviews and clicks Submit. This never submits anything itself.

Setup: pip install playwright && playwright install chromium
Usage: python autofill.py <apply_url> --packet packets/<dir>
"""
import argparse
import json
import sys
from pathlib import Path

# label/placeholder/name keywords -> answers.json key
FIELD_MAP = [
    (["full name", "first name", "name"], "full_name"),
    (["email"], "email"),
    (["phone", "mobile", "telephone"], "phone"),
    (["location", "city", "address"], "current_location"),
    (["linkedin"], "linkedin_url"),
]


def main():
    ap = argparse.ArgumentParser(description="Experimental ATS form pre-fill")
    ap.add_argument("url")
    ap.add_argument("--packet", required=True)
    args = ap.parse_args()

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("Playwright not installed. Run: pip install playwright && playwright install chromium")
        sys.exit(1)

    answers = json.loads((Path(args.packet) / "answers.json").read_text())

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        page = browser.new_page()
        page.goto(args.url)
        page.wait_for_timeout(2000)

        filled = 0
        for el in page.query_selector_all("input, textarea"):
            try:
                label = ""
                for attr in ["placeholder", "name", "id", "aria-label"]:
                    label += " " + (el.get_attribute(attr) or "")
                # associated <label> text
                el_id = el.get_attribute("id")
                if el_id:
                    lab = page.query_selector(f"label[for='{el_id}']")
                    if lab:
                        label += " " + (lab.inner_text() or "")
                label = label.lower()
                for keywords, key in FIELD_MAP:
                    if any(k in label for k in keywords) and answers.get(key):
                        el.fill(str(answers[key]))
                        filled += 1
                        break
            except Exception:
                continue

        print(f"Filled {filled} field(s). Review the form and click Submit yourself.")
        print("Press Enter here when you are done (the browser will close).")
        input()
        browser.close()


if __name__ == "__main__":
    main()
