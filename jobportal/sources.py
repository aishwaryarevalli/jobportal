"""Collect job postings and normalise them to one shape.

Two sources, both on by default:
  jsearch  Google for Jobs, through the JSearch API on RapidAPI (RAPIDAPI_KEY). Google gathers postings from
           LinkedIn, Dice, Glassdoor, Indeed, ZipRecruiter, company career sites and more; each job records which
           site Google found it on ("via") and every other site listing it ("also_via").
  careers  company career sites, read from the public job feeds of Greenhouse, Lever, Ashby and SmartRecruiters
           (no key): see jobportal/careers.py. The same job found by both is kept once (screen.dedupe_key).
LinkedIn, Dice, Indeed and Glassdoor have no public job-search APIs of their own and are not scraped.

Each job is a plain dict (so it can be saved as JSON as-is):
  key, source, title, company, location, locations[], remote (True/False/None), url,
  description (plain text), posted (YYYY-MM-DD or None), salary (text or None), via, also_via[]
"""
from __future__ import annotations

import html
import logging
import re
import time
from datetime import datetime, timezone
from typing import Callable

import requests

from jobportal.config import Secrets

log = logging.getLogger(__name__)

UA = {"User-Agent": "Mozilla/5.0 (Macintosh) JobPortal/0.1 (personal job search)"}
TIMEOUT = 60
JSEARCH_HOST = "jsearch.p.rapidapi.com"

TitleCheck = Callable[[str], bool]


class SkipSource(Exception):
    """A source that is switched on but can't run (usually: its API key isn't set)."""


def get_json(url: str, params: dict | None = None, headers: dict | None = None):
    r = requests.get(url, params=params, headers={**UA, **(headers or {})}, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()


def html_to_text(raw: str | None) -> str:
    """Descriptions can arrive as HTML. Keep line breaks and bullets."""
    if not raw:
        return ""
    t = html.unescape(raw)
    t = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", t)
    t = re.sub(r"(?i)<li[^>]*>", "\n• ", t)
    t = re.sub(r"(?i)<br\s*/?>|</(p|div|h\d|ul|ol|li|tr)>", "\n", t)
    t = re.sub(r"<[^>]+>", " ", t)
    t = t.replace("\xa0", " ")
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\s*\n\s*", "\n", t)
    return t.strip()


def _date(value) -> str | None:
    """ISO string, epoch seconds or epoch milliseconds -> YYYY-MM-DD."""
    if value in (None, ""):
        return None
    try:
        if isinstance(value, (int, float)) or str(value).isdigit():
            v = float(value)
            if v > 1e11:
                v /= 1000
            return datetime.fromtimestamp(v, tz=timezone.utc).date().isoformat()
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date().isoformat()
    except (ValueError, OSError):
        return None


def _money(lo, hi, period: str | None = None) -> str | None:
    def fmt(v):
        try:
            v = float(v)
        except (TypeError, ValueError):
            return None
        return f"${v / 1000:.0f}k" if v >= 1000 else f"${v:,.0f}"
    lo, hi = fmt(lo), fmt(hi)
    if not (lo or hi):
        return None
    rng = f"{lo}–{hi}" if lo and hi and lo != hi else (lo or hi)
    return rng + {"year": "/yr", "hour": "/hr", "month": "/mo"}.get((period or "").lower(), "")


_AMOUNT = r"\$\s?(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s?([kK])?"
_SALARY_RANGE = re.compile(_AMOUNT + r"(?:\s?(?:usd|per hour|/hr|/hour|an hour|/yr|/year))?\s?(?:-|–|—|to)\s?" + _AMOUNT
                           + r"(?:\s?(?:usd))?\s?(?:(?:per|/|an?|a)\s?(hour|hr|year|yr|annum|annually|annual))?", re.I)
_SALARY_SINGLE = re.compile(_AMOUNT + r"\s?(?:usd\s?)?(?:per|/|an?)\s?(hour|hr|year|yr|annum)\b", re.I)


def salary_from_text(text: str) -> str | None:
    """Pay stated in a posting's text: "$130,000 - $160,000", "$60-$68/hr", "$145K to $175K per year", "$75 per hour".
    Ranges that don't look like pay (e.g. "$5 - $10 million revenue") are skipped."""
    def num(v, k):
        return float(v.replace(",", "")) * (1000 if k else 1)
    for m in _SALARY_RANGE.finditer(text or ""):
        lo, hi = num(m.group(1), m.group(2)), num(m.group(3), m.group(4))
        tail = text[m.end():m.end() + 12].lower()
        if "million" in tail or "billion" in tail or not (0 < lo <= hi):
            continue
        period = (m.group(5) or "").lower()
        period = "hour" if period.startswith(("hour", "hr")) else "year" if period else ("hour" if hi < 500 else "year")
        if (period == "hour" and 15 <= lo <= 400) or (period == "year" and 30_000 <= lo <= 1_000_000):
            return _money(lo, hi, period)
    for m in _SALARY_SINGLE.finditer(text or ""):
        v, period = num(m.group(1), m.group(2)), ("hour" if m.group(3).lower().startswith(("hour", "hr")) else "year")
        if (period == "hour" and 15 <= v <= 400) or (period == "year" and 30_000 <= v <= 1_000_000):
            return _money(v, v, period)
    return None


def jsearch_job(j: dict) -> dict:
    """One JSearch result -> our job shape."""
    city, state = j.get("job_city"), j.get("job_state")
    place = ", ".join(x for x in (city, state) if x) or j.get("job_location") or ""
    if place.strip().lower() in ("anywhere", "united states", "us", "usa"):
        place = ""
    remote = bool(j.get("job_is_remote"))
    options = j.get("apply_options") or j.get("job_apply_options") or []
    via = j.get("job_publisher") or ""
    also = sorted({o.get("publisher") for o in options if o.get("publisher") and o.get("publisher") != via})
    return {
        "key": f"jsearch:{j.get('job_id')}", "source": "jsearch",
        "title": re.sub(r"\s+", " ", j.get("job_title") or "").strip(),
        "company": (j.get("employer_name") or "").strip(),
        "location": ("Remote" + (f" (company in {place})" if place else "")) if remote else place,
        "locations": [place] if place else [], "remote": remote, "country": j.get("job_country") or "US",
        "url": j.get("job_apply_link") or j.get("job_google_link"),
        "description": (desc := html_to_text(j.get("job_description"))),
        "posted": _date(j.get("job_posted_at_datetime_utc") or j.get("job_posted_at_timestamp")),
        # Google's own salary first; otherwise the pay stated in the posting's text
        "salary": j.get("job_salary_string") or _money(j.get("job_min_salary"), j.get("job_max_salary"),
                                                      j.get("job_salary_period")) or salary_from_text(desc),
        "via": via, "also_via": also,
        # FULLTIME / PARTTIME / CONTRACTOR / INTERN, as Google classified the posting
        "employment_types": [re.sub(r"[^A-Z]", "", e.upper()) for e in (j.get("job_employment_types") or
                                                  ([j["job_employment_type"]] if j.get("job_employment_type") else []))],
    }


def jsearch(cfg: dict, queries: list[str], wanted: TitleCheck, secrets: Secrets) -> tuple[list[dict], list[str]]:
    """Returns (jobs, problems). One slow or failing search phrase doesn't stop the others; it is retried once
    (after a timeout, connection error or 5xx) and then reported. Only if every phrase fails is it an error."""
    if not secrets.rapidapi_key:
        raise SkipSource("the RAPIDAPI_KEY secret is not set")
    out, problems = [], []
    for q in queries:
        params = {"query": f"{q} in United States", "page": 1, "num_pages": int(cfg.get("num_pages", 1)),
                  "country": "us", "date_posted": cfg.get("date_posted", "3days"), **(cfg.get("extra_params") or {})}
        headers = {"X-RapidAPI-Key": secrets.rapidapi_key, "X-RapidAPI-Host": JSEARCH_HOST}
        for attempt in (1, 2):
            try:
                d = get_json(f"https://{JSEARCH_HOST}/search-v2", params, headers)
                break
            except requests.HTTPError as e:
                code = e.response.status_code if e.response is not None else 0
                if code < 500 or attempt == 2:  # 4xx (bad key, quota used up) won't fix itself on a retry
                    problems.append(f'"{q}": HTTP {code}')
                    d = None
                    break
            except (requests.Timeout, requests.ConnectionError) as e:
                if attempt == 2:
                    problems.append(f'"{q}": {type(e).__name__}')
                    d = None
                    break
            log.info('JSearch "%s" failed (attempt %d), retrying…', q, attempt)
            time.sleep(5)
        if d is None:
            continue
        data = d.get("data") or {}
        found = (data.get("jobs") or []) if isinstance(data, dict) else data  # v2 wraps the list in {"jobs": [...]}
        out += [jsearch_job(j) for j in found if wanted(j.get("job_title") or "")]
    if problems and len(problems) == len(queries):
        raise RuntimeError("every search failed: " + "; ".join(problems))
    return out, problems


def collect(settings, secrets: Secrets, wanted: TitleCheck) -> tuple[list[dict], dict]:
    """Run every enabled source. Returns (jobs, status) where status[source] = {count, error|skipped}."""
    src = settings["sources"]
    queries = settings["search"]["queries"]
    status: dict[str, dict] = {}
    jobs: list[dict] = []
    from jobportal.careers import careers  # here, not at the top: careers.py imports helpers from this module
    from jobportal import discover

    def run_careers(c):
        scanned = discover.load(discover.boards_path(settings)) if (c.get("scan") or {}).get("enabled") else []
        return careers(c, wanted, scanned)

    runners = {"jsearch": lambda c: jsearch(c, queries, wanted, secrets), "careers": run_careers}
    for name, fn in runners.items():
        cfg = src.get(name) or {}
        if not cfg.get("enabled"):
            continue
        try:
            found, problems, *rest = fn(cfg)
            total = rest[0] if rest else len(queries)
            status[name] = {"count": len(found)}
            if name == "careers":
                status[name]["checked"] = total
            if problems:  # some phrases / sites failed, the rest worked: still a usable run
                what = "searches" if name == "jsearch" else "career sites"
                shown = "; ".join(problems[:8]) + (f"; … and {len(problems) - 8} more" if len(problems) > 8 else "")
                status[name]["error"] = f"{len(problems)} of {total} {what} failed: " + shown
            jobs.extend(found)
        except SkipSource as e:
            status[name] = {"count": 0, "skipped": str(e)}
        except Exception as e:  # noqa: BLE001
            log.warning("Source %s failed: %s", name, e)
            status[name] = {"count": 0, "error": str(e)[:300], "failed": True}
    for name, s in status.items():
        log.info("Source %-10s %3d matching jobs%s", name, s["count"],
                 f" — skipped: {s['skipped']}" if s.get("skipped") else (f" — {s['error']}" if s.get("error") else ""))
    if jobs:
        sites = {}
        for j in jobs:
            for p in {j["via"], *j["also_via"]}:
                sites[p] = sites.get(p, 0) + 1
        log.info("Listed on: %s", ", ".join(f"{k} {v}" for k, v in sorted(sites.items(), key=lambda x: -x[1])[:10]))
    return jobs, status
