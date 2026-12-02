#!/usr/bin/env python3
"""Test the email path without running the pipeline.

    python tools/test_email.py             # dry run: show the config, send nothing
    python tools/test_email.py --send      # send one real test message to herself
    python tools/test_email.py --sample    # send a sample digest with fake jobs

`py job_agent.py` is the wrong way to test this. It fetches from paid Apify
actors, spends LLM quota and writes to the tracker just to find out whether
SMTP works. This does one thing: authenticate and send.

If `--send` fails, the error is shown in full rather than swallowed into a
`[warn]` line, because a silent email failure is exactly what left the digest
invisible for six days a week.
"""
import argparse
import json
import smtplib
import sys

from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import notify


def main():
    ap = argparse.ArgumentParser(description="Test SMTP without running the pipeline")
    ap.add_argument("--send", action="store_true", help="send one plain test email")
    ap.add_argument("--sample", action="store_true",
                    help="send a sample digest with three fake jobs")
    args = ap.parse_args()

    import settings
    cfg = settings.load(ROOT)
    em = cfg.get("email_digest", {})
    cred = notify.credentials(cfg)

    print("email_digest settings")
    print(f"  enabled    {em.get('enabled')}")
    print(f"  frequency  {em.get('frequency', 'daily')}")
    print(f"  username   {cred['user'] or '(not set)'}")
    print(f"  to         {cred['to'] or '(not set)'}")
    print(f"  reply_to   {cred['reply_to'] or '(not set)'}")
    print(f"  smtp       {cred['host']}:{cred['port']}")
    print(f"  imap       {em.get('imap_host', '(default)')}:{em.get('imap_port', 993)}")
    print(f"  password   {'set (' + str(len(cred['password'])) + ' chars)' if cred['password'] else '(NOT SET)'}")

    problems = []
    if not em.get("enabled"):
        problems.append("email_digest.enabled is false in config.json")
    if not cred["user"]:
        problems.append("email_digest.username is empty")
    if not cred["to"]:
        problems.append("email_digest.to is empty")
    if not cred["password"]:
        problems.append("no password: put \"smtp_password\" in config.local.json")

    if notify.password_is_exposed(cfg):
        problems.append(
            "config.json contains an email password. config.json is committed to "
            "a public repo — move it to config.local.json and rotate the password.")

    if problems:
        print("\nNot ready:")
        for p in problems:
            print(f"  - {p}")
        if not args.send and not args.sample:
            return 1

    if not (args.send or args.sample):
        print("\nConfig shown only; nothing sent. Add --send to send a test "
              "message, or --sample for a full sample digest.")
        return 0 if not problems else 1

    # Authenticate and send. Report the real error if it fails.
    try:
        if args.sample:
            import sources
            class J:
                def __init__(self, t, c, loc, u, sal=""):
                    self.title, self.company, self.location = t, c, loc
                    self.url, self.salary = u, sal
                    self.remote = False
            rows = [
                (J("Core Banking Program Manager", "Citibank",
                   "Chennai, Tamil Nadu", "https://example.com/1"),
                 {"score": 98, "fit_reasons": ["flexcube", "core banking", "P&L"],
                  "gaps": []}, 101, None),
                (J("VP - Delivery Head, BFSI", "Infosys", "Chennai",
                   "https://example.com/2"),
                 {"score": 92, "fit_reasons": ["delivery management", "PMP"],
                  "gaps": ["wants fintech experience"]}, 102, None),
                (J("Senior Delivery Manager", "TCS", "Remote, India",
                   "https://example.com/3"),
                 {"score": 84, "fit_reasons": ["delivery management", "agile"],
                  "gaps": [], "qc_failed": True}, 103, None),
            ]
            fu = [{"id": 9, "title": "Program Manager", "company": "HCLTech",
                   "applied_date": "2026-11-24"}]
            subject, html = notify.build_digest_html(
                rows, date.today().isoformat(), 47, fu, cfg)
            text = notify.build_digest_text(
                rows, date.today().isoformat(), 47, fu, cfg)
            ok = notify.send_email(f"[SAMPLE] {subject} — {date.today()}", text,
                                   cfg, html=html)
        else:
            ok = notify.send_email(
                "Job agent email test",
                "If you are reading this, the email path works.\n\n"
                "Next: run  python tools/test_email.py --sample  to see a "
                "real digest.\n",
                cfg)
    except smtplib.SMTPAuthenticationError:
        print("\nAUTHENTICATION FAILED.")
        print("  Gmail rejects a normal account password. Use an App Password:")
        print("  Google Account -> Security -> 2-Step Verification -> App passwords")
        print("  Then in config.local.json:  {\"smtp_password\": \"the 16 chars\"}")
        return 1
    except smtplib.SMTPException as e:
        print(f"\nSMTP error: {type(e).__name__}: {e}")
        return 1
    except OSError as e:
        print(f"\nNetwork error: {e}")
        print("  If this is a firewall, try port 465 with smtp_port 465.")
        return 1

    if ok:
        print(f"\nSent to {cred['to']}. Check the inbox and the spam folder.")
        print("If it landed in spam, mark it 'not spam' once so later "
              "digests arrive.")
        print("\nTo test the reply loop: tap 'I applied' in the sample, send "
              "it, then run  python tools/inbox.py")
        return 0
    print("\nNot sent — see the 'Not ready' list above.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
