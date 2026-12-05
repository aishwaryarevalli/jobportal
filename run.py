#!/usr/bin/env python3
"""Job Portal — daily Salesforce job briefing. Command-line entry point.

Examples
  python run.py                # full flow: collect jobs -> screen -> Claude scores new ones -> PDF -> email
  python run.py --no-email     # everything except the email
  python run.py --no-ai        # collect + screen only: no Claude (no cost), no email, nothing marked as seen
  python run.py --demo         # offline test: made-up jobs + sample analysis (no network, no cost)
  python run.py --open         # open the finished PDF when done
  python run.py --profile partner     # a second person's briefing: config/profiles/partner.yaml on top of settings
"""
from __future__ import annotations

import argparse
import logging
import signal
import sys
import webbrowser
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))

from jobportal.config import PROJECT_ROOT, Secrets, load_settings  # noqa: E402
from jobportal.pipeline import run  # noqa: E402
from jobportal.runlock import RunLock  # noqa: E402


def _timeout_handler(signum, frame):
    raise TimeoutError("run exceeded app.run_timeout_minutes — giving up instead of hanging")


def notify_failure(settings, secrets, error: Exception) -> None:
    """Best-effort email so a failed run is never silent."""
    from html import escape
    try:
        from jobportal.email import send_email
        now = datetime.now(ZoneInfo(settings["app"].get("timezone", "America/Los_Angeles")))
        date = f"{now:%a, %b} {now.day}"
        body = (f"<div style='font-family:-apple-system,Segoe UI,Arial,sans-serif'><h2>⚠️ The job briefing run failed</h2>"
                f"<pre style='background:#f1f5f9;padding:10px;white-space:pre-wrap'>{escape(str(error))}</pre>"
                f"<p>No briefing was produced. New jobs were not marked as seen, so the next run will include them.</p></div>")
        who = f" ({settings.profile})" if settings.profile else ""
        send_email(body, f"⚠️ {date} — Job briefing{who} failed", secrets, settings["email"], plain_body=str(error))
    except Exception as e:  # noqa: BLE001
        logging.getLogger("run").warning("Could not send the failure email: %s", e)


def main() -> int:
    ap = argparse.ArgumentParser(description="Daily Salesforce job briefing.")
    ap.add_argument("--config", help="path to settings.yaml (default: config/settings.yaml)")
    ap.add_argument("--profile", help="run the briefing for config/profiles/<PROFILE>.yaml instead of the main one")
    ap.add_argument("--demo", action="store_true", help="offline run with made-up jobs and a sample analysis")
    ap.add_argument("--no-email", action="store_true", help="do not send the email")
    ap.add_argument("--no-ai", action="store_true", help="skip Claude (no cost); also no email, nothing marked seen")
    ap.add_argument("--open", action="store_true", help="open the finished PDF (or HTML) when done")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s", datefmt="%H:%M:%S")
    for noisy in ("urllib3", "httpx", "httpcore", "anthropic"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    settings = load_settings(args.config, args.profile)
    secrets = Secrets.from_env()
    log = logging.getLogger("run")
    lock = RunLock(PROJECT_ROOT / "logs" / (f"run-{args.profile}.lock" if args.profile else "run.lock"))
    try:
        free = lock.acquire(stale_minutes=float(settings["app"].get("stale_lock_minutes", 45)),
                            on_wait=lambda who: log.warning("Another run is in progress (%s) — waiting for it…", who))
    except TimeoutError as e:
        log.error("%s", e)
        return 1
    if not free:
        lock.release()
        print("\nThe other run has finished, so no second run was started (no extra cost).")
        return 0
    limit = int(settings["app"].get("run_timeout_minutes", 20)) * 60
    has_alarm = hasattr(signal, "SIGALRM")  # not on Windows: the run timeout only applies on Linux/macOS
    if limit > 0 and has_alarm:
        signal.signal(signal.SIGALRM, _timeout_handler)
        signal.alarm(limit)
    try:
        out = run(settings, secrets, demo=args.demo, no_email=args.no_email, no_ai=args.no_ai)
    except Exception as e:  # noqa: BLE001
        log.error("Run finished with an error: %s", e)
        if not args.demo:
            notify_failure(settings, secrets, e)
        return 1
    finally:
        if has_alarm:
            signal.alarm(0)
        lock.release()
    c = out["ctx"]["counts"]
    print()
    b = out["ctx"].get("brief") or {}
    print(f"Jobs         : {c['new']} new ({c['scored']} {b.get('evidence_label') or 'with H-1B evidence'}, "
          f"{c['unverified']} without), {c['no_sponsor']} {b.get('restricted_label') or 'said no sponsorship'}, "
          f"{c['seen_before']} seen before")
    print(f"Briefing     : {out['pdf'] or out['html']}")
    if out["ctx"].get("cost_usd"):
        print(f"Claude cost  : ${out['ctx']['cost_usd']:.2f}")
    print(f"Emailed      : {'yes' if out['emailed'] else 'no'}")
    if args.open:
        webbrowser.open(Path(out["pdf"] or out["html"]).resolve().as_uri())
    return 0


if __name__ == "__main__":
    sys.exit(main())
