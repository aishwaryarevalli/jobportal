"""Turn the raw postings into the list worth reading.

  title    — Salesforce developer/engineer/lead titles, not junior/manager (search.title_* regexes)
  company  — drops search.exclude_companies (e.g. your current employer)
  age      — drops postings older than search.max_age_days
  years    — drops postings that ask for more years of experience than search.max_years_required
  location — US only; drops jobs whose only locations are in location.exclude_states (California);
             US-remote jobs are kept
  H-1B     — drops postings that say they won't sponsor; tags the rest with the evidence
             ("posting says it sponsors" / "employer had N H-1B approvals" / unknown)
  dupes    — the same job found twice (e.g. by two searches, or reposted) is kept once
  pre-rank — points for resume skills the posting asks for; gaps = common asks not on the resume
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import date, timedelta

from jobportal.h1b import H1BIndex, normalize, text_signal
from jobportal.rating import years_asked

US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
    "CT": "Connecticut", "DE": "Delaware", "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho",
    "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire",
    "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York", "NC": "North Carolina", "ND": "North Dakota",
    "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island",
    "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont",
    "VA": "Virginia", "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
    "DC": "District of Columbia",
}
_US = re.compile(r"united states|\bu\.?s\.?a\.?\b|\bu\.s\.|\bus\b|\bamericas?\b(?!.*latam)|"
                 r",\s*(" + "|".join(US_STATES) + r")\b|\b(" + "|".join(US_STATES.values()) + r")\b", re.I)
_FOREIGN = re.compile(
    r"\b(india|bangalore|bengaluru|hyderabad|pune|chennai|mumbai|delhi|gurgaon|gurugram|noida|karnataka|"
    r"canada|toronto|vancouver|montreal|ontario|british columbia|united kingdom|\buk\b|england|london|"
    r"ireland|germany|berlin|munich|france|paris|spain|madrid|barcelona|netherlands|amsterdam|poland|warsaw|"
    r"krakow|portugal|lisbon|italy|sweden|stockholm|denmark|copenhagen|norway|finland|switzerland|zurich|"
    r"austria|belgium|czech|prague|romania|serbia|ukraine|israel|tel aviv|australia|sydney|melbourne|"
    r"new zealand|singapore|japan|tokyo|korea|seoul|china|hong kong|taiwan|philippines|manila|malaysia|"
    r"indonesia|vietnam|thailand|brazil|s[aã]o paulo|mexico|costa rica|argentina|buenos aires|colombia|"
    r"bogota|chile|peru|uruguay|emea|apac|latam|europe|uae|dubai|saudi|south africa|nigeria|kenya|egypt)\b",
    re.I)


_STATE_CODE = re.compile(r",\s*(" + "|".join(US_STATES) + r")\b")  # case-sensitive: ", NY" not ", ny"
_US_STATE_NAME = re.compile(r"\b(" + "|".join(US_STATES.values()) + r")\b", re.I)


def place_is_us(place: str) -> bool | None:
    """True / False when the text says, None when it doesn't (e.g. just "Remote" or "Hybrid")."""
    place = place or ""
    if _FOREIGN.search(place):  # "Remote - US or Canada" still counts as US
        return bool(re.search(r"united states|\busa?\b", place, re.I) or _STATE_CODE.search(place))
    return True if _US.search(place) else None


def _parts(job: dict) -> list[str]:
    out = []
    for loc in job.get("locations") or [job.get("location", "")]:
        out += [p.strip() for p in re.split(r";|\||\s/\s|\bor\b", loc or "") if p.strip()]
    return out or [job.get("location", "")]


_HYBRID = re.compile(r"\bhybrid\b(?!\s+(cloud|app|integration|architecture|environment of|mobile))"
                     r"|\b\d\s?(?:-|to|or)?\s?\d?\s?days?\s+(?:a|per|each|every)\s+week\s+(?:in|on|at)[- ](?:the\s+)?(?:office|site)"
                     r"|\bin[- ]office\s+\d\s?(?:-|to)?\s?\d?\s?days", re.I)
_REMOTE_TEXT = re.compile(r"\b(fully|100%|completely|entirely) remote\b|\bremote[- ](first|position|role|opportunity|job|work)\b"
                          r"|\bwork(ing)? from home\b|\bwfh\b|\bremote within the (us|u\.s\.|united states)", re.I)
_REMOTE_PLACE = re.compile(r"\bremote\b", re.I)
_ONSITE = re.compile(r"\bon[- ]?site\b(?! (support|visits?|travel|client))|\bin[- ]office\b|\bin[- ]person\b|\b5 days (a|per) week in", re.I)


def work_mode(job: dict) -> str:
    """Remote / Hybrid / On-site, from Google's remote flag plus the posting's own words. Hybrid wins over a remote
    flag (Google marks many hybrid jobs remote); "Likely on-site" when nothing is said and Google says not remote."""
    head = f"{job.get('title', '')} {job.get('location', '')}"
    desc = job.get("description") or ""
    if _HYBRID.search(head) or _HYBRID.search(desc):
        return "Hybrid"
    if _REMOTE_PLACE.search(head) or job.get("remote") is True or _REMOTE_TEXT.search(desc):
        return "Remote"
    if _ONSITE.search(head) or _ONSITE.search(desc):
        return "On-site"
    return "Likely on-site"


class ExcludedPlaces:
    """Is a place in an excluded state? ", CA" / "California" always count; a bare city name from
    location.exclude_areas counts only when the place names no state at all ("Pasadena, TX" is fine)."""

    def __init__(self, states: list[str], areas: list[str]):
        self.label = "only in " + "/".join(states) if states else "excluded area"
        codes = [s.upper() for s in states]
        names = [US_STATES[c] for c in codes if c in US_STATES]
        self.state = re.compile(r",\s*(" + "|".join(codes) + r")\b") if codes else re.compile(r"(?!)")
        self.state_name = re.compile(r"\b(" + "|".join(names) + r")\b", re.I) if names else re.compile(r"(?!)")
        self.area = re.compile(r"\b(" + "|".join(re.escape(a) for a in areas) + r")\b", re.I) if areas else re.compile(r"(?!)")

    def __call__(self, place: str) -> bool:
        if self.state.search(place) or self.state_name.search(place):
            return True
        names_a_state = _STATE_CODE.search(place) or _US_STATE_NAME.search(place)
        return bool(not names_a_state and self.area.search(place))


def location_check(job: dict, excluded: ExcludedPlaces, allow_remote: bool) -> tuple[bool, str]:
    """(keep?, reason). Keep when at least one listed location is in the US and not excluded, or the job is
    US-remote (remote jobs are kept wherever the company itself is)."""
    country = (job.get("country") or "").upper()
    job_is_us = country in ("", "US", "USA", "UNITED STATES")
    parts = _parts(job)
    saw_excluded = False
    for part in parts:
        us = place_is_us(part)
        if us is None:  # "Remote", "Hybrid": trust the job's country
            us = job_is_us
        if not us:
            continue
        remote = bool(re.search(r"\bremote\b", part, re.I)) or job.get("remote") is True
        if remote and not allow_remote:
            continue
        if excluded(part) and not remote:
            saw_excluded = True
            continue
        return True, ""
    return False, excluded.label if saw_excluded else "outside the US"


def skill_points(text: str, have: dict, gaps: list[str]) -> tuple[int, list[str], list[str]]:
    """(0–100 points, resume skills the job asks for, gap skills the job asks for)."""
    total = sum(have.values()) or 1
    got, matched = 0, []
    for pat, w in have.items():
        m = re.search(pat, text, re.I)
        if m:
            got += w
            matched.append(m.group(0).strip())
    found_gaps = [g for g in gaps if re.search(r"\b" + re.escape(g) + r"\b", text, re.I)]
    return round(100 * got / total), matched, found_gaps



def dedupe_key(job: dict) -> str:
    title = re.sub(r"\b(sr|snr)\b\.?", "senior", job["title"].lower())
    title = re.sub(r"[^a-z0-9]+", " ", re.sub(r"\(.*?\)|-\s*(remote|hybrid).*$", "", title)).strip()
    return f"{normalize(job['company'])}|{title}"


_TITLE_PART = re.compile(r"\bpart[- ]time\b", re.I)
_TITLE_CONTRACT = re.compile(r"\bcontract(or|[- ]to[- ]hire)?\b|\bc2c\b|\bcorp[- ]to[- ]corp\b|\b1099\b|\bfreelance\b|"
                             r"\btemp(orary)?\b", re.I)
_TITLE_FULL = re.compile(r"\bfull[- ]time\b", re.I)
# contract wording strong enough to trust in a description ("contract management" is a Salesforce product area, not this)
_DESC_CONTRACT = re.compile(
    r"\b\d{1,2}\s?\+?\s?(months?|mos?)\b[^.\n]{0,30}\bcontract\b|\bcontract\b[^.\n]{0,15}\b\d{1,2}\s?\+?\s?(months?|mos?)\b"
    r"|\b(long|short)[- ]term contract\b|\bcontract[- ](role|position|assignment|opportunity|engagement|to[- ]hire)\b"
    r"|\b(c2c|corp[- ]to[- ]corp|w-?2 contract|1099 contract|contract w-?2)\b|\bduration\s?:\s?\d", re.I)


def employment_kind(job: dict) -> set[str]:
    """{"FULLTIME" / "PARTTIME" / "CONTRACTOR"}: the title decides when it says so, then clear contract wording in
    the description (Google often labels contract jobs full-time), then Google's own classification."""
    title = job.get("title") or ""
    kinds = set()
    if _TITLE_PART.search(title):
        kinds.add("PARTTIME")
    if _TITLE_CONTRACT.search(title):
        kinds.add("CONTRACTOR")
    if _TITLE_FULL.search(title):
        kinds.add("FULLTIME")
    if kinds:
        return kinds
    if _DESC_CONTRACT.search(job.get("description") or ""):
        return {"CONTRACTOR"}
    return {k for k in job.get("employment_types") or [] if k in ("FULLTIME", "PARTTIME", "CONTRACTOR")}


def hours_ok(job: dict, wanted: set[str]) -> bool:
    """Keep a job of a wanted kind; a contract job is dropped unless contracts are wanted. Unknown kind: kept."""
    kinds = employment_kind(job)
    if not kinds:
        return True
    if "CONTRACTOR" in kinds and "CONTRACTOR" not in wanted:
        return False
    return bool(kinds & wanted)


def screen(jobs: list[dict], settings, h1b: H1BIndex | None, today: date | None = None) -> dict:
    """Returns {"jobs": kept (best pre-rank first), "dropped": Counter of reasons, "no_sponsor": [...]}

    h1b.mode "h1b": the job needs H-1B sponsorship evidence (posting wording or USCIS history); for someone who
    already holds an H-1B, so "transfers welcome" counts.
    h1b.mode "opt": for someone on (STEM) OPT who needs a NEW H-1B petition (cap lottery): transfers don't count,
    "transfers only" / "no new H-1B" / "no OPT/CPT" postings are dropped, and employer history counts only new
    petitions (USCIS "initial" approvals, h1b.min_new_petitions).
    h1b.mode "ead": work authorization needs no sponsorship (H-4 EAD), so only citizen / green-card / clearance
    restrictions drop a job, and every other job counts as open to the candidate."""
    today = today or date.today()
    s, loc, hb = settings["search"], settings["location"], settings["h1b"]
    exclude = {normalize(c) for c in s.get("exclude_companies") or []}
    oldest = today - timedelta(days=int(s.get("max_age_days", 30)))
    excluded = ExcludedPlaces(loc.get("exclude_states") or [], loc.get("exclude_areas") or [])
    have, gaps = settings["skills"]["have"], settings["skills"].get("gaps") or []
    senior = re.compile(r"\b(staff|principal|lead|architect|manager)\b|tech(nical)? lead", re.I)  # above "Senior"
    mode = hb.get("mode", "h1b")
    restricted = hb.get("restricted_patterns") or []
    allowed_modes = loc.get("allowed_work_modes") or []
    wanted_types = {t.upper() for t in s.get("employment_types") or []}
    max_years = s.get("max_years_required")

    dropped: Counter = Counter()
    no_sponsor: list[dict] = []
    best: dict[str, dict] = {}
    for job in jobs:
        if not title_ok(job["title"], s):
            dropped["title"] += 1
            continue
        if normalize(job["company"]) in exclude:
            dropped["excluded company"] += 1
            continue
        if job.get("posted") and job["posted"] < oldest.isoformat():
            dropped[f"older than {s.get('max_age_days', 30)} days"] += 1
            continue
        if max_years is not None:
            asked = years_asked(job.get("description") or "")
            if asked is not None and asked > int(max_years):
                dropped[f"asks for more than {max_years} years"] += 1
                continue
        ok, why = location_check(job, excluded, bool(loc.get("allow_remote", True)))
        if not ok:
            dropped[why] += 1
            continue
        how = work_mode(job)
        if allowed_modes and how not in allowed_modes:
            dropped[f"not {' / '.join(allowed_modes).lower()}"] += 1
            continue
        if wanted_types and not hours_ok(job, wanted_types):
            dropped[f"not {' / '.join(k.lower().replace('fulltime', 'full-time').replace('parttime', 'part-time') for k in sorted(wanted_types))}"] += 1
            continue
        text = f"{job['title']}\n{job['description']}"
        if mode == "ead":
            signal, phrase = text_signal(text, restricted, [], [])
        elif mode == "opt":
            signal, phrase = text_signal(text, (hb.get("no_sponsorship_patterns") or []) + restricted
                                         + (hb.get("opt_no_patterns") or []), hb.get("opt_sponsorship_patterns") or [], [])
        else:
            signal, phrase = text_signal(text, (hb.get("no_sponsorship_patterns") or []) + restricted,
                                         hb.get("sponsorship_patterns") or [], hb.get("transfer_patterns") or [])
        if signal == "no":
            dropped["US citizens / green card / clearance only" if mode == "ead" else "says no sponsorship"] += 1
            if not any(n["company"] == job["company"] and n["title"] == job["title"] for n in no_sponsor):
                no_sponsor.append({k: job[k] for k in ("title", "company", "location", "url")} | {"phrase": phrase})
            continue
        rec = h1b.lookup(job.get("h1b_employer") or job["company"]) if (h1b and mode != "ead") else None
        if mode == "ead":
            sponsor = {"status": "ead", "label": "No sponsorship needed (H-4 EAD)",
                       "detail": "H-4 EAD allows work for any US employer; the posting doesn't limit it to citizens or "
                                 "green-card holders or ask for a clearance"}
        elif signal == "yes":
            sponsor = {"status": "posting", "label": "Posting says it sponsors", "detail": phrase}
        elif mode == "opt" and rec and rec.initial >= int(hb.get("min_new_petitions" if rec.exact else "min_new_petitions_loose", 1)):
            sponsor = {"status": "history", "label": f"{rec.initial:,} new H-1B petition{'s' if rec.initial != 1 else ''} approved ({rec.years})",
                       "detail": f"USCIS: {rec.employer} — {rec.initial:,} new H-1B petitions approved (first-time "
                                 f"H-1Bs, the kind an OPT candidate needs), plus {rec.approvals - rec.initial:,} "
                                 f"extensions/transfers, {rec.denials:,} denied, {rec.years}"
                                 + ("" if rec.exact else " (name matched loosely — check it's the same company)")}
        elif mode != "opt" and rec and rec.approvals >= int(hb.get("min_approvals" if rec.exact else "min_approvals_loose", 1)):
            sponsor = {"status": "history", "label": f"{rec.approvals:,} H-1B approvals ({rec.years})",
                       "detail": f"USCIS: {rec.employer} — {rec.initial:,} new + {rec.approvals - rec.initial:,} "
                                 f"extensions/transfers approved, {rec.denials:,} denied, {rec.years}"
                                 + ("" if rec.exact else " (name matched loosely — check it's the same company)")}
        else:
            sponsor = {"status": "unknown", "label": "No H-1B record found",
                       "detail": "Employer not found in USCIS FY data and the posting doesn't mention sponsorship"}
        pts, matched, found_gaps = skill_points(f"{job['title']}\n{job['description']}", have, gaps)
        job = {**job, "sponsor": sponsor, "skill_points": pts, "skills_matched": matched, "gaps": found_gaps,
               "work_mode": how,
               "dedupe_key": dedupe_key(job)}
        job["pre_rank"] = min(100, pts + (10 if senior.search(job["title"]) else 0)
                           + {"posting": 15, "history": 10, "ead": 10}.get(sponsor["status"], 0)
                           + (5 if len(job["description"]) > 800 else 0))
        prev = best.get(job["dedupe_key"])
        if prev is not None:  # same job twice: keep the fuller copy, remember every site that lists it
            sites = {prev.get("via"), *prev.get("also_via", []), job.get("via"), *job.get("also_via", [])}
            if _quality(job) > _quality(prev):
                prev, job = job, prev
            prev["also_via"] = sorted(s for s in sites if s and s != prev.get("via"))
            job = prev
        best[job["dedupe_key"]] = job
        if prev is not None:
            dropped["duplicate (same job listed twice)"] += 1
    kept = sorted(best.values(), key=lambda j: j["pre_rank"], reverse=True)
    return {"jobs": kept, "dropped": dict(dropped), "no_sponsor": no_sponsor}


def title_ok(title: str, s: dict) -> bool:
    return bool(re.search(s["title_must_match"], title, re.I) and re.search(s["title_role"], title, re.I)
                and re.search(s.get("title_seniority") or ".", title, re.I)
                and not re.search(s["title_exclude"], title, re.I))


def _quality(job: dict) -> tuple:
    return (len(job.get("also_via") or []), len(job.get("description") or ""))
