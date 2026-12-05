"""Remember every job already shown, so each briefing only scores what is new.

<data>/seen_jobs.csv — one row per job: when it was first and last seen, and its fit score from the rating.
Delete a row (or the whole file) to have a job treated as new again.
"""
from __future__ import annotations

import csv
from pathlib import Path

FIELDS = ["key", "dedupe_key", "first_seen", "last_seen", "title", "company", "location", "url",
          "fit_score", "verdict", "sponsor"]


class SeenJobs:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.rows: dict[str, dict] = {}
        if self.path.exists():
            with open(self.path, newline="", encoding="utf-8") as fh:
                for r in csv.DictReader(fh):
                    self.rows[r["key"]] = r
        self._dedupe = {r["dedupe_key"]: k for k, r in self.rows.items() if r.get("dedupe_key")}

    def find(self, job: dict) -> dict | None:
        """The earlier row for this job — same source id, or same company + title from another source."""
        if job["key"] in self.rows:
            return self.rows[job["key"]]
        k = self._dedupe.get(job.get("dedupe_key", ""))
        return self.rows.get(k) if k else None

    def split(self, jobs: list[dict]) -> tuple[list[dict], list[dict]]:
        """(new jobs, jobs seen on an earlier day — each with its earlier row as job['seen'])."""
        new, old = [], []
        for j in jobs:
            row = self.find(j)
            (old if row else new).append({**j, "seen": row} if row else j)
        return new, old

    def record(self, jobs: list[dict], today: str, scores: dict[str, dict] | None = None) -> None:
        scores = scores or {}
        for j in jobs:
            row = self.find(j)
            if row is None:
                row = {"key": j["key"], "dedupe_key": j.get("dedupe_key", ""), "first_seen": today,
                       "title": j["title"], "company": j["company"], "location": j.get("location", ""),
                       "url": j.get("url", ""), "fit_score": "", "verdict": "",
                       "sponsor": (j.get("sponsor") or {}).get("status", "")}
                self.rows[row["key"]] = row
                self._dedupe[row["dedupe_key"]] = row["key"]
            row["last_seen"] = today
            s = scores.get(j["key"])
            if s:
                row["fit_score"], row["verdict"] = s.get("fit_score", ""), s.get("verdict", "")

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        with open(tmp, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=FIELDS, extrasaction="ignore")
            w.writeheader()
            for r in sorted(self.rows.values(), key=lambda r: (r.get("first_seen", ""), r["key"])):
                w.writerow(r)
        tmp.replace(self.path)
