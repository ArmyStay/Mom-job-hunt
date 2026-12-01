#!/usr/bin/env python3
"""Install the repo's git hooks. Run once after cloning:  python tools/install_hooks.py"""
import os, stat, subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / ".git" / "hooks" / "pre-commit"

HOOK.write_text("""#!/bin/sh
# Refuse commits containing real API keys. Installed by tools/install_hooks.py
exec python "$(git rev-parse --show-toplevel)/tools/check_secrets.py" --staged
""")
HOOK.chmod(HOOK.stat().st_mode | stat.S_IEXEC)
print(f"installed {HOOK}")
