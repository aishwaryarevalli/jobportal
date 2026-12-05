#!/usr/bin/env python3
"""Find which hiring system a company's careers site uses, and its board name, for sources.careers.companies.

    python scripts/find_board.py "Capital One" "Workiva" stripe

For each name it tries a few likely board names (capitalone, capital-one, CapitalOne…) on Greenhouse, Lever, Ashby
and SmartRecruiters, and prints a ready-to-paste config line for every board that answers. No key needed.
If nothing is found: open the company's careers page, click a job, and look at the address
(boards.greenhouse.io/<board>, jobs.lever.co/<board>, jobs.ashbyhq.com/<board>, jobs.smartrecruiters.com/<board>).
Companies on Workday, iCIMS, Taleo and similar aren't covered; JSearch still finds their jobs through Google.
"""
from __future__ import annotations

import re
import sys

import requests

UA = {"User-Agent": "JobPortal/0.1 (personal job search; find_board)"}


def candidates(name: str) -> list[str]:
    words = re.sub(r"\b(inc|llc|ltd|corp|corporation|co|company|technologies|technology)\b\.?", "", name, flags=re.I)
    words = re.findall(r"[A-Za-z0-9]+", words)
    out = ["".join(words).lower(), "-".join(words).lower(), "".join(words), "".join(w.capitalize() for w in words),
           name.strip()]
    return [c for c in dict.fromkeys(out) if c]


def count(ats: str, board: str) -> int | None:
    """Open jobs on the board, or None when the board doesn't exist."""
    urls = {"greenhouse": f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs",
            "lever": f"https://api.lever.co/v0/postings/{board}?mode=json",
            "ashby": f"https://api.ashbyhq.com/posting-api/job-board/{board}",
            "smartrecruiters": f"https://api.smartrecruiters.com/v1/companies/{board}/postings?limit=1"}
    try:
        r = requests.get(urls[ats], headers=UA, timeout=20)
    except requests.RequestException:
        return None
    if r.status_code != 200:
        return None
    d = r.json()
    if ats == "lever":
        return len(d) if isinstance(d, list) and d else None  # Lever answers [] for names that don't exist
    if ats == "smartrecruiters":
        return int(d.get("totalFound") or 0) or None  # likewise: unknown companies come back empty
    return len(d.get("jobs") or [])


def main(names: list[str]) -> int:
    if not names:
        print(__doc__)
        return 1
    for name in names:
        found = False
        for ats in ("greenhouse", "lever", "ashby", "smartrecruiters"):
            for board in candidates(name):
                n = count(ats, board)
                if n is not None:
                    print(f'      - {{name: "{name}", ats: {ats}, board: {board}}}    # {n} open jobs')
                    found = True
                    break
        if not found:
            print(f"# {name}: not found on Greenhouse, Lever, Ashby or SmartRecruiters (see the note at the top)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
