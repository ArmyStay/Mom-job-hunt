#!/usr/bin/env python3
"""Refuse to commit real API keys.

Installed as a git pre-commit hook by tools/install_hooks.py, and runnable
directly:

    python tools/check_secrets.py          # scan the repo now
    python tools/check_secrets.py --staged # what the hook checks

Catches the patterns these services actually use, and also any non-empty
secret field inside a tracked config.json — the specific mistake this repo
is set up to prevent.
"""
import json
import re
import subprocess
import sys

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PATTERNS = [
    ("Google/Gemini API key", re.compile(r"AIza[0-9A-Za-z_\-]{35}")),
    ("Jooble key in a URL", re.compile(r"jooble\.org/api/[A-Za-z0-9\-_]{16,}")),
    ("SerpApi key", re.compile(r"(?:serpapi[_-]?key\"?\s*[:=]\s*\"|api_key=)[0-9a-f]{64}")),
    ("Apify token", re.compile(r"apify_api_[A-Za-z0-9]{20,}")),
    ("OpenAI key", re.compile(r"sk-[A-Za-z0-9]{32,}")),
    ("Anthropic key", re.compile(r"sk-ant-[A-Za-z0-9\-_]{20,}")),
    ("GitHub token", re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}")),
    ("AWS access key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("Slack token", re.compile(r"xox[baprs]-[A-Za-z0-9\-]{10,}")),
    ("Private key block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
]

SECRET_FIELDS = (
    "gemini_api_key", "jooble_api_key", "serpapi_key", "apify_token", "adzuna_app_id", "adzuna_app_key",
    "smtp_password", "email_password", "api_key", "token", "password",
)

# Files whose whole point is to hold secrets without being committed.
SKIP_NAMES = {"config.local.json", ".env"}


def staged_files():
    out = subprocess.run(
        ["git", "-C", str(ROOT), "diff", "--cached", "--name-only", "--diff-filter=ACMR"],
        capture_output=True, text=True,
    ).stdout
    return [ROOT / f for f in out.splitlines() if f.strip()]


def scan_text(path, text):
    problems = []
    for label, rx in PATTERNS:
        for m in rx.finditer(text):
            line = text[: m.start()].count("\n") + 1
            problems.append(f"{path.relative_to(ROOT)}:{line}  {label}: {m.group()[:12]}...")

    if path.name == "config.json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return problems
        if isinstance(data, dict):
            for key, value in data.items():
                if any(s in key.lower() for s in SECRET_FIELDS) and isinstance(value, str) and value.strip():
                    problems.append(
                        f"{path.relative_to(ROOT)}  {key} is not empty — "
                        "move it to config.local.json"
                    )
    return problems


def main():
    staged = "--staged" in sys.argv
    files = staged_files() if staged else sorted(
        p for p in ROOT.rglob("*")
        if p.is_file() and ".git" not in p.parts and p.name not in SKIP_NAMES
        and p.suffix in {".py", ".json", ".md", ".txt", ".yml", ".yaml", ".cfg", ".ini", ""}
        and "__pycache__" not in p.parts
    )

    problems = []
    for path in files:
        if not path.exists() or path.name in SKIP_NAMES:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        problems.extend(scan_text(path, text))

    if problems:
        print("BLOCKED — real credentials found:\n", file=sys.stderr)
        for p in problems:
            print(f"  {p}", file=sys.stderr)
        print(
            "\nMove keys into config.local.json (gitignored), blank them in "
            "config.json, then re-stage.\n"
            "If a key was already pushed, rotate it — deleting the line later "
            "does not remove it from history.", file=sys.stderr,
        )
        return 1

    print(f"checks passed ({len(files)} files scanned)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
