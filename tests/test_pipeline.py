"""Offline tests (no network, no API cost). Run:
.venv/bin/python -c "import tests.test_pipeline as t; [getattr(t,n)() for n in dir(t) if n.startswith('test_')]; print('ok')"
"""
from __future__ import annotations

import re
import tempfile
from datetime import date
from pathlib import Path

from jobportal import demo, rating
from jobportal.config import load_settings
from jobportal.h1b import H1BIndex, normalize, text_signal
from jobportal.history import SeenJobs
from jobportal.report import email_body, render_briefing
from jobportal.screen import ExcludedPlaces, location_check, place_is_us, screen, title_ok, work_mode
from jobportal.sources import jsearch_job, salary_from_text

FIXTURES = Path(__file__).parent / "fixtures"
EXAMPLE = FIXTURES / "example_settings.yaml"   # fixed example rules, so your own config never breaks these tests
S = load_settings(EXAMPLE)                    # the example, in OPT mode
S_H1B = load_settings(EXAMPLE)                # the same, in H-1B-transfer mode, for the tests of that mode
S_H1B["h1b"] = {**S_H1B["h1b"], "mode": "h1b"}
TODAY = date(2026, 10, 9)
CA = ExcludedPlaces(S["location"]["exclude_states"], S["location"]["exclude_areas"])


def _loc(location, **kw):
    return location_check({"source": "jsearch", "country": "US", "location": location, "locations": [location], **kw},
                          CA, True)[0]


def test_titles():
    s = S["search"]
    # senior and above, plus first-line engineering managers
    for t in ["Senior Salesforce Developer", "Lead Salesforce Engineer", "Sr. SFDC Developer", "Salesforce Technical Lead",
              "Salesforce Tech Lead", "Staff Salesforce Engineer", "Staff Software Engineer-Salesforce",
              "Principal Salesforce Developer", "Salesforce Architect", "Salesforce Developer III",
              "Salesforce Engineering Manager", "Manager, Salesforce Development", "Salesforce Development Manager",
              "Associate Manager, Salesforce Engineering", "Senior Salesforce DevOps Engineer"]:
        assert title_ok(t, s), t
    for t in ["Salesforce Developer", "Salesforce Engineer", "Salesforce Engineer II", "Salesforce Developer I",
              "Junior Salesforce Developer", "Associate Salesforce Developer", "Salesforce Administrator",
              "Senior Manager, Salesforce Engineering", "Director, Salesforce Engineering", "Head of Salesforce",
              "Salesforce Product Manager", "Salesforce Project Manager", "Salesforce Program Manager",
              "Salesforce Account Manager", "Salesforce Business Systems Manager", "Salesforce Release Manager",
              "Salesforce QA Engineer", "Account Executive, Salesforce", "Senior Java Developer"]:
        assert not title_ok(t, s), t


def test_locations():
    assert place_is_us("Austin, TX") and place_is_us("Remote - United States")
    assert place_is_us("Bangalore, Karnataka, India") is False and place_is_us("Toronto, ON") is False
    assert place_is_us("Remote") is None
    assert _loc("Austin, TX") and _loc("Remote - US") and _loc("Remote")
    for ca in ["San Francisco, CA", "Irvine, CA", "Los Angeles, California", "San Diego", "Sacramento, CA", "Bay Area"]:
        assert not _loc(ca), ca
    assert _loc("Pasadena, TX") and _loc("Portland, OR")  # a CA city name in another state is fine
    assert _loc("Irvine, CA", remote=True)                 # remote job, company in California: kept
    assert not _loc("London, UK") and not _loc("Toronto, ON")
    assert _loc("New York, NY / San Francisco, CA")         # another US city is listed
    assert location_check({"source": "jsearch", "country": "US", "location": "x", "locations": ["Oakland, CA"]}, CA, True) \
        == (False, "only in CA")
    assert location_check({"source": "jsearch", "country": "IN", "location": "Remote", "locations": ["Remote"]}, CA, True) \
        == (False, "outside the US")


def test_h1b_names_and_phrases():
    assert normalize("Acme Analytics, Inc.") == normalize("ACME ANALYTICS INC") == "ACME ANALYTICS"
    assert normalize("Foo LLC dba Bar") == "FOO"
    idx = H1BIndex({"PURE STORAGE": {"name": "PURE STORAGE INC", "initial": 1, "continuing": 2, "denials": 0},
                    "ACME HOLDINGS EAST": {"name": "ACME HOLDINGS EAST LLC", "initial": 5, "continuing": 5, "denials": 0},
                    "ELASTICSEARCH": {"name": "ELASTICSEARCH INC", "initial": 4, "continuing": 4, "denials": 0}},
                   [2023], {"Elastic": "Elasticsearch Inc"})
    assert idx.lookup("Pure Storage").exact and idx.lookup("purestorage").exact
    assert not idx.lookup("Acme").exact and idx.lookup("Acme").approvals == 10
    assert idx.lookup("Elastic").employer == "ELASTICSEARCH INC"
    assert idx.lookup("Nobody Corp") is None
    hb = S["h1b"]
    sig = lambda t: text_signal(t, hb["no_sponsorship_patterns"] + hb["restricted_patterns"], hb["sponsorship_patterns"],
                                hb["transfer_patterns"])[0]
    # real postings that slipped through before (2026-10-12) plus common variants
    for no in ["Must be authorized to work in the US without sponsorship.",
               "We are unable to sponsor employment visas at this time.",
               "UA does not offer sponsorship of job applicants for employment-based work authorization for this position.",
               "Please note, this role is not able to offer visa transfer or sponsorship now or in the future.",
               "Sponsorship is not available for this role.", "Visa sponsorship: N/A", "We cannot transfer H-1B visas.",
               "H1B candidates will not be considered.", "No H1B.", "U.S. Citizens only.", "U.S. Citizenship is required.",
               "Only US Citizens and Green Card holders.", "USC/GC only, W2.", "GC-EAD, USC",
               "Requires an active Secret clearance.", "Public Trust is preferred.", "DoD Salesforce Release Engineer"]:
        assert sig(no) == "no", no
    for yes in ["Visa sponsorship is available for this role.", "We will sponsor H-1B for the right candidate.",
                "H-1B transfer candidates are encouraged to apply. We are unable to sponsor new H-1B petitions.",
                "U.S. Citizens, Green Card Holders, EAD Holders, and H-1B transfer candidates are encouraged to apply.",
                "Sponsorship: available"]:
        assert sig(yes) == "yes", yes
    for neither in ["No security clearance required.", "Clearance not required.",
                    "Open to US citizens, green card holders and H-1B visa holders.",
                    "We do not discriminate on the basis of race.", "Experience with Shield, not just Sales Cloud."]:
        assert sig(neither) != "no", neither
    assert sig("Great benefits and a fun team.") is None


def test_screen_demo_jobs():
    res = screen(demo.example_jobs(TODAY), S_H1B, demo.example_h1b_index(), TODAY)
    kept = {j["company"]: j for j in res["jobs"]}
    assert set(kept) == {"Acme Analytics", "Northwind Health", "Globex Consulting", "Initech", "Brightline Software"}
    acme = kept["Acme Analytics"]
    assert acme["key"] == "jsearch:demo1" and acme["via"] == "LinkedIn" and acme["also_via"] == ["Dice", "Glassdoor"]
    assert kept["Acme Analytics"]["sponsor"]["status"] == "history"
    assert kept["Northwind Health"]["sponsor"]["status"] == "posting"  # "H-1B transfers welcome"
    assert kept["Brightline Software"]["sponsor"]["status"] == "unknown"
    assert "Agentforce" in kept["Acme Analytics"]["gaps"]
    d = res["dropped"]
    assert d["says no sponsorship"] == 1 and d["only in CA"] == 1 and d["outside the US"] == 1
    assert d["title"] == 1 and d["excluded company"] == 1 and d["older than 30 days"] == 1
    assert d["not full-time"] == 1  # the 12-month W2 contract
    assert [n["company"] for n in res["no_sponsor"]] == ["Umbrella Corp"]


def test_jsearch_result_shape():
    j = jsearch_job({"job_id": "abc", "job_title": "Senior Salesforce Developer", "employer_name": "Acme",
                     "job_city": "Austin", "job_state": "TX", "job_country": "US", "job_is_remote": False,
                     "job_apply_link": "https://x", "job_description": "<p>LWC &amp; Apex</p>",
                     "job_posted_at_timestamp": 1791504000, "job_min_salary": 150000, "job_max_salary": 180000,
                     "job_salary_period": "YEAR", "job_publisher": "LinkedIn",
                     "apply_options": [{"publisher": "LinkedIn"}, {"publisher": "Dice"}, {"publisher": "Glassdoor"}]})
    assert j["key"] == "jsearch:abc" and j["location"] == "Austin, TX" and j["description"] == "LWC & Apex"
    assert j["via"] == "LinkedIn" and j["also_via"] == ["Dice", "Glassdoor"] and j["salary"] == "$150k–$180k/yr"
    r = jsearch_job({"job_id": "r", "job_title": "t", "job_is_remote": True, "job_city": "Irvine", "job_state": "CA"})
    assert r["remote"] and r["location"] == "Remote (company in Irvine, CA)"
    a = jsearch_job({"job_id": "a", "job_title": "t", "job_is_remote": True, "job_location": "Anywhere",
                     "job_salary_string": "60–68 an hour", "job_country": None})
    assert a["location"] == "Remote" and a["salary"] == "60–68 an hour" and a["country"] == "US"


def test_work_mode():
    j = lambda title="Senior Salesforce Developer", location="Austin, TX", description="", **kw: \
        {"title": title, "location": location, "description": description, **kw}
    assert work_mode(j(description="Hybrid schedule: 3 days a week in the office.")) == "Hybrid"
    assert work_mode(j(description="Must work 2 days per week on site.", remote=True)) == "Hybrid"  # beats Google's flag
    assert work_mode(j(title="Sr Salesforce Dev - Hybrid")) == "Hybrid"
    assert work_mode(j(location="Remote")) == "Remote" and work_mode(j(remote=True)) == "Remote"
    assert work_mode(j(description="This is a fully remote position.")) == "Remote"
    assert work_mode(j(description="This role is on-site in Austin.")) == "On-site"
    assert work_mode(j(description="Build LWC components.")) == "Likely on-site"
    assert work_mode(j(description="Experience with hybrid cloud architectures.")) == "Likely on-site"


def test_salary_from_posting_text():
    cases = {"The base pay range for this role is $130,000 - $160,000 per year.": "$130k–$160k/yr",
             "Pay: $60-$68/hr on W2.": "$60–$68/hr", "Salary: $145K to $175K": "$145k–$175k/yr",
             "Compensation $120,000.00 – $150,000.00 USD annually": "$120k–$150k/yr",
             "$55.00 - $65.00 an hour": "$55–$65/hr", "Rate: $75 per hour": "$75/hr",
             "We grew from $5 - $10 million in revenue.": None, "401k match up to $5,000.": None, "No pay here.": None}
    for text, want in cases.items():
        assert salary_from_text(text) == want, (text, salary_from_text(text))
    # Google's own salary wins; the posting text is only the fallback
    j = jsearch_job({"job_id": "s", "job_title": "t", "job_description": "Base pay $130,000 - $160,000 per year."})
    assert j["salary"] == "$130k–$160k/yr"
    j = jsearch_job({"job_id": "s", "job_title": "t", "job_salary_string": "150K–180K a year",
                     "job_description": "Base pay $130,000 - $160,000 per year."})
    assert j["salary"] == "150K–180K a year"


def test_one_slow_search_does_not_fail_the_run():
    import requests
    from jobportal import sources
    from jobportal.config import Secrets
    calls = []

    def fake_get_json(url, params=None, headers=None):
        calls.append(params["query"])
        if params["query"].startswith("slow"):
            raise requests.Timeout("read timed out")
        return {"data": {"jobs": [{"job_id": params["query"], "job_title": "Senior Salesforce Developer",
                                   "employer_name": "Acme", "job_city": "Austin", "job_state": "TX"}]}}

    real, real_sleep = sources.get_json, sources.time.sleep
    sources.get_json, sources.time.sleep = fake_get_json, lambda s: None
    try:
        jobs, problems = sources.jsearch({}, ["slow one", "fast one"], lambda t: True, Secrets(rapidapi_key="k"))
        assert len(jobs) == 1 and problems == ['"slow one": Timeout'] and calls.count("slow one in United States") == 2
        try:
            sources.jsearch({}, ["slow a", "slow b"], lambda t: True, Secrets(rapidapi_key="k"))
            assert False, "every search failing must be an error"
        except RuntimeError as e:
            assert "every search failed" in str(e)
    finally:
        sources.get_json, sources.time.sleep = real, real_sleep


def test_full_time_part_time_contract():
    from jobportal.screen import employment_kind, hours_ok
    job = lambda title, types=(), desc="": {"title": title, "employment_types": list(types), "description": desc}
    full, part = {"FULLTIME"}, {"PARTTIME"}
    # the title decides when it says so
    assert employment_kind(job(".NET Programmer - Contract - Remote", ["FULLTIME"])) == {"CONTRACTOR"}
    assert employment_kind(job("Customer Support - Part Time", ["FULLTIME"])) == {"PARTTIME"}
    assert employment_kind(job("Salesforce Developer (C2C)")) == {"CONTRACTOR"}
    # clear contract wording in the description beats Google's "full-time" label
    assert employment_kind(job("Senior Salesforce Developer", ["FULLTIME"], "This is a 12-month W2 contract.")) == {"CONTRACTOR"}
    assert employment_kind(job("Senior Salesforce Developer", ["FULLTIME"], "Duration: 6 months")) == {"CONTRACTOR"}
    # "contract" as a subject area is not a contract job
    assert employment_kind(job("Senior Salesforce Developer", ["FULLTIME"], "Build contract management and CLM flows.")) == {"FULLTIME"}
    # Main profile: full-time only
    assert hours_ok(job("Senior Salesforce Developer", ["FULLTIME"]), full)
    assert not hours_ok(job("Senior Salesforce Developer", ["CONTRACTOR"]), full)
    assert not hours_ok(job("Salesforce Lead - Contract to Hire", ["FULLTIME"]), full)
    assert not hours_ok(job("Senior Salesforce Developer (Part-Time)"), full)
    assert hours_ok(job("Senior Salesforce Developer"), full)                      # unknown: kept
    # Partner profile: part-time only, no contracts
    assert hours_ok(job("Customer Support Specialist", ["PARTTIME"]), part)
    assert not hours_ok(job("AI Code Evaluator", ["CONTRACTOR"]), part)
    assert not hours_ok(job("AI Code Evaluator (Part-Time, 1099)"), part)        # part-time but a contract
    assert not hours_ok(job("Virtual Assistant (Full-Time)", ["FULLTIME", "PARTTIME"]), part)
    assert not hours_ok(job(".NET Developer", ["FULLTIME"]), part)


def test_partner_profile():
    """H-4 EAD: no sponsorship check, remote + part-time/contract only, no senior roles, citizens-only dropped."""
    from jobportal.config import load_settings as load
    k = load(EXAMPLE, "partner", FIXTURES / "profiles")
    assert k.profile == "partner" and k["h1b"]["mode"] == "ead" and k.output_dir.name == "partner"
    assert S["h1b"]["mode"] == "opt" and S.profile is None  # the main profile is untouched
    res = screen(demo.example_jobs(TODAY, "partner"), k, None, TODAY)
    kept = {j["company"]: j for j in res["jobs"]}
    assert set(kept) == {"Brightpath Software", "Northwind Retail"}  # the AI evaluator role is a contract
    # "without sponsorship" is fine on an EAD; the job counts as open to them
    assert kept["Brightpath Software"]["sponsor"]["status"] == "ead"
    assert all(j["work_mode"] == "Remote" for j in kept.values())
    d = res["dropped"]
    assert d["not remote"] == 1 and d["not part-time"] == 2 and d["title"] == 1
    assert d["US citizens / green card / clearance only"] == 1
    # the partner briefing renders with its own wording
    to_ai = res["jobs"]
    ctx = {"run_name": "t", "date": "2026-10-13", "date_long": "Tue", "date_short": "Tue, Oct 13", "generated_at": "4:00 AM",
           "demo": True, "model": None, "cost_usd": 0, "analysis": rating.rate(to_ai, k, TODAY), "no_ai_reason": "",
           "max_jobs": 25, "h1b_years": "", "sources": {}, "dropped": d, "no_sponsor": [],
           "scored": rating.attach_scores(rating.rate(to_ai, k, TODAY), to_ai), "more_new": [], "unverified": [], "still_open": [],
           "brief": dict(k["briefing"]), "profile": "partner",
           "counts": {"raw": 7, "new": 2, "scored": 2, "unverified": 0, "no_sponsor": 1, "still_open": 0,
                      "seen_before": 0, "strong": 1}}
    html = render_briefing(ctx)
    assert "H-4 EAD" in html and ">Work auth<" in html and "with H-1B evidence" not in html
    from jobportal.report import email_subject
    assert "Partner: 2 new remote part-time jobs" in email_subject(ctx)


def test_history_marks_jobs_seen():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "seen.csv"
        jobs = screen(demo.example_jobs(TODAY), S, demo.example_h1b_index(), TODAY)["jobs"]
        seen = SeenJobs(path)
        new, old = seen.split(jobs)
        assert len(new) == 5 and not old
        seen.record(jobs, "2026-10-09", {jobs[0]["key"]: {"fit_score": 88, "verdict": "Strong match"}})
        seen.save()
        again = SeenJobs(path)
        new, old = again.split(jobs)
        assert not new and len(old) == 5
        assert next(j for j in old if j["key"] == jobs[0]["key"])["seen"]["fit_score"] == "88"
        # an earlier match that no longer has H-1B evidence must not come back as "still open"
        assert all(j["sponsor"]["status"] != "unknown" for j in old if j["key"] == jobs[0]["key"])
        # the same job found later on a different source is not "new"
        moved = {**jobs[0], "key": "jsearch:other-id"}
        assert again.find(moved) is not None


def test_scores_join_back_and_render():
    jobs = screen(demo.example_jobs(TODAY), S, demo.example_h1b_index(), TODAY)["jobs"]
    to_ai = [j for j in jobs if j["sponsor"]["status"] != "unknown"]
    analysis = rating.rate(to_ai, S, TODAY)
    scored = rating.attach_scores(analysis, to_ai)
    assert len(scored) == len(to_ai) and scored[0]["ai"]["fit_score"] >= scored[-1]["ai"]["fit_score"]
    ctx = {"run_name": "test", "date": "2026-10-09", "date_long": "Friday", "date_short": "Fri, Oct 9",
           "generated_at": "7:00 AM", "demo": True, "model": None, "cost_usd": 0, "analysis": analysis,
           "no_ai_reason": "", "max_jobs": 30, "h1b_years": "FY2021–FY2023", "sources": {"demo": {"count": 12}},
           "dropped": {"title": 1}, "no_sponsor": [], "scored": scored, "more_new": [], "unverified": [],
           "still_open": [{**jobs[0], "seen": {"fit_score": "80", "first_seen": "2026-10-01"}}],
           "counts": {"raw": 12, "new": 5, "scored": 4, "unverified": 1, "no_sponsor": 1, "still_open": 1,
                      "seen_before": 0, "strong": 1}}
    html = render_briefing(ctx)
    assert "Why you fit" in html and "Score: skills" in html and "How the score works" in html
    assert "Interview prep" not in html and "Claude" not in html and "Earlier good matches" in html
    assert ">Salary<" in html and "Not stated" in html and "$150k–$185k/yr" in html
    assert ">Work mode<" in html and any(m in html for m in ("Hybrid", "Remote", "On-site"))
    body, plain = email_body(ctx)
    assert scored[0]["url"] in body and scored[0]["title"] in plain
    assert ">Salary<" in body and "$150k–$185k/yr" in body and "Earlier good matches" in body
    assert ">Work mode<" in body
    # with no rating, the jobs still render (pre-rank instead of fit score)
    assert "PRE-RANK" in render_briefing({**ctx, "analysis": None, "scored": to_ai, "no_ai_reason": "--no-ai"})


def test_standard_rating():
    """The rule-based rating: same input, same score; gaps, scams and years count; honest wording."""
    import copy
    import sys
    base = {"key": "t1", "title": "Senior Salesforce Developer", "company": "Acme", "location": "Austin, TX",
            "posted": "2026-10-08", "salary": "$150k/yr", "work_mode": "Hybrid",
            "sponsor": {"status": "history", "label": "120 H-1B approvals (FY2021-FY2023)", "detail": "USCIS: ACME INC"},
            "description": ("Build Lightning Web Components and Apex triggers, batch Apex and REST integrations. "
                            "Sales Cloud and Service Cloud. Gearset CI/CD, Git, MuleSoft, platform events, SFDX. "
                            "Platform Developer II preferred. Mentor the team. " * 3)}
    S = S_H1B  # noqa: N806 — this test covers the transfer-mode wording; OPT wording is in test_opt_mode
    one = rating.rate_job(base, 1, S, TODAY)
    assert one == rating.rate_job(copy.deepcopy(base), 1, S, TODAY)  # deterministic
    assert one["verdict"] == "Strong match" and one["fit_score"] >= 85 and one["apply_priority"] == "Apply today"
    assert one["breakdown"]["work_auth"] == 20 and one["breakdown"]["details"] == 20
    assert "confirm with the recruiter" in one["h1b_note"]  # evidence, not a guarantee

    gappy = rating.rate_job({**base, "description": base["description"] + " CPQ, Data Cloud and Agentforce required."},
                            1, S, TODAY)
    assert gappy["fit_score"] == one["fit_score"] - 18 and len([g for g in gappy["gaps"] if "not on your resume" in g]) == 3
    assert any(t.startswith("Don't claim CPQ") for t in gappy["resume_tips"])  # never suggest claiming a gap skill
    assert not any("CPQ" in t and "Put your" in t for t in gappy["resume_tips"])

    scam = rating.rate_job({**base, "description": base["description"] + " Interviews are held on Telegram chat."}, 1, S, TODAY)
    assert scam["fit_score"] <= 20 and scam["apply_priority"] == "Skip" and "Possible scam" in scam["gaps"][0]

    assert rating.years_asked("You have 10+ years of Salesforce experience and 3 years leading teams.") == 10
    assert rating.years_asked("Experience: 5-7 years in Apex.") == 5
    senior = {**base, "description": base["description"] + " Requires 12+ years of experience."}
    s2 = load_settings(EXAMPLE)
    s2["h1b"] = S_H1B["h1b"]
    s2["rating"] = {"years_experience": 8}
    stretch = rating.rate_job(senior, 1, s2, TODAY)
    assert stretch["breakdown"]["level"] == 5 and any("12+ years" in g for g in stretch["gaps"])

    analysis = rating.rate([base, {**base, "key": "t2", "company": "Globex", "salary": None}], S, TODAY)
    assert [m["id"] for m in analysis["matches"]] == ["J1", "J2"]  # best first
    assert analysis["headline"].startswith("Best match today") and analysis["action_plan"]
    assert any(d["skill"] == "Lightning Web Components" and d["on_your_resume"] for d in analysis["skills_in_demand"])
    assert all(not k.startswith("_") for m in analysis["matches"] for k in m)
    assert "anthropic" not in sys.modules  # no AI library is loaded


def test_career_sites():
    """Company career-site feeds (Greenhouse, Lever, Ashby, SmartRecruiters): parsed into the same job shape,
    title-filtered, screened like any other job, and merged with the same job found through JSearch."""
    import requests
    from jobportal import careers, sources
    from jobportal.config import Secrets
    from jobportal.screen import dedupe_key, employment_kind
    desc = "<p>Build Lightning Web Components and Apex. 7+ years of Salesforce experience.</p>"
    feeds = {
        "boards-api.greenhouse.io/v1/boards/acme/jobs": {"jobs": [
            {"id": 11, "title": "Senior Salesforce Developer", "location": {"name": "Austin, TX"},
             "absolute_url": "https://boards.greenhouse.io/acme/jobs/11", "updated_at": "2026-10-08T10:00:00-05:00",
             "first_published": "2026-10-07T09:00:00-05:00"},
            {"id": 12, "title": "Account Executive", "location": {"name": "Austin, TX"}}]},
        "boards-api.greenhouse.io/v1/boards/acme/jobs/11": {"id": 11, "content": "&lt;p&gt;Build LWC and Apex.&lt;/p&gt;"},
        "api.lever.co/v0/postings/globex": [
            {"id": "lv-1", "text": "Lead Salesforce Engineer", "hostedUrl": "https://jobs.lever.co/globex/lv-1",
             "categories": {"location": "Remote - US", "commitment": "Full-time"}, "workplaceType": "remote",
             "country": "US", "createdAt": 1791460800000, "descriptionPlain": "Own our Salesforce org.",
             "lists": [{"text": "Requirements", "content": "<li>Apex</li><li>LWC</li>"}],
             "salaryRange": {"min": 160000, "max": 190000, "currency": "USD", "interval": "per-year-salary"}},
            {"id": "lv-2", "text": "Senior Salesforce Developer", "hostedUrl": "https://jobs.lever.co/globex/lv-2",
             "categories": {"location": "Toronto", "commitment": "Contract"}, "country": "CA", "createdAt": 1791460800000,
             "descriptionPlain": "6-month contract."}],
        "api.ashbyhq.com/posting-api/job-board/initech": {"jobs": [
            {"id": "ab-1", "title": "Staff Salesforce Engineer", "location": "New York, NY",
             "secondaryLocations": [{"location": "San Francisco, CA"}], "isRemote": False, "isListed": True,
             "employmentType": "FullTime", "jobUrl": "https://jobs.ashbyhq.com/initech/ab-1",
             "publishedAt": "2026-10-06T12:00:00.000+00:00", "descriptionPlain": "Apex and LWC.",
             "address": {"postalAddress": {"addressCountry": "United States"}},
             "compensation": {"compensationTierSummary": "$170K – $210K"}},
            {"id": "ab-2", "title": "Senior Salesforce Developer", "isListed": False, "location": "Remote"}]},
        "api.smartrecruiters.com/v1/companies/Umbrella/postings": {"totalFound": 1, "content": [
            {"id": "sr-1", "name": "Senior Salesforce Developer", "releasedDate": "2026-10-05T16:54:54.835Z",
             "location": {"city": "Chicago", "region": "IL", "country": "us", "remote": False},
             "typeOfEmployment": {"label": "Full-time"}}]},
        "api.smartrecruiters.com/v1/companies/Umbrella/postings/sr-1": {
            "postingUrl": "https://jobs.smartrecruiters.com/Umbrella/sr-1",
            "jobAd": {"sections": {"jobDescription": {"text": desc}, "qualifications": {"text": "<li>Apex</li>"}}}},
    }

    def fake_get_json(url, params=None, headers=None):
        key = url.split("://", 1)[1]
        if key not in feeds:
            resp = requests.Response()
            resp.status_code = 404
            raise requests.HTTPError("404", response=resp)
        return feeds[key]

    cfg = {"companies": [{"name": "Acme Analytics", "ats": "greenhouse", "board": "acme"},
                         {"name": "Globex", "ats": "lever", "board": "globex"},
                         {"name": "Initech", "ats": "ashby", "board": "initech"},
                         {"name": "Umbrella Corp", "ats": "smartrecruiters", "board": "Umbrella"},
                         {"name": "Gone Inc", "ats": "greenhouse", "board": "gone"},
                         {"name": "Typo", "ats": "workday", "board": "x"}]}
    real, real_sleep = careers.get_json, careers.time.sleep
    careers.get_json, careers.time.sleep = fake_get_json, lambda s: None
    try:
        jobs, problems, checked = careers.careers(cfg, lambda t: title_ok(t, S["search"]))
        assert checked == 6
        by = {j["key"]: j for j in jobs}
        assert set(by) == {"greenhouse:acme:11", "lever:globex:lv-1", "lever:globex:lv-2", "ashby:initech:ab-1",
                           "smartrecruiters:Umbrella:sr-1"}  # Account Executive and the unlisted job are skipped
        gh = by["greenhouse:acme:11"]
        assert gh["description"] == "Build LWC and Apex." and gh["posted"] == "2026-10-07" and gh["location"] == "Austin, TX"
        assert gh["source"] == "careers" and gh["via"] == "Acme Analytics careers site" and gh["company"] == "Acme Analytics"
        lv = by["lever:globex:lv-1"]
        assert lv["remote"] is True and lv["salary"] == "$160k–$190k/yr" and lv["employment_types"] == ["FULLTIME"]
        assert "• Apex" in lv["description"] and lv["country"] == "US" and lv["posted"] == "2026-10-08"
        assert employment_kind(by["lever:globex:lv-2"]) == {"CONTRACTOR"}
        ab = by["ashby:initech:ab-1"]
        assert ab["salary"] == "$170K – $210K" and ab["locations"] == ["New York, NY", "San Francisco, CA"]
        sr = by["smartrecruiters:Umbrella:sr-1"]
        assert sr["location"] == "Chicago, IL" and "7+ years" in sr["description"] and sr["country"] == "US"
        assert sr["url"] == "https://jobs.smartrecruiters.com/Umbrella/sr-1"
        assert any("Gone Inc: HTTP 404" in p for p in problems) and any("unknown hiring system 'workday'" in p for p in problems)

        # screened like any other job: the Canadian contract job is dropped, New York + San Francisco is kept
        res = screen(jobs, S, None, TODAY)
        kept = {j["key"] for j in res["jobs"]}
        assert "lever:globex:lv-2" not in kept and "ashby:initech:ab-1" in kept and "greenhouse:acme:11" in kept

        # the same job through JSearch and the careers site is shown once, listed on both
        js = jsearch_job({"job_id": "x", "job_title": "Senior Salesforce Developer", "employer_name": "Acme Analytics, Inc.",
                          "job_city": "Austin", "job_state": "TX", "job_publisher": "LinkedIn",
                          "job_description": "Build LWC and Apex.", "job_posted_at_datetime_utc": "2026-10-08T00:00:00Z"})
        assert dedupe_key(js) == dedupe_key(gh)
        both = screen([js, gh], S, None, TODAY)
        assert len(both["jobs"]) == 1 and both["dropped"]["duplicate (same job listed twice)"] == 1
        one = both["jobs"][0]
        assert {one["via"], *one["also_via"]} == {"LinkedIn", "Acme Analytics careers site"}

        # every company failing is an error; no companies listed means the source is skipped
        try:
            careers.careers({"companies": [{"name": "Gone", "ats": "lever", "board": "gone"}]}, lambda t: True)
            assert False, "every career site failing must be an error"
        except RuntimeError as e:
            assert "every career site failed" in str(e)
        try:
            careers.careers({"companies": []}, lambda t: True)
            assert False
        except sources.SkipSource:
            pass

        # both sources run side by side in collect(); JSearch without a key is skipped, careers still delivers
        s2 = load_settings(EXAMPLE)
        s2["sources"] = {"jsearch": {"enabled": True}, "careers": {"enabled": True, **cfg}}
        found, status = sources.collect(s2, Secrets(), lambda t: title_ok(t, S["search"]))
        assert status["jsearch"]["skipped"] and status["careers"]["count"] == 5 and status["careers"]["checked"] == 6
        assert "2 of 6 career sites failed" in status["careers"]["error"]

        # scanned boards are read on top of your own list (a board in both is read once), and carry the
        # employer's USCIS name for an exact H-1B lookup
        scanned = [{"name": "Globex", "ats": "lever", "board": "globex", "h1b_employer": "GLOBEX CORPORATION"},
                   {"name": "Initech", "ats": "ashby", "board": "initech", "h1b_employer": "INITECH LLC"},
                   {"name": "Acme", "ats": "greenhouse", "board": "ACME"}]  # already in your list: read once
        jobs2, _, checked2 = careers.careers({"companies": cfg["companies"][:1]}, lambda t: title_ok(t, S["search"]), scanned)
        assert checked2 == 3 and {j["key"].split(":")[0] for j in jobs2} == {"greenhouse", "lever", "ashby"}
        lv2 = next(j for j in jobs2 if j["key"] == "lever:globex:lv-1")
        assert lv2["h1b_employer"] == "GLOBEX CORPORATION" and "h1b_employer" not in next(
            j for j in jobs2 if j["source"] == "careers" and j["key"].startswith("greenhouse"))
        idx = H1BIndex({normalize("GLOBEX CORPORATION"): {"name": "GLOBEX CORPORATION", "initial": 30, "continuing": 70,
                                                           "denials": 1}}, [2023])
        r = screen([{**lv2, "company": "Globex Labs"}], S_H1B, idx, TODAY)["jobs"][0]
        assert r["sponsor"]["status"] == "history" and "100 H-1B approvals" in r["sponsor"]["label"]
    finally:
        careers.get_json, careers.time.sleep = real, real_sleep


def test_find_board_names():
    import importlib.util
    spec = importlib.util.spec_from_file_location("find_board", Path(__file__).parent.parent / "scripts" / "find_board.py")
    fb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fb)
    assert fb.candidates("Capital One, Inc.")[:3] == ["capitalone", "capital-one", "CapitalOne"]
    assert "palantir" in fb.candidates("Palantir Technologies")


def test_career_site_scan():
    """The weekly scan: big H-1B sponsors from the USCIS data, matched to career sites only when it's the same
    company, saved for the daily run, and rerun once the list is a week old."""
    from jobportal import discover

    class Resp:
        def __init__(self, data, code=200):
            self.status_code, self._data, self.headers = code, data, {}

        def json(self):
            return self._data

    class FakeSession:
        """Greenhouse knows acmedata (right company) and globex (a different company with the same name);
        SmartRecruiters knows Initech; Lever knows umbrellahealth; everything else is 404."""
        calls: list = []

        def get(self, url, params=None, headers=None, timeout=None):
            self.calls.append(url)
            feeds = {
                "https://boards-api.greenhouse.io/v1/boards/acmedata": {"name": "Acme Data, Inc."},
                "https://boards-api.greenhouse.io/v1/boards/acmedata/jobs": {"jobs": [{"id": 1}, {"id": 2}]},
                "https://boards-api.greenhouse.io/v1/boards/globex": {"name": "Globex Pizza Shop"},
                "https://api.smartrecruiters.com/v1/companies/Initech/postings": {
                    "totalFound": 7, "content": [{"company": {"name": "Initech"}}]},
                "https://api.lever.co/v0/postings/umbrellahealth": [{"id": "x"}],
            }
            return Resp(feeds[url]) if url in feeds else Resp({}, 404)

    rows = {normalize(n): {"name": n, "initial": a, "continuing": 0, "denials": 0} for n, a in [
        ("ACME DATA INC", 900), ("GLOBEX CORPORATION", 400), ("INITECH LLC", 300), ("UMBRELLA HEALTH LLC", 50),
        ("TINY SHOP LLC", 3), ("IBM CORPORATION", 5000)]}
    h1b = H1BIndex(rows, [2023])
    assert [n for n, _ in discover.employers(h1b, 20, 10)] == [
        "IBM CORPORATION", "ACME DATA INC", "GLOBEX CORPORATION", "INITECH LLC", "UMBRELLA HEALTH LLC"]
    assert discover.employers(h1b, 20, 2)[-1][0] == "ACME DATA INC"  # biggest first, capped
    assert discover.slugs("Acme Data, Inc.") == ["acmedata", "acme-data"]
    assert discover.same_company("Acme Data, Inc.", "ACME DATA INC") and not discover.same_company("Globex Pizza Shop", "GLOBEX CORP")
    assert discover.same_company("Workiva", "WORKIVA TECHNOLOGIES INC") and not discover.same_company("Apple", "APPLE HOSPITALITY")
    assert discover.display_name("IBM CORPORATION") == "IBM" and discover.display_name("UMBRELLA HEALTH LLC") == "Umbrella Health"

    found = discover.scan(h1b, {"min_approvals": 20, "workers": 4}, TODAY, FakeSession())
    by = {r["h1b_employer"]: r for r in found}
    assert set(by) == {"ACME DATA INC", "INITECH LLC", "UMBRELLA HEALTH LLC"}  # Globex's board is someone else's
    assert by["ACME DATA INC"] == {"name": "Acme Data, Inc.", "h1b_employer": "ACME DATA INC", "approvals": 900,
                                   "ats": "greenhouse", "board": "acmedata", "verified": "yes", "jobs": 2,
                                   "found_on": "2026-10-09"}
    assert by["INITECH LLC"]["ats"] == "smartrecruiters" and by["INITECH LLC"]["board"] == "Initech"
    assert by["UMBRELLA HEALTH LLC"]["verified"] == "no" and by["UMBRELLA HEALTH LLC"]["name"] == "Umbrella Health"
    assert not any("tinyshop" in u for u in FakeSession.calls)  # under min_approvals: never checked

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "data" / discover.BOARDS_FILE
        assert discover.due(path, 7, TODAY)
        discover.save(path, found, TODAY, 5)
        assert not discover.due(path, 7, TODAY) and discover.due(path, 7, date(2026, 10, 16))
        loaded = discover.load(path)
        assert {(c["ats"], c["board"]) for c in loaded} == {("greenhouse", "acmedata"), ("smartrecruiters", "Initech"),
                                                             ("lever", "umbrellahealth")}
        assert all(c["auto"] and c["h1b_employer"] for c in loaded)
        assert discover.load(Path(tmp) / "nope.csv") == []

    # every profile reads the main profile's list
    k = load_settings(EXAMPLE, "partner", FIXTURES / "profiles")
    assert discover.boards_path(k) == discover.boards_path(S) == S.output_dir / "data" / discover.BOARDS_FILE


def test_opt_mode():
    """On OPT the candidate needs a NEW H-1B petition: transfers don't count, transfer-only / no-new-H-1B / no-OPT
    postings are dropped, and employer history counts only new petitions."""
    hb = S["h1b"]
    assert hb["mode"] == "opt"
    no = hb["no_sponsorship_patterns"] + hb["restricted_patterns"] + hb["opt_no_patterns"]
    sig = lambda t: text_signal(t, no, hb["opt_sponsorship_patterns"], [])[0]  # noqa: E731
    for dropped in ["H-1B transfers only.", "We only accept H1B transfers at this time.",
                    "H-1B transfer candidates are encouraged to apply. We are unable to sponsor new H-1B petitions.",
                    "No new H-1B sponsorship.", "No OPT/CPT.", "No C2C, OPT or CPT candidates.",
                    "Not accepting OPT candidates.", "OPT/CPT candidates will not be considered.",
                    "F-1 OPT need not apply.", "Must be authorized to work without sponsorship.",
                    "US citizens and green card holders only."]:
        assert sig(dropped) == "no", dropped
    for neutral in ["H-1B transfers welcome.", "No C2C. OPT EAD welcome.", "No C2C, OPT EAD welcome.",
                    "Great team, 401k match."]:
        assert sig(neutral) is None, neutral  # a transfer welcome is not evidence for someone on OPT
    for yes in ["Visa sponsorship is available for this role.", "We will sponsor H-1B for the right candidate."]:
        assert sig(yes) == "yes", yes

    # employer history: only new petitions count, and one is enough. ZERO NEW (0 new + 40 transfers) doesn't qualify.
    idx = demo.example_h1b_index()
    idx = H1BIndex({**idx.rows, normalize("ZERO NEW LLC"): {"name": "ZERO NEW LLC", "initial": 0, "continuing": 40,
                                                            "denials": 0},
                    normalize("ONE PETITION INC"): {"name": "ONE PETITION INC", "initial": 1, "continuing": 0,
                                                    "denials": 0}}, idx.years)
    jobs = [{"key": f"k{i}", "source": "careers", "title": "Senior Salesforce Developer", "company": c,
             "location": "Austin, TX", "locations": ["Austin, TX"], "remote": False, "country": "US",
             "url": "u", "description": d, "posted": "2026-10-08", "salary": None, "via": "x", "also_via": []}
            for i, (c, d) in enumerate([("Acme Analytics", "Build LWC."), ("Initech", "Build LWC."),
                                        ("Northwind Health", "H-1B transfers welcome."),
                                        ("Globex", "Visa sponsorship is available."),
                                        ("Hooli", "H-1B transfers only."), ("Zero New", "Build LWC."),
                                        ("One Petition", "Build LWC."), ("One", "Build LWC.")])]
    res = screen(jobs, S, idx, TODAY)
    by = {j["company"]: j for j in res["jobs"]}
    assert by["Acme Analytics"]["sponsor"]["status"] == "history"
    assert by["Acme Analytics"]["sponsor"]["label"].startswith("40 new H-1B petitions approved")
    assert by["Initech"]["sponsor"]["label"].startswith("3 new H-1B petitions")  # 3 new (its 18 transfers don't count)
    assert by["One Petition"]["sponsor"]["label"].startswith("1 new H-1B petition approved")  # one is enough
    assert by["Zero New"]["sponsor"]["status"] == "unknown"   # transfers/extensions only: not shown
    assert by["One"]["sponsor"]["status"] == "unknown"        # "One" ~ "ONE PETITION INC" is only a loose match
    # 2 new petitions count; its "transfers welcome" wording does not
    assert by["Northwind Health"]["sponsor"]["status"] == "history"
    assert by["Globex"]["sponsor"]["status"] == "posting"
    assert "Hooli" not in by and res["dropped"]["says no sponsorship"] == 1
    # the same data in transfer mode keeps the old behaviour
    h = {j["company"]: j for j in screen(jobs, S_H1B, idx, TODAY)["jobs"]}
    assert h["Initech"]["sponsor"]["status"] == "history" and h["Northwind Health"]["sponsor"]["status"] == "posting"

    # the rating's notes tell an OPT candidate what to ask
    m = rating.rate_job({**by["Acme Analytics"], "description": "Build LWC. We participate in E-Verify."}, 1, S, TODAY)
    assert "new H-1B petition (the lottery)" in m["h1b_note"] and "E-Verify" in m["h1b_note"]
    assert any("STEM OPT" in w for w in m["why_you_fit"])
    plan = rating.rate([by["Acme Analytics"]], S, TODAY)["action_plan"]
    assert any("new H-1B (lottery)" in p for p in plan) and not any("transfer." in p for p in plan)

    # the weekly scan ranks employers by new petitions in OPT mode
    from jobportal import discover
    names = [n for n, _ in discover.employers(idx, 10, 10, new_only=True)]
    assert names == ["ACME ANALYTICS INC", "UMBRELLA CORPORATION"]


def test_your_search_rules():
    """config/settings.yaml: entry-level (0–3 years) data engineer / data scientist / software engineer / SDE jobs,
    anywhere in the US, and only at companies with evidence of sponsoring NEW H-1B petitions."""
    me = load_settings()
    s = me["search"]
    keep = ["Data Engineer", "Data Engineer I", "Junior Data Engineer", "Data Engineer - Entry Level",
            "Associate Data Scientist", "Data Scientist", "Data Scientist II", "Software Engineer",
            "Software Engineer II", "Software Engineer - New Grad", "Associate Software Engineer",
            "Software Development Engineer", "SDE I", "SDE-1", "Software Developer", "Software Engineer, Data Platform",
            "Data Engineering Analyst", "Analytics Engineer", "Big Data Engineer", "ETL Developer",
            "Data Platform Engineer", "Data Integration Engineer", "Business Intelligence Engineer", "BI Engineer",
            "Machine Learning Engineer", "ML Engineer I", "AI/ML Engineer", "AI Engineer", "Applied Scientist",
            "Machine Learning Scientist", "Decision Scientist", "Backend Engineer", "Back-End Developer",
            "Frontend Engineer", "Full Stack Developer", "Full-Stack Engineer", "Web Developer",
            "Application Developer", "Mobile Engineer", "iOS Developer", "Android Engineer", "Python Developer",
            "Java Engineer", ".NET Developer", "C# Developer", "C++ Engineer", "Golang Developer",
            "Programmer Analyst", "Member of Technical Staff", "Associate Member of Technical Staff", "SDET",
            "SDET II", "Junior Full Stack Developer"]
    drop = ["Senior Data Engineer", "Sr. Software Engineer", "Staff Software Engineer", "Lead Data Scientist",
            "Principal Data Scientist", "Software Engineering Manager", "Software Engineer III", "SDE III",
            "Software Engineer 3", "Software Engineering Intern", "Data Science Intern", "Data Engineer Co-op",
            "Data Architect", "Data Analyst", "Salesforce Developer", "Software Engineer (Contract)", "QA Analyst",
            "Director of Data Science", "Senior Machine Learning Engineer", "Lead Backend Engineer",
            "Staff Full Stack Engineer", "Applied Scientist Intern", "Principal Member of Technical Staff",
            "DevOps Engineer", "Site Reliability Engineer", "Solutions Engineer", "Sales Engineer",
            "Business Intelligence Analyst", "Data Science Manager", "iOS Engineer III", "Network Engineer"]
    assert [t for t in keep if not title_ok(t, s)] == []
    assert [t for t in drop if title_ok(t, s)] == []

    # 0–3 years: more than 3 years asked is dropped; ranges count from their lower end
    assert s["max_years_required"] == 3
    # anywhere in the US, visa: new H-1B petition evidence is mandatory
    assert me["location"]["exclude_states"] == [] and me["location"]["allowed_work_modes"] == []
    hb = me["h1b"]
    assert hb["mode"] == "opt" and hb["show_unverified"] is False and hb["min_new_petitions"] == 1
    # the free JSearch plan: 200 requests a month over ~22 weekdays
    assert len(s["queries"]) * int(me["sources"]["jsearch"].get("num_pages", 1)) * 22 <= 200

    # end to end on the --demo jobs
    res = screen(demo.jobs(TODAY), me, demo.h1b_index(), TODAY)
    shown = {j["company"]: j for j in res["jobs"] if j["sponsor"]["status"] != "unknown"}
    assert set(shown) == {"Acme Analytics", "Northwind Health", "Globex Consulting", "Initech", "Umbrella Corp"}
    assert shown["Initech"]["location"] == "San Francisco, CA"  # California counts now
    assert shown["Acme Analytics"]["title"] == "Data Engineer I"  # not the Senior one
    assert [j["company"] for j in res["jobs"] if j["sponsor"]["status"] == "unknown"] == ["Tiny Startup"]  # hidden
    d = res["dropped"]
    assert d["asks for more than 3 years"] == 1 and d["title"] == 2 and d["says no sponsorship"] == 2
    assert d["outside the US"] == 1
