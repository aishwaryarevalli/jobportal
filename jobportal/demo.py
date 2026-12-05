"""Made-up jobs for `--demo` runs (jobs(), h1b_index(): entry-level data / software roles, matching
config/settings.yaml) and for the unit tests (example_jobs(), example_h1b_index(): the fixed Salesforce example in
tests/fixtures). No network, no cost."""
from __future__ import annotations

from datetime import date, timedelta

from jobportal.h1b import H1BIndex, normalize

_DESC = ("We're hiring a {title} to own our Salesforce platform. You will build Lightning Web Components and Apex "
         "(triggers, batch Apex, REST integrations), lead code reviews, and partner with Sales and Service Cloud "
         "stakeholders. 7+ years of Salesforce development. Experience with Gearset or another CI/CD tool, Git, "
         "and integrating with middleware. {extra}")


def _j(today, n, title, company, location, extra="", days=1, via="LinkedIn", **kw) -> dict:
    return {"key": f"jsearch:demo{n}", "source": "jsearch", "title": title, "company": company, "location": location,
            "locations": kw.pop("locations", [location]), "remote": kw.pop("remote", False), "country": "US",
            "url": f"https://example.com/jobs/demo-{n}", "description": _DESC.format(title=title, extra=extra),
            "posted": (today - timedelta(days=days)).isoformat(), "salary": kw.pop("salary", None),
            "via": via, "also_via": kw.pop("also_via", []), **kw}


def example_jobs(today: date | None = None, profile: str | None = None) -> list[dict]:
    """The test example's jobs (senior Salesforce roles; see tests/fixtures/example_settings.yaml)."""
    d = today or date.today()
    if profile == "partner":
        return partner_jobs(d)
    return [
        _j(d, 1, "Senior Salesforce Developer", "Acme Analytics", "Austin, TX",
           "Experience with Agentforce and Data Cloud is a plus.", salary="$150k–$185k/yr", also_via=["Glassdoor"]),
        _j(d, 2, "Lead Salesforce Engineer", "Northwind Health", "Remote (company in Irvine, CA)",
           "H-1B transfers welcome. Health Cloud experience preferred.", remote=True, locations=["Irvine, CA"],
           via="Dice"),
        _j(d, 3, "Salesforce Technical Lead", "Globex Consulting", "Dallas, TX",
           "Visa sponsorship available. CPQ and Revenue Cloud required.", via="Glassdoor"),
        _j(d, 4, "Senior Salesforce Developer", "Initech", "New York, NY / San Francisco, CA",
           "Hybrid, 3 days a week in office.", locations=["New York, NY", "San Francisco, CA"], via="Indeed"),
        _j(d, 5, "Senior Salesforce Developer", "Brightline Software", "Remote", "Fully remote.", remote=True,
           locations=[], via="ZipRecruiter"),
        # filtered out:
        _j(d, 6, "Senior Salesforce Developer", "Umbrella Corp", "Chicago, IL",
           "Candidates must be authorized to work in the US without sponsorship."),
        _j(d, 7, "Senior Salesforce Engineer", "Hooli", "Los Angeles, California"),
        _j(d, 8, "Lead Salesforce Developer", "Acme Analytics", "Bangalore, Karnataka, India", country="IN"),
        _j(d, 9, "Junior Salesforce Developer", "Vandelay", "Denver, CO"),
        _j(d, 10, "Sr. Salesforce Developer", "Acme Analytics", "Austin, TX", via="Dice", also_via=["LinkedIn"],
           description_is_partial=True),
        _j(d, 11, "Staff Software Engineer-Salesforce", "Pinnacle Systems", "Chicago, IL"),
        _j(d, 12, "Senior Salesforce Developer", "Old Posting Inc", "Seattle, WA", days=60),
        _j(d, 13, "Senior Salesforce Developer", "Contracto Staffing", "Columbus, OH",
           "This is a 12-month W2 contract.", employment_types=["FULLTIME"]),
    ]


def partner_jobs(d: date) -> list[dict]:
    """Remote part-time roles for the example partner profile (a returning .NET developer on an EAD), plus ones that must be dropped."""
    def k(n, title, company, desc, types=("PARTTIME",), remote=True, location="Remote", **kw):
        return {"key": f"jsearch:k-demo{n}", "source": "jsearch", "title": title, "company": company,
                "location": location, "locations": [] if remote else [location], "remote": remote, "country": "US",
                "url": f"https://example.com/jobs/k-demo-{n}", "description": desc,
                "posted": (d - timedelta(days=1)).isoformat(), "salary": kw.pop("salary", None),
                "via": kw.pop("via", "LinkedIn"), "also_via": [], "employment_types": list(types), **kw}
    return [
        k(1, ".NET Developer (Part-Time, Remote)", "Brightpath Software",
          "Part-time (20 hrs/week) remote role maintaining ASP.NET MVC and .NET Core apps with SQL Server and Entity "
          "Framework. Must be authorized to work in the US without sponsorship.", salary="$45–$60/hr"),
        k(2, "AI Code Evaluator (C#, contract)", "Evalworks AI",
          "Review and rate AI-written C# and SQL code. Flexible hours, fully remote, 1099 contract.", types=("CONTRACTOR",),
          salary="$40–$55/hr", via="Dice"),
        k(3, "Customer Support Specialist - Part Time", "Northwind Retail",
          "Answer customer chats and emails, 15–25 hours a week, work from home.", salary="$18–$21/hr", via="Indeed"),
        # filtered out:
        k(4, "QA Tester (Part-Time)", "Contoso Labs", "Hybrid: 2 days per week in the office in Austin.",
          remote=False, location="Austin, TX"),
        k(5, ".NET Developer", "Fabrikam", "Full-time, fully remote.", types=("FULLTIME",)),
        k(6, "Data Entry Clerk - Remote", "Gov Records LLC", "Part-time remote. US Citizens only."),
        k(7, "Senior .NET Developer (Contract)", "Tailspin", "Remote contract.", types=("CONTRACTOR",)),
    ]


def example_h1b_index() -> H1BIndex:
    rows = {normalize(n): {"name": n, "initial": i, "continuing": c, "denials": 1, "_best": i + c}
            for n, i, c in [("ACME ANALYTICS INC", 40, 210), ("INITECH LLC", 3, 18), ("NORTHWIND HEALTH CORP", 2, 9),
                            ("UMBRELLA CORPORATION", 12, 50)]}
    return H1BIndex(rows, [2021, 2022, 2023])


_DATA = ("Join our data platform team as a {title}. You'll build batch and streaming pipelines in Python and SQL, "
         "model data in Snowflake, orchestrate with Airflow, and work with Spark on AWS. {extra}")
_SWE = ("We're hiring a {title} to build backend services in Java and Python, design REST APIs, write unit tests, "
        "and ship with Git and CI/CD on AWS. Computer science fundamentals (data structures, algorithms). {extra}")


def jobs(today: date | None = None, profile: str | None = None) -> list[dict]:
    """--demo jobs for the real settings: kept, and dropped by each rule."""
    d = today or date.today()

    def j(n, title, company, location, desc, extra="", **kw):
        return {"key": f"jsearch:new{n}", "source": "jsearch", "title": title, "company": company, "location": location,
                "locations": kw.pop("locations", [location]), "remote": kw.pop("remote", False), "country": "US",
                "url": f"https://example.com/jobs/new-{n}", "description": desc.format(title=title, extra=extra),
                "posted": (d - timedelta(days=kw.pop("days", 1))).isoformat(), "salary": kw.pop("salary", None),
                "via": kw.pop("via", "LinkedIn"), "also_via": kw.pop("also_via", []), **kw}
    return [
        j(1, "Data Engineer I", "Acme Analytics", "Austin, TX", _DATA, "0-2 years of experience. New grads welcome.",
          salary="$95k–$115k/yr", also_via=["Glassdoor"]),
        j(2, "Software Development Engineer", "Northwind Health", "Seattle, WA", _SWE,
          "1+ years of experience. We participate in E-Verify.", via="Indeed"),
        j(3, "Associate Data Scientist", "Globex Consulting", "Remote", _DATA,
          "Python, SQL, statistics and machine learning. Visa sponsorship is available.", remote=True, locations=[]),
        j(4, "Software Engineer - New Grad", "Initech", "San Francisco, CA", _SWE, "2026 graduates.", via="Dice",
          salary="$130k–$150k/yr"),
        j(5, "Software Engineer II", "Umbrella Corp", "Chicago, IL", _SWE, "2-3 years of experience.", via="ZipRecruiter"),
        # dropped:
        j(6, "Senior Data Engineer", "Acme Analytics", "Austin, TX", _DATA, "6+ years of experience."),
        j(7, "Software Engineer", "Hooli", "Denver, CO", _SWE, "5+ years of professional experience."),
        j(8, "Data Scientist", "Vandelay", "Boston, MA", _DATA, "Must be authorized to work without sponsorship."),
        j(9, "Software Engineer", "Contoso", "Dallas, TX", _SWE, "H-1B transfers only."),
        j(10, "Software Engineering Intern", "Initech", "Austin, TX", _SWE),
        j(11, "Data Engineer", "Tiny Startup", "Miami, FL", _DATA, "Join a 5-person team."),  # no sponsor evidence
        j(12, "Software Engineer", "Fabrikam", "Toronto, Ontario, Canada", _SWE, country="CA"),
    ]


def h1b_index() -> H1BIndex:
    """--demo USCIS data: new (initial) and continuing approvals per employer."""
    rows = {normalize(n): {"name": n, "initial": i, "continuing": c, "denials": 1, "_best": i + c}
            for n, i, c in [("ACME ANALYTICS INC", 40, 210), ("NORTHWIND HEALTH CORP", 12, 30), ("INITECH LLC", 3, 18),
                            ("UMBRELLA CORPORATION", 1, 50), ("CONTOSO LTD", 0, 25)]}
    return H1BIndex(rows, [2021, 2022, 2023])
