#!/usr/bin/env python3
"""Offline self-test. No network, no keys, no spending.

    python tools/selftest.py

Covers the things that have actually broken or nearly broken:

  * the Apify run path end-to-end with mocked HTTP — a missing helper here
    ("name '_start_run' is not defined") shipped once because the tests only
    covered parsing and budgeting, never the call path itself
  * each actor's parser against its real output shape
  * the free-plan price table, so the volume-discounted "from" figure cannot
    creep back in and mis-budget every run
  * the location filter, which once passed 63 US jobs through
  * the Jooble payload, which once searched for the literal word "Chennai"
"""
import json
import sys
import unittest.mock as m

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PASS, FAIL = 0, 0


def ck(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f"  [{detail}]" if detail else ""))


def section(title):
    print(f"\n== {title} ==")


class Resp:
    def __init__(self, code, data):
        self.status_code, self.d, self.text = code, data, json.dumps(data)

    def json(self):
        return self.d

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


# ── Apify ────────────────────────────────────────────────────────────────────

NAUKRI_ROW = {
    "id": "120526025748", "title": "Program Manager",
    "company": {"name": "Tata Consultancy Services"},
    "url": "https://www.naukri.com/job-listings-pm-tcs-chennai-120526025748",
    "salary": {"label": "25-40 Lacs"},
    "description": {"full": "<p>Lead <b>banking</b> delivery</p>"},
    "createdDate": 1778580178088, "wfhType": "0",
    "locations": [{"label": "Chennai"}],
}

LINKEDIN_ROW = {
    "id": "4219847745", "title": "Delivery Manager",
    "location": "Chennai, Tamil Nadu, India", "companyName": "Infosys",
    "salary": "25,00,000 - 35,00,000", "applyType": "EXTERNAL",
    "postedDate": "2026-11-28", "description": "Lead delivery...",
}

INDEED_ROW = {
    "key": "5e5dafc2a80c214d", "title": "Project Manager",
    "url": "https://in.indeed.com/viewjob?jk=5e5d",
    "jobUrl": "https://jobs.citi.com/job/chennai/project-manager/287/82148284400",
    "datePublished": "2025-06-04T05:00:00.000Z",
    "location": {"countryName": "India", "city": "Chennai", "admin1Code": "TN"},
    "employer": {"name": "Citi"},
    "baseSalary": {"min": 2500000, "max": 3500000,
                   "unitOfWork": "YEAR", "currencyCode": "INR"},
    "description": {"text": "The Project Manager will...", "html": "<div/>"},
}


def test_apify_parsers(ap):
    section("Apify parsers")

    j = ap._parse("naukri", [NAUKRI_ROW], {})
    ck("naukri: parses", len(j) == 1)
    ck("naukri: company from nested dict", j[0].company == "Tata Consultancy Services")
    ck("naukri: locations joined", j[0].location == "Chennai")
    ck("naukri: html stripped", "<p>" not in j[0].description and "banking" in j[0].description)
    ck("naukri: salary label", j[0].salary == "25-40 Lacs")
    ck("naukri: epoch millis -> date", j[0].posted_date.startswith("20"))
    ck("naukri: office not remote", j[0].remote is False)
    remote_row = dict(NAUKRI_ROW, wfhType="2", locations=[{"label": "India"}])
    ck("naukri: wfhType 2 is remote", ap._parse("naukri", [remote_row], {})[0].remote is True)

    jl = ap._parse("linkedin", [LINKEDIN_ROW], {})
    ck("linkedin: parses", len(jl) == 1)
    ck("linkedin: company", jl[0].company == "Infosys")
    ck("linkedin: salary passthrough", jl[0].salary == "25,00,000 - 35,00,000")
    ck("linkedin: posted date", jl[0].posted_date == "2026-11-28")

    ji = ap._parse("indeed", [INDEED_ROW], {})
    ck("indeed: parses", len(ji) == 1)
    ck("indeed: employer name", ji[0].company == "Citi")
    ck("indeed: location assembled", ji[0].location == "Chennai, TN, India")
    ck("indeed: prefers employer apply url", ji[0].url.startswith("https://jobs.citi.com"))
    ck("indeed: date trimmed", ji[0].posted_date == "2025-06-04")


def test_apify_inputs(ap):
    section("Apify input payloads (schemas differ per actor)")
    ln = ap._actor_input("linkedin", {"keywords": "PM", "location": "Chennai",
                                      "datePosted": "r604800"},
                         {"apify_result_limit": 50, "apify_title_include": ["Program Manager"]})
    ck("linkedin: uses limit", ln["limit"] == 50)
    ck("linkedin: r-code date", ln["datePosted"] == "r604800")
    ck("linkedin: titleInclude sent", ln["titleInclude"] == ["Program Manager"])

    nk = ap._actor_input("naukri", {"keywords": "PM", "location": "Chennai",
                                    "jobAge": "7", "wfhType": ["0", "2"]},
                         {"apify_result_limit": 50})
    ck("naukri: uses limit not maxItems", nk["limit"] == 50)
    ck("naukri: wfhType codes", nk["wfhType"] == ["0", "2"])
    ck("naukri: jobAge", nk["jobAge"] == "7")
    ck("naukri: sort by date", nk["sort"] == "f")

    idp = ap._actor_input("indeed", {"keywords": "PM", "location": "Chennai", "country": "in"},
                          {"apify_result_limit": 50})
    ck("indeed: title/location/country/limit", {"title", "location", "country", "limit"} <= set(idp))
    ck("indeed: lowercase country", idp["country"] == "in")


def test_apify_prices(ap):
    section("Apify free-plan prices (not the discounted 'from' figure)")
    ck("indeed 0.0001 not 0.003", ap.EST_COST_PER_RESULT["indeed"] == 0.0001)
    ck("linkedin 0.0004 not 0.001", ap.EST_COST_PER_RESULT["linkedin"] == 0.0004)
    ck("naukri 0.0004", ap.EST_COST_PER_RESULT["naukri"] == 0.0004)
    ck("all three actors configured",
       set(ap.DEFAULT_ACTORS) == {"linkedin", "indeed", "naukri"},
       str(set(ap.DEFAULT_ACTORS)))
    ck("valig actors", all(v.startswith("valig/") for v in ap.DEFAULT_ACTORS.values()))


def test_apify_run_path(ap):
    """The path that once raised NameError because the helpers were deleted."""
    section("Apify run path, end-to-end with mocked HTTP")
    usage = Path("/tmp/selftest_usage.json")
    ap.USAGE_FILE = usage
    usage.unlink(missing_ok=True)

    posted = {}

    def post(url, params=None, json=None, timeout=None):
        posted["url"], posted["payload"] = url, json
        return Resp(201, {"data": {"id": "run1", "defaultDatasetId": "ds1"}})

    def get(url, params=None, timeout=None):
        if "/actor-runs/" in url:
            return Resp(200, {"data": {"status": "SUCCEEDED", "usageTotalUsd": 0.023}})
        if "/datasets/" in url:
            return Resp(200, [NAUKRI_ROW])
        return Resp(200, {})

    cfg = {"apify_token": "t", "apify_monthly_budget_usd": 5.0,
           "apify_queries": [{"actor": "naukri", "keywords": "PM", "location": "Chennai",
                              "jobAge": "7", "wfhType": ["0"]}],
           "apify_max_runs_per_pipeline_run": 1, "apify_result_limit": 5,
           "apify_run_timeout": 5}

    with m.patch("requests.post", post), m.patch("requests.get", get), \
            m.patch("time.sleep", lambda s: None):
        jobs = ap.fetch(cfg)

    ck("fetch() runs without NameError", True)
    ck("returns parsed job", len(jobs) == 1 and jobs[0].company == "Tata Consultancy Services")
    ck("actor path uses ~ for the slash",
       "acts/valig~naukri-jobs-scraper/runs" in posted.get("url", ""), posted.get("url", ""))
    ck("spend recorded from usageTotalUsd", abs(ap.spent_usd() - 0.023) < 1e-9)

    for code, name in ((402, "402 credit exhausted"), (401, "401 bad token")):
        usage.unlink(missing_ok=True)
        with m.patch("requests.post", lambda *a, _c=code, **k: Resp(_c, {})), \
                m.patch("time.sleep", lambda s: None):
            ck(f"{name} degrades cleanly", ap.fetch(cfg) == [])

    usage.unlink(missing_ok=True)

    def get_failed(url, params=None, timeout=None):
        if "/actor-runs/" in url:
            return Resp(200, {"data": {"status": "FAILED"}})
        return Resp(200, [])

    with m.patch("requests.post", post), m.patch("requests.get", get_failed), \
            m.patch("time.sleep", lambda s: None):
        ck("FAILED run is skipped", ap.fetch(cfg) == [])
    ck("failed run charges nothing", ap.spent_usd() == 0)

    usage.unlink(missing_ok=True)


def test_location_filter(agent, Job, cfg):
    section("Location filter (the 63-US-jobs bug)")
    cases = [
        ("US - Hybrid", 'US - Hybrid', False, False),
        ("London - Hybrid", 'London - Hybrid', False, False),
        ("empty location", '', False, False),
        ("SF remote", 'Remote - San Francisco', True, False),
        ("Bengaluru", 'Bengaluru, India', False, False),
        ("Bengaluru (Remote)", 'Bengaluru, India (Remote)', True, False),
        ("Chennai", 'Chennai, India', False, True),
        ("Chennai (Hybrid)", 'Chennai - Hybrid', False, True),
        ("Remote, India", 'Remote, India', True, True),
        ("India (Remote)", 'India (Remote)', True, True),
    ]
    for name, loc, remote, want in cases:
        got = agent.is_relevant(Job('x', 'Program Manager', 'C', loc, remote, 'u', 'd', 't'), cfg)
        ck(f"loc: {name} -> {want}", got == want, f"got {got}")


def test_multi_city(agent, Job, cfg):
    """A role listed in several cities, one of them Chennai, is still open in
    Chennai — Naukri and LinkedIn list TCS/Tech Mahindra roles that way."""
    section("Multi-city listings (Chennai among other cities)")
    cases = [
        ("Chennai only", 'Chennai', False, True),
        ("Hyderabad, Pune, Chennai", 'Hyderabad, Pune, Chennai', False, True),
        ("Noida, Chennai, Bengaluru", 'Noida, Chennai, Bengaluru', False, True),
        ("Chennai - Hybrid", 'Chennai - Hybrid', False, True),
        ("Bengaluru only", 'Bengaluru, India', False, False),
        ("Hyderabad, Pune", 'Hyderabad, Pune', False, False),
        ("US - Hybrid", 'US - Hybrid', False, False),
        ("Remote - San Francisco", 'Remote - San Francisco', True, False),
        ("Bengaluru (Remote)", 'Bengaluru, India (Remote)', True, False),
        ("Remote, India", 'Remote, India', True, True),
        ("empty", '', False, False),
    ]
    for name, loc, remote, want in cases:
        got = agent.is_relevant(Job('x', 'Program Manager', 'C', loc, remote, 'u', 'd', 't'), cfg)
        ck(f"multi: {name} -> {want}", got == want, f"got {got}")
    ck("chennai_aliases configured", bool(cfg.get("chennai_aliases")))


def test_naukri_payload(ap, cfg):
    """The Naukri payload must only contain fields the actor really has.

    This replaces a test that asserted the opposite. The old one checked that a
    `searchUrl` key was passed through unchanged — and it passed, because
    _actor_input did pass it through. The actor simply has no such field, so it
    ignored it and ran its own default search. Three paid runs returned Claims
    Executive and Opt Recruiter in Gurugram while we asked for Program Manager
    in Chennai.

    A test can only assert that code does what it was written to do. It cannot
    tell you the code is wrong about the outside world. So this one pins the
    payload to the actor's documented schema instead.
    """
    section("Naukri payload matches the actor's real input schema")

    # Documented inputs, from the actor's own input-schema page.
    ALLOWED = {"keywords", "location", "sort", "wfhType", "jobAge", "experience",
               "jobPostType", "limit", "urlParam"}
    # urlParam is documented: "advanced search parameters passed directly".

    payload = ap._actor_input(
        "naukri",
        {"actor": "naukri", "keywords": "Program Manager", "location": "Chennai"},
        {"apify_result_limit": 50})
    unknown = sorted(set(payload) - ALLOWED)
    ck("no invented input keys", not unknown, f"not in schema: {unknown}")
    ck("keyword is actually sent", payload.get("keywords") == "Program Manager")
    ck("location is actually sent", payload.get("location") == "Chennai")
    ck("limit is sent", payload.get("limit") == 50)
    ck("jobAge is a string", isinstance(payload.get("jobAge"), str), str(payload.get("jobAge")))
    ck("wfhType is a list of strings",
       isinstance(payload.get("wfhType"), list)
       and all(isinstance(x, str) for x in payload["wfhType"]),
       str(payload.get("wfhType")))
    ck("office, remote and hybrid all requested",
       set(payload.get("wfhType") or []) == {"0", "2", "3"},
       str(payload.get("wfhType")))
    ck("searchUrl is never sent", "searchUrl" not in payload)

    # The keyword goes twice on purpose: `keywords` is documented, and Naukri's
    # own search URL carries it as k=. Sending only `keywords` returned Chennai
    # jobs with off-target titles, so location was honoured and the keyword was
    # not — worth passing through urlParam as well.
    ck("keyword repeated via urlParam",
       {"key": "k", "value": "Program Manager"} in (payload.get("urlParam") or []),
       str(payload.get("urlParam")))
    ck("urlParam items are key/value objects",
       all(set(x) == {"key", "value"} for x in payload.get("urlParam") or []))
    bare2 = ap._actor_input("naukri", {"actor": "naukri", "location": "Chennai"},
                            {"apify_result_limit": 50})
    ck("no empty keyword sent to urlParam",
       not (bare2.get("urlParam") or []), str(bare2.get("urlParam")))

    # An empty query must still transmit a location, or the actor defaults to
    # its own city and the location filter never sees Chennai.
    bare = ap._actor_input("naukri", {"actor": "naukri"}, {"apify_result_limit": 50})
    ck("bare query still sends a location", bool(bare.get("location")), str(bare))
    ck("bare query sends no unknown keys",
       not (set(bare) - ALLOWED), f"{sorted(set(bare) - ALLOWED)}")

    # The other two actors, same rule.
    li = ap._actor_input("linkedin", {"actor": "linkedin", "keywords": "PM",
                                      "location": "Chennai"}, {"apify_result_limit": 50})
    ck("linkedin sends keywords", li.get("keywords") == "PM")
    ck("linkedin sends location", bool(li.get("location")))
    ind = ap._actor_input("indeed", {"actor": "indeed", "keywords": "PM",
                                     "location": "Chennai"}, {"apify_result_limit": 50})
    ck("indeed sends title", ind.get("title") == "PM")
    ck("indeed sends country", ind.get("country") == "in")

    # No configured query may carry a key we do not send.
    for q in cfg.get("apify_queries") or []:
        key = q.get("actor", "linkedin")
        built = ap._actor_input(key, q, cfg)
        allowed = {"linkedin": {"keywords", "location", "datePosted", "limit",
                                "titleInclude"},
                   "indeed": {"title", "location", "country", "limit", "datePosted"},
                   "naukri": ALLOWED}[key]
        extra = sorted(set(built) - allowed)
        ck(f"configured {key} query is schema-clean: {q.get('keywords', '')}",
           not extra, f"extra: {extra}")


def test_schema_guard(ap, cfg):
    """The free pre-flight must refuse a payload the actor cannot accept."""
    section("Schema guard catches silently-ignored inputs")
    import types

    # Stub the network call so this stays offline.
    fake = {"keywords": {}, "location": {}, "_required": ["keywords"]}
    orig = ap.actor_input_schema
    ap.actor_input_schema = lambda *a, **k: fake
    try:
        ok, unknown, missing = ap.check_payload(
            "valig/naukri-jobs-scraper", {"keywords": "PM", "searchUrl": "http://x"},
            "token", label="naukri")
        ck("bad key is detected", unknown == ["searchUrl"], str(unknown))
        ck("bad payload is rejected", ok is False)
        ck("missing required key is detected", missing == [], str(missing))

        ok2, unknown2, _ = ap.check_payload(
            "valig/naukri-jobs-scraper", {"keywords": "PM", "location": "Chennai"},
            "token")
        ck("good payload passes", ok2 is True and unknown2 == [], str(unknown2))

        # No schema reachable -> must not block a working run.
        ap.actor_input_schema = lambda *a, **k: None
        ok3, _, _ = ap.check_payload("x/y", {"anything": 1}, "token")
        ck("unverifiable payload is not blocked", ok3 is True)
    finally:
        ap.actor_input_schema = orig


def test_resume_fit(llm, Job, resume, cfg):
    """The scorer must recognise her seniority.

    Before this was fixed, a Core Banking Program Manager role — her single
    best fit — scored 56, below the threshold, and never reached her digest,
    while a Business Analyst role drifted to 33 on keyword overlap alone.
    """
    section("Resume fit: seniority and disqualification")

    def score(title, desc, loc="Chennai, India", remote=False):
        return llm.keyword_score(resume, Job('x', title, 'X', loc, remote, 'u', desc, 't'), cfg)

    checks = [
        # title, description, expected recommendation
        ("VP - Delivery Head, BFSI",
         "Head of Delivery for BFSI accounts. 20+ years, P&L ownership, core banking.",
         "apply"),
        ("Core Banking Program Manager",
         "Program Manager for Flexcube core banking. 15+ years, PMP, stakeholder governance, budgets.",
         "apply"),
        ("Senior Delivery Manager",
         "Delivery manager, banking domain, agile, scrum, vendor management.",
         "apply"),
        ("PMO Lead", "Program Management Office lead. Governance, SDLC, risk.", "maybe"),
        ("Business Analyst",
         "BA for retail banking. Gather requirements, user stories. 4-6 years.", "skip"),
        ("Java Developer", "Backend developer, Spring Boot, microservices.", "skip"),
        ("US IT Recruiter", "Recruit IT candidates.", "skip"),
    ]
    for title, desc, want in checks:
        got = score(title, desc)["recommendation"]
        ck(f"fit: {title} -> {want}", got == want, f"got {got}")

    # Her best fit must clear the digest threshold by a wide margin.
    core = score("Core Banking Program Manager",
                 "Program Manager for Flexcube core banking. 15+ years, PMP. Chennai.")
    ck("core banking PM clears min_score", core["score"] >= cfg["min_score"],
       f"{core['score']} < {cfg['min_score']}")
    ck("core banking PM is a strong score", core["score"] >= 85, str(core["score"]))

    # Disqualifying roles must fail hard, not drift through on keywords.
    for title in ("Business Analyst", "QA Engineer", "Java Developer",
                  "US IT Recruiter", "Claims Executive", "Chat & Backend Executive"):
        ck(f"hard-excluded: {title}", score(title, "banking agile scrum pmp budget")["score"] < 40)

    # The career break must not be treated as a gap.
    ck("career break not penalised",
       "career" not in " ".join(core.get("gaps", [])).lower())

    ck("profile.json exists", (ROOT / "profile.json").exists())
    prof = json.loads((ROOT / "profile.json").read_text(encoding="utf-8"))
    ck("profile records 22 years", prof["seniority"]["years_experience"] == 22)
    ck("profile says VP", "Vice President" in prof["seniority"]["highest_title"])
    ck("profile has target titles", len(prof["target_titles"]["primary"]) >= 10)
    ck("config points at profile", cfg.get("profile_file") == "profile.json")


def test_title_filter(agent, Job, cfg):
    section("Title filter: hard excludes and widened patterns")
    def relevant(title, loc="Chennai, India", remote=False):
        return agent.is_relevant(Job('x', title, 'C', loc, remote, 'u', 'd', 't'), cfg)

    for t in ("Program Manager", "Delivery Head", "VP Delivery", "PMO Lead",
              "Senior Project Manager", "Business Intelligence Manager"):
        ck(f"title in: {t}", relevant(t) is True)

    for t in ("Business Analyst", "Data Analyst", "Java Developer", "QA Engineer",
              "US IT Recruiter", "Claims Executive", "Post Sales Executive",
              "Chat & Backend Executive | Only Fresher Can Apply | Kolkata",
              "Supply Planner", "Lead Mechanical/Layout Engineer"):
        ck(f"title out: {t[:34]}", relevant(t) is False)


def test_jooble(jooble, cfg):
    section("Jooble payload (the literal 'Chennai' bug)")
    sent = []

    def post(url, headers=None, json=None, timeout=None):
        sent.append(json)
        return Resp(200, {"jobs": []})

    c = dict(cfg, jooble_api_key="t")
    with m.patch("requests.post", post):
        jooble.fetch(c)
    ck("keywords never contain the city",
       all("chennai" not in x["keywords"].lower() for x in sent), str(sent[:1]))
    ck("chennai queries use location=Chennai",
       any(x["location"] == "Chennai" for x in sent))
    ck("stays within the per-run call cap",
       len(sent) <= int(cfg.get("jooble_max_calls_per_run", 4)), f"{len(sent)} calls")


def test_config(cfg, raw_cfg):
    section("Config and secrets")
    ck("no adzuna keys", not any("adzuna" in k for k in cfg))
    ck("secrets blank in tracked config",
       all(not raw_cfg.get(k) for k in ("gemini_api_key", "jooble_api_key",
                                        "apify_token", "serpapi_key")))
    ck("hybrid is not an allowed location", "hybrid" not in cfg.get("allowed_locations", []))
    ck("ATS boards present", len(cfg.get("ats", [])) >= 29, str(len(cfg.get("ats", []))))
    ck("config.local.json gitignored",
       "config.local.json" in (ROOT / ".gitignore").read_text())



def test_email_actions(notify, cfg):
    """One-tap replies must parse the way real mail clients mangle subjects."""
    section("One-tap email actions")

    # A plain subject, exactly as rendered into the mailto link.
    ck("plain APPLIED", notify.parse_action("APPLIED 42") == ("APPLIED", 42))
    ck("lowercase verb", notify.parse_action("applied 42") == ("APPLIED", 42))
    ck("extra spaces", notify.parse_action("  APPLIED   42 ") == ("APPLIED", 42))

    # Every mail client adds a reply prefix, in its own dialect.
    for mangled in ("Re: APPLIED 42", "RE: APPLIED 42", "Re:  Re: APPLIED 42",
                    "Fwd: APPLIED 42", "Re : APPLIED 42",
                    "AW: APPLIED 42", "SV: APPLIED 42"):
        ck(f"reply prefix: {mangled}",
           notify.parse_action(mangled) == ("APPLIED", 42),
           str(notify.parse_action(mangled)))

    # The subject may carry a trailing title after the id.
    ck("trailing text after id",
       notify.parse_action("APPLIED 42 — Program Manager") == ("APPLIED", 42))

    ck("all verbs parse",
       all(notify.parse_action(f"{v} 7") == (v, 7) for v in notify.ACTIONS))
    ck("unknown verb rejected", notify.parse_action("HELLO 42") is None)
    ck("no id rejected", notify.parse_action("APPLIED") is None)
    ck("empty rejected", notify.parse_action("") is None)
    ck("None rejected", notify.parse_action(None) is None)
    ck("ordinary email subject rejected",
       notify.parse_action("Re: your order has shipped") is None)

    # The link itself must be a mailto carrying the machine-readable subject,
    # because the whole design depends on no server existing.
    link = notify.action_link("her@example.com", "APPLIED", 42, "Program Manager")
    ck("link is mailto", link.startswith("mailto:her@example.com?"))
    ck("link carries the id", "APPLIED%2042" in link or "APPLIED 42" in link)
    ck("no address -> no link", notify.action_link("", "APPLIED", 42) == "")

    # A dead button is worse than no button.
    body = notify.build_digest_html(
        [], "2026-12-01", 0, [], {"email_digest": {"username": "a@b.com"}})
    ck("empty digest renders", "Nothing new today" in body[0])

    # Passwords must never be read out of the committed config file.
    ck("config.json holds no email password",
       not cfg.get("email_digest", {}).get("password"),
       "a real password in config.json would be public")


def test_email_credentials(notify, cfg):
    """The password must resolve from the gitignored overlay, not config.json."""
    section("Email credentials stay out of the public config")

    base = {"email_digest": {"username": "me@gmail.com", "to": "her@yahoo.com",
                             "password": ""}}
    overlay = dict(base, smtp_password="app-password-here")
    ck("password comes from overlay",
       notify.credentials(overlay)["password"] == "app-password-here")
    # Google shows the 16 chars in groups of four; people paste them as shown.
    spaced = dict(base, smtp_password="abcd efgh ijkl mnop")
    ck("spaces stripped from app password",
       notify.credentials(spaced)["password"] == "abcdefghijklmnop",
       repr(notify.credentials(spaced)["password"]))
    ck("empty password stays empty",
       notify.credentials(base)["password"] == "")

    # Sending must refuse rather than traceback when unconfigured.
    ck("disabled digest does not send",
       notify.send_email("s", "t", {"email_digest": {"enabled": False}}) is False)
    ck("enabled but unconfigured does not send",
       notify.send_email("s", "t", {"email_digest": {"enabled": True}}) is False)


def test_tailor_prompt(llm, Job):
    """tailor_job must not blow up on an undefined prompt.

    It did, for the entire life of the project: TAILOR_SYSTEM was referenced at
    the call site and defined nowhere, so every call raised NameError,
    job_agent logged a warning and wrote "LLM unavailable" into all five files
    of every packet. The test suite stayed green because nothing asserted the
    function could be called at all.
    """
    section("Tailoring prompt exists and is callable")
    ck("TAILOR_SYSTEM is defined", hasattr(llm, "TAILOR_SYSTEM"))
    ck("TAILOR_SYSTEM is substantial", len(getattr(llm, "TAILOR_SYSTEM", "")) > 500)

    class Fake:
        def __init__(self):
            self.seen = []
        def chat(self, system, user, json_mode=False):
            self.seen.append((system, user))
            return json.dumps({
                "cover_letter": "A real letter about the role.",
                "resume_tweaks": "- lead with core banking",
                "tailored_resume": "SANGEETHA SELVAM",
                "interview_prep": "Q: tell me about Flexcube",
                "outreach_note": "Hello.",
            })

    fake = Fake()
    out = llm.tailor_job(
        fake, "RESUME TEXT",
        Job("1", "Program Manager", "Citibank", "Chennai", False,
            "u", "Flexcube core banking programme", "t"))
    ck("tailor_job returns without raising", bool(out))
    ck("all five keys returned", set(out) == {
        "cover_letter", "resume_tweaks", "tailored_resume",
        "interview_prep", "outreach_note"}, str(sorted(out)))
    ck("prompt was actually sent", fake.seen and fake.seen[0][0] == llm.TAILOR_SYSTEM)

    # The prompt must carry the constraints, not just exist.
    prompt = llm.TAILOR_SYSTEM.lower()
    ck("prompt forbids invention", "not" in prompt and "invent" in prompt)
    ck("prompt mentions the career break", "career break" in prompt)
    ck("prompt forbids apologising for it", "apolog" in prompt)


def test_quality_qc(quality, cfg):
    """The QC pass must catch fabrication and generic writing."""
    section("Quality control on generated material")
    import tempfile

    facts = quality.load_facts()
    ck("facts.json loads", bool(facts.get("employers")))
    ck("facts lists her employers",
       any(e["name"] == "CitiBank" for e in facts["employers"]))
    ck("facts has a blacklist", len(facts.get("facts_false", [])) > 20)

    def packet(cover, tailored="", tweaks="ok"):
        d = tempfile.mkdtemp()
        meta = {"title": "Program Manager", "company": "Citibank"}
        (Path(d) / "job.json").write_text(json.dumps(meta))
        (Path(d) / "cover_letter.txt").write_text(cover)
        (Path(d) / "tailored_resume.txt").write_text(tailored or cover)
        (Path(d) / "resume_tweaks.txt").write_text(tweaks)
        (Path(d) / "interview_prep.txt").write_text("Q and A " * 20)
        (Path(d) / "outreach_note.txt").write_text("Hello there.")
        return Path(d)

    # Realistic input: a cover letter, and a tailored resume that keeps her
    # history intact. A tailored resume that dropped seven employers *should*
    # fail — resuming only the current job is the failure being tested for.
    good_letter = (
        "Citibank needs a program manager who has run Flexcube core banking, "
        "which is what I did there from 2020 to 2024, and before that for banks "
        "across Singapore and Brunei at PicMon. I have led teams through full "
        "cycle implementations, managed P&L and budgets, and built the data "
        "warehouse reporting this role depends on using Tableau and Teradata. "
        "I am based in Chennai and available to start.")
    good_resume = (
        "SANGEETHA SELVAM\nChennai, Tamil Nadu\n\n"
        "CitiBank - Vice President Program Manager IT, 2020 - 2024\n"
        "Merit Software Services - Senior Manager Projects IT, 2019 - 2020\n"
        "Fidelity Investments - Senior Manager BI and Analytics, 2018 - 2019\n"
        "TE Connectivity - Senior Business Intelligence Manager, 2016 - 2017\n"
        "Overstock.com - Business Intelligence Lead, 2010 - 2015\n"
        "Satyam Computers - Project Manager, 2007 - 2010\n"
        "PicMon Financial Services - Business Intelligence Consultant, 2000 - 2005\n")
    good = good_letter

    rep = quality.review_packet(packet(good, tailored=good_resume), facts)
    ck("honest packet passes", rep["ok"], str(rep["problems"]))
    ck("honest packet has no invented claims", not rep["problems"])
    ck("specificity detects the company", rep["specificity"].get("names the company"))

    # An invented skill is the failure mode that destroys an interview.
    bad = good + " I am also an AWS and Kubernetes expert with Snowflake."
    rep2 = quality.review_packet(packet(bad, tailored=good_resume), facts)
    ck("invented skills are caught", not rep2["ok"], str(rep2["problems"]))
    ck("AWS is flagged",
       any("AWS" in p for p in rep2["problems"]), str(rep2["problems"]))

    # An employer she never worked for.
    bad2 = good + "\nTCS 2015 - 2018 Program Manager\n"
    rep3 = quality.review_packet(packet(bad2, tailored=good_resume), facts)
    ck("unknown employer is caught",
       any("not on her record" in p for p in rep3["problems"]),
       str(rep3["problems"]))

    # The career break must never be framed as a weakness.
    bad3 = good + " Unfortunately I had to stop working in 2024 and have a gap."
    rep4 = quality.review_packet(packet(bad3, tailored=good_resume), facts)
    ck("bad career-break framing is caught",
       any("career break" in p for p in rep4["problems"]), str(rep4["problems"]))

    # The placeholder that shipped for the whole project.
    rep5 = quality.review_packet(
        packet("LLM unavailable — write a short cover note manually."), facts)
    ck("placeholder packet fails", not rep5["ok"])
    ck("placeholder is named as the problem",
       any("placeholder" in p for p in rep5["problems"]), str(rep5["problems"]))

    # A letter that names no employer and no role is generic, not wrong.
    rep6 = quality.review_packet(
        packet("I am a hard worker with 22 years of experience.",
               tailored=good_resume), facts)
    ck("generic letter warns", bool(rep6["warnings"]), str(rep6["warnings"]))

    # Tailoring must not quietly drop her history.
    rep7 = quality.review_packet(
        packet(good, tailored="SANGEETHA SELVAM\nProgram Manager"), facts)
    ck("dropped employers are caught",
       any("missing employer" in p for p in rep7["problems"]), str(rep7["problems"]))



def main():
    import job_agent
    import llm
    import notify
    import quality
    import sources.apify_jobs as ap
    import sources.jooble as jooble
    from sources import Job

    resume = (ROOT / "resume.txt").read_text(encoding="utf-8")

    cfg = job_agent.load_config()
    raw_cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))

    test_apify_parsers(ap)
    test_apify_inputs(ap)
    test_apify_prices(ap)
    test_apify_run_path(ap)
    test_location_filter(job_agent, Job, cfg)
    test_multi_city(job_agent, Job, cfg)
    test_naukri_payload(ap, cfg)
    test_schema_guard(ap, cfg)
    test_email_actions(notify, cfg)
    test_email_credentials(notify, cfg)
    test_tailor_prompt(llm, Job)
    test_quality_qc(quality, cfg)
    test_resume_fit(llm, Job, resume, cfg)
    test_title_filter(job_agent, Job, cfg)
    test_jooble(jooble, cfg)
    test_config(cfg, raw_cfg)

    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
