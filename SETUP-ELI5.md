# Setup, explained like you're five

No jargon. Follow in order. If a step fails, stop and read the "If it breaks"
line under it — most problems are one specific thing.

**What you're building:** a program on your laptop that wakes up every morning,
looks for Chennai/remote Program-Manager jobs, reads each one, scores how well
it fits mom's resume, writes her a cover letter, and puts everything on a web
page she can check on her phone.

Time: about 30 minutes, mostly waiting for downloads.

---

## Step 0 — What you need before starting

- The laptop (Acer Predator). Everything runs there.
- Internet.
- About 2 GB free disk.

You do **not** need: a paid API, a domain name, a server, or a credit card.

---

## Step 1 — Get the code onto the laptop

Open a terminal (Windows: "Command Prompt" or "PowerShell"; Mac: "Terminal").

```bash
git clone https://github.com/ArmyStay/Mom-job-hunt.git
cd Mom-job-hunt
```

**If it breaks:** "git is not recognized" → install Git from
https://git-scm.com/downloads, close the terminal, open it again.

---

## Step 2 — Check Python is there

```bash
python --version
```

You want **3.10 or higher**. "Python 3.12.4" is perfect.

**If it breaks:** "not recognized" or a version below 3.10 → install from
https://python.org/downloads. **On Windows, tick "Add Python to PATH" on the
first screen** — skipping that tickbox is the #1 cause of pain later.

---

## Step 3 — Install the two libraries

```bash
pip install requests reportlab
```

That's it for now. `playwright` (the auto-apply part) is a later step — it's a
big download, and you don't need it to see jobs.

(`requirements.txt` also lists `playwright`, but installing it now just makes
this step slower. Step 13 covers it.)

**If it breaks:** "pip is not recognized" → try `pip install --user requests reportlab`,
or `python -m pip install requests reportlab`.

---

## Step 4 — Get a free Google AI key (this does the reading)

This is what reads job descriptions and writes the cover letters.

1. Go to https://aistudio.google.com/apikey
2. Sign in with any Google account.
3. Click **Create API key** → copy the string (looks like `AIza...`).
4. Keep it in a notepad for 2 minutes.

**Cost:** zero. The free tier gives ~1,500 uses a day. This program uses about
35. You will not hit the limit.

**Privacy, plainly:** when it reads a job, it sends mom's resume (minus her
phone and email, which are stripped out first) to Google. If that's not okay,
skip to Step 15 — there's a fully-offline option.

---

## Step 5 — Optional: get a Jooble key (more jobs)

Adzuna is **not** used by this program. It now requires a credit card before
it will serve more than a 25-call trial, so it is switched off. Ignore any
older guide that tells you to sign up there.

**Jooble** (optional, extra coverage):
1. https://jooble.org/api/about → fill the short form
2. The key arrives by email (may take an hour)

**Important — the limit:** the free tier is **100 requests per day**. The
program batches its searches into 2 calls per run, so a daily run uses ~60 a
month. You have plenty of room, but don't run it in a tight loop.

You can skip Jooble entirely. The program simply uses fewer sources — the
company job boards and the remote boards still work.

---

## Step 6 — Put the keys in the right file (this part matters)

**Do not put keys in `config.json`.** That file is uploaded to GitHub. Anyone
can read it, and once a key is pushed it stays in the history even if you
delete it later. Keys go in a second file that is never uploaded:

Create a file called **`config.local.json`** next to `config.json` and put this
in it:

```json
{
  "gemini_api_key": "paste-here",
  "jooble_api_key": "paste-here"
}
```

Only include the keys you actually have. Save it.

**Why this file:** `config.local.json` is listed in `.gitignore`, which tells
git to pretend it doesn't exist. It never leaves your laptop.

**Check it worked:**

```powershell
python settings.py
```

You should see:

```
  gemini_api_key       set                        config.local.json
  jooble_api_key       set                        config.local.json
config.local.json gitignored: yes
```

If you see **`config.json — MOVE THIS OUT`**, a key is in the wrong file. Move
it to `config.local.json` and blank it in `config.json`.

**There is a safety net:** a commit hook blocks any commit containing a real
key. If you ever try, it stops and tells you which file. Install it once per
clone:

```powershell
python tools/install_hooks.py
```

**Careful with the JSON:** keep the quotes and the commas. No trailing comma
after the last entry. If the program says "Expecting ',' delimiter" or
"not valid JSON", that's the cause.

---

## Step 7 — The resume date fix (2 minutes, do not skip)

Mom's original resume PDF says she's **still at CitiBank**. She left in 2024.
If that goes out on an application, it looks careless — or worse, dishonest.

Two places:

- `resume.txt` and `profile.md` — **already correct** (Jun 2020 – 2024). Nothing to do.
- `resume.pdf` — **still wrong.** Open it in Word/Google Docs, change
  "Jun'20 – Present" to "Jun'20 – 2024", save as PDF, replace the file.

Anything the program generates later is auto-corrected. This step is only about
the original file, in case you email it to someone directly.

**While you're here:** add one line under her summary explaining the break —
"Career break 2024–present for family responsibilities; actively returning to
program management." A gap looks bad only when it's unexplained.

---

## Step 8 — First run (dry run — looks, doesn't touch anything)

```bash
python job_agent.py --dry-run
```

You'll see lines like:

```
[jooble] fetched 42 raw listings (2 API call(s))
Fetched 180 raw listings.
31 passed title/location filter (after dedupe).
27 are new (not seen before).
  - Delivery Manager @ Standard Chartered (Chennai, Tamil Nadu) [workable]
```

That's a list of jobs it found. It hasn't called the AI yet, hasn't written
anything. Just proving the plumbing works.

**If it breaks:**
- `[jooble] skipped: no API key` → Step 6, the key isn't in `config.local.json`.
- `ModuleNotFoundError: requests` → Step 3.
- Nothing found, no errors → your filters may be too narrow. That's Step 11.

---

## Step 9 — Real run

```bash
python job_agent.py
```

This one takes 2–5 minutes (it's calling the AI for each job). When it finishes:

- `digests/<today>.md` — the list, in plain text
- `packets/<date>_<company>_<role>/` — one folder per job, containing:
  - `cover_letter.txt`
  - `tailored_resume.txt`
  - `resume.pdf` ← upload this one
  - `interview_prep.txt`
  - `checklist.md` ← read this first

Open a packet and read the cover letter. **Read it properly.** The AI is told
never to invent experience, but it can still phrase something oddly. If a
letter sounds wrong, tell me and I'll tighten the prompt.

**If it breaks:**
- `provider: keyword` in the log → the Gemini key isn't working. Check Step 6,
  or check you didn't paste a space in front of it.
- Rate-limit messages → it retries automatically and falls back. A few are fine.

---

## Step 10 — Let it run itself every morning

**Windows:** press Win, type "Task Scheduler", open it.
1. Right panel → **Create Basic Task**
2. Name: `Job hunt` → Next
3. **Daily**, 8:00 AM → Next
4. **Start a program** → Next
5. Program/script: `python`
   Add arguments: `job_agent.py`
   Start in: the full path to your `Mom-job-hunt` folder (e.g.
   `C:\Users\You\Mom-job-hunt`)
6. Finish.

**Mac/Linux:** run `crontab -e` and add one line:

```
0 8 * * * cd /full/path/to/Mom-job-hunt && /usr/bin/python3 job_agent.py >> run.log 2>&1
```

**To test it worked:** leave the laptop on overnight, then check that
`digests/` has a new file the next morning.

**Important:** the laptop must be **on and awake** at 8 AM. A closed laptop runs
nothing. Set it to wake on schedule, or just run it manually when you use the
computer — it takes 3 minutes.

---

## Step 11 — Making it find *better* jobs (the tuning loop)

Do this once a week for the first month. This is the part that actually decides
whether the tool is useful.

Open `config.json`:

**Too many bad matches?** Raise the bar:
```json
"min_score": 60   →   "min_score": 70
```

**Not enough results?** Add search phrases:
```json
"queries": [
  "Program Manager Chennai",
  "Delivery Manager Chennai",
  "Head of Delivery Chennai",
  "Transformation Program Manager Chennai"
]
```

**A company she'd love to work at?** Add it, and it gets a score bonus:
```json
"watchlist": ["citi", "jpmorgan", "zoho", "freshworks"]
```

**A job she'd never take?** Add the title fragment to `title_excludes`:
```json
"title_excludes": ["intern", "trainee", "fresher", "junior", "night shift"]
```

After changing anything, just run `python job_agent.py` again.

---

## Step 12 — Getting it onto her phone (GitHub Pages)

Right now the page only exists on the laptop. This step puts it on the internet
so she can check it anywhere.

1. Make sure you've pushed your changes to GitHub.
2. On GitHub → your repo → **Settings** → **Pages**
3. Under "Source", pick **Deploy from a branch**
4. Branch: `main`, folder: `/docs` → **Save**
5. Wait ~2 minutes. The URL appears at the top:
   `https://armystay.github.io/Mom-job-hunt/`
6. Send that link to mom. Tell her to bookmark it.

Then turn on auto-publishing so it updates itself. In `config.json`:

```json
"pages": { "enabled": true }
```

Now every run regenerates the page and pushes it.

**Think about this before you do it:** free GitHub Pages needs a **public**
repo. Public means anyone can see `resume.pdf`, `config.json`, and mom's phone
number. The *generated page* has no personal data in it — but the repo does.

Your options, honestly ranked:
1. **Keep the repo private** and skip Pages. Email her a weekly summary instead
   (Step 14). Free, private, zero risk.
2. **Public repo, but delete `resume.pdf` from it first** and keep the resume
   only on your laptop. The code and sample config are harmless.
3. **Pay for GitHub Pro** (~$4/mo) → Pages works on a private repo.
4. Publish only `docs/` to a separate public repo. Most work, cleanest result.

My recommendation: option 1 or 2. Nobody needs her phone number in a git repo.

---

## Step 13 — Auto-applying (optional, and be careful)

This is the part that fills application forms for her. It can genuinely submit
on Greenhouse / Lever / Workable / Ashby / SmartRecruiters pages.

It does **not** touch LinkedIn, Naukri, or Indeed — those ban automation, and
getting her real profile flagged would be far worse than applying slowly.

**Install the browser tool:**

```bash
pip install playwright
playwright install chromium
```

That download is ~150 MB. One time only.

**Then look before you leap:**

```bash
python autofill.py --list
python autofill.py --dry-run --max 5
```

`--dry-run` fills the form but **never clicks Submit**. It saves a screenshot
to `audit/<today>/` for every job. **Open those screenshots.** Check that:

- the resume went into the resume box
- name, phone, email are right
- the cover letter is in the cover-letter box, not the "why us?" box
- nothing says "Yes, I require sponsorship"

Do 10 of those. Read all 10 screenshots. Only then:

1. Set `"enabled": true` inside `auto_apply` in `config.json`
2. Run `python autofill.py --submit --max 3`

Start at 3 per day. Increase only after a week with no mistakes.

**Emergency stop:** set `"kill_switch": true` inside `auto_apply` in
`config.json`. Nothing will submit, even if you pass `--submit`. It's a config
value, not a command-line flag — edit the file, save, done.

**One thing that will block you:** expected salary. It's deliberately blank.
Ask mom what she wants, then fill it once:

```json
"expected_salary": "Negotiable, ₹45–55 LPA"
```

Until you do, any form with a mandatory salary field will stop and tell you
which field is missing — instead of making up a number.

---

## Step 14 — The daily email

This is how she actually hears about a job. The agent emails her whenever it
finds something above the score threshold — daily by default, not weekly.

**⚠️ The password does NOT go in `config.json`.** That file is committed to a
public GitHub repo, so anything in it is public forever, even if a later commit
deletes the line. The password goes in `config.local.json`, which is gitignored.

### 1. Get a Gmail App Password

1. Google Account → Security → turn on **2-Step Verification** (required)
2. Search "App passwords" → create one for "Mail"
3. Copy the 16-character code

Your normal Gmail password will **not** work. That is deliberate on Google's
side.

### 2. Put the password in `config.local.json`

Create this file in the repo root (it is gitignored — check with
`py settings.py`):

```json
{
  "smtp_password": "the 16 character app password"
}
```

### 3. Fill in the sender in `config.json`

```json
"email_digest": {
  "enabled": true,
  "frequency": "daily",
  "username": "your.name@gmail.com",
  "to": "sangeet05@yahoo.com",
  "reply_to": "your.name@gmail.com",
  "smtp_host": "smtp.gmail.com",
  "smtp_port": 587,
  "imap_host": "imap.gmail.com",
  "imap_port": 993
}
```

`reply_to` is where her one-tap replies come back. Leave `password` empty.

### 4. Test it — without running the pipeline

```powershell
py tools/test_email.py            # check the settings, sends nothing
py tools/test_email.py --send     # send one plain test
py tools/test_email.py --sample   # send a full sample digest
```

`--sample` is the one to use: it gives you a real digest with three fake jobs
so you can see exactly what she will get, and try the buttons.

If it lands in spam, mark it "not spam" once. Gmail learns.

### 5. The one-tap replies

Every role in the email has **I applied** and **Not for me** buttons. Tapping
one opens a reply with the subject already filled in (`APPLIED 42`). She just
sends it.

Next run, the agent reads those replies:

```powershell
py tools/inbox.py            # show what would change
py tools/inbox.py --apply    # actually update the tracker
```

Only mail from addresses in `reply_to` / `to` / `username` is trusted, so
nobody else can mark her applications.

`job_agent.py` runs this automatically at the end of each pipeline run, so in
practice she never has to.

---

## Step 15 — Don't want to send her resume to Google? Fully offline

1. Install Ollama: https://ollama.com/download
2. In a terminal: `ollama pull gemma4:12b` (about 8 GB download)
3. In `config.json`: `"llm_provider": "ollama"`

Now nothing leaves the laptop. It's slower per job (10–20s instead of 2s) and
the writing is a bit blunter, but it's private and free forever.

**Why the 12B and not something bigger.** Your card has 12 GB of VRAM. A
12B model at ~8 GB fits fully on the card with room left for the conversation
memory. The tempting 26B/27B models are 16–20 GB — they *almost* fit, so Ollama
quietly splits them between the graphics card and regular RAM, and you get
single-digit tokens per second. That looks like "Ollama is broken" but it's
just the wrong model for the card.

After your first run, check:

```bash
ollama ps
```

It should say `100% GPU`. If it doesn't, tell me — it means the model spilled
over and we should step down a size.

Model sizes to know:

| Model | Download | Good for your card? |
|---|---|---|
| `gemma4:12b` | ~8 GB | **Yes — use this** |
| `gemma4:12b-it-qat` | 7.2 GB | Yes, a touch smaller |
| `qwen3.5:9b` | ~7 GB | Yes, a bit faster |
| `qwen3:14b` | ~9 GB | Works, but cramped |
| `gemma4:26b`, `qwen3.5:27b` | 16–20 GB | No — will run very slowly |

---

## The whole thing as a checklist

- [ ] Code cloned
- [ ] Python 3.10+ installed (PATH ticked on Windows)
- [ ] `pip install requests reportlab`
- [ ] Gemini key from aistudio.google.com/apikey
- [ ] Keys put in `config.local.json` (NOT `config.json`)
- [ ] `python tools/install_hooks.py` run once
- [ ] `resume.pdf` date fixed: Present → 2024
- [ ] `python job_agent.py --dry-run` lists jobs
- [ ] `python job_agent.py` writes a digest + packets
- [ ] Read one cover letter properly
- [ ] Schedule the daily run (Task Scheduler / cron)
- [ ] Decide the hosting question (Step 12) — private + email is the safe choice
- [ ] *(optional)* Playwright + 10 dry runs, then `--submit`
- [ ] Ask mom her salary expectation, put it in config
- [ ] After a week: adjust `min_score`, `queries`, `watchlist`

---

## When something goes wrong

| What you see | What it means | Fix |
|---|---|---|
| `[jooble] skipped: no API key` | Jooble key not found | Step 6 — check `config.local.json` and its commas |
| `ModuleNotFoundError` | A library is missing | `pip install <the name in the error>` |
| `Expecting ',' delimiter` | Broken `config.json` | A missing comma; paste it into jsonlint.com |
| Only `[warn] source X failed` | One job board is down | Ignore — the others still work |
| `provider: keyword` | AI key not working | Check `gemini_api_key` |
| Empty digest every day | Filters too tight | Lower `min_score`, add `queries` |
| Same jobs every day | `job_hunt.db` not updating | Normal — it hides seen jobs on purpose |
| Playwright: "Executable doesn't exist" | Browser not installed | `playwright install chromium` |

---

## You're done

The thing to remember: **this tool finds and prepares. Mom applies.**

That's not a limitation to fix — it's the design. An automated blast at
VP-level roles reads like spam and gets ignored, and a wrong salary number
follows her through the whole negotiation. Thirty seconds of her clicking, on
ten well-matched jobs a week, beats a hundred automated ones.
