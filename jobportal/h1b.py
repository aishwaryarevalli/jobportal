"""Has this employer sponsored H-1B workers before? — from USCIS's H-1B Employer Data Hub.

USCIS publishes, per fiscal year, every employer's approved and denied H-1B petitions ("initial" = new
H-1B, "continuing" = extensions, transfers and amendments). The yearly files are downloaded once and
cached in <data>/h1b/. Employer names are matched loosely (case, punctuation and Inc/LLC/Corp are ignored).

Also scans a job posting's text for phrases like "we are unable to sponsor" / "H-1B transfers welcome".
"""
from __future__ import annotations

import csv
import io
import logging
import re
from dataclasses import dataclass
from pathlib import Path

import requests

log = logging.getLogger(__name__)

_SUFFIXES = {"INC", "INCORPORATED", "LLC", "L L C", "LLP", "LP", "PLLC", "CORP", "CORPORATION", "CO", "COMPANY",
             "LTD", "LIMITED", "PBC", "PC", "NA", "NV", "SA", "AG", "GMBH", "PLC", "HOLDINGS", "GROUP", "THE",
             "USA", "US", "AMERICA", "AMERICAS", "NORTH"}


def normalize(name: str) -> str:
    n = (name or "").upper().replace("&", " AND ")
    n = re.split(r"\bD/?B/?A\b", n)[0]                     # "X LLC DBA Y" -> X
    n = re.sub(r"[^A-Z0-9 ]+", " ", n)
    words = n.split()
    while words and words[-1] in _SUFFIXES:
        words.pop()
    while words and words[0] == "THE":
        words.pop(0)
    return " ".join(words)


@dataclass
class SponsorRecord:
    employer: str          # name as USCIS has it
    approvals: int         # initial + continuing approvals in the years loaded
    initial: int
    denials: int
    years: str
    exact: bool            # exact normalised-name match (False = matched as "<name> …")


class H1BIndex:
    def __init__(self, rows: dict[str, dict], years: list[int], aliases: dict[str, str] | None = None):
        self.rows = rows
        self.years = years
        self.aliases = {normalize(k): normalize(v) for k, v in (aliases or {}).items()}
        self._by_first: dict[str, list[str]] = {}
        self._squashed: dict[str, str] = {}
        for k in rows:
            self._by_first.setdefault(k.split()[0], []).append(k)
            self._squashed.setdefault(k.replace(" ", ""), k)

    @classmethod
    def load(cls, cache_dir: Path, years: list[int], url: str, aliases: dict | None = None) -> "H1BIndex":
        cache_dir.mkdir(parents=True, exist_ok=True)
        rows: dict[str, dict] = {}
        loaded = []
        for y in years:
            path = cache_dir / f"h1b_datahubexport-{y}.csv"
            if not path.exists():
                try:
                    r = requests.get(url.format(year=y), timeout=120, headers={"User-Agent": "Mozilla/5.0 JobPortal/0.1"})
                    r.raise_for_status()
                    if not r.text.lstrip().startswith('"Fiscal Year"') and not r.text.startswith("Fiscal Year"):
                        raise ValueError("not a USCIS data file")
                    path.write_text(r.text, encoding="utf-8")
                except Exception as e:  # noqa: BLE001
                    log.warning("Could not download USCIS H-1B data for FY%s: %s", y, e)
                    continue
            loaded.append(y)
            with open(path, newline="", encoding="utf-8", errors="replace") as fh:
                for row in csv.DictReader(fh):
                    key = normalize(row.get("Employer") or "")
                    if not key:
                        continue
                    rec = rows.setdefault(key, {"name": row["Employer"], "initial": 0, "continuing": 0, "denials": 0,
                                                "_best": 0})
                    ia, ca = _int(row.get("Initial Approval")), _int(row.get("Continuing Approval"))
                    rec["initial"] += ia
                    rec["continuing"] += ca
                    rec["denials"] += _int(row.get("Initial Denial")) + _int(row.get("Continuing Denial"))
                    if ia + ca > rec["_best"]:  # show the name of the biggest filing entity
                        rec["_best"], rec["name"] = ia + ca, row["Employer"]
        log.info("H-1B data: %d employers from FY%s", len(rows), ",".join(map(str, loaded)) or " none")
        return cls(rows, loaded, aliases)

    def lookup(self, company: str) -> SponsorRecord | None:
        key = normalize(company)
        key = self.aliases.get(key, key)
        if not key or not self.rows:
            return None
        years = f"FY{min(self.years)}–{max(self.years)}" if self.years else ""
        exact = self.rows.get(key) or self.rows.get(self._squashed.get(key.replace(" ", ""), ""))
        if exact:  # the space-less form catches "PureStorage" (from a URL slug) vs "PURE STORAGE"
            return self._record(exact, years, True)
        # "Pure Storage" vs "PURE STORAGE INTERNATIONAL…", "MongoDB" vs "MONGODB INC DBA …":
        # employers whose name starts with the whole company name; take the biggest.
        if len(key) < 4:
            return None
        cands = [k for k in self._by_first.get(key.split()[0], []) if k.startswith(key + " ")]
        if not cands:
            return None
        best = max(cands, key=lambda k: self.rows[k]["initial"] + self.rows[k]["continuing"])
        return self._record(self.rows[best], years, False)

    @staticmethod
    def _record(rec: dict, years: str, exact: bool) -> SponsorRecord:
        return SponsorRecord(employer=rec["name"], approvals=rec["initial"] + rec["continuing"], initial=rec["initial"],
                             denials=rec["denials"], years=years, exact=exact)


def _int(v) -> int:
    try:
        return int(str(v).replace(",", "").strip() or 0)
    except ValueError:
        return 0


def text_signal(text: str, no_patterns: list[str], yes_patterns: list[str],
                transfer_patterns: list[str] = ()) -> tuple[str | None, str | None]:
    """('no' | 'yes' | None, the phrase found) from the posting's own words. A welcome to H-1B transfers wins;
    otherwise 'no' wins if both appear."""
    for pat in transfer_patterns:
        m = re.search(pat, text or "", re.I)
        if m:
            return "yes", _context(text, m)
    for pat in no_patterns:
        m = re.search(pat, text or "", re.I)
        if m:
            return "no", _context(text, m)
    for pat in yes_patterns:
        m = re.search(pat, text or "", re.I)
        if m:
            return "yes", _context(text, m)
    return None, None


def _context(text: str, m: re.Match, pad: int = 60) -> str:
    s = text[max(0, m.start() - pad): m.end() + pad].replace("\n", " ")
    return ("…" if m.start() > pad else "") + s.strip() + ("…" if m.end() + pad < len(text) else "")
