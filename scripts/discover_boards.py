#!/usr/bin/env python3
"""Weekly scan for career sites of big H-1B sponsors (see jobportal/discover.py).

    python scripts/discover_boards.py            # scan only if the last scan is older than scan.max_age_days
    python scripts/discover_boards.py --force    # scan now

Writes <output>/data/career_boards.csv, which the daily careers source reads. No key, no cost. Run by the
workflow before the briefing; a failed scan never stops the briefing (the previous list is kept).
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jobportal import discover  # noqa: E402
from jobportal.config import load_settings  # noqa: E402
from jobportal.h1b import H1BIndex  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--force", action="store_true", help="scan even if the last scan is recent")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")

    settings = load_settings()
    careers = dict((settings["sources"].get("careers") or {}))
    cfg = dict(careers.get("scan") or {})
    cfg["new_only"] = settings["h1b"].get("mode") == "opt"  # OPT: only employers that file new H-1B petitions
    if not careers.get("enabled") or not cfg.get("enabled"):
        print("Career-site scan is off (sources.careers.scan.enabled).")
        return 0
    path = discover.boards_path(settings)
    if not args.force and not discover.due(path, int(cfg.get("max_age_days", 7))):
        print(f"Career-site list is recent ({path.name}); next scan after {cfg.get('max_age_days', 7)} days.")
        return 0
    hb = settings["h1b"]
    h1b = H1BIndex.load(settings.data_dir / "h1b", list(hb["years"]), hb["url"], hb.get("aliases"))
    if not h1b.rows:
        print("No USCIS H-1B data available, so there is nothing to scan. The previous list is kept.")
        return 0
    todo = discover.employers(h1b, int(cfg.get("min_approvals", 20)), int(cfg.get("max_employers", 6000)), cfg["new_only"])
    rows = discover.scan(h1b, cfg)
    if not rows:  # not saved, so the next run tries again instead of waiting a week
        print("The scan found no career sites (feeds unreachable?). Nothing saved; the next run will try again.")
        return 0
    discover.save(path, rows, date.today(), len(todo))
    print(f"Saved {len(rows)} career sites to {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
