"""One run: collect jobs -> screen -> keep only new ones -> Claude scores them -> HTML + PDF -> email."""
from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from jobportal import ai, demo as demo_data
from jobportal.config import Secrets, load_resume
from jobportal.email import send_email
from jobportal.h1b import H1BIndex
from jobportal.history import SeenJobs
from jobportal.pdf import html_to_pdf
from jobportal.report import email_body, email_subject, render_briefing, unique_path
from jobportal.screen import screen, title_ok
from jobportal.sources import collect

log = logging.getLogger(__name__)


def run(settings, secrets: Secrets, *, demo: bool = False, no_email: bool = False, no_ai: bool = False) -> dict:
    now = datetime.now(ZoneInfo(settings["app"].get("timezone", "America/Los_Angeles")))
    today = now.date().isoformat()
    out_dir, data_dir = settings.output_dir, settings.data_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)
    cfg = dict(settings["ai_analysis"])
    hb = settings["h1b"]

    # 1. Collect + screen
    needs_h1b = hb.get("mode", "h1b") != "ead"
    if demo:
        raw = demo_data.jobs(now.date(), settings.profile)
        status = {"demo": {"count": len(raw)}}
        h1b = demo_data.h1b_index()
        seen = SeenJobs(Path("/nonexistent/seen.csv"))  # demo runs never read or write the real history
    else:
        raw, status = collect(settings, secrets, lambda t: title_ok(t, settings["search"]))
        h1b = H1BIndex.load(data_dir / "h1b", list(hb["years"]), hb["url"], hb.get("aliases")) if needs_h1b else None
        seen = SeenJobs(data_dir / "seen_jobs.csv")
    if not demo and status and all(s.get("failed") or s.get("skipped") for s in status.values()):
        raise RuntimeError("Every job source failed: " + "; ".join(f"{k}: {v.get('error') or v.get('skipped')}" for k, v in status.items()))
    res = screen(raw, settings, h1b, now.date())
    new, old = seen.split(res["jobs"])
    verified = [j for j in new if j["sponsor"]["status"] != "unknown"]
    unverified = [j for j in new if j["sponsor"]["status"] == "unknown"]
    max_jobs = int(cfg.get("max_jobs", 30))
    to_ai, more_new = verified[:max_jobs], verified[max_jobs:]
    # earlier matches still listed, re-checked against today's rules (e.g. the H-1B evidence minimum)
    still_open = sorted([j for j in old if _int(j["seen"].get("fit_score")) >= 70 and j["sponsor"]["status"] != "unknown"],
                        key=lambda j: _int(j["seen"].get("fit_score")), reverse=True)
    log.info("%d raw → %d after filters → %d new (%d open to the candidate, %d without H-1B evidence), %d seen before",
             len(raw), len(res["jobs"]), len(new), len(verified), len(unverified), len(old))

    # 2. Claude
    analysis, model, tin, tout, cost, no_ai_reason = None, None, 0, 0, 0.0, ""
    if no_ai or not cfg.get("enabled", True):
        no_ai_reason = "--no-ai" if no_ai else "ai_analysis.enabled is off"
    elif not to_ai:
        no_ai_reason = "no new jobs that pass the filters"
    elif demo:
        analysis, model = ai.sample_analysis(to_ai), "sample (no API call)"
    else:
        if not secrets.anthropic_api_key:
            raise RuntimeError("the ANTHROPIC_API_KEY secret is not set")
        log.info("Sending %d jobs + your resume to %s…", len(to_ai), cfg.get("model"))
        analysis, model, tin, tout = ai.call_claude(
            load_resume(settings.profile), to_ai, cfg, secrets.anthropic_api_key, f"{now:%A, %B} {now.day}, {now.year}",
            int(settings["search"].get("max_age_days", 30)), _years(h1b), dict(settings["briefing"]))
        cost = ai.estimate_cost(model, tin, tout, cfg)
        log.info("Claude usage: %d input + %d output tokens ≈ $%.3f", tin, tout, cost)
    scored = ai.attach_scores(analysis, to_ai) if analysis else to_ai

    # 3. Save the data + render
    run_name = settings["app"].get("filename_pattern", "Job Matches {date} {time}").format(
        date=today, time=now.strftime("%H-%M-%S")) + (" (demo)" if demo else "")
    ctx = {
        "run_name": run_name, "date": today, "date_long": f"{now:%A, %B} {now.day}, {now.year}",
        "date_short": f"{now:%a, %b} {now.day}", "generated_at": f"{now.hour % 12 or 12}:{now:%M %p %Z}",
        "demo": demo, "model": model, "cost_usd": cost, "analysis": analysis, "no_ai_reason": no_ai_reason,
        "max_jobs": max_jobs, "h1b_years": _years(h1b), "sources": status, "dropped": res["dropped"],
        "brief": {k: str(v).format(h1b_years=_years(h1b), max_age=settings["search"].get("max_age_days", 30))
                  for k, v in dict(settings["briefing"]).items()},
        "profile": settings.profile,
        "no_sponsor": res["no_sponsor"], "scored": scored, "more_new": more_new,
        "unverified": unverified if hb.get("show_unverified") else [],
        "still_open": still_open,
        "counts": {"raw": len(raw), "new": len(new), "scored": len(verified), "unverified": len(unverified),
                   "no_sponsor": len(res["no_sponsor"]), "still_open": len(still_open), "seen_before": len(old),
                   "strong": sum(1 for j in scored if ((j.get("ai") or {}).get("fit_score") or 0) >= 85)},
    }
    html_path = unique_path(out_dir, run_name, ".html")
    html_path.write_text(render_briefing(ctx), encoding="utf-8")
    (data_dir / f"{html_path.stem}.json").write_text(json.dumps(_slim(ctx), indent=1, default=str), encoding="utf-8")
    log.info("Briefing saved: %s", html_path)
    pdf_path = None
    try:
        pdf_path = html_to_pdf(html_path)
    except Exception as e:  # noqa: BLE001 — the HTML is still there and still gets emailed
        log.error("PDF failed: %s", e)

    # 4. Remember what was shown (only after a successful analysis, so a failed run re-scores tomorrow)
    if not demo and not no_ai:
        seen.record(res["jobs"], today, {j["key"]: j["ai"] for j in scored if j.get("ai")})
        seen.save()
        if tin:
            ai.log_usage(data_dir, html_path.stem, model, tin, tout, cost, len(to_ai))

    # 5. Email
    emailed = False
    if not no_email and not no_ai:
        body_html, body_txt = email_body(ctx)
        emailed = send_email(body_html, email_subject(ctx), secrets, settings["email"],
                             attachments=[pdf_path] if pdf_path else [html_path], plain_body=body_txt)
    return {"html": html_path, "pdf": pdf_path, "emailed": emailed, "ctx": ctx}


def _slim(ctx: dict) -> dict:
    """The saved data file: everything except the long job descriptions."""
    def trim(jobs):
        return [{k: v for k, v in j.items() if k != "description"} | {"description_chars": len(j.get("description") or "")}
                for j in jobs]
    return {**ctx, **{k: trim(ctx[k]) for k in ("scored", "more_new", "unverified", "still_open")}}


def _years(h1b: H1BIndex | None) -> str:
    return f"FY{min(h1b.years)}–FY{max(h1b.years)}" if h1b and h1b.years else "no USCIS data loaded"


def _int(v) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return -1
