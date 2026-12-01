# Mom-job-hunt — daily job-match agent for Sangeetha Selvam

Finds Program/Delivery Manager roles in **Chennai or Remote (India)**, scores
them against her resume with a **local LLM (Ollama)**, and prepares a
ready-to-apply packet for each match. She clicks **Apply** — the agent never
applies on her behalf (see "Why not full auto-apply?" below).

```
fetch (Adzuna, Jooble, ATS feeds, remote boards)
  -> filter (title + Chennai/Remote only)
  -> dedupe (SQLite seen.db)
  -> score (Ollama LLM, keyword fallback if Ollama is down)
  -> tailor (cover letter + resume tweaks + recruiter note)
  -> digest (digests/<today>.md) + apply packets (packets/...)
  -> tracker (job_hunt.db)
```

## Why not full auto-apply?

Fully automated applying was considered and deliberately rejected:

- **LinkedIn / Indeed / Naukri ban it** in their terms. Scrapers and bots
  risk getting her real account restricted — not worth it.
- **CAPTCHAs and bot detection** block most automated form submissions anyway.
- **VP-level roles need a tailored application.** A generic blast gets
  filtered; a specific cover note + tailored resume gets read.
- **Expected salary, notice period, and "why this company"** are personal
  answers no tool should guess.

What *is* automated (about 95% of the work): discovery, filtering, ranking,
tailored cover letter, resume tweaks, pre-filled form answers, recruiter
outreach draft, tracker. Her part: open the packet, paste answers, click
Submit — roughly 30 seconds per job.

## One-time setup

1. **Python 3.10+** — `python --version`
2. **Ollama** — install from https://ollama.com/download, then:
   ```bash
   ollama --version          # need v0.20.2+ for gemma4 (tool-call bug fix)
   ollama pull qwen3:8b      # default model, fast and fits easily
   ```
   On the Acer Predator (RTX 5070, 16 GB RAM) you can go bigger for tailoring:
   `ollama pull gemma3:12b` or `qwen3:14b`, then set
   `ollama_model_tailoring` in `config.json`. Scoring stays on `qwen3:8b`
   (many calls, speed matters). Check https://ollama.com/library for current
   model names.
3. **Dependencies:** `pip install requests`
4. **Free API keys** (optional but recommended — Adzuna is the best India
   source):
   - Adzuna: https://developer.adzuna.com (instant App ID + App Key)
   - Jooble: https://jooble.org/api/about (emailed key)
   Paste them into `config.json` (or set env vars `ADZUNA_APP_ID`,
   `ADZUNA_APP_KEY`, `JOOBLE_API_KEY`).
5. **Employer boards** — add Chennai employers under `"ats"` in `config.json`
   (see "Finding company slugs"). Verify with `python tools/check_ats.py`.
6. **Fix the resume PDF dates:** CitiBank "Jun'20 – Present" → "Jun'20 – 2024"
   (career break since 2024). `profile.md` is already corrected.
7. **Test:** `python job_agent.py --dry-run`, then `python job_agent.py`
   and read `digests/<today>.md`.

## Daily run

```bash
python job_agent.py            # full run (writes digest + packets)
python job_agent.py --open     # also open top apply links
python tracker.py list         # see the pipeline
```

**Linux/macOS (cron):**
```
0 8 * * * cd /path/to/Mom-job-hunt && /usr/bin/python3 job_agent.py >> run.log 2>&1
```

**Windows (Task Scheduler):** Create Basic Task → Daily 8:00 →
Action: Start a program → Program: `python`, Arguments: `job_agent.py`,
Start in: the Mom-job-hunt folder.

Ollama must be running (autostarts after install on Windows/macOS; on Linux:
`systemctl enable --now ollama`).

Optional: enable the email digest in `config.json` (`email_digest.enabled`)
to get the day's digest in her inbox.

## Finding company slugs

Open a company's careers page and read the URL:

| Careers URL | type | slug |
|---|---|---|
| `boards.greenhouse.io/acme` or `job-boards.greenhouse.io/acme` | `greenhouse` | `acme` |
| `jobs.lever.co/acme` | `lever` | `acme` |
| `jobs.ashbyhq.com/acme` | `ashby` | `acme` |
| `jobs.smartrecruiters.com/Acme` | `smartrecruiters` | `Acme` |

Add `{"type": "...", "slug": "..."}` to `"ats"` in `config.json`, then run
`python tools/check_ats.py` to confirm the slug works.

**Big banks (Citi, JPMorgan, etc.)** mostly use Workday/Oracle portals with
no public JSON feed — set job alerts on their careers pages instead, plus
LinkedIn/Naukri alerts (free, emailed). The ATS list is for fintechs, GCCs,
and product companies hiring directly.

## Tracker

```bash
python tracker.py list
python tracker.py status 3 applied
python tracker.py status 3 followup --notes "Emailed recruiter"
python tracker.py export tracker.md
```

Statuses: `new`, `packet_ready`, `applied`, `followup`, `interview`,
`rejected`, `skipped`.

## Tuning

After a few digests, adjust in `config.json`:
- `queries` — search phrases for Adzuna/Jooble
- `title_patterns` / `title_excludes` — which titles count
- `min_score` — raise it if too many weak matches (try 70)
- `top_n` / `tailor_top_n` — how many to show / tailor per day
- `allowed_locations` / `excluded_cities` — the Chennai/Remote rule

## Repo layout

```
job_agent.py      # orchestrator (fetch -> filter -> score -> tailor -> digest)
llm.py            # Ollama client, scoring, tailoring, keyword fallback
tracker.py        # SQLite seen-db + application tracker
autofill.py       # EXPERIMENTAL: pre-fill an ATS form (human clicks Submit)
config.json       # queries, filters, models, API keys, ATS boards
profile.md        # corrected profile (Citi ends 2024)
resume.txt        # resume text the LLM scores against
resume.pdf        # original resume (contains personal info — keep repo private)
sources/          # adzuna.py, jooble.py, ats.py, remote.py
tools/check_ats.py# verify ATS slugs
digests/          # daily markdown digests (gitignored)
packets/          # per-job apply packets (gitignored)
```

## Notes

- `seen.db`/`job_hunt.db` remember scored jobs so each day only shows new
  ones. Delete `job_hunt.db` to start fresh.
- Remotive asks for ≤ 4 calls/day and a credit link back; Arbeitnow asks for
  a link back. Both credits are in the digest footer.
- The agent never invents resume facts. Tailored output must be reviewed
  before sending — the LLM can still get things wrong.
- MCP servers (adzuna-mcp, remotive-mcp-server, etc.) are useful for
  MCP-capable chat clients but are intentionally not used here: small local
  models are unreliable at tool-calling, so fetching is plain Python and
  Ollama is only used for scoring/tailoring.
