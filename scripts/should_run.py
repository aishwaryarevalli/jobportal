#!/usr/bin/env python3
"""Decide whether this GitHub Actions run should produce today's report. Prints a notice and writes go=true/false
to $GITHUB_OUTPUT.

GitHub's scheduled triggers are best effort: at busy times they arrive late or are dropped altogether, so the
workflow is scheduled several times across a morning window and this gate lets exactly one of them through:

  * a manual run ("Run workflow") always goes ahead;
  * a scheduled run goes ahead only inside the window (Pacific time), and only if no earlier run today already
    completed the main step successfully. The window is wide on purpose (early morning to evening): GitHub has
    delivered triggers 5-10 hours late, and a late report is better than none. Runs titled "(test run)" (or the older "(no AI)"
    test runs) don't count as today's report;
  * a run started by the outside timer (the "Report Starter" Google Apps Script, kept in the SpendingLogger repo, which
    presses "Run workflow" with from_timer ticked, FROM_TIMER=true here) is treated exactly like a scheduled run,
    so the timer and GitHub's own schedule can never both produce a report on the same day.

Usage: should_run.py --window 04:00-20:00 --step "Run the main briefing"
Needs GITHUB_TOKEN (actions: read), GITHUB_REPOSITORY, GITHUB_RUN_ID, GITHUB_EVENT_NAME, GITHUB_WORKFLOW_REF;
FROM_TIMER is optional.
Standard library only, so it runs before Python is set up.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, time
from zoneinfo import ZoneInfo

PT = ZoneInfo("America/Los_Angeles")
API = "https://api.github.com"


def api(path: str) -> dict:
    req = urllib.request.Request(f"{API}{path}", headers={
        "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}", "Accept": "application/vnd.github+json",
        "User-Agent": "should-run-gate"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def done_today(repo: str, workflow_file: str, step: str, this_run: str, now: datetime) -> str | None:
    """The URL of an earlier run today whose main step succeeded, or None."""
    midnight_utc = datetime.combine(now.date(), time(0), PT).astimezone(ZoneInfo("UTC"))
    runs = api(f"/repos/{repo}/actions/workflows/{workflow_file}/runs?per_page=30"
               f"&created={urllib.parse.quote('>=' + midnight_utc.strftime('%Y-%m-%dT%H:%M:%SZ'))}").get("workflow_runs", [])
    for run in runs:
        if str(run["id"]) == this_run or any(t in (run.get("display_title") or "") for t in ("no AI", "test run")):
            continue
        for job in api(f"/repos/{repo}/actions/runs/{run['id']}/jobs").get("jobs", []):
            for s in job.get("steps", []):
                if s.get("name") == step and s.get("conclusion") == "success":
                    return run["html_url"]
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--window", required=True, help="HH:MM-HH:MM, Pacific time")
    ap.add_argument("--step", required=True, help="name of the step that produces the report")
    args = ap.parse_args()

    now = datetime.now(PT)
    when = now.strftime("%a %Y-%m-%d %H:%M %Z")
    start, end = (time.fromisoformat(x) for x in args.window.split("-"))
    event = os.environ.get("GITHUB_EVENT_NAME", "")
    from_timer = os.environ.get("FROM_TIMER", "").strip().lower() == "true"

    if event != "schedule" and not from_timer:
        go, why = True, f"manual run — {when}"
    elif not (start <= now.time() <= end):
        go, why = False, f"{when} is outside the {args.window} PT window"
    else:
        wf_file = os.environ["GITHUB_WORKFLOW_REF"].split("@")[0].rsplit("/", 1)[-1]
        try:
            earlier = done_today(os.environ["GITHUB_REPOSITORY"], wf_file, args.step, os.environ.get("GITHUB_RUN_ID", ""), now)
        except Exception as e:  # noqa: BLE001 — if GitHub's API is down, better a possible duplicate than no report
            earlier = None
            print(f"::warning::Couldn't check earlier runs ({e}); running anyway")
        go, why = (False, f"today's report already ran: {earlier}") if earlier else (True, f"first report of the day — {when}")

    print(f"::notice::{'Running' if go else 'Skipping'}: {why}")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a") as fh:
            fh.write(f"go={'true' if go else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
