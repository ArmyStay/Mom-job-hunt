# Where this actually stands

Written 2026-12-01, after the resume-calibration and Apify-payload work.
This is the honest map: what works, what is a stub, and what we have never
built. Read this before choosing what to do next.

The pipeline today:

```
fetch  -> filter -> score -> tailor -> packet -> digest -> SHE STILL TYPES
```

Everything up to `digest` is real. Everything after it is the gap.

---

## 1. What is genuinely working

| Piece | State | Evidence |
|---|---|---|
| Resume-derived scoring | **Working** | 15/15 hand-checked roles land in the right band; her best fit scores 98 |
| Title / location filter | **Working** | 137 selftest checks |
| Chennai + Remote-India rule | **Working** | multi-city and hybrid cases covered |
| ATS board fetch (29 boards) | **Working** | Greenhouse/Lever/Ashby/Workable/SmartRecruiters |
| Dedupe + seen-db | **Working** | SQLite `job_hunt.db` |
| Tailoring (cover letter, resume, prep) | **Working** | LLM or offline fallback |
| Apply packets | **Working** | written to `packets/` |
| Tracker | **Working, but CLI-only** | `python tracker.py list` |
| ATS form filling | **Working, unscoped** | `autofill.py`, 1011 lines |
| Selftest | **Working** | 137 checks, 0 failing |

## 2. What is built but switched off

| Piece | Why off | What it takes |
|---|---|---|
| `email_digest.enabled: false` | Never configured an SMTP sender | A Gmail app password + 6 fields |
| `pages.enabled: false` | Never enabled Pages | Repo setting + a public-repo privacy call |
| `auto_apply.enabled: false` | Deliberate | Reviewing 20 dry runs first |

**The email path has a bug even once enabled.** `notify.py` reads
`em.get("password")`, but `settings.py` treats `smtp_password` /
`email_password` as the secret keys, and the setup guide tells the user to put
the app password in `email_digest.password` — which is inside the committed,
public `config.json`. Those two contradict each other. Whichever way we go, the
app password must live in `config.local.json`, never in `config.json`.

## 3. What we have never built

This is the part the request keeps circling. Ranked by how much it actually
matters, not by how fun it is to code.

### P0 — Without these, nothing reaches her

1. **No push. She must open a file.**
   The digest is written to `digests/<today>.md` on the laptop. The weekly email
   fires Mondays only. On every other day, the pipeline can find her a perfect
   role and she never finds out. Email exists but is weekly and unwired.
   *Smallest fix that matters: send the digest whenever it is non-empty, daily.*

2. **No application tracking that a human can keep up with.**
   `tracker.py status <id> applied` is a terminal command. She is not going to
   run it. `applied / followup / interview / rejected` are statuses nobody sets,
   so `followup_reminders()` has nothing real to remind about.

3. **No "did anything change since yesterday".**
   A 40-row digest every day is noise. What she needs is: 3 new, 1 wants a
   follow-up, 2 closed.

### P1 — The auto-apply dream, honestly scoped

4. **Auto-submit is wired to 5 ATS vendors, not to her real targets.**
   `config.auto_apply.sources` lists greenhouse, lever, ashby, workable,
   smartrecruiters. **None of TCS, Infosys, Wipro, HCLTech, LTIMindtree,
   Cognizant run a public ATS API she can apply through** — they use Workday,
   SuccessFactors, or their own portals. So the single most valuable class of
   employer for her is *not* auto-submittable with the current design, and no
   amount of work on `autofill.py` changes that.

   The realistic ladder, in order of payoff:
   - assistant-filled forms on the big-5 IT portals (she clicks submit)
   - Workday, which is the actual ATS behind most of them
   - Naukri/LinkedIn "Easy Apply" — **blocked by design**; automating those
     risks a ban on her real accounts, and I would not do it

5. **No Naukri/LinkedIn application state.**
   Even manual applies leave no record, so we cannot tell whether she has
   already applied to a role that reappears next week.

### P2 — Things that would make it better but are not blocking

6. **One laptop, one user, no mobile path.** Pages is the mobile answer and it
   is off. A private repo + a tiny read-only page is the alternative.
7. **No salary intelligence.** `auto_apply.expected_salary` is empty, so
   mandatory salary fields stop the run. We have never researched what a
   Chennai VP/Delivery Head actually earns in 2026.
8. **Coverage is still unproven for IT services.** Three Apify runs, three
   generic feeds. Until `py tools/test_apify.py --run` returns PM titles, we do
   not know whether the pipeline can see TCS at all.

## 4. The uncomfortable summary

The repo is in good shape on the two things I have been polishing (scoring and
the scraper payload). The things that decide whether this helps your mom are
all in section 3, and they are mostly not the interesting problems:

- a daily email that actually sends, and
- a tracker she will actually use.

The auto-apply work is real, but it is aimed at ATS vendors her target
employers do not use. I would not build more of it before the push and
tracking gaps are closed.

## 5. Suggested order

1. **Fix and enable the daily email** — smallest change, largest effect.
2. **Prove or kill Apify** with one paid run.
3. **A tracker she can update from her phone or inbox** (a reply-to-email, or
   one-tap links — no terminal).
4. **Then** revisit auto-apply, starting with Workday instead of the 5 vendors.
5. **Last:** Pages, salary research, polish.
