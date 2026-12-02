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




## Naukri + LinkedIn + Indeed via Apify

**This is the route to the IT-services giants.** Naukri is where every TCS,
Infosys, Wipro, HCLTech, LTIMindtree and Cognizant Chennai PM role is posted.
The ATS boards never carry them (see `data/portal_only.csv`), so without this
source those companies are invisible to the pipeline.

Apify runs the scraping on their infrastructure. **Her LinkedIn and Naukri
accounts are never touched**, which is why this is safe where scraping those
sites directly is not.

### Actors and real free-plan prices

Each actor's headline ("$0.4/1K jobs") is the **free-plan store price**. The
"from $0.28" in the Pricing box is the volume-discounted Gold tier — **not what
you pay**. Costs below use the free-plan numbers.

| Actor | Free-plan price | 50 results |
|---|---|---|
| `valig/naukri-jobs-scraper` | **$0.4 / 1K** | $0.020 |
| `valig/linkedin-jobs-scraper` | **$0.4 / 1K** | $0.020 |
| `valig/indeed-jobs-scraper` | **$0.1 / 1K** | $0.005 |

Plus an actor-start fee (~$0.02) per run. Three runs per pipeline run ≈ **$0.16
a day → ~31 runs a month** inside the $5 free credit.

### Why these three and not others

- **`cheap_scraper/linkedin-job-scraper`** ($0.70/1k) has excellent `jobTitleInclude`
  filtering that is *not billed*, but it costs 75% more per result. Our own
  `is_relevant()` filters locally for free, so the extra price buys nothing.
  It is also LinkedIn-only despite the "works with n8n/Make/Zapier/Sheets"
  wording — those are output destinations, not job sources.
- **`curious_coder/linkedin-jobs-scraper`** ($1.00/1k) and
  **`misceres/indeed-scraper`** ($3.00/1k) were the first choice and are 2.5×
  and 30× more expensive for the same data.
- **`muhammetakkurtt/naukri-job-scraper`** is $0.80/1k — double, for filters
  this pipeline does not need.
- **`valig/glassdoor-jobs-scraper`** overlaps Indeed's data at 4× the price.

### Setup

**1. Get the token** — https://console.apify.com/settings/integrations
→ *Personal API tokens*. It looks like `apify_api_...`.

**2. Put it in `config.local.json`** (never `config.json` — that file is public):

```json
{ "apify_token": "apify_api_..." }
```

**3. Verify without spending anything:**

```powershell
py tools/test_apify.py
```

It confirms the token, shows your plan and remaining credit, and charges nothing.

**4. One real run to prove the Naukri parser (costs ~$0.02):**

```powershell
py tools/test_apify.py --run
```

This runs a single 5-result Naukri search and prints every parsed field plus
whether each job survives the Chennai filter. If those fields look right, the
whole source is working.

**5. Run the offline self-test (no network, no keys, no spending):**

```powershell
py tools/selftest.py
```

```
57 passed, 0 failed
```

It exercises the Apify run path end-to-end with mocked HTTP, every actor parser,
the free-plan price table, the location filter and the Jooble payload — all the
bugs that have actually shipped. Run it after any change.

**6. Check the budget any time:**

```powershell
py sources/apify_jobs.py
```

### Budget safety

Dollar spend is read back from each run's `usageTotalUsd`, not estimated. A
pre-check skips any run whose projected cost exceeds the remaining budget, so it
cannot hit a hard 402 mid-month. `apify_queries` rotate so all eight searches
get covered rather than the first three running every day.

### Two things worth knowing

**Indeed returns the employer's own apply link.** Its `jobUrl` field resolves to
the company's portal (e.g. `jobs.citi.com`) rather than an Indeed interstitial,
and the parser prefers it — the employer form is the only kind that can ever be
auto-submitted.

**Naukri's output is nested** (`company{}`, `locations[]`, `description{}`,
`salary{}`, epoch-millisecond dates). The parser flattens all of it; that work
is already done and tested.

## Google Jobs via SerpApi — the route to TCS/Infosys/Naukri

SerpApi's Google Jobs engine indexes what Google Jobs indexes: Naukri, LinkedIn,
Indeed, Foundit, and the companies' own career portals. That makes it the only
free-ish route to the portal-only firms in `data/portal_only.csv` (TCS, Infosys,
Wipro, HCLTech, LTIMindtree, Cognizant…) without writing a scraper per portal.

**Free plan: 100 searches/month, 20/hour, no credit card.** Same no-card rule
that ruled out Adzuna — this one passes it.

### The quota is the whole design

100/month is about 3/day. A naive one-search-per-query-per-day run needs ~360
and dies in ten days, so:

| Knob | Default | What it does |
|---|---|---|
| `serpapi_searches_per_run` | 3 | Hard cap per run |
| `serpapi_monthly_budget` | 100 | Stops dead at the limit; raise it if you upgrade |
| `serpapi_hourly_cap` | 20 | Respects the 20/hour throughput limit |
| `serpapi_cache_hours` | 12 | Re-running twice an afternoon costs nothing |

Spend is tracked in `serpapi_usage.json` (gitignored). **Queries rotate by
least-recently-searched**, so all 12 get covered over ~4 days rather than the
first three being hammered every run.

Check your budget any time:

```powershell
py sources/google_jobs.py
```

```
SerpApi budget for 2026-12: 6 of 100 searches used (94 left)
Days of budget remaining at that rate: 31

Next run will search:
  - Project Manager Chennai LTIMindtree
  - Program Manager Chennai HCL
  - Delivery Manager Chennai Cognizant
```

### Setup

1. https://serpapi.com → sign up (email or Google, **no card**)
2. Dashboard → API Key → copy it
3. Put it in `config.local.json`:

```json
{ "serpapi_key": "..." }
```

The direct-apply link is preferred over the aggregator redirect, so a TCS role
gives you `ibegin.tcs.com/job/...` rather than a Naukri interstitial.

## Indian companies: what is reachable and what is not

The Indian IT-services giants are **not on Greenhouse, Lever, Ashby or
Workable**. This was established by probing 93 tokens across TCS, Infosys,
Wipro, HCLTech, LTIMindtree, Tech Mahindra, Mphasis, Persistent, Coforge,
Zensar, Hexaware and the rest:

| Company | Where they actually hire |
|---|---|
| TCS | `ibegin.tcs.com` — custom portal (their Greenhouse board is **UK-only**) |
| Infosys | `career.infosys.com` — custom portal |
| Wipro | `careers.wipro.com` — custom portal |
| HCLTech | Workday — needs browser automation |
| LTIMindtree | SuccessFactors / custom |
| Cognizant, Accenture, Capgemini, Genpact | custom portals |
| Zoho | `careers.zohocorp.com` — custom portal |

None of these expose a free public job API, so **no amount of ATS-board work
will ever surface them**. They are recorded in `data/portal_only.csv` so the
gap is tracked rather than quietly forgotten. They can only be reached through
Jooble keyword search or a browser bot.

### What *is* reachable

`data/indian_boards.csv` holds 57 Indian companies that do publish a public
board. 14 of them are **headquartered in Chennai**:

```
Freshworks  Chargebee  Uniphore  Mad Street Den  Tiger Analytics
LatentView Analytics  Yubi  CredAvenue  Facilio  Paperflite
Agnikul Cosmos  Waycool  Crayon Data  Intellect Design Arena
```

Load them:

```bash
python tools/add_indian_boards.py --chennai            # preview
python tools/add_indian_boards.py --chennai --write    # add to config.json
python tools/add_indian_boards.py --write              # all 57
```

Each board is reachability-checked before it is written. Slugs come from
`career-ops-india`'s curated 150-company list.

## Secrets

Never put API keys in `config.json` — it is tracked in a public repo and
history is permanent. Keys go in `config.local.json` (gitignored) or env vars.
`python settings.py` prints the source of every key; `tools/check_secrets.py`
blocks committing one.

## Applying: what is automated, and what stays human

The old README said "full auto-apply was rejected". That was half right. The
half it got wrong is the half that matters: **employer ATS forms are not
LinkedIn.** Nobody gets banned for submitting a Greenhouse application.

| Channel | Behaviour | Why |
|---|---|---|
| **Greenhouse, Lever, Ashby, Workable, SmartRecruiters** | `autofill.py --submit` submits for you (score >= 80, capped) | Public forms, stable DOM, no bot detection, no account at risk |
| **Workday** (Citi, JPMorgan, most banks) | manual | Account creation + email OTP *per company* — not worth automating |
| **LinkedIn / Naukri / Indeed** | manual, packet pre-filled | ToS forbid automation; a flagged account is a real loss for her |
| **Everything else** | `autofill.py --dry-run` fills the form, she clicks Submit | Unknown DOM — a human eye is cheaper than a broken submit |

What that means in practice: ~40-60% of her funnel can be submitted without
her touching it, the rest arrives pre-filled and takes ~30 seconds.

Why it is not *unattended* by default: expected salary, notice period, and
"why this company" are personal answers, and a wrong auto-answer on a VP role
does more damage than a day's delay. So the default is `--dry-run`, and
`--submit` is opt-in per run behind a config flag.

### Per-ATS quirks this handles

Learned from AIHawk's plugin notes (MIT), which encode many real trial runs.
These are the fields that do *not* behave like a normal form:

| ATS | The trap |
|---|---|
| Greenhouse | `#resume` is hidden by CSS and refuses a direct upload — you must click `[aria-labelledby='upload-label-resume'] button` first |
| Lever | Upload the CV **first**; Lever may autofill and overwrite answers typed before it. "Success!" after upload ≠ application sent |
| Workable | Two file inputs; the one that accepts the file is `#description_input_<id>`, not `#input_files_input_<id>` |
| Ashby | The first file input is a decoy "Autofill from resume"; the real one is `#_systemfield_resume` |
| SmartRecruiters | Multi-step, inside a shadow root — "Next" until the last step |

Cookie banners (Workable's "Cookie Consent", SmartRecruiters' OneTrust) are
dismissed before any clicking, because a banner eats the click.

### Submission is three states, not two

`submitted` / `rejected` / `unknown`. A form still showing with no error is
**unknown**, not a failure — a send can take seconds to leave the page, and
retrying an unknown risks a double application. Only validation errors and
explicit failure messages count as rejected.

### Applying: the commands

```bash
python autofill.py --list                        # packets ready to apply
python autofill.py --id 3 --dry-run              # fill one, screenshot, leave open
python autofill.py --submit --max 3 --min-score 80   # submit up to 3
python resume_pdf.py packets/<dir>               # rebuild just the resume PDF
python autofill.py --id 3 --dry-run --rebuild-pdf    # force a fresh PDF in dry-run
```

A dry run no longer rebuilds `resume.pdf` — it used to overwrite a hand-edited
copy in the packet every pass. It is now regenerated only when the file is
missing or about to be uploaded, or when you pass `--rebuild-pdf`.

`--list` shows the ATS each job came from and flags anything that is not
auto-submittable, so you can see why a row is not queued.

Every attempt writes a full-page screenshot and a JSON record to
`audit/<date>/`. Read those before you trust `--submit`.

**Answering free-text questions:** with an LLM configured, `llm.answer_questions`
drafts `why_company`, `why_role`, `about_you` and a career-gap sentence from the
JD, and they are routed to the matching boxes. Blank answers are left blank —
the cover letter is never pasted into a "why do you want to work here" box as a
stand-in. Answers are cached per packet in `answers_resolved.json` so a retry
does not spend another API call; delete that file to force a rewrite.

**Guardrails that are actually enforced in code:**

- `auto_apply.enabled` must be `true` in `config.json` or `--submit` refuses to run
- `auto_apply.kill_switch: true` stops all submission instantly
- `--submit` refuses any job whose form still has empty required fields
  (it reports the labels instead of submitting a broken application)
- `submit_daily_cap` and `max_per_run` bound the blast radius
- jobs already marked `applied` are never queued again (dedupe is on
  title+company+city, so a role seen on both Adzuna and Greenhouse is one job)
- the queue is filtered by `auto_apply.sources` *before* `max_per_run` is
  applied, so non-ATS rows cannot consume a submission slot
- success is confirmed by the ATS's own confirmation wording, never by a URL
  change — forms redirect back with validation errors all the time
- a persistent Chrome profile (`--disable-blink-features=AutomationControlled`,
  real cookies) so runs do not look like a fresh bot every morning

**Rollout, in order — do not skip step 2:**

1. `python job_agent.py` — confirm `packets/*/tailored_resume.txt` has content
   and `packets/*/resume.pdf` exists
2. `python autofill.py --dry-run --max 10` — read all 10 screenshots. Fix
   labels/selects that missed before going further
3. Only when fills look clean: set `auto_apply.enabled: true`, then
   `--submit --max 3` daily for a week
4. Raise `max_per_run` and `submit_daily_cap` after a clean week

### What each packet contains

```
job.json            score, fit reasons, gaps, url
cover_letter.txt    tailored, specific to the JD
tailored_resume.txt full resume re-emphasised for this role
resume.pdf          the ATS-uploadable version (dates normalised to 2024)
interview_prep.txt  likely questions + STAR talking points from her history
outreach_note.txt   short LinkedIn message to a recruiter
followup_email.txt  ready to send if no reply in 7 days
answers.json        pre-filled form answers (paste-ready block)
checklist.md        the exact steps, including marking it applied
```

## LLM providers: Gemini (free) + Ollama (local)

`llm_provider: "auto"` (default) tries in order:

1. **Gemini** — free AI Studio key, best quality, zero local setup.
   Get one at https://aistudio.google.com/apikey, paste into `gemini_api_key`
   (or env `GEMINI_API_KEY`). Default model `gemini-2.5-flash` — the free
   tier (~1,500 req/day) is far more than the ~35 calls/day this agent makes.
2. **Ollama** — local, private, offline-capable. Install from
   https://ollama.com/download, then pull one model:

   ```
   ollama pull gemma4:12b      # 7.7-8.0GB, 256K context — the pick
   ```

   **Why this one, for a 12GB card (RTX 5070) and 16GB of system RAM:**

   | Model | Download | Fits 12GB? | Notes |
   |---|---|---|---|
   | **gemma4:12b** | **7.7–8.0GB** | **Yes, comfortably** | Current generation, 256K context, strong instruction following |
   | gemma4:12b-it-qat | 7.2GB | Yes | Quantisation-aware version, slightly smaller |
   | qwen3.5:9b | 6.6–7.6GB | Yes | Faster; 256K context; hybrid thinking |
   | qwen3:14b | ~9GB | Yes, tight | Previous generation; leaves little room for context |
   | gemma4:26b | 16–19GB | **No** | Spills to CPU → single-digit tok/s |
   | qwen3.5:27b | 17–20GB | **No** | Same trap |

   The 12B is the sweet spot: newer than qwen3:14b, smaller, and with far more
   headroom for the KV cache. Anything at 16GB+ *almost* fits and Ollama will
   silently split it across GPU and CPU — which is slower than a smaller model
   that fits entirely.

   After installing, run `ollama ps` after a run: it should say `100% GPU`.
   If it says anything else, pick a smaller model or lower `ollama_num_ctx`.

   **Tuning knobs** in `config.json`:
   - `ollama_num_ctx` (8192) — Ollama's default context is small; resume + JD +
     output exceeds it and gets truncated silently
   - `ollama_think` (false) — Qwen3/Gemma4 can "think" before answering, which
     for "score this job 1-100" just adds seconds. Set `true` if you want it
   - `ollama_temperature` (0.2) — repeatable scores, not creative ones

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

**Email setup:** any SMTP account can be the sender (e.g. your Gmail with an
app password: Google Account → Security → App passwords), mom's Yahoo as
recipient. Set `email_digest.enabled: true` in `config.json`, but **the password
itself goes in the gitignored `config.local.json`** as `"smtp_password"`.
`config.json` is public, so a password placed there is permanent.

Test it without running the pipeline:

```powershell
py tools/test_email.py --sample   # a real digest with three fake jobs
```

Every role carries **I applied** / **Not for me** buttons — `mailto:` replies
with a pre-filled subject. `py tools/inbox.py --apply` reads them and updates
the tracker, so she never has to touch a terminal.

## Quality control on generated material

A prompt that says "never invent facts" is a request, not a guarantee. Every
packet is checked against `facts.json` — a hand-verified sheet from
`resume.txt` — before she sees it.

```powershell
py quality.py packets/<dir>       # one packet
py quality.py --all               # every packet
```

It flags invented skills and employers, a tailored resume that dropped real
jobs, career-break language that diminishes her, placeholder output, and a
cover letter that never names the company. A failing packet is marked
`qc_failed` and the email says **"needs a check"** rather than presenting it as
ready.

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
3. **Dependencies:** `pip install -r requirements.txt` then
   `playwright install chromium` (only needed for `autofill.py`)
4. **Free API key** (optional but recommended — Adzuna is the best India
   source):
   - Jooble: https://jooble.org/api/about (emailed key, **100 requests/day**)
   - Adzuna is **not used**: it requires a credit card beyond a 25-call trial.
     `sources/adzuna.py` is kept as documentation in case that changes.
   Paste it into **`config.local.json`**, not `config.json`:

   ```json
   { "jooble_api_key": "...", "gemini_api_key": "..." }
   ```

   `config.local.json` is gitignored. `config.json` is committed, so keys in it
   would be published permanently. Env vars also work
   (`JOOBLE_API_KEY`, `GEMINI_API_KEY`) and take precedence.

   Loading order is `config.json` < `config.local.json` < environment, handled
   by `settings.py`. Run `python settings.py` to see where each key comes from.
   `python tools/install_hooks.py` installs a pre-commit hook that blocks any
   commit containing a real key.

   Because of the 100/day cap, Jooble queries are **batched** — one call per
   `jooble_max_calls_per_run` (default 2) instead of one per query. Eight
   queries at one call each would burn the whole quota in 12 runs.
5. **Employer boards** — add Chennai employers under `"ats"` in `config.json`
   (see "Finding company slugs"). Verify with `python tools/check_ats.py`.
6. **Resume dates:** `resume.txt` and `profile.md` already say Citi ends 2024.
   The original `resume.pdf` still says "Jun'20 – Present" — generated PDFs
   normalise this automatically (`career_end_year` in config), but if you send
   the original file anywhere, fix it first.
7. **Salary band:** set `auto_apply.expected_salary` once you have asked her.
   Until then salary fields are left blank and reported as missing, rather than
   guessed.
8. **Test:** `python job_agent.py --dry-run`, then `python job_agent.py`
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

## Where the real Chennai roles actually are

Worth knowing before you spend a weekend adding companies. I classified every
career URL in a public Chennai company directory (170+ employers, 519 links):

| Platform | Links | Usable by this tool? |
|---|---|---|
| Company's own careers page | 247 | No — scrape only |
| LinkedIn | 184 | No — ToS |
| Workday | 28 | No — account + email OTP per company |
| Taleo / Oracle | 9 | No |
| **Greenhouse** | **7** | **Yes** |
| SmartRecruiters | 2 | Yes |
| Lever | 1 | Yes |
| Jobvite, Amazon, Eightfold, iCIMS | 9 | No |

**Only ~2% of Chennai employers expose a free job API.** The big banks and IT
majors run Workday or their own portals. So a "50 ATS employers" list will not
fill up with Chennai jobs no matter how long it is — the coverage simply isn't
there on those platforms.

That's why `config.json` ships with 9 *verified* Chennai boards instead of 50
guessed ones, and why the Indian job boards below matter more than ATS feeds
for local volume.

### Check any list before trusting it

```bash
# saved CSV from a public board list (columns: company,ats,slug)
python tools/pick_boards.py --csv boards.csv

# what are the boards already in config.json actually posting?
python tools/pick_boards.py --config

# add whatever qualifies straight into config.json
python tools/pick_boards.py --csv boards.csv --write
```

It queries each board's public API, counts roles in Chennai/India, filters by
title regex, and prints only the boards that would actually give mom something.
Much better than adding 50 slugs and finding out later that 48 of them only
hire in San Francisco.

## Indian job boards, and the one repo worth reading

The best-maintained starting point for Indian job-board automation is
[`Ashish94312/job-apply-bots`](https://github.com/Ashish94312/job-apply-bots)
(MIT) — separate Playwright bots for **Instahyre, Cutshort, Hirist, Wellfound
and LinkedIn**, with per-run/daily caps, `--dry-run`/`--confirm` modes, a
screenshot when it can't answer a screening question, and an applied-history so
it never double-applies. It handles the login problem properly: Instahyre and
Wellfound take email/password, while Cutshort, Hirist and LinkedIn need Google
sign-in or OTP, so it opens a real Chrome window once for you and reuses that
session.

Hirist in particular is worth a look — it's India-focused and the bot builds
search URLs itself (`hirist.tech/search/<keyword>?minexp=..&maxexp=..`).

Practical note: these boards search by *keyword and experience*, not city, so
you steer location with a "are you based in Chennai?" screening answer plus the
existing location filter.

### The bridge: `indian_boards.py`

Run both tools rather than merging them — their bots are tested against live
sites, ours is not, and rewriting them here would be strictly worse. The bridge
supplies the half they lack: the Chennai filter and a single source of truth for
screening answers.

```bash
git clone https://github.com/Ashish94312/job-apply-bots ../job-apply-bots

python indian_boards.py --answers         # screening answers derived from our config
python indian_boards.py --write-configs   # push keywords + answers into their config.yaml
python indian_boards.py --status          # what have the bots applied to?
python indian_boards.py --run hirist --dry-run
python indian_boards.py --import-applied  # mirror their applications into job_hunt.db
```

`--import-applied` is the important one: it reads their SQLite history and marks
those jobs `applied` in our tracker, so the main pipeline never re-suggests or
re-applies to something a bot already sent. It only mirrors `applied` and
`already_applied` — `skipped` and `needs_manual` stay out.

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
autofill.py       # ATS form filler/submitter (Playwright); --dry-run by default
answers.py        # answer bank + label->field matching for ATS forms
resume_pdf.py     # ATS-safe resume PDF, normalises stale "Present" dates
config.json       # queries, filters, models, API keys, ATS boards, watchlist
profile.md        # corrected profile (Citi ends 2024)
resume.txt        # resume text the LLM scores against
resume.pdf        # original resume (contains personal info — keep repo private)
sources/          # adzuna.py, jooble.py, ats.py, remote.py
tools/check_ats.py# verify ATS slugs
docs/             # GitHub Pages site (generated, committed by the agent)
audit/            # screenshots + JSON log per apply attempt (gitignored)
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
- `expected_salary` is deliberately never guessed. It is the one answer worth
  getting from her directly; a wrong number anchors the whole negotiation.
- MCP servers (adzuna-mcp, remotive-mcp-server, etc.) are useful for
  MCP-capable chat clients but are intentionally not used here: small local
  models are unreliable at tool-calling, so fetching is plain Python and
  the LLM is only used for scoring/tailoring.
