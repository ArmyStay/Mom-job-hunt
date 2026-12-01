#!/usr/bin/env python3
"""Fill an ATS application form from a pre-built packet. Does not decide to submit.

This replaces the earlier 60-line version, which only understood
name/email/phone/city/LinkedIn, called el.fill() on checkboxes (throws,
swallowed), and never touched input[type=file] — the one field that actually
matters, the resume upload.

What this handles now:
  - multi-signal label resolution (label[for], wrapping label, <legend>,
    aria-labelledby, aria-label, placeholder, name/id, preceding sibling)
  - text/textarea/select/combobox, radio groups, checkboxes
  - file upload (resume PDF, auto-generated per packet by resume_pdf.py)
  - iframes (Greenhouse embeds its form inside one)
  - honeypot and hidden-field avoidance
  - required-field validation after filling, so a submit that would fail is
    caught before it happens
  - full-page screenshots into audit/<date>/ for every attempt

Default is fill-only. --submit is opt-in per run.

Setup: pip install playwright reportlab && playwright install chromium

Usage:
  python autofill.py --list                        # packets ready to apply
  python autofill.py --id 3 --dry-run              # fill one, screenshot, stay open
  python autofill.py --id 3 --submit                # fill and submit one
  python autofill.py --submit --max 3 --min-score 80  # batch, capped
  python autofill.py --url https://... --dry-run   # arbitrary apply page
"""
import argparse
import difflib
import json
import re
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import answers as answer_bank

AUDIT = ROOT / "audit"
PROFILE = ROOT / ".chrome-profile"

# Per-ATS knowledge, largely from AIHawk's plugin notes (MIT) which encode
# hundreds of real trial runs. The interesting bits are the fields that do NOT
# behave like a normal form:
#
#  - Greenhouse: the visible file widget is a button; the real <input type=file>
#    (#resume) is hidden by CSS and refuses a direct upload.
#  - Lever: upload the CV FIRST (it may autofill the form and overwrite answers),
#    and "Success!" after upload is not a submitted application.
#  - Workable: there are two file inputs. The one that accepts the file is
#    #description_input_<id>, not the obvious #input_files_input_<id>.
#  - Ashby: the first file input is a decoy "Autofill from resume"; the real one
#    is #_systemfield_resume. Yes/No are buttons, not radios.
#
# Entry URL, submit selector, and the ATS's own success wording.
ATS = {
    "greenhouse": {
        "enter": lambda u: u,
        "submit": "#submit_app, button[type=submit], input[type=submit]",
        "success": ("thank you for applying", "application received", "application submitted"),
    },
    "lever": {
        "enter": lambda u: u,
        "submit": "button[type=submit], .postings-btn-submit",
        "success": ("thank you", "application submitted", "we've received"),
    },
    "ashby": {
        "enter": lambda u: u,
        "submit": "button[type=submit]",
        "success": ("application submitted", "thank you for applying", "received your application"),
    },
    "workable": {
        "enter": lambda u: u,
        "submit": "button[type=submit]",
        "success": ("thank you", "application submitted", "successfully"),
    },
    "smartrecruiters": {
        "enter": lambda u: u,
        "submit": "button[type=submit]",
        "success": ("thank you", "application submitted", "we have received"),
    },
}

SUBMITTABLE = tuple(ATS)

# Upload/answer quirks per ATS. Selectors are tried in order; the first that
# exists wins. "upload_first" means set the file before touching any text field.
ATS_HINTS = {
    "greenhouse": {
        "upload_first": False,
        "file_candidates": [
            "#resume",                                  # hidden but usually accepts
            "input[type=file][name='resume']",
            "input[type=file]",
        ],
        "file_trigger": [                                # click to reveal/unlock
            "[aria-labelledby='upload-label-resume'] button",
            "button:has-text('Attach')",
        ],
        "textarea_extra": ["#cover_letter_text", "textarea[name*='cover']"],
        # Closed postings redirect to /<company>?error=true
        "closed_hint": "?error=true",
    },
    "lever": {
        "upload_first": True,     # upload, then re-read: Lever may overwrite fields
        "file_candidates": ["#resume-upload-input", "input[name='resume']"],
        "file_trigger": ["a:has-text('ATTACH RESUME')", ".resume-upload-btn"],
        "textarea_extra": ["textarea[name='comments']"],
    },
    "workable": {
        "upload_first": False,
        "file_candidates": [
            "input[id^='description_input_']",   # the one that actually takes it
            "input[id^='input_files_input_']",
            "input[type=file]",
        ],
        "file_trigger": [],
        "textarea_extra": ["textarea[name*='cover']"],
        "dismiss": ["div[aria-label='Cookie Consent'] button:has-text('Decline all')"],
    },
    "ashby": {
        "upload_first": False,
        "file_candidates": ["#_systemfield_resume", "input[type=file]"],
        "file_trigger": [],
        "textarea_extra": [],
        # First file input is "Autofill from resume" — never use it.
        "file_skip": ["input[type=file] >> nth=0"],
    },
    "smartrecruiters": {
        "upload_first": False,
        "file_candidates": ["input[type=file]"],
        "file_trigger": [],
        "textarea_extra": ["textarea[name*='message']"],
        "dismiss": ["#onetrust-reject-all-handler"],
        "multistep": True,      # "Next" until the last step, then submit
    },
}

LABEL_JS = r"""
el => {
  // innerText is browser-richer but can be empty (hidden nodes) or missing
  // entirely (some DOM engines) — always fall back to textContent.
  const txt = n => (n ? (n.innerText || n.textContent || '') : '');
  const bits = [];
  if (el.id) {
    try {
      const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (l) bits.push(txt(l));
    } catch (e) {}
  }
  const anc = el.closest('label');
  if (anc) bits.push(txt(anc));
  const fs = el.closest('fieldset');
  if (fs) { const lg = fs.querySelector('legend'); if (lg) bits.push(txt(lg)); }
  const alb = el.getAttribute('aria-labelledby');
  if (alb) alb.split(/\s+/).forEach(i => {
    const t = document.getElementById(i); if (t) bits.push(txt(t));
  });
  ['aria-label','placeholder','name','id','data-testid','autocomplete','title']
    .forEach(a => { const v = el.getAttribute(a); if (v) bits.push(v); });
  const prev = el.previousElementSibling;
  if (prev) bits.push(txt(prev));
  const par = el.parentElement;
  if (par) bits.push(txt(par).slice(0, 160));
  return bits.join(' | ').toLowerCase().replace(/\s+/g, ' ').trim();
}
"""

# Same signals as LABEL_JS but without the parent-text tail. Long free-text
# boxes sit in containers full of unrelated copy ("Current location: Chennai",
# a nav blurb, the JD itself), and that tail was enough to classify a cover
# letter box as current_location or why_company.
SHORT_LABEL_JS = r"""
el => {
  const txt = n => (n ? (n.innerText || n.textContent || '') : '');
  const bits = [];
  if (el.id) {
    try {
      const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (l) bits.push(txt(l));
    } catch (e) {}
  }
  const anc = el.closest('label');
  if (anc) bits.push(txt(anc));
  const alb = el.getAttribute('aria-labelledby');
  if (alb) alb.split(/\s+/).forEach(i => {
    const t = document.getElementById(i); if (t) bits.push(txt(t));
  });
  ['aria-label','placeholder','name','id','data-testid','title']
    .forEach(a => { const v = el.getAttribute(a); if (v) bits.push(v); });
  return bits.join(' | ').toLowerCase().replace(/\s+/g, ' ').trim();
}
"""

HONEYPOT = re.compile(r"honeypot|bot[\s_-]*field|leave[\s_-]*blank|do[\s_-]*not[\s_-]*fill", re.I)


def _shout(msg):
    print(msg, flush=True)


def _label_of(el):
    try:
        return el.evaluate(LABEL_JS) or ""
    except Exception:
        return ""


def _short_label(el):
    try:
        return el.evaluate(SHORT_LABEL_JS) or ""
    except Exception:
        return ""


def _is_fillable(el):
    """Skip hidden, disabled, readonly, and honeypot inputs."""
    try:
        info = el.evaluate(
            """e => {
                const st = getComputedStyle(e);
                const r = e.getBoundingClientRect();
                return {
                  tag: e.tagName, type: (e.type||'').toLowerCase(),
                  hidden: e.type === 'hidden',
                  disabled: e.disabled || e.readOnly,
                  offscreen: st.display === 'none' || st.visibility === 'hidden'
                             || r.width === 0 || r.height === 0,
                  tabindex: e.getAttribute('tabindex'),
                  name: e.getAttribute('name') || '',
                  id: e.getAttribute('id') || '',
                  value: e.value || ''
                };
            }"""
        )
    except Exception:
        return False, {}
    if info.get("hidden") or info.get("disabled") or info.get("offscreen"):
        return False, info
    if info.get("tabindex") == "-1":
        return False, info
    if HONEYPOT.search(info.get("name", "") + " " + info.get("id", "")):
        return False, info
    return True, info


def _usable(options):
    out = []
    for v, t in options:
        t = (t or "").strip()
        if not t or t.lower() in ("select", "please select", "select an option", "--",
                                  "choose", "select...", "-", "please choose"):
            continue
        out.append((v, t))
    return out


def _is_negative(opt_text):
    """Option text that would answer the opposite of what we mean."""
    return bool(re.search(r"^\W*(no|not|none|n\/a|never)\b", opt_text.lower()))


def _bucket_match(value, options):
    """Match a numeric answer against range options: 22 -> "16-20", "20+ years"."""
    m = re.search(r"\b(\d{1,2})\b", value or "")
    if not m:
        return None
    n = int(m.group(1))
    best, best_d = None, None
    for v, t in _usable(options):
        bm = answer_bank.NUMERIC_BUCKET.search(t.lower())
        if not bm:
            continue
        if bm.group(3):
            lo, hi = int(bm.group(3)), 10**6
        else:
            lo, hi = int(bm.group(1)), int(bm.group(2))
        if lo <= n <= hi:
            return v
        d = min(abs(n - lo), abs(n - hi))
        if best_d is None or d < best_d:
            best, best_d = v, d
    return best


def _match_option(value, options, key=None):
    """Pick an option value for a desired answer.

    Precedence, strictest first:
      1. exact option text
      2. numeric buckets        ("22" -> "16-20 years")
      3. preferences that the answer itself mentions ("15 days" -> "15")
      4. option text contained in a prose answer (not a negation)
      5. generic per-key preferences, only for short categorical answers
      6. fuzzy ratio >= 0.8

    Fuzzy is last because it is least reliable on short option text, and
    generic preferences are gated on answer length so a long sentence cannot
    accidentally pull in the first preference in the list.
    """
    want = (value or "").lower().strip()
    if not want:
        return None
    opts = _usable(options)
    if not opts:
        return None

    for v, t in opts:
        if want == t.lower():
            return v

    # Only bucket-match a genuinely numeric answer. "zzzz" must never be
    # coerced into "16-20 years" just because it is the nearest option.
    if re.fullmatch(r"\s*\d{1,2}(?:\s*(?:\+|years?|yrs?))?\s*", want):
        bucket = _bucket_match(want, opts)
        if bucket is not None:
            return bucket

    prefs = answer_bank.OPTION_PREFS.get(key or "", [])
    for pref in [p for p in prefs if p in want]:
        for v, t in opts:
            if pref in t.lower():
                return v

    for v, t in opts:
        tl = t.lower()
        if len(tl) >= 3 and tl in want and not _is_negative(tl):
            return v

    # Slightly longer allowance for the sentence-shaped answers
    # ("Chennai only, or fully remote (India)"); still short of a paragraph.
    if len(want) <= 45:
        for pref in prefs:
            # The preference must be a real token in the answer ("20+",
            # "immediate"), not a bare prefix of an unrelated word — otherwise
            # "zzzz" matches the "20+" years preference via its leading "2".
            if not re.search(r"(?<![a-z0-9])" + re.escape(pref), want):
                continue
            for v, t in opts:
                if pref in t.lower():
                    return v

    for v, t in opts:
        if difflib.SequenceMatcher(None, want, t.lower()).ratio() >= 0.8 \
                and not (_is_negative(t) and not _is_negative(want)):
            return v
    return None


def _fill_select(el, value, key=None):
    opts = el.evaluate("e => [...e.options].map(o => [o.value, o.textContent])")
    chosen = _match_option(value, opts, key)
    if chosen is None:
        return False
    el.select_option(value=chosen)
    return True


def _fill_radio_group(scope, el, value, key=None):
    name = el.get_attribute("name")
    if not name:
        return False
    want = (value or "").lower()
    radios = scope.query_selector_all(f"input[type=radio][name='{name}']")
    for pref in answer_bank.OPTION_PREFS.get(key or "", []):
        for r in radios:
            if pref in _label_of(r):
                if not r.is_checked():
                    r.check()
                return True
    for r in scope.query_selector_all(f"input[type=radio][name='{name}']"):
        lab = _label_of(r)
        cand = [lab]
        try:
            cand.append((r.evaluate("e => e.value") or "").lower())
        except Exception:
            pass
        for c in cand:
            c = (c or "").lower()
            if not c:
                continue
            if c in want or want in c or difflib.SequenceMatcher(None, want, c).ratio() >= 0.6:
                if not r.is_checked():
                    r.check()
                return True
    return False


def upload_resume(page, scope, ats, resume_pdf):
    """Attach the CV using the ATS-specific file input.

    Generic "first input[type=file]" is wrong on three of the five supported
    ATSs: Greenhouse hides the real input behind a button, Workable has two
    inputs and only the second accepts the file, Ashby's first one is a decoy
    that autofills from the CV. Returns (ok, detail).
    """
    if not resume_pdf:
        return False, "no resume PDF"
    hints = ATS_HINTS.get(ats, {})
    candidates = hints.get("file_candidates") or ["input[type=file]"]

    # Click any reveal/unlock trigger first (Greenhouse, Lever).
    for trig in hints.get("file_trigger") or []:
        try:
            t = scope.query_selector(trig)
            if t and t.is_visible():
                t.click(timeout=3000)
                page.wait_for_timeout(400)
                break
        except Exception:
            continue

    skip_first = bool(hints.get("file_skip"))
    for idx, sel in enumerate(candidates):
        if skip_first and idx == 0:
            # Ashby: explicitly skip the "Autofill from resume" input.
            if sel.startswith("input[type=file]"):
                continue
        try:
            inputs = scope.query_selector_all(sel)
        except Exception:
            continue
        for el in inputs:
            try:
                el.set_input_files(str(resume_pdf))
                page.wait_for_timeout(500)
                # Confirm the file landed somewhere visible.
                name = Path(resume_pdf).name
                try:
                    body = (scope.inner_text("body") or "")[:20000]
                    shown = name in body or "resume" in body.lower()
                except Exception:
                    shown = True
                return True, f"{sel} (visible={shown})"
            except Exception:
                continue
    return False, "no file input accepted the resume"


def dismiss_blockers(scope, ats):
    """Click cookie/consent banners that swallow clicks."""
    for sel in ATS_HINTS.get(ats, {}).get("dismiss") or []:
        try:
            el = scope.query_selector(sel)
            if el and el.is_visible():
                el.click(timeout=3000)
                return sel
        except Exception:
            continue
    return None


def fill_form(scope, answers, resume_pdf=None, cover_letter=None):
    """Fill every resolvable field in a page or frame.

    Returns (filled_count, unfilled_required_labels, filled_labels).
    """
    filled, labels_done, skipped_required = 0, [], []

    for el in scope.query_selector_all("input, textarea, select"):
        ok, info = _is_fillable(el)
        if not ok:
            continue
        tag, kind = info.get("tag", ""), info.get("type", "text")
        label = _label_of(el)

        if kind == "file":
            # Handled separately by upload_resume() once, before text fields:
            # the right input is ATS-specific and sometimes hidden or a decoy.
            continue
        if kind in ("submit", "button", "image", "reset", "search"):
            continue

        key = answer_bank.key_for(label, answers)
        value = answers.get(key) if key else ""

        if kind in ("radio", "checkbox"):
            if not value:
                continue
            try:
                if kind == "radio":
                    got = _fill_radio_group(scope, el, value, key)
                else:
                    got = True if not el.is_checked() else False
                    if got:
                        el.check()
                if got:
                    filled += 1
                    labels_done.append(f"{kind}:{label[:50]}")
            except Exception:
                continue
            continue

        if not value:
            continue

        try:
            if tag == "SELECT":
                got = _fill_select(el, value, key)
            else:
                el.fill(str(value))
                got = True
            if got:
                filled += 1
                labels_done.append(f"{tag}:{label[:50]}")
                time.sleep(0.04)
        except Exception:
            continue

    # Free-text boxes: cover letter + job-specific answers.
    #
    # The old version skipped any textarea whose label resolved to a known key,
    # then broke out of the loop on the first keyword match even when it filled
    # nothing — so on a two-textarea form the letter landed nowhere. It also
    # classified boxes using 160 chars of surrounding page text, which was
    # enough to route a "Cover Letter" box to why_company or current_location.
    # Now: cover-letter labels win outright, labels are scoped to the field
    # itself, and every empty matching box is filled (no break).
    for ta in scope.query_selector_all("textarea"):
        try:
            if not _is_fillable(ta)[0]:
                continue
            if (ta.input_value() or "").strip():
                continue  # never overwrite something already there

            lab = _short_label(ta)
            is_cover_box = bool(re.search(r"cover[\s_-]*letter|covering[\s_-]*letter", lab))

            # A dedicated cover-letter box always gets the letter — checked
            # first so container text mentioning "why" cannot steal it.
            if is_cover_box and cover_letter:
                ta.fill(cover_letter[:6000])
                filled += 1
                labels_done.append("TEXTAREA:cover letter (dedicated)")
                continue

            # Job-specific free-text answers (why_company / why_role / about_you).
            key = answer_bank.key_for(lab, answers)
            if key and str(answers.get(key) or "").strip():
                ta.fill(str(answers[key])[:6000])
                filled += 1
                labels_done.append(f"TEXTAREA:{key}")
                continue

            # Known free-text question with no answer yet -> leave it for the
            # human rather than pasting the cover letter into it.
            if key in answer_bank.FREE_TEXT:
                labels_done.append(f"TEXTAREA:{key} (no answer, left blank)")
                continue

            # Generic catch-all box: put the cover letter there.
            if cover_letter and not key and not is_cover_box and any(
                k in lab for k in ("cover", "additional", "message", "comment",
                                   "note", "anything else", "tell us", "about")
            ):
                ta.fill(cover_letter[:6000])
                filled += 1
                labels_done.append("TEXTAREA:cover letter (generic box)")
        except Exception:
            continue

    # Required-field validation — the bit that prevents bad submits.
    for el in scope.query_selector_all("[required], [aria-required='true']"):
        ok, info = _is_fillable(el)
        if not ok:
            continue
        try:
            if info.get("tag") == "SELECT":
                good = el.evaluate("e => e.selectedIndex > 0")
            elif info.get("type") in ("radio", "checkbox"):
                name = info.get("name", "")
                good = el.evaluate(
                    "e => e.name ? !!document.querySelector(`input[name='${e.name}']:checked`) : e.checked")
            else:
                good = bool((el.input_value() or "").strip())
            if not good:
                skipped_required.append(_label_of(el)[:70])
        except Exception:
            continue

    return filled, skipped_required, labels_done


def open_session(p, headless=None):
    """Persistent Chrome profile: stable fingerprint and cookies across runs.

    Uses the installed Chrome rather than bundled Chromium when available —
    a fresh Chromium profile every run looks like a bot.
    """
    if headless is None:
        headless = False
    PROFILE.mkdir(exist_ok=True)
    kwargs = dict(headless=headless, viewport={"width": 1366, "height": 900},
                  args=["--disable-blink-features=AutomationControlled",
                        "--start-maximized"])
    try:
        ctx = p.chromium.launch_persistent_context(str(PROFILE), channel="chrome", **kwargs)
    except Exception:
        ctx = p.chromium.launch_persistent_context(str(PROFILE), **kwargs)
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    return ctx, page


# A redirect away from /apply is NOT proof of success — ATS forms routinely
# redirect back to the same posting with validation errors shown. Require the
# confirmation wording, and treat known error wording as an immediate no.
ERROR_PHRASES = (
    "please fix", "please correct", "is required", "required field",
    "there was a problem", "something went wrong", "invalid", "error:",
    "could not submit", "try again",
)

SUCCESS_PHRASES = (
    "thank you for applying", "thanks for applying", "application received",
    "application submitted", "we've received your application",
    "we have received your application", "successfully applied",
    "your application has been", "application complete",
    # Observed on real forms (Ashby and Workable respectively).
    "application was successfully submitted",
    "successfully submitted", "your application was submitted",
)


def submission_state(page, url_before=None, success_phrases=(), scope=None):
    """Classify the result of a submit as submitted / rejected / unknown.

    Returns "submitted", "rejected", or "unknown".

    Why three states instead of a boolean: a send can take seconds to leave the
    form. AIHawk's trial notes put it well — a form still on the page with no
    error is *unknown*, not a failure; only a validation error or an explicit
    failure message means rejected. Treating "unknown" as failure would make us
    retry and double-apply, which is the worst outcome.
    """
    target = scope if scope is not None else page
    try:
        body = re.sub(r"\s+", " ", (target.inner_text("body") or "").lower()).strip()
    except Exception:
        body = ""
    try:
        url = target.url or ""
    except Exception:
        url = ""

    phrases = tuple(success_phrases) or SUCCESS_PHRASES
    if body and any(ph in body for ph in phrases):
        return "submitted"

    # Unambiguous failure wording.
    hard_fail = ("could not submit", "couldn't submit", "there was a problem",
                 "something went wrong", "please fix", "please correct",
                 "is required", "required field", "invalid phone", "invalid email")
    if body and any(e in body for e in hard_fail):
        return "rejected"

    # ATS-specific confirmation locations.
    if re.search(r"/confirmation|/thanks|thank-you", url, re.I):
        return "submitted"
    if "leverageappid=" in url.lower() or "leverappid=" in url.lower():
        # Lever redirects to the employer site; nothing on the page confirms it,
        # but the application's id in the URL means it was received.
        return "submitted"
    if re.search(r"error=true", url):
        return "rejected"

    if body and any(e in body for e in ERROR_PHRASES):
        return "rejected"
    return "unknown"


def looks_submitted(page, url_before=None, success_phrases=(), scope=None):
    """Backwards-compatible: True only for a confident success."""
    return submission_state(page, url_before, success_phrases, scope) == "submitted"


def _form_scope(page):
    """Greenhouse embeds its form in an iframe; pick the frame with most inputs."""
    best, best_n = page, -1
    for f in page.frames:
        try:
            n = len(f.query_selector_all("input, textarea, select"))
        except Exception:
            continue
        if n > best_n:
            best, best_n = f, n
    return best


def llm_answerer(cfg, packet=None, resume_path=None):
    """Return a callable(job) -> dict of job-specific answers, or None.

    This is what makes answers.resolve()'s job layer live. It is deliberately
    lazy and failure-tolerant: no LLM reachable means forms still fill from the
    static bank, which is the old behaviour rather than a crash.
    """
    if not cfg.get("use_llm", True):
        return None
    try:
        from llm import answer_questions, get_client, sanitize_resume
    except Exception:
        return None

    try:
        resume_text = (Path(resume_path) if resume_path
                       else ROOT / "resume.txt").read_text()
        resume_text = sanitize_resume(resume_text)
    except Exception:
        return None

    client, provider = get_client(cfg)
    if client is None:
        _shout(f"  [answers] no LLM ({provider}) — using the static answer bank")
        return None
    _shout(f"  [answers] job-specific answers via {provider}")

    def _call(job):
        # A job.json dict is not a Job dataclass; adapt the few fields used.
        class _J:
            pass

        j = _J()
        j.title = job.get("title", "")
        j.company = job.get("company", "")
        j.location = job.get("location", "")
        j.description = job.get("description", "") or ""
        return answer_questions(client, resume_text, j)

    return _call


def build_pdf_for(packet, cfg):
    try:
        import resume_pdf
    except Exception as e:
        _shout(f"  [warn] resume_pdf unavailable: {e}")
        return None
    try:
        return resume_pdf.from_packet(packet, cfg)
    except Exception as e:
        _shout(f"  [warn] PDF build failed: {e}")
        return None


def apply_one(page, job, packet, cfg, answers, do_submit=False, row_id=None,
              rebuild_pdf=False):
    """Fill/submit one job. Returns (record, row_id).

    row_id is threaded through so the caller never has to re-scan the tracker
    to find the row it just submitted.
    """
    src = (job.get("source") or "").lower()
    adapter = ATS.get(src)
    if not adapter:
        return {"skipped": f"source '{src}' is not submit-safe — apply manually"}, row_id

    day = AUDIT / date.today().isoformat()
    day.mkdir(parents=True, exist_ok=True)
    tag = re.sub(r"[^a-z0-9]+", "-", f"{job.get('company','')}-{job.get('title','')}".lower())[:60]
    shot = day / f"{tag}.png"

    rec = {"company": job.get("company"), "title": job.get("title"),
           "source": src, "url": job.get("url")}
    try:
        # Rebuilding on every dry run overwrote a possibly hand-edited
        # resume.pdf in the packet. Only regenerate when the file is about to
        # be uploaded, or when explicitly requested.
        want_pdf = Path(packet) / "resume.pdf"
        if do_submit or rebuild_pdf or not want_pdf.exists():
            pdf = build_pdf_for(packet, cfg)
        else:
            pdf = want_pdf
        cover = ""
        cl = Path(packet) / "cover_letter.txt"
        if cl.exists():
            cover = cl.read_text().strip()
            if cover.lower().startswith("llm unavailable"):
                cover = ""

        url = adapter["enter"](job["url"])
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(2500)
        scope = _form_scope(page)
        try:
            scope.wait_for_selector("input, textarea", timeout=8000)
        except Exception:
            pass

        dismissed = dismiss_blockers(scope, src)

        # Lever: upload the CV first, then re-read the page — Lever may fill
        # fields from it, and anything we type before that can be overwritten.
        hints = ATS_HINTS.get(src, {})
        up_ok, up_detail = None, None
        if hints.get("upload_first"):
            up_ok, up_detail = upload_resume(page, scope, src, pdf)
            page.wait_for_timeout(1200)

        filled, missed, done = fill_form(scope, answers, pdf, cover)

        if up_ok is None:
            up_ok, up_detail = upload_resume(page, scope, src, pdf)
        if up_ok:
            filled += 1
            done.append(f"FILE:{up_detail}")
        page.wait_for_timeout(400)
        page.screenshot(path=str(shot), full_page=True)
        rec.update(filled=filled, missing_required=missed,
                   resume_uploaded=bool(up_ok), upload_detail=up_detail,
                   dismissed=dismissed, fields=done[:25], screenshot=str(shot))

        if not do_submit:
            rec["mode"] = "dry-run (form filled, nothing submitted)"
            return rec, row_id

        if missed:
            rec["mode"] = "submit refused"
            rec["reason"] = "required fields still empty — answer them, then re-run"
            return rec, row_id

        before = page.url
        page.click(adapter["submit"], timeout=15000)
        page.wait_for_timeout(5000)
        page.screenshot(path=str(day / f"{tag}-after.png"), full_page=True)
        state = submission_state(page, before, adapter["success"])
        rec["submission_state"] = state
        rec["submitted"] = state == "submitted"
        if state == "submitted":
            rec["mode"] = "submitted"
        elif state == "unknown":
            # Do NOT retry: a second submission could double-apply.
            rec["mode"] = "sent, unconfirmed — check the screenshot, do not re-run"
        else:
            rec["mode"] = "rejected by the form — fields need fixing"
    except Exception as e:
        rec["error"] = str(e)[:400]
    return rec


def _packet_source(pkt):
    """Read the real ATS source out of a packet's job.json."""
    try:
        return (json.loads((Path(pkt) / "job.json").read_text()).get("source") or "").lower()
    except Exception:
        return ""


def queue_from_tracker(cfg, min_score=None, limit=None):
    """Rows ready to apply, filtered *before* the limit is applied.

    Previously this queued every packet_ready row above the score threshold and
    left apply_one() to bounce non-ATS sources one at a time — which meant
    --max 3 could spend all three slots on jobs that were never submittable.
    """
    import tracker
    aa = cfg.get("auto_apply", {})
    min_score = aa.get("min_score", 80) if min_score is None else min_score
    limit = aa.get("max_per_run", 3) if limit is None else limit
    allowed = {str(s).lower() for s in aa.get("sources", [])}

    # Legacy rows predate the source column; recover it from the packet once.
    try:
        tracker.backfill_source(lambda row: _packet_source(ROOT / (row["packet_path"] or "")))
    except Exception:
        pass

    rows = tracker.list_tracked()
    applied = {(r["dedupe_key"] or "").lower() for r in rows if r["status"] == "applied"}
    out = []
    for r in rows:
        if r["status"] != "packet_ready":
            continue
        if (r["dedupe_key"] or "").lower() in applied:
            continue
        if (r["score"] or 0) < min_score:
            continue
        pkt = ROOT / (r["packet_path"] or "")
        if not pkt.exists():
            continue
        src = (r["source"] or "").lower() or _packet_source(pkt)
        if allowed and src not in allowed:
            continue
        out.append((r, pkt))
        if len(out) >= limit:
            break
    return out


def list_table(cfg):
    """--list output: shows what is queued and why anything was skipped."""
    import tracker
    aa = cfg.get("auto_apply", {})
    allowed = {str(s).lower() for s in aa.get("sources", [])}
    rows = tracker.list_tracked()
    if not rows:
        _shout("No tracked jobs yet. Run: python job_agent.py")
        return
    for r in rows:
        pkt = ROOT / (r["packet_path"] or "")
        src = (r["source"] or "").lower() or _packet_source(pkt)
        submittable = bool(src) and (not allowed or src in allowed)
        note = "" if submittable else "  <- manual (not an auto-submit ATS)"
        _shout(f"#{r['id']:<4} [{r['status']:<13}] score={str(r['score']):<4} "
               f"{src or '?':<16} {r['title'][:40]:<40} @ {r['company'][:20]}{note}")


def main():
    ap = argparse.ArgumentParser(description="Fill/submit ATS application forms")
    ap.add_argument("--id", type=int, help="tracker id (see --list)")
    ap.add_argument("--url", help="arbitrary apply URL (dry-run only, no packet)")
    ap.add_argument("--list", action="store_true", help="show packets ready to apply")
    ap.add_argument("--dry-run", action="store_true", help="fill only (default)")
    ap.add_argument("--submit", action="store_true", help="actually submit")
    ap.add_argument("--max", type=int, default=3, help="max jobs in a batch")
    ap.add_argument("--min-score", type=int, default=None,
                    help="override auto_apply.min_score")
    ap.add_argument("--url-source", default="greenhouse",
                    help="which ATS the --url page is (affects submit selector)")
    ap.add_argument("--rebuild-pdf", action="store_true",
                    help="rebuild resume.pdf even in a dry run")
    ap.add_argument("--headless", action="store_true")
    ap.add_argument("--pause", action="store_true", help="keep browser open until Enter")
    args = ap.parse_args()

    cfg = json.loads((ROOT / "config.json").read_text())

    if args.list:
        list_table(cfg)
        return

    aa = cfg.get("auto_apply", {})
    do_submit = args.submit and not aa.get("kill_switch")

    if do_submit and not aa.get("enabled"):
        _shout("auto_apply.enabled is false in config.json — refusing to submit.")
        _shout("Set it to true once you have reviewed 20 dry-run screenshots.")
        return

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        _shout("Playwright not installed: pip install playwright && playwright install chromium")
        sys.exit(1)

    if args.url and not args.id:
        jobs = [({"url": args.url, "company": "manual", "title": "manual",
                  "source": args.url_source.lower()}, None, None)]
    else:
        rows = queue_from_tracker(cfg, args.min_score, None if args.id else args.max)
        if args.id:
            chosen = [x for x in rows if x[0]["id"] == args.id]
            if not chosen:
                _shout(f"#{args.id} is not queued (wrong status, below min_score, "
                       f"already applied, or not an auto-submit ATS). "
                       f"Run --list to see what is available.")
                return
            rows = chosen
        jobs = []
        for r, pkt in rows:
            job = json.loads((pkt / "job.json").read_text())
            job.setdefault("url", r["url"])
            job.setdefault("source", r["source"] or "unknown")
            jobs.append((job, pkt, r["id"]))

    if not jobs:
        _shout(f"Nothing queued at score >= {args.min_score}. Try a lower --min-score.")
        return

    _shout(f"{len(jobs)} job(s) | mode={'SUBMIT' if do_submit else 'DRY-RUN'}")
    results = []
    with sync_playwright() as p:
        ctx, page = open_session(p, args.headless)
        for job, pkt, row_id in jobs:
            _shout(f"\n→ {job.get('title')} @ {job.get('company')}")
            answers = answer_bank.resolve(cfg, job, pkt, llm_answerer(cfg, pkt))
            if not answers.get("expected_salary"):
                _shout("  [note] expected_salary is blank — salary fields will be skipped "
                       "(set auto_apply.expected_salary in config.json)")
            rec, row_id = apply_one(page, job, pkt, cfg, answers, do_submit,
                                    row_id, args.rebuild_pdf)
            _shout("  " + json.dumps({k: v for k, v in rec.items() if k != "fields"}))
            results.append(rec)
            if rec.get("submitted") and row_id is not None:
                try:
                    import tracker
                    tracker.set_status(row_id, "applied",
                                       notes=f"auto-submitted {date.today().isoformat()}")
                except Exception as e:
                    _shout(f"  [warn] could not mark #{row_id} applied: {e}")
            time.sleep(2)
        if args.pause:
            input("\nBrowser stays open. Press Enter to close…")
        ctx.close()

    day = AUDIT / date.today().isoformat()
    day.mkdir(parents=True, exist_ok=True)
    with open(day / "run.jsonl", "a") as f:
        for r in results:
            f.write(json.dumps(r) + "\n")
    ok = sum(1 for r in results if r.get("submitted"))
    _shout(f"\nDone. {len(results)} attempted, {ok} submitted. Audit: {day}")


if __name__ == "__main__":
    main()
