"""Jobs straight from company career sites, through the public job feeds of the hiring systems they use.

No API key, no account, no cost. Each feed is the same data the company's own careers page shows:

  greenhouse       GET https://boards-api.greenhouse.io/v1/boards/{board}/jobs  (+ one call per matching job for
                   its description)
  lever            GET https://api.lever.co/v0/postings/{board}?mode=json
  ashby            GET https://api.ashbyhq.com/posting-api/job-board/{board}?includeCompensation=true
  smartrecruiters  GET https://api.smartrecruiters.com/v1/companies/{board}/postings  (+ one call per matching job
                   for its description)

Which companies: the ones listed in sources.careers.companies (config/settings.yaml), plus, when
sources.careers.scan is on, every big H-1B sponsor the weekly scan found a board for (jobportal/discover.py,
<output>/data/career_boards.csv). Boards are read in parallel (sources.careers.workers at a time).

LinkedIn, Indeed, Dice and Glassdoor are never scraped: their terms forbid it and they block it. JSearch (Google for
Jobs) covers those sites.
"""
from __future__ import annotations

import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

import requests

from jobportal.sources import SkipSource, _date, _money, get_json, html_to_text, salary_from_text

log = logging.getLogger(__name__)

ATS = ("greenhouse", "lever", "ashby", "smartrecruiters")
PAUSE = 0.3          # seconds between requests, to be polite to each feed
SR_PAGE, SR_MAX_PAGES = 100, 10

TitleCheck = Callable[[str], bool]


def _kind(text: str | None) -> list[str]:
    """Employment type words from a feed ("Full-time", "PartTime", "Contract", "Intern") -> FULLTIME / PARTTIME /
    CONTRACTOR / INTERN, the same labels JSearch uses."""
    t = re.sub(r"[^a-z]", "", (text or "").lower())
    if not t:
        return []
    if "intern" in t:
        return ["INTERN"]
    if "contract" in t or "temporary" in t or "freelance" in t:
        return ["CONTRACTOR"]
    if "parttime" in t:
        return ["PARTTIME"]
    if "fulltime" in t or "permanent" in t or "regular" in t:
        return ["FULLTIME"]
    return []


def _job(company: dict, jid, title: str, places: list[str], remote: bool | None, url: str, desc: str, posted,
         salary: str | None, kinds: list[str], country: str = "") -> dict:
    places = [p.strip() for p in places if p and p.strip()]
    place = "; ".join(dict.fromkeys(places))
    remote = bool(remote) or bool(re.search(r"\bremote\b", place, re.I))
    loc = place if place else ("Remote" if remote else "")
    if remote and place and not re.search(r"\bremote\b", place, re.I):
        loc = f"Remote (company in {place})"
    return {
        "key": f"{company['ats']}:{company['board']}:{jid}", "source": "careers",
        "title": re.sub(r"\s+", " ", title or "").strip(), "company": company["name"],
        "location": loc, "locations": places, "remote": remote, "country": country,
        "url": url, "description": desc, "posted": _date(posted),
        "salary": salary or salary_from_text(desc), "via": f"{company['name']} careers site", "also_via": [],
        "employment_types": kinds,
        # the scan knows the employer's USCIS name, which makes the H-1B lookup exact
        **({"h1b_employer": company["h1b_employer"]} if company.get("h1b_employer") else {}),
    }


def _country(value) -> str:
    v = (value or "").strip().upper()
    return "US" if v in ("US", "USA", "UNITED STATES", "UNITED STATES OF AMERICA") else v


def greenhouse(company: dict, wanted: TitleCheck) -> list[dict]:
    base = f"https://boards-api.greenhouse.io/v1/boards/{company['board']}/jobs"
    d = get_json(base)  # titles only: a big board's full descriptions can be megabytes
    out = []
    for j in d.get("jobs") or []:
        if not wanted(j.get("title") or ""):
            continue
        if not j.get("content"):
            time.sleep(PAUSE)
            j = {**j, **get_json(f"{base}/{j.get('id')}")}
        desc = html_to_text(j.get("content"))
        out.append(_job(company, j.get("id"), j.get("title"), [(j.get("location") or {}).get("name", "")], None,
                        j.get("absolute_url"), desc, j.get("first_published") or j.get("updated_at"), None, []))
    return out


def lever(company: dict, wanted: TitleCheck) -> list[dict]:
    d = get_json(f"https://api.lever.co/v0/postings/{company['board']}", {"mode": "json"})
    out = []
    for j in d if isinstance(d, list) else []:
        if not wanted(j.get("text") or ""):
            continue
        cat = j.get("categories") or {}
        places = cat.get("allLocations") or [cat.get("location", "")]
        parts = [j.get("descriptionPlain") or html_to_text(j.get("description"))]
        for lst in j.get("lists") or []:
            parts.append(f"{lst.get('text', '')}\n{html_to_text(lst.get('content'))}")
        parts.append(j.get("additionalPlain") or html_to_text(j.get("additional")))
        desc = "\n".join(p for p in parts if p).strip()
        sr = j.get("salaryRange") or {}
        period = "hour" if "hour" in str(sr.get("interval", "")) else "year" if sr else None
        salary = _money(sr.get("min"), sr.get("max"), period) if sr.get("currency", "USD") == "USD" else None
        out.append(_job(company, j.get("id"), j.get("text"), places, j.get("workplaceType") == "remote",
                        j.get("hostedUrl"), desc, j.get("createdAt"), salary, _kind(cat.get("commitment")),
                        _country(j.get("country"))))
    return out


def ashby(company: dict, wanted: TitleCheck) -> list[dict]:
    d = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{company['board']}", {"includeCompensation": "true"})
    out = []
    for j in d.get("jobs") or []:
        if j.get("isListed") is False or not wanted(j.get("title") or ""):
            continue
        places = [j.get("location", "")] + [s.get("location", "") for s in j.get("secondaryLocations") or []]
        addr = ((j.get("address") or {}).get("postalAddress") or {})
        comp = j.get("compensation") or {}
        salary = comp.get("compensationTierSummary") or comp.get("scrapeableCompensationSalarySummary")
        desc = j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml"))
        out.append(_job(company, j.get("id"), j.get("title"), places,
                        j.get("isRemote") or str(j.get("workplaceType", "")).lower() == "remote",
                        j.get("jobUrl"), desc, j.get("publishedAt"), salary, _kind(j.get("employmentType")),
                        _country(addr.get("addressCountry"))))
    return out


def smartrecruiters(company: dict, wanted: TitleCheck) -> list[dict]:
    base = f"https://api.smartrecruiters.com/v1/companies/{company['board']}/postings"
    out = []
    for page in range(SR_MAX_PAGES):
        d = get_json(base, {"limit": SR_PAGE, "offset": page * SR_PAGE})
        items = d.get("content") or []
        for j in items:
            if not wanted(j.get("name") or ""):
                continue
            time.sleep(PAUSE)
            detail = get_json(f"{base}/{j.get('id')}")
            sections = ((detail.get("jobAd") or {}).get("sections") or {})
            desc = "\n".join(html_to_text((sections.get(k) or {}).get("text"))
                             for k in ("jobDescription", "qualifications", "additionalInformation") if sections.get(k))
            loc = j.get("location") or {}
            place = ", ".join(x for x in (loc.get("city"), (loc.get("region") or "").upper() if len(loc.get("region") or "") == 2
                                          else loc.get("region")) if x)
            out.append(_job(company, j.get("id"), j.get("name"), [place], loc.get("remote"),
                            detail.get("postingUrl") or f"https://jobs.smartrecruiters.com/{company['board']}/{j.get('id')}",
                            desc, j.get("releasedDate"), None, _kind((j.get("typeOfEmployment") or {}).get("label")),
                            _country(loc.get("country"))))
        if len(items) < SR_PAGE or (page + 1) * SR_PAGE >= int(d.get("totalFound") or 0):
            break
        time.sleep(PAUSE)
    return out


FETCH = {"greenhouse": greenhouse, "lever": lever, "ashby": ashby, "smartrecruiters": smartrecruiters}


def _one(c: dict, wanted: TitleCheck) -> tuple[list[dict], str | None]:
    fetch = FETCH.get(c["ats"])
    if not fetch:
        return [], f"{c['name']}: unknown hiring system {c['ats']!r} (use one of {', '.join(ATS)})"
    try:
        found = fetch(c, wanted)
        if found:
            log.info("Careers %-32s %3d matching jobs", f"{c['name']} ({c['ats']})", len(found))
        return found, None
    except requests.HTTPError as e:
        code = e.response.status_code if e.response is not None else 0
        hint = " (board name wrong, or the company moved to another hiring system)" if code == 404 else ""
        return [], f"{c['name']}: HTTP {code}{hint}"
    except (requests.RequestException, ValueError) as e:
        return [], f"{c['name']}: {type(e).__name__}"


def careers(cfg: dict, wanted: TitleCheck, scanned: list[dict] | None = None) -> tuple[list[dict], list[str], int]:
    """Returns (jobs, problems, companies checked). Your own list comes first; scanned boards are added unless
    already listed. A company whose feed fails is reported and the rest carry on; only if every company fails
    is it an error."""
    companies, seen = [], set()
    for c in [*(cfg.get("companies") or []), *(scanned or [])]:
        if not c or not c.get("board"):
            continue
        c = {**c, "ats": str(c.get("ats", "")).lower(), "name": c.get("name") or c["board"]}
        k = (c["ats"], str(c["board"]).lower())
        if k not in seen:
            seen.add(k)
            companies.append(c)
    if not companies:
        raise SkipSource("no companies listed in sources.careers.companies, and no scanned career sites yet")
    out, problems = [], []
    with ThreadPoolExecutor(max_workers=max(1, int(cfg.get("workers", 16)))) as pool:
        for found, problem in pool.map(lambda c: _one(c, wanted), companies):
            out += found
            if problem:
                problems.append(problem)
    if problems and len(problems) == len(companies):
        raise RuntimeError("every career site failed: " + "; ".join(problems[:5]))
    log.info("Career sites: %d checked, %d matching jobs, %d failed", len(companies), len(out), len(problems))
    return out, problems, len(companies)
