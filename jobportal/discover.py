"""Weekly scan: which big H-1B sponsors have a career site the careers source can read?

There is no list of every company on Greenhouse, Lever, Ashby or SmartRecruiters, so the scan starts from the
USCIS H-1B data (already downloaded for the sponsorship check): every employer with at least
sources.careers.scan.min_approvals approvals. For each one it tries the board names its name suggests
("Acme Data Systems Inc" -> acmedatasystems, acme-data-systems) on each hiring system, and keeps a board only when
it looks like the same company:

  greenhouse, smartrecruiters  the board's own company name must match the USCIS name   (verified)
  lever, ashby                 these feeds don't give a company name, so only a board named exactly after the whole
                               company name (at least 5 letters) is kept                    (not verified)

The result is <output>/data/career_boards.csv (kept on the job-data branch between runs), which the daily careers
source reads. No key and no cost; the scan runs from GitHub Actions at most once every scan.max_age_days.
"""
from __future__ import annotations

import csv
import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import requests

from jobportal.h1b import H1BIndex, normalize

log = logging.getLogger(__name__)

UA = {"User-Agent": "JobPortal/0.1 (personal job search; weekly career-site scan)"}
FIELDS = ["name", "h1b_employer", "approvals", "ats", "board", "verified", "jobs", "found_on"]
BOARDS_FILE, META_FILE = "career_boards.csv", "career_boards_scan.json"


def slugs(employer: str) -> list[str]:
    words = normalize(employer).lower().split()
    if not words:
        return []
    return list(dict.fromkeys(["".join(words), "-".join(words)]))


# words a company adds to its name without becoming a different company ("Acme" = "Acme Technologies")
_GENERIC = {"TECHNOLOGIES", "TECHNOLOGY", "TECH", "SOLUTIONS", "SYSTEMS", "SERVICES", "SOFTWARE", "LABS", "LAB",
            "INTERNATIONAL", "GLOBAL", "WORLDWIDE", "CONSULTING", "DIGITAL", "PLATFORMS", "NETWORKS", "HQ", "ONLINE",
            "COM", "IO", "AI", "INFORMATION", "ENTERPRISES", "INDUSTRIES", "OPERATIONS"}


def same_company(a: str, b: str) -> bool:
    """Same employer? Equal after normalising, or one name is the other plus only generic words."""
    na, nb = normalize(a), normalize(b)
    if not na or not nb:
        return False
    if na == nb or na.replace(" ", "") == nb.replace(" ", ""):
        return True
    short, long_ = sorted((na, nb), key=len)
    if len(short) < 4 or not long_.startswith(short + " "):
        return False
    return all(w in _GENERIC for w in long_[len(short):].split())


def _get(session: requests.Session, url: str, params: dict | None = None):
    """JSON, or None when the board doesn't exist / the feed won't answer. One retry after a rate limit."""
    for attempt in (1, 2):
        try:
            r = session.get(url, params=params, headers=UA, timeout=15)
        except requests.RequestException:
            return None
        if r.status_code == 429 and attempt == 1:
            time.sleep(float(r.headers.get("Retry-After") or 5))
            continue
        if r.status_code != 200:
            return None
        try:
            return r.json()
        except ValueError:
            return None
    return None


def probe(session: requests.Session, employer: str) -> dict | None:
    """The employer's board on the first hiring system that has one, or None."""
    whole = normalize(employer).lower().replace(" ", "")
    for slug in slugs(employer):
        d = _get(session, f"https://boards-api.greenhouse.io/v1/boards/{slug}")
        if d and same_company(d.get("name") or "", employer):
            jobs = _get(session, f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs") or {}
            return {"name": d["name"], "ats": "greenhouse", "board": slug, "verified": True, "jobs": len(jobs.get("jobs") or [])}
    for slug in slugs(employer):
        cap = "".join(w.capitalize() for w in slug.split("-"))
        for board in dict.fromkeys([slug, cap]):
            d = _get(session, f"https://api.smartrecruiters.com/v1/companies/{board}/postings", {"limit": 1})
            items = (d or {}).get("content") or []
            if items and same_company(((items[0].get("company") or {}).get("name")) or "", employer):
                return {"name": items[0]["company"]["name"], "ats": "smartrecruiters", "board": board, "verified": True,
                        "jobs": int(d.get("totalFound") or 0)}
    if len(whole) >= 5:  # no company name to check in these two feeds: only an exact whole-name board counts
        d = _get(session, f"https://api.lever.co/v0/postings/{whole}", {"mode": "json"})
        if isinstance(d, list) and d:
            return {"name": None, "ats": "lever", "board": whole, "verified": False, "jobs": len(d)}
        d = _get(session, f"https://api.ashbyhq.com/posting-api/job-board/{whole}")
        if d and d.get("jobs"):
            return {"name": None, "ats": "ashby", "board": whole, "verified": False, "jobs": len(d["jobs"])}
    return None


def display_name(uscis_name: str) -> str:
    """"ACME DATA SYSTEMS INC" -> "Acme Data Systems" (short words like IBM stay upper case)."""
    words = normalize(uscis_name).split()
    return " ".join(w if len(w) <= 3 and not w.isdigit() and w not in ("AND", "OF", "THE") else w.capitalize()
                    for w in words) or uscis_name


def employers(h1b: H1BIndex, min_approvals: int, limit: int, new_only: bool = False) -> list[tuple[str, int]]:
    """(USCIS name, approvals), biggest first. new_only (OPT mode): count only new H-1B petitions."""
    rows = [(r["name"], r["initial"] + (0 if new_only else r["continuing"])) for r in h1b.rows.values()]
    rows = [r for r in rows if r[1] >= min_approvals]
    return sorted(rows, key=lambda r: -r[1])[:limit]


def scan(h1b: H1BIndex, cfg: dict, today: date | None = None, session: requests.Session | None = None) -> list[dict]:
    today = today or date.today()
    todo = employers(h1b, int(cfg.get("min_approvals", 20)), int(cfg.get("max_employers", 6000)), bool(cfg.get("new_only")))
    log.info("Scanning %d employers with %d+ H-1B approvals for career sites…", len(todo), int(cfg.get("min_approvals", 20)))
    session = session or requests.Session()
    found: list[dict] = []
    seen_boards: set[tuple[str, str]] = set()

    def one(item):
        name, approvals = item
        hit = probe(session, name)
        return (name, approvals, hit)

    with ThreadPoolExecutor(max_workers=int(cfg.get("workers", 24))) as pool:
        for i, (name, approvals, hit) in enumerate(pool.map(one, todo), 1):
            if hit and (hit["ats"], hit["board"].lower()) not in seen_boards:
                seen_boards.add((hit["ats"], hit["board"].lower()))
                found.append({"name": hit["name"] or display_name(name), "h1b_employer": name, "approvals": approvals,
                              "ats": hit["ats"], "board": hit["board"], "verified": "yes" if hit["verified"] else "no",
                              "jobs": hit["jobs"], "found_on": today.isoformat()})
            if i % 500 == 0:
                log.info("  …%d of %d checked, %d career sites found", i, len(todo), len(found))
    log.info("Career-site scan: %d of %d employers have a board the careers source can read", len(found), len(todo))
    return found


def save(path: Path, rows: list[dict], scanned_on: date, employers_checked: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)
    (path.parent / META_FILE).write_text(json.dumps({"scanned_on": scanned_on.isoformat(), "employers_checked":
                                                     employers_checked, "boards_found": len(rows)}), encoding="utf-8")


def load(path: Path) -> list[dict]:
    """The scanned boards, as careers-source company entries."""
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as fh:
        return [{"name": r["name"], "ats": r["ats"], "board": r["board"], "h1b_employer": r.get("h1b_employer") or None,
                 "auto": True} for r in csv.DictReader(fh) if r.get("ats") and _slug_ok(r.get("board", ""))]


def due(path: Path, max_age_days: int, today: date | None = None) -> bool:
    """True when there is no scan yet, or the last one is older than max_age_days."""
    meta = path.parent / META_FILE
    if not path.exists() or not meta.exists():
        return True
    try:
        last = date.fromisoformat(json.loads(meta.read_text(encoding="utf-8"))["scanned_on"])
    except (ValueError, KeyError, json.JSONDecodeError):
        return True
    return ((today or date.today()) - last).days >= max_age_days


def boards_path(settings) -> Path:
    """The scan's file lives with the main profile's data, and every profile reads the same one."""
    base = settings.output_dir.parent if settings.profile else settings.output_dir
    return base / "data" / BOARDS_FILE


def _slug_ok(board: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}", board or ""))
