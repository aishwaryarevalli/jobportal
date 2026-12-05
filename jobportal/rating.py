"""Standard rating: scores each new job against your skills with fixed rules. No AI, no API key, no cost.

Every job gets a fit score from 0 to 100, built from four parts:

  skills         0-45  share of your resume skills (skills.have, weighted) the posting asks for
  gaps           0 to -18  minus 6 for each skills.gaps item the posting asks for (max 3 counted)
  level          0-15  15 for a title at your level; minus 10 if it asks for more years than rating.years_experience
  work auth      0-20  posting says it sponsors / H-4 EAD = 20; USCIS history = 15, or 20 with 50+ approvals
  details        0-20  5 each: salary stated, posted in the last 3 days (3 within a week), full description,
                       work mode stated
  scam signs     a job that asks you to pay, buy equipment or deposit a check is capped at 20

85+ = Strong match, 70-84 = Good match, 50-69 = Stretch, below 50 = Weak match (same bands as before).

The result has the same shape the briefing template already renders (matches, summary, action plan, skills in
demand), so the report layout does not change. Interview prep needs judgment, so there is none.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date

VERDICTS = ["Strong match", "Good match", "Stretch", "Weak match"]
PRIORITIES = ["Apply today", "Apply this week", "If you have time", "Skip"]

_YEARS = re.compile(r"\b(\d{1,2})\s*\+?\s*(?:(?:-|to)\s*\d{1,2}\s*\+?\s*)?(?:years?|yrs?)\b(?=[^.\n]{0,60}\bexperience)"
                    r"|\bexperience[^.\n]{0,30}?\b(\d{1,2})\s*\+?\s*(?:(?:-|to)\s*\d{1,2}\s*\+?\s*)?(?:years?|yrs?)\b", re.I)
_SCAM = re.compile(r"\b(pay|paid|payment)\b[^.\n]{0,30}\b(to start|for training|registration fee|starter kit)"
                   r"|\bbuy (your own )?(equipment|laptop|supplies)\b[^.\n]{0,40}\breimburs"
                   r"|\bdeposit (a |the )?(check|cheque)\b|\b(telegram|whatsapp)\b[^.\n]{0,40}\b(interview|contact|chat)"
                   r"|\b(interview|contact|chat)\b[^.\n]{0,40}\b(telegram|whatsapp)\b", re.I)
_MANAGER = re.compile(r"\bmanager\b", re.I)
_EVERIFY = re.compile(r"\be-?verify\b", re.I)


def _label(text: str) -> str:
    text = " ".join(text.split())
    return text[:1].upper() + text[1:] if text.islower() else text


def _skills(text: str, have: dict, gaps: list[str]) -> tuple[list[tuple[str, str, int]], list[str]]:
    """([(pattern, matched text, weight)] best weight first, [gap names the posting asks for])."""
    found = []
    for pat, w in have.items():
        m = re.search(pat, text, re.I)
        if m:
            found.append((pat, _label(m.group(0)), int(w)))
    found.sort(key=lambda x: -x[2])
    got_gaps = [g for g in gaps if re.search(r"\b" + re.escape(g) + r"\b", text, re.I)]
    return found, got_gaps


def years_asked(text: str) -> int | None:
    """The most years of experience the posting asks for (ignores silly numbers)."""
    nums = [int(a or b) for a, b in _YEARS.findall(text or "") if 0 < int(a or b) <= 20]
    return max(nums) if nums else None


def _verdict(score: int) -> str:
    return VERDICTS[0] if score >= 85 else VERDICTS[1] if score >= 70 else VERDICTS[2] if score >= 50 else VERDICTS[3]


def rate_job(job: dict, n: int, settings, today: date | None = None) -> dict:
    """One job's rating, in the shape the briefing renders (job["ai"])."""
    today = today or date.today()
    sk, rcfg = settings["skills"], dict(settings.get("rating") or {})
    mode = (settings.get("h1b") or {}).get("mode", "h1b")
    text = f"{job['title']}\n{job.get('description') or ''}"
    matched, gaps = _skills(text, sk["have"], sk.get("gaps") or [])
    total = sum(int(w) for w in sk["have"].values()) or 1
    share = sum(w for _, _, w in matched) / total

    # skills: a posting rarely asks for everything on a resume, so half your weighted skills counts as full marks
    skills_pts = round(45 * min(1.0, share / 0.5))
    gap_pts = -6 * min(3, len(gaps))

    level_pts, level_notes = 15, []
    asked = years_asked(job.get("description") or "")
    mine = rcfg.get("years_experience")
    if asked:
        level_notes.append(f"Asks for {asked}+ years of experience.")
        if mine is not None and asked > int(mine):
            level_pts -= 10
            level_notes.append(f"That's more than your {mine} years, so it may be a stretch.")
        elif mine is not None:
            level_notes.append(f"You have {mine}, so the level fits.")
    if _MANAGER.search(job["title"]):
        level_notes.append("Manager role: check whether it manages engineers directly (first-line) or expects "
                           "managing other managers.")
    if not level_notes:
        level_notes.append(f"The title ({job['title']}) is at the level you search for; the posting doesn't say how "
                           "many years it wants.")

    sp = job.get("sponsor") or {}
    status = sp.get("status", "unknown")
    approvals = _first_int(sp.get("label", ""))
    auth_pts = {"posting": 20, "ead": 20, "history": 20 if approvals >= 50 else 15}.get(status, 0)

    desc = job.get("description") or ""
    partial = bool(job.get("description_is_partial")) or len(desc) < 300
    age = _age_days(job.get("posted"), today)
    details = (5 if job.get("salary") else 0) + (5 if age is not None and age <= 3 else 3 if age is not None and age <= 7 else 0) \
        + (0 if partial else 5) + (5 if job.get("work_mode") and job["work_mode"] != "Likely on-site" else 0)

    score = max(0, min(100, skills_pts + gap_pts + level_pts + auth_pts + details))
    scam = _SCAM.search(desc)
    if scam:
        score = min(score, 20)
    verdict = _verdict(score)
    clear_auth = status in ("posting", "history", "ead")
    priority = ("Skip" if scam else PRIORITIES[0] if verdict == VERDICTS[0] and clear_auth
                else PRIORITIES[1] if score >= 70 else PRIORITIES[2] if score >= 50 else PRIORITIES[3])

    names = [m for _, m, _ in matched]
    why = [f"Asks for {m}, which is on your resume." for m in names[:3]]
    if status == "posting":
        why.append("The posting itself says it sponsors.")
    if mode == "opt" and _EVERIFY.search(desc):
        why.append("Mentions E-Verify, which a STEM OPT extension requires.")
    if not why:
        why = ["None of your listed skills appear in the posting text."]
    gap_lines = [f"Asks for {g}, which is not on your resume." for g in gaps[:4]]
    if mine is not None and asked and asked > int(mine):
        gap_lines.append(f"Wants {asked}+ years; you have {mine}.")
    if scam:
        gap_lines.insert(0, f"Possible scam: the posting says \"{scam.group(0)}\". Never pay to start a job.")
    if partial:
        gap_lines.append("Only part of the description was available. Read the full posting before applying.")

    tips = [f"Put your {m} work near the top of your resume, using the posting's own words." for m in names[:2]]
    if gaps:
        tips.append(f"Don't claim {gaps[0]}. If you have related experience, say so in your cover note, "
                    "or mention a plan to learn it.")

    bits = [f"{len(names)} of your skills match" if names else "few of your skills match"]
    if gaps:
        bits.append(f"{len(gaps)} gap{'s' if len(gaps) != 1 else ''}")
    bits.append(job.get("salary") or "salary not stated")
    return {"id": f"J{n}", "fit_score": score, "verdict": verdict, "apply_priority": priority,
            "one_line": "; ".join(bits) + ".", "why_you_fit": why, "gaps": gap_lines,
            "seniority_check": " ".join(level_notes), "h1b_note": _auth_note(sp, mode, desc),
            "resume_tips": tips,
            "breakdown": {"skills": skills_pts, "gaps": gap_pts, "level": level_pts, "work_auth": auth_pts,
                          "details": details, "scam_cap": bool(scam)},
            "_skills": [(p, m) for p, m, _ in matched], "_gaps": gaps}


def _auth_note(sp: dict, mode: str = "h1b", desc: str = "") -> str:
    status, detail = sp.get("status"), sp.get("detail") or ""
    if mode == "opt" and status in ("posting", "history"):
        loose = " The company name was matched loosely, so check it's the same employer." if "loosely" in detail else ""
        first = (f"The posting says it sponsors (\"{detail}\")." if status == "posting"
                 else f"{sp.get('label')}. Past petitions don't guarantee this role.")
        ev = (" The posting mentions E-Verify, which a STEM OPT extension requires." if _EVERIFY.search(desc or "")
              else " Also ask whether they use E-Verify, which a STEM OPT extension requires.")
        return (f"{first} Confirm with the recruiter that they'll file a new H-1B petition (the lottery) for someone "
                f"on OPT, not only transfers.{ev}{loose}")
    if status == "ead":
        return "No sponsorship needed (H-4 EAD), and the posting doesn't limit it to citizens or green-card holders."
    if status == "posting":
        return (f"The posting says it sponsors (\"{detail}\"). Still confirm with the recruiter that they support "
                "an H-1B transfer for this role.")
    if status == "history":
        loose = " The company name was matched loosely, so check it's the same employer." if "loosely" in detail else ""
        return (f"{sp.get('label')}. Past sponsorship doesn't guarantee this role, so confirm with the recruiter "
                f"that they support an H-1B transfer.{loose}")
    return "No sponsorship evidence found. Ask the recruiter before applying."


def rate(jobs: list[dict], settings, today: date | None = None) -> dict:
    """Rate every job. Returns the analysis dict the briefing renders (matches best first, summary, plan, skills)."""
    if not jobs:
        return {}
    matches = [rate_job(j, i + 1, settings, today) for i, j in enumerate(jobs)]
    by_id = {f"J{i + 1}": j for i, j in enumerate(jobs)}
    order = sorted(matches, key=lambda m: m["fit_score"], reverse=True)

    # skills in demand: how many of today's jobs ask for each skill, on your resume or not
    counts, labels = Counter(), defaultdict(Counter)
    for m in matches:
        for pat, label in m["_skills"]:
            counts[("have", pat)] += 1
            labels[("have", pat)][label] += 1
        for g in m["_gaps"]:
            counts[("gap", g)] += 1
            labels[("gap", g)][g] += 1
    demand = [{"skill": labels[k].most_common(1)[0][0], "jobs": n, "on_your_resume": k[0] == "have",
               "note": "On your resume. Make it easy to find." if k[0] == "have"
               else "Not on your resume. A gap to address honestly."}
              for k, n in counts.most_common(8)]

    noun = str((settings.get("briefing") or {}).get("job_noun") or "job")
    bands = Counter(m["verdict"] for m in matches)
    best = order[0]
    bj = by_id[best["id"]]
    headline = (f"Best match today: {bj['title']} at {bj['company']} (score {best['fit_score']})."
                if best["fit_score"] >= 70 else
                f"No strong matches today. The closest is {bj['title']} at {bj['company']} (score {best['fit_score']}).")
    remote = sum(1 for j in jobs if (j.get("work_mode") or "") == "Remote")
    paid = sum(1 for j in jobs if j.get("salary"))
    top_skills = ", ".join(d["skill"] for d in demand[:3])
    summary = (f"{len(jobs)} new {noun}{'s' if len(jobs) != 1 else ''} rated: "
               + ", ".join(f"{bands[v]} {_plural(v.lower(), bands[v])}" for v in VERDICTS if bands[v]) + ". "
               + f"{remote} remote, {paid} with a salary listed."
               + (f" Most asked for: {top_skills}." if top_skills else ""))

    plan = []
    today_jobs = [by_id[m["id"]] for m in order if m["apply_priority"] == "Apply today"][:3]
    week_jobs = [by_id[m["id"]] for m in order if m["apply_priority"] == "Apply this week"][:3]
    if today_jobs:
        plan.append("Apply today: " + "; ".join(f"{j['title']} at {j['company']}" for j in today_jobs) + ".")
    if week_jobs:
        plan.append("This week: " + "; ".join(f"{j['title']} at {j['company']}" for j in week_jobs) + ".")
    gap_demand = [d for d in demand if not d["on_your_resume"]]
    if gap_demand:
        g = gap_demand[0]
        plan.append(f"The most common gap today is {g['skill']} ({g['jobs']} job{'s' if g['jobs'] != 1 else ''}). "
                    "Address it honestly in cover notes, or plan to learn it.")
    if any((by_id[m["id"]].get("sponsor") or {}).get("status") in ("posting", "history") for m in matches):
        if (settings.get("h1b") or {}).get("mode") == "opt":
            plan.append("Before you spend time on an application, confirm with the recruiter that they'll sponsor a "
                        "new H-1B (lottery) for someone on OPT, and whether they use E-Verify (for STEM OPT).")
        else:
            plan.append("Before you spend time on an application, confirm with the recruiter that they support an "
                        "H-1B transfer.")
    if not plan:
        plan.append("Nothing urgent today. Skim the stretch roles in case one is worth a closer look.")

    clean = [{k: v for k, v in m.items() if not k.startswith("_")} for m in order]
    return {"headline": headline, "summary": summary, "matches": clean, "skills_in_demand": demand,
            "action_plan": plan, "interview_prep": None, "bottom_line": ""}


def attach_scores(analysis: dict, jobs: list[dict]) -> list[dict]:
    """Join the ratings back onto the jobs (by J-number), best fit first."""
    by_id = {f"J{i + 1}": j for i, j in enumerate(jobs)}
    out = []
    for m in (analysis or {}).get("matches") or []:
        job = by_id.pop(m.get("id"), None)
        if job:
            out.append({**job, "ai": m})
    out += [{**job, "ai": None} for job in by_id.values()]
    return sorted(out, key=lambda j: (j["ai"] or {}).get("fit_score", -1), reverse=True)


def _plural(label: str, n: int) -> str:
    """"good match" -> "good matches", "stretch" -> "stretches" (n != 1)."""
    if n == 1:
        return label
    return label + ("es" if label.endswith(("ch", "sh")) else "s")


def _first_int(s: str) -> int:
    m = re.search(r"\d[\d,]*", s or "")
    return int(m.group(0).replace(",", "")) if m else 0


def _age_days(posted, today: date) -> int | None:
    try:
        return (today - date.fromisoformat(str(posted)[:10])).days
    except (TypeError, ValueError):
        return None
