"""Claude reads your resume and today's new jobs, and scores how well each one fits you.

Claude answers in structured JSON (plain-text fields, no HTML), which templates/briefing.html.j2 renders,
so the layout is the same every day.
"""
from __future__ import annotations

import csv
import json
import logging
from datetime import datetime
from pathlib import Path

from jobportal.config import PROJECT_ROOT

log = logging.getLogger(__name__)

SAMPLE_ANALYSIS = PROJECT_ROOT / "tests" / "fixtures" / "sample_analysis.json"

_STR = {"type": "string"}
_STRS = {"type": "array", "items": _STR}


def _obj(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


VERDICTS = ["Strong match", "Good match", "Stretch", "Weak match"]
PRIORITIES = ["Apply today", "Apply this week", "If you have time", "Skip"]

ANALYSIS_SCHEMA = _obj({
    "headline": _STR,
    "summary": _STR,
    "matches": {"type": "array", "items": _obj({
        "id": _STR,
        "fit_score": {"type": "integer"},
        "verdict": {"type": "string", "enum": VERDICTS},
        "apply_priority": {"type": "string", "enum": PRIORITIES},
        "one_line": _STR,
        "why_you_fit": _STRS,
        "gaps": _STRS,
        "seniority_check": _STR,
        "h1b_note": _STR,
        "resume_tips": _STRS,
    })},
    "skills_in_demand": {"type": "array", "items": _obj({
        "skill": _STR, "jobs": {"type": "integer"}, "on_your_resume": {"type": "boolean"}, "note": _STR})},
    "action_plan": _STRS,
    "interview_prep": _obj({"question": _STR, "what_they_want": _STR, "sample_answer": _STR}),
    "bottom_line": _STR,
})

INSTRUCTIONS = """Today is {today}. Below are (1) the candidate's resume and (2) the new job postings found today
that passed these filters: {filters}

{candidate} Some descriptions are partial ("description_is_partial": true) — then judge from what's there and say
the full posting must be read.

What to write (fill every field of the JSON shape; plain text only, no HTML or markdown):
- headline: one sentence — the most important thing about today's jobs for this candidate.
- summary: 2-4 sentences: how many new jobs, how many are strong, any pattern (skills asked for, remote vs on-site, pay).
- matches: exactly one entry for EVERY job given, using its "id", best fit first.
  fit_score 0-100: 85+ = strong (meets nearly every requirement, right seniority), 70-84 = good (one or two gaps),
  50-69 = stretch, below 50 = weak. Judge the job's REAL requirements (years, specific clouds/products,
  certifications, leadership, domain) against what the resume actually shows.
  verdict must agree with fit_score. apply_priority: {priority_rule}
  one_line: 12-20 words, why it's worth (or not worth) the candidate's time.
  why_you_fit: 2-4 bullets, each pointing at specific resume experience that matches a specific requirement.
  gaps: 0-4 honest gaps (e.g. "asks for CPQ — not on your resume"). Empty only if there are none.
  seniority_check: {seniority_check}
  h1b_note: {auth_note}
  resume_tips: 1-3 concrete edits for THIS application — which existing experience to move up or reword with the
  posting's words. Never suggest claiming skills or experience the resume doesn't show; for a real gap, suggest
  how to address it honestly (a project, a certification, a line in the cover note).
- skills_in_demand: 4-8 skills/products that appear across today's jobs, with how many jobs mention each,
  whether the resume shows it, and a short note (e.g. {skills_note}).
- action_plan: 3-5 concrete steps for today, most valuable first (which applications, who to message, what to fix).
- interview_prep: one question these jobs are likely to ask {interview}, what the
  interviewer wants to hear, and a strong sample answer drawn from the candidate's real experience.
- bottom_line: 2-3 sentences to close.

Rules: use only facts in the resume and the postings — never invent salaries, requirements, company facts or
sponsorship policies; if something important is missing (salary, remote policy, years required), say it is not
stated.

RESUME:
{resume}

JOBS:
{jobs}
"""


def slim_job(job: dict, n: int, chars: int) -> dict:
    d = job.get("description") or ""
    return {"id": f"J{n}", "title": job["title"], "company": job["company"], "location": job.get("location"),
            "remote": job.get("remote"), "work_mode": job.get("work_mode"), "posted": job.get("posted"),
            "salary": job.get("salary"),
            "sponsor": {"status": job["sponsor"]["status"], "evidence": job["sponsor"]["detail"]},
            "description_is_partial": bool(job.get("description_is_partial")) or len(d) > chars,
            "description": d[:chars]}


def call_claude(resume: str, jobs: list[dict], cfg: dict, api_key: str, today: str, max_age: int,
                h1b_years: str, brief: dict) -> tuple[dict, str, int, int]:
    """Returns (analysis, model_used, input_tokens, output_tokens)."""
    import anthropic

    client = anthropic.Anthropic(api_key=api_key, timeout=float(cfg.get("request_timeout", 600)),
                                 max_retries=int(cfg.get("max_retries", 2)))
    chars = int(cfg.get("description_chars", 3500))
    payload = [slim_job(j, i + 1, chars) for i, j in enumerate(jobs)]
    fill = {"max_age": max_age, "h1b_years": h1b_years}
    profile_text = {k: str(brief.get(k, "")).format(**fill) for k in
                    ("filters", "candidate", "priority_rule", "seniority_check", "auth_note", "skills_note", "interview")}
    prompt = INSTRUCTIONS.format(today=today, resume=resume.strip(), jobs=json.dumps(payload, indent=1, default=str),
                                 **profile_text)
    # Streaming avoids HTTP timeouts on long answers; fallbacks="default" re-runs the request on
    # Anthropic's recommended fallback model if this one declines it.
    with client.beta.messages.stream(
        model=cfg.get("model", "claude-opus-5-5"),
        max_tokens=int(cfg.get("max_tokens", 64000)),
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        thinking={"type": "adaptive"},
        output_config={"effort": cfg.get("effort", "high"),
                       "format": {"type": "json_schema", "schema": ANALYSIS_SCHEMA}},
        system=cfg.get("persona", ""),
        messages=[{"role": "user", "content": prompt}],
    ) as stream:
        msg = stream.get_final_message()

    if msg.stop_reason == "refusal":
        raise RuntimeError(f"Claude declined the request: {getattr(msg, 'stop_details', None)}")
    if msg.stop_reason == "max_tokens":
        raise RuntimeError("Claude's answer was cut off (max_tokens reached) — raise ai_analysis.max_tokens "
                           "or lower ai_analysis.max_jobs")
    text = next((b.text for b in msg.content if b.type == "text"), "")
    return json.loads(text), msg.model, msg.usage.input_tokens, msg.usage.output_tokens


def attach_scores(analysis: dict, jobs: list[dict]) -> list[dict]:
    """Join Claude's matches back onto the jobs (by J-number), best fit first."""
    by_id = {f"J{i + 1}": j for i, j in enumerate(jobs)}
    out = []
    for m in analysis.get("matches") or []:
        job = by_id.pop(m.get("id"), None)
        if job:
            out.append({**job, "ai": m})
    for job in by_id.values():  # anything Claude skipped still shows up, unscored
        out.append({**job, "ai": None})
    return sorted(out, key=lambda j: (j["ai"] or {}).get("fit_score", -1), reverse=True)


def estimate_cost(model: str, input_tokens: int, output_tokens: int, cfg: dict) -> float:
    price = (cfg.get("pricing_per_million_tokens") or {}).get(model)
    if not price:
        return 0.0
    return round(input_tokens / 1e6 * float(price["input"]) + output_tokens / 1e6 * float(price["output"]), 4)


def log_usage(data_dir: Path, run_name: str, model: str, tin: int, tout: int, cost: float, jobs: int) -> None:
    path = data_dir / "usage_log.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with open(path, "a", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(["run_at", "run", "model", "jobs_scored", "input_tokens", "output_tokens", "est_cost_usd"])
        w.writerow([datetime.now().strftime("%Y-%m-%d %H:%M:%S"), run_name, model, jobs, tin, tout, f"{cost:.4f}"])


def sample_analysis(jobs: list[dict]) -> dict:
    """The demo analysis, with its matches re-pointed at however many demo jobs there are."""
    a = json.loads(SAMPLE_ANALYSIS.read_text(encoding="utf-8"))
    tmpl = a["matches"]
    a["matches"] = [{**tmpl[i % len(tmpl)], "id": f"J{i + 1}", "fit_score": max(40, tmpl[i % len(tmpl)]["fit_score"] - 3 * (i // len(tmpl)))}
                    for i in range(len(jobs))]
    return a
