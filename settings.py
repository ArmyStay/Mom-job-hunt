"""Config loading with a secrets overlay.

`config.json` is committed to a public repo. API keys must never live in it,
because anything committed is permanent — git history keeps it even after a
later commit deletes the line, and forks/caches keep it too.

So secrets go in `config.local.json`, which is gitignored:

    {
      "gemini_api_key": "AIza...",
      "jooble_api_key": "..."
    }

Precedence, lowest to highest:

    config.json  <  config.local.json  <  environment variables

Environment variables win so that CI or a one-off run can override without
touching files.

Every module should call `load()` instead of reading config.json directly.

    python settings.py            # show where each secret is coming from
"""
import json
import os
import subprocess

from pathlib import Path

ROOT = Path(__file__).resolve().parent

SECRET_KEYS = (
    "gemini_api_key",
    "jooble_api_key",
    "serpapi_key",
    "apify_token",
    "adzuna_app_id",
    "adzuna_app_key",
    "smtp_password",
    "email_password",
)

ENV_ALIASES = (
    ("JOOBLE_API_KEY", "jooble_api_key"),
    ("GEMINI_API_KEY", "gemini_api_key"),
    ("GOOGLE_API_KEY", "gemini_api_key"),
    ("SERPAPI_KEY", "serpapi_key"),
    ("APIFY_TOKEN", "apify_token"),
)


def load(root=None):
    """Return the merged config dict."""
    root = Path(root) if root else ROOT
    cfg = json.loads((root / "config.json").read_text(encoding="utf-8"))

    local = root / "config.local.json"
    if local.exists():
        try:
            overlay = json.loads(local.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise SystemExit(
                f"config.local.json is not valid JSON ({e}).\n"
                "Careful with trailing commas — standard JSON does not allow them."
            )
        if not isinstance(overlay, dict):
            raise SystemExit("config.local.json must contain a JSON object.")
        cfg.update(overlay)

    for env, key in ENV_ALIASES:
        if os.environ.get(env):
            cfg[key] = os.environ[env]

    return cfg


def secret_sources(root=None):
    """Where each secret is coming from — for `python settings.py`."""
    root = Path(root) if root else ROOT
    base = json.loads((root / "config.json").read_text(encoding="utf-8"))
    local = {}
    if (root / "config.local.json").exists():
        local = json.loads((root / "config.local.json").read_text(encoding="utf-8"))

    rows = []
    for key in SECRET_KEYS:
        env_name = next((e for e, k in ENV_ALIASES if k == key), None)
        if env_name and os.environ.get(env_name):
            where, shown = f"env {env_name}", "set"
        elif local.get(key):
            where, shown = "config.local.json", "set"
        elif base.get(key):
            where = "config.json — MOVE THIS OUT"
            shown = "set (EXPOSED IF PUSHED)"
        else:
            where, shown = "", "not set"
        if shown != "not set":
            rows.append((key, where, shown))
    return rows


if __name__ == "__main__":
    print(f"config root: {ROOT}\n")
    rows = secret_sources()
    if not rows:
        print("No secrets configured yet. Put keys in config.local.json.")
    for key, where, shown in rows:
        print(f"  {key:20} {shown:26} {where}")
    if not (ROOT / "config.local.json").exists():
        print("\nconfig.local.json does not exist yet — that is safe, just unconfigured.")
    # Use subprocess, not os.popen with 2>/dev/null — that redirect only works
    # in a POSIX shell, so on Windows it printed "The system cannot find the
    # path specified" and then wrongly warned the file was not ignored.
    try:
        res = subprocess.run(
            ["git", "-C", str(ROOT), "check-ignore", "config.local.json"],
            capture_output=True, text=True,
        )
        ignored = res.returncode == 0
    except (OSError, subprocess.SubprocessError):
        ignored = False
    print(f"\nconfig.local.json gitignored: "
          f"{'yes' if ignored else 'NO — add it to .gitignore'}")
