"""Delivery: the daily digest email, plus one-tap action links.

Why email
---------
The pipeline used to write `digests/<today>.md` to the laptop and stop there.
On six days out of seven nothing reached her, so a perfect match could sit on
disk unseen. Email is the only channel that needs no hosting, no public repo
and no monthly fee.

Why there is no web app
-----------------------
A one-tap "I applied" button normally needs a server to receive the click.
That means hosting, a database and a bill — all avoidable. Instead each button
is a `mailto:` link with the subject pre-filled:

    APPLIED 42

She taps it, her mail app opens a reply with that subject, she hits send.
`tools/inbox.py` reads her reply over IMAP on the next run and updates the
tracker. Nothing is hosted, nothing is exposed publicly, and it works from the
phone she already has.

Credentials
-----------
The SMTP password and IMAP password must live in `config.local.json`, which is
gitignored. `config.json` is committed to a public repo, so a password placed
there is public forever — even if a later commit deletes the line.
"""
import smtplib
import ssl

from email.message import EmailMessage
from html import escape
from urllib.parse import quote

# Verbs she can reply with. Keep this list short: every extra verb is another
# thing to explain, and `inbox.py` accepts exactly these.
ACTIONS = {
    "APPLIED": ("applied", "Applied ✓"),
    "SKIP": ("skipped", "Not for me"),
    "FOLLOWUP": ("followup", "Followed up"),
    "INTERVIEW": ("interview", "Got an interview"),
    "REJECTED": ("rejected", "Rejected"),
}


# ── one-tap links ────────────────────────────────────────────────────────────

def action_link(to_address, verb, tid, title=""):
    """A mailto: link that replies with `VERB <id>` as the subject.

    Returns "" when no reply address is configured, so callers can fall back to
    plain text rather than rendering a dead button.
    """
    if not to_address:
        return ""
    subject = f"{verb} {tid}"
    body = (f"Replying with the subject unchanged is enough.\n"
            f"{verb} for #{tid}" + (f" — {title}" if title else "") + "\n")
    return (f"mailto:{to_address}?subject={quote(subject)}"
            f"&body={quote(body)}")


def parse_action(subject):
    """Parse a reply subject into (verb, id). Returns None if it is not one.

    Tolerates what mail clients actually do to subjects: "Re:", "RE :",
    "Fwd:", leading whitespace, and the id being formatted oddly.
    """
    if not subject:
        return None
    s = subject.strip()
    # Strip any number of reply/forward prefixes, in any casing or spacing.
    changed = True
    while changed:
        changed = False
        for prefix in ("re:", "re :", "fwd:", "fw:", "aw:", "sv:"):
            if s.lower().startswith(prefix):
                s = s[len(prefix):].strip()
                changed = True
    s = " ".join(s.split())
    head = s.split(" ")[0].upper()
    if head not in ACTIONS:
        return None
    rest = s[len(head):].strip()
    # The id is the first run of digits; ignore anything after it.
    digits = ""
    for ch in rest:
        if ch.isdigit():
            digits += ch
        elif digits:
            break
    if not digits:
        return None
    return head, int(digits)


# ── HTML digest ──────────────────────────────────────────────────────────────

_STYLE = """
body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;
margin:0;padding:0;background:#f4f5f7;color:#1a1a1a;line-height:1.5}
.wrap{max-width:620px;margin:0 auto;padding:16px}
.head{background:#0b3d91;color:#fff;padding:18px 20px;border-radius:10px 10px 0 0}
.head h1{margin:0;font-size:1.15rem;font-weight:600}
.head p{margin:6px 0 0;font-size:.85rem;opacity:.85}
.card{background:#fff;padding:16px 20px;border-bottom:1px solid #e6e8ec}
.card:last-of-type{border-radius:0 0 10px 10px;border-bottom:none}
.title{font-size:1.02rem;font-weight:600;margin:0 0 3px}
.meta{font-size:.85rem;color:#5b6472;margin:0 0 8px}
.score{display:inline-block;background:#e8f0ff;color:#0b3d91;font-weight:600;
font-size:.78rem;padding:2px 8px;border-radius:10px;margin-left:6px}
.why{font-size:.88rem;margin:8px 0}
.why b{color:#1a7f37}
.gap{font-size:.85rem;color:#8a5a00;margin:6px 0 0}
.btn{display:inline-block;padding:9px 16px;border-radius:7px;font-size:.88rem;
font-weight:600;text-decoration:none;margin:10px 8px 0 0}
.go{background:#0b3d91;color:#fff}
.done{background:#e8f0ff;color:#0b3d91}
.no{background:#f0f1f4;color:#5b6472}
.sec{font-size:.95rem;font-weight:700;margin:22px 0 8px;color:#333}
.foot{font-size:.78rem;color:#7b8394;padding:16px 4px;text-align:center}
.plain{font-size:.82rem;color:#7b8394;margin-top:10px}
"""


def _card(row, reply_to, cfg):
    job, info, tid, pdir = row
    score = info.get("score", 0)
    why = [r for r in (info.get("fit_reasons") or []) if r][:4]
    gaps = [g for g in (info.get("gaps") or []) if g][:2]

    applied = action_link(reply_to, "APPLIED", tid, job.title)
    skip = action_link(reply_to, "SKIP", tid, job.title)

    bits = [
        '<div class="card">',
        f'<p class="title">{escape(job.title)}<span class="score">{score}</span></p>',
        f'<p class="meta">{escape(job.company)} · {escape(job.location or "—")}'
        + (f' · {escape(job.salary)}' if getattr(job, "salary", "") else "")
        + "</p>",
    ]
    if why:
        bits.append(f'<p class="why"><b>Why her:</b> {escape(", ".join(why))}</p>')
    if gaps:
        bits.append(f'<p class="gap"><b>Gap:</b> {escape("; ".join(gaps))}</p>')
    # A packet that failed the truthfulness check must never be presented as
    # ready. Say so plainly, in the email, where she will read it first.
    if info.get("qc_failed"):
        bits.append(
            '<p class="gap"><b>Needs a check:</b> the generated resume or cover '
            "letter has unverified claims. Review "
            "<code>qc_report.txt</code> in the packet before using it.</p>")

    if job.url:
        bits.append(f'<a class="btn go" href="{escape(job.url)}">Open the posting</a>')
    if applied:
        bits.append(f'<a class="btn done" href="{applied}">I applied</a>')
    if skip:
        bits.append(f'<a class="btn no" href="{skip}">Not for me</a>')
    if not applied:
        bits.append(
            '<p class="plain">No reply address configured, so one-tap tracking is '
            "off. Set <code>email_digest.reply_to</code> in config.local.json.</p>"
        )
    bits.append("</div>")
    return "".join(bits)


def build_digest_html(rows, today, total_new, followups, cfg):
    """Render the digest she actually reads on her phone."""
    em = cfg.get("email_digest", {})
    reply_to = em.get("reply_to") or em.get("username", "")

    n = len(rows)
    if n == 0:
        sub = "Nothing new today"
    elif n == 1:
        sub = "1 new role worth a look"
    else:
        sub = f"{n} new roles worth a look"

    parts = [
        f'<div class="head"><h1>{escape(sub)} — {today}</h1>',
        f'<p>{total_new} new listing(s) found, {n} made the cut</p></div>',
    ]
    for row in rows:
        parts.append(_card(row, reply_to, cfg))

    fu = followups or []
    if fu:
        parts.append('<div class="wrap"><p class="sec">Follow up</p></div>')
        items = []
        for r in fu:
            items.append(
                f"<li>{escape(r['title'])} at {escape(r['company'])} "
                f"— applied {escape(str(r['applied_date'] or '?'))}</li>"
            )
        parts.append('<div class="card"><ul style="margin:0;padding-left:18px">'
                     + "".join(items) + "</ul></div>")

    parts.append(
        '<p class="foot">Apply packets are on the laptop under '
        "<code>packets/</code>. Tap a button above and it is recorded "
        "automatically — no need to reply in words.</p>"
    )

    html = ("<!DOCTYPE html><html><head><meta charset=utf-8>"
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<style>{_STYLE}</style></head><body>{''.join(parts)}</body></html>")
    return sub, html


def build_digest_text(rows, today, total_new, followups, cfg):
    """Plain-text fallback for clients that refuse HTML."""
    em = cfg.get("email_digest", {})
    reply_to = em.get("reply_to") or em.get("username", "")
    lines = [f"Job digest — {today}", "",
             f"{total_new} new listing(s) found, {len(rows)} made the cut.", ""]
    for job, info, tid, _pdir in rows:
        lines += [f"[{info.get('score', 0)}] {job.title} — {job.company}",
                  f"      {job.location or '—'}",
                  f"      {job.url}"]
        why = [r for r in (info.get("fit_reasons") or []) if r][:4]
        if why:
            lines.append(f"      Why her: {', '.join(why)}")
        if info.get("qc_failed"):
            lines.append("      !! needs a check: unverified claims in the "
                         "generated material (see qc_report.txt)")
        if reply_to:
            lines.append(f"      Applied? reply with subject: APPLIED {tid}")
        lines.append("")
    if followups:
        lines += ["Follow up:"]
        for r in followups:
            lines.append(f"  #{r['id']} {r['title']} @ {r['company']} "
                         f"(applied {r['applied_date']})")
        lines.append("")
    return "\n".join(lines)


# ── sending ──────────────────────────────────────────────────────────────────

def credentials(cfg):
    """Resolve SMTP settings, preferring the gitignored overlay.

    `email_digest.password` in config.json would be published. It is read only
    as a last resort so an existing local setup keeps working, but the correct
    place is `smtp_password` / `email_password` in config.local.json (or the
    DIGEST_SMTP_PASSWORD env var, which settings.py exposes).
    """
    em = cfg.get("email_digest", {})
    user = em.get("username", "")
    password = (em.get("password")            # legacy; may be in config.json
                or cfg.get("smtp_password", "")
                or cfg.get("email_password", ""))
    # Google displays app passwords as "abcd efgh ijkl mnop". The spaces are
    # cosmetic and the real secret has none, but people paste them as shown.
    if password:
        password = password.replace(" ", "")
    return {
        "host": em.get("smtp_host", "smtp.gmail.com"),
        "port": int(em.get("smtp_port", 587)),
        "user": user,
        "password": password,
        "to": em.get("to", ""),
        "reply_to": em.get("reply_to") or user,
    }


def password_is_exposed(cfg):
    """True if a real password sits in the committed config.json."""
    from pathlib import Path
    root = Path(__file__).resolve().parent
    try:
        import json
        base = json.loads((root / "config.json").read_text(encoding="utf-8"))
    except Exception:
        return False
    return bool((base.get("email_digest") or {}).get("password"))


def send_email(subject, text, cfg, html=None):
    """Send one message. Returns True if it went out.

    Raises nothing on the disabled path; raises SMTP errors upward so the
    caller can log them, because a silent email failure is exactly the bug
    that made the digest invisible for six days a week.
    """
    em = cfg.get("email_digest", {})
    if not em.get("enabled"):
        return False
    cred = credentials(cfg)
    if not (cred["user"] and cred["password"] and cred["to"]):
        print("[email] not sent: username, password or recipient is missing")
        return False

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cred["user"]
    msg["To"] = cred["to"]
    if cred["reply_to"] and cred["reply_to"] != cred["user"]:
        msg["Reply-To"] = cred["reply_to"]
    elif cred["reply_to"]:
        msg["Reply-To"] = cred["reply_to"]
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")

    ctx = ssl.create_default_context()
    port = cred["port"]
    # 465 is implicit TLS, not STARTTLS. A corporate firewall or ISP that blocks
    # 587 will fail with "connection unexpectedly closed", and 465 is the usual
    # way around it — so honour whichever port is configured rather than always
    # doing STARTTLS.
    if port == 465:
        with smtplib.SMTP_SSL(cred["host"], port, timeout=45, context=ctx) as s:
            s.login(cred["user"], cred["password"])
            s.send_message(msg)
    else:
        with smtplib.SMTP(cred["host"], port, timeout=45) as s:
            s.starttls(context=ctx)
            s.login(cred["user"], cred["password"])
            s.send_message(msg)
    print("[email] sent")
    return True
