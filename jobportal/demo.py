"""Made-up jobs for `--demo` runs: exercises every filter and the whole layout with no network and no cost."""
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


def jobs(today: date | None = None, profile: str | None = None) -> list[dict]:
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


def h1b_index() -> H1BIndex:
    rows = {normalize(n): {"name": n, "initial": i, "continuing": c, "denials": 1, "_best": i + c}
            for n, i, c in [("ACME ANALYTICS INC", 40, 210), ("INITECH LLC", 3, 18), ("NORTHWIND HEALTH CORP", 2, 9),
                            ("UMBRELLA CORPORATION", 12, 50)]}
    return H1BIndex(rows, [2021, 2022, 2023])
