"""Render digests to a static HTML site for GitHub Pages (docs/).

job_agent calls publish() after each run; with "pages.enabled" it also
git-commits + pushes docs/ so the site updates automatically.
Enable Pages in repo Settings -> Pages -> source: docs/ (same branch).
"""
import html
import re
from pathlib import Path

TEMPLATE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>body{{font-family:-apple-system,system-ui,sans-serif;max-width:720px;margin:0 auto;padding:16px;line-height:1.5;color:#1a1a1a}}a{{color:#0b5fff}}h1{{font-size:1.4rem}}h2{{font-size:1.1rem;margin-top:1.5em;border-bottom:1px solid #ddd;padding-bottom:4px}}li{{margin:4px 0}}code{{background:#f0f0f0;padding:1px 4px;border-radius:3px}}</style>
</head><body>{body}</body></html>"""


def _inline(text):
    text = html.escape(text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"(https?://[^\s<]+)", r'<a href="\1">\1</a>', text)
    return text


def md_to_html(md):
    out = []
    in_list = False
    for line in md.splitlines():
        line = line.rstrip()
        if line.startswith("## "):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<h2>{html.escape(line[3:])}</h2>")
        elif line.startswith("# "):
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<h1>{html.escape(line[2:])}</h1>")
        elif line.startswith("- "):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{_inline(line[2:])}</li>")
        elif line.strip() == "---":
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append("<hr>")
        elif not line.strip():
            if in_list:
                out.append("</ul>")
                in_list = False
        else:
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<p>{_inline(line)}</p>")
    if in_list:
        out.append("</ul>")
    return "\n".join(out)


def publish(digest_path, today, root):
    docs = root / "docs"
    (docs / "digests").mkdir(parents=True, exist_ok=True)
    body = md_to_html(digest_path.read_text())
    (docs / "digests" / f"{today}.html").write_text(
        TEMPLATE.format(title=f"Job digest — {today}", body=body)
    )
    archive = sorted((docs / "digests").glob("*.html"), reverse=True)
    links = "\n".join(
        f'<li><a href="digests/{p.name}">{p.stem}</a></li>' for p in archive
    )
    index_body = body + f"<h2>Archive</h2><ul>{links}</ul>"
    (docs / "index.html").write_text(
        TEMPLATE.format(title="Job digest — latest", body=index_body)
    )
    (docs / ".nojekyll").write_text("")
    return docs / "index.html"
