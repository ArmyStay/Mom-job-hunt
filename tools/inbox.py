#!/usr/bin/env python3
"""Read her replies and update the tracker.

    Bump — one-tap status from email

She taps "I applied" in the digest, her mail app opens a reply whose subject is
already `APPLIED 42`, she hits send. This script reads that inbox over IMAP and
writes the status into `job_hunt.db`, so nobody has to open a terminal.

    python tools/inbox.py              # show what would change
    python tools/inbox.py --apply      # actually update the tracker
    python tools/inbox.py --mark-read  # only consider unread mail

Why IMAP and not a webhook
--------------------------
A webhook needs a public endpoint, which needs hosting and a bill. IMAP is a
mailbox she already has. The cost is that updates land on the next scheduled
run rather than instantly, which for a job hunt measured in days does not
matter.

Safety
------
* Only mail from `email_digest.reply_to` (or `to`) is trusted. Anyone else who
  emails `APPLIED 42` is ignored — otherwise a stranger could mark her
  applications, and the id is a small integer.
* The subject must parse exactly; a forwarded thread ("Fwd: Re: APPLIED 42")
  still works because prefixes are stripped.
* `--apply` is required to write. The default is a dry run.
"""
import argparse
import email
import imaplib
import json
import re
import sys

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import notify
import tracker


def _settings(cfg):
    """IMAP settings. Falls back to the SMTP host, which is usually right."""
    em = cfg.get("email_digest", {})
    cred = notify.credentials(cfg)
    host = em.get("imap_host") or (
        "imap.gmail.com" if "gmail" in cred["host"] else cred["host"])
    port = int(em.get("imap_port", 993))
    return {
        "host": host,
        "port": port,
        "user": cred["user"],
        "password": (cred["password"] or "").replace(" ", ""),
        "trusted": {a.lower() for a in
                    (em.get("reply_to"), em.get("to"), cred["user"]) if a},
    }


def _decode(raw):
    msg = email.message_from_bytes(raw)
    subject = str(email.header.make_header(email.header.decode_header(
        msg.get("Subject", "") or "")))
    sender = str(email.header.make_header(email.header.decode_header(
        msg.get("From", "") or "")))
    return msg, subject, sender


def _sender_addr(sender):
    m = re.search(r"[\w.+-]+@[\w.-]+", sender or "")
    return m.group(0).lower() if m else ""


def fetch_actions(cfg, unread_only=False, limit=200):
    """Return [(verb, tid, status, subject, sender)] from her replies."""
    st = _settings(cfg)
    if not (st["user"] and st["password"]):
        print("[inbox] no IMAP credentials configured (email_digest.username + "
              "a password in config.local.json)")
        return []

    out = []
    try:
        m = imaplib.IMAP4_SSL(st["host"], st["port"], timeout=45)
    except Exception as e:
        print(f"[inbox] could not connect to {st['host']}:{st['port']} — {e}")
        return []

    try:
        m.login(st["user"], st["password"])
        m.select("INBOX")
        criteria = "(UNSEEN)" if unread_only else "ALL"
        typ, data = m.search(None, criteria)
        if typ != "OK":
            print(f"[inbox] search failed: {typ}")
            return []
        ids = data[0].split()[-limit:]
        for num in reversed(ids):          # newest first
            typ, msg_data = m.fetch(num, "(RFC822)")
            if typ != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                continue
            _msg, subject, sender = _decode(msg_data[0][1])
            parsed = notify.parse_action(subject)
            if not parsed:
                continue
            addr = _sender_addr(sender)
            if st["trusted"] and addr not in st["trusted"]:
                print(f"[inbox] ignoring action from untrusted sender {addr}: "
                      f"{subject[:50]}")
                continue
            verb, tid = parsed
            out.append((verb, tid, notify.ACTIONS[verb][0], subject, addr))
    finally:
        try:
            m.logout()
        except Exception:
            pass
    return out


def main():
    ap = argparse.ArgumentParser(description="Apply one-tap email replies")
    ap.add_argument("--apply", action="store_true",
                    help="write changes (default is a dry run)")
    ap.add_argument("--mark-read", action="store_true",
                    help="only scan unread mail")
    args = ap.parse_args()

    import settings
    cfg = settings.load(ROOT)
    tracker.init_db()

    actions = fetch_actions(cfg, unread_only=args.mark_read)
    if not actions:
        print("[inbox] no action replies found.")
        return 0

    known = {r["id"]: r for r in tracker.list_tracked()}
    changed = 0
    for verb, tid, status, subject, addr in actions:
        row = known.get(tid)
        if not row:
            print(f"  ?  {verb} {tid} — no such tracker id ({subject[:40]})")
            continue
        if row["status"] == status:
            print(f"  =  #{tid} already {status}")
            continue
        print(f"  {'->' if args.apply else 'dry'} #{tid} {row['title'][:34]:34} "
              f"{row['status']} -> {status}")
        if args.apply:
            tracker.set_status(tid, status, notes=f"via email from {addr}")
            changed += 1

    if args.apply:
        print(f"[inbox] {changed} application(s) updated.")
    else:
        print(f"\n{len(actions)} action(s) found. Re-run with --apply to write them.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
