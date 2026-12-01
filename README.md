# Mom-job-hunt — daily job-match agent for Sangeetha Selvam

Finds Program/Delivery Manager roles in **Chennai or Remote (India)**, scores
them against her resume with an LLM, and prepares a ready-to-apply packet for
each match. She clicks **Apply** — the agent never applies on her behalf
(see "Why not full auto-apply?" below).

```
fetch (Adzuna, Jooble, ATS feeds, remote boards)
  -> filter (title + Chennai/Remote only) + cross-source dedupe
  -> score (Gemini -> Ollama -> keyword, throttled + daily-capped)
  -> tailor (cover letter, tailored resume, interview prep, outreach note)
  -> digest (digests/<today>.md) + apply packets (packets/...)
  -> tracker (job_hunt.db) + GitHub Pages (docs/) + weekly email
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
tailored cover letter, tailored resume, interview prep, pre-filled form
answers, recruiter outreach draft, follow-up draft, tracker. Her part: open
the packet, paste answers, click Submit — roughly 30 seconds per job.

## LLM providers: Gemini (free) + Ollama (local)

`llm_provider: "auto"` (default) tries in order:

1. **Gemini** — free AI Studio key, best quality, zero local setup.
   Get one at https://aistudio.google.com/apikey, paste into `gemini_api_key`
   (or env `GEMINI_API_KEY`). Default model `gemini-2.5-flash` — the free
   tier (~1,500 req/day) is far more than the ~35 calls/day this agent makes.
2. **Ollama** — local, private, offline-capable. Install from
   https://ollama.com/download, then `ollama pull qwen3:8b` (needs Ollama
   v0.20.2+ for gemma4). On the Acer Predator (RTX 5070, 16 GB RAM) you can
   use `gemma3:12b`/`qwen3:14b` for tailoring via `ollama_model_tailoring`.
3. **Keyword scoring** — always works, no LLM needed.

**Rate-limit safety:** calls are throttled (`llm_delay_seconds`) and capped
(`max_llm_calls_per_day`, default 60). If Gemini ever 429s or fails, the
agent automatically falls back to Ollama/keyword for that job — the run
never breaks. If quality disappoints after a week, flip scoring to Ollama
with one config change (`llm_provider: "ollama"`).

**Privacy note:** with Gemini, the resume + job descriptions leave the
laptop. The agent strips her phone/email before any cloud call
(`sanitize_resume`), but experience details still go to Google (free-tier
terms allow review). If that matters, set `llm_provider: "ollama"` and
everything stays local.

## How mom gets the digest

Two channels, both free:

| Channel | Cadence | What she gets |
|---|---|---|
| **Weekly email** | Every Monday (configurable) | Top matches of the week + follow-up reminders, at sangeet05@yahoo.com |
| **GitHub Pages** | Updated after every run | Phone-friendly page she can open anytime — latest digest + archive |

**Email setup:** use any SMTP account as sender (e.g. your Gmail with an app
password: Google Account → Security → App passwords), mom's Yahoo as
recipient. Set `email_digest.enabled: true` in `config.json`.

**Pages setup:** repo Settings → Pages → source: `docs/` on the branch you
push. The agent regenerates `docs/` and pushes it after each run
(`pages.enabled: true`). The cron job needs git push access on the laptop.

> **Privacy warning:** GitHub Pages requires a **public** repo (free tier).
> That exposes `config.json` and `resume.pdf` (phone/email). Either accept
> that, or keep the repo private and use Pages only with a Pro account —
> or publish `docs/` to a separate public repo. The digests themselves
> contain no personal data.

Honest flow: the phone is for **triage** (see what's new, tap through to the
role). **Applying still happens on the laptop** — forms, resume upload, and
salary entry are painful on a phone, and the packets live there.

## One-time setup

1. **Python 3.10+** — `python --version`
2. **LLM:** Gemini key (above) *or* Ollama + `ollama pull qwen3:8b`
3. **Dependencies:** `pip install requests`
4. **Free API keys** (optional but recommended — Adzuna is the best India
   source):
   - Adzuna: https://developer.adzuna.com (instant App ID + App Key)
   - Jooble: https://jooble.org/api/about (emailed key)
   Paste them into `config.json` (or env vars `ADZUNA_APP_ID`,
   `ADZUNA_APP_KEY`, `JOOBLE_API_KEY`).
5. **Employer boards** — add Chennai employers under `"ats"` in `config.json`
   (see "Finding company slugs"). Verify with `python tools/check_ats.py`.
6. **Fix the resume PDF dates:** CitiBank "Jun'20 – Present" → "Jun'20 – 2024"
   (career break since 2024). `profile.md` is already corrected.
7. **Test:** `python job_agent.py --dry-run`, then `python job_agent.py`
   and read `digests/<today>.md`.

## Daily run

```bash
python job_agent.py            # full run (digest + packets + Pages + weekly email)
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

The agent runs daily (fresh Pages + new matches caught early); the email
only sends on the configured weekday. The LLM must be reachable (Gemini
needs internet; Ollama must be running — it autostarts after install on
Windows/macOS; on Linux: `systemctl enable --now ollama`).

## Finding company slugs

Open a company's careers page and read the URL:

| Careers URL | type | slug |
|---|---|---|
| `boards.greenhouse.io/acme` or `job-boards.greenhouse.io/acme` | `greenhouse` | `acme` |
| `jobs.lever.co/acme` | `lever` | `acme` |
| `jobs.ashbyhq.com/acme` | `ashby` | `acme` |
| `jobs.smartrecruiters.com/Acme` | `smartrecruiters` | `Acme` |
| `apply.workable.com/acme` | `workable` | `acme` |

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
`rejected`, `skipped`. Applied jobs older than 7 days automatically appear
in the digest's **Follow up** section and the weekly email.

## Tuning

After a few digests, adjust in `config.json`:
- `queries` — search phrases for Adzuna/Jooble
- `title_patterns` / `title_excludes` — which titles count
- `min_score` — raise it if too many weak matches (try 70)
- `top_n` / `tailor_top_n` — how many to show / tailor per day
- `watchlist` — target companies get a +10 score boost
- `allowed_locations` / `excluded_cities` — the Chennai/Remote rule
- `max_llm_calls_per_day` / `llm_delay_seconds` — Gemini rate-limit safety

## Repo layout

```
job_agent.py      # orchestrator (fetch -> filter -> score -> tailor -> digest)
llm.py            # Gemini/Ollama clients, scoring, tailoring, keyword fallback
notify.py         # weekly email delivery
pages.py          # digest -> static HTML for GitHub Pages
tracker.py        # SQLite seen-db + application tracker
autofill.py       # EXPERIMENTAL: pre-fill an ATS form (human clicks Submit)
config.json       # queries, filters, models, API keys, ATS boards, watchlist
profile.md        # corrected profile (Citi ends 2024)
resume.txt        # resume text the LLM scores against
resume.pdf        # original resume (contains personal info — keep repo private)
sources/          # adzuna.py, jooble.py, ats.py, remote.py
tools/check_ats.py# verify ATS slugs
docs/             # GitHub Pages site (generated, committed by the agent)
digests/          # daily markdown digests (gitignored)
packets/          # per-job apply packets (gitignored)
```

## Notes

- `job_hunt.db` remembers scored jobs so each day only shows new ones.
  Delete it to start fresh.
- Remotive asks for ≤ 4 calls/day and a credit link back; Arbeitnow asks for
  a link back. Both credits are in the digest footer.
- The agent never invents resume facts. Tailored output must be reviewed
  before sending — the LLM can still get things wrong.
- MCP servers (adzuna-mcp, remotive-mcp-server, etc.) are useful for
  MCP-capable chat clients but are intentionally not used here: small local
  models are unreliable at tool-calling, so fetching is plain Python and
  the LLM is only used for scoring/tailoring.
