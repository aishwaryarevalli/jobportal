# Job Portal — notes for whoever maintains this code

Daily job briefing. Python collects jobs from Google for Jobs (via the JSearch API) and from company career sites
(public Greenhouse / Lever / Ashby / SmartRecruiters feeds, `jobportal/careers.py`), screens them, rates the new
ones with fixed rules (`jobportal/rating.py`, no AI), Chrome makes a PDF, Gmail sends it. See README.md, and
SETUP.md for first-time setup.

## Where things are
- Runs ONLY in the cloud: GitHub Actions `.github/workflows/jobs.yml`, weekdays ~6:00am Pacific (cron every
  30 min across 6:00–7:59am PT plus backups every 2 hours into the afternoon; `scripts/should_run.py` runs
  only the first trigger that arrives between 6:00am and 8:00pm PT, because GitHub sometimes drops scheduled
  triggers or delivers them hours late). An external timer (e.g. a Google Apps Script, see SETUP.md) can
  dispatch the workflow with `from_timer` ticked for an on-time start; GitHub's schedule is the backup.
- Secrets (GitHub Actions): GMAIL_ADDRESS, GMAIL_APP_PASSWORD, EMAIL_TO, RAPIDAPI_KEY. Secrets live only in GitHub —
  never recreate a local `.env` or commit `config/resume*.md`.
- Data kept between runs: the `job-data` branch (`data/seen_jobs.csv`, `data/h1b/`, `data/career_boards.csv` —
  the weekly career-site scan of big H-1B sponsors, `jobportal/discover.py` — and run JSON), written by
  `scripts/push_job_data.py`. The PDF is emailed and attached to each run as an
  artifact (90 days).
- One briefing (`config/settings.yaml`): entry-level (0–3 years) data engineer / data scientist / software
  engineer / SDE jobs, anywhere in the US, only at companies with new-H-1B-petition evidence (`h1b.mode: opt`,
  mandatory). Extra people can be added as profiles (`config/profiles/<name>.yaml`, `--profile <name>`).
- Unit tests use fixed fixtures (`tests/fixtures/example_settings.yaml`, `tests/fixtures/profiles/`, and
  `demo.example_jobs()`), so changing `config/settings.yaml` never breaks them; `test_your_search_rules` checks the
  real config.

## When asked…
- **"run today's jobs"**: start the workflow (Actions → Job Briefing → Run workflow, or the
  workflow_dispatch API), wait for it, then summarize from the run log / artifact. It only scores jobs not
  seen yet, so a second run on the same day is cheap but usually empty.
- **"show today's jobs"**: the PDF is in the email inbox and in the latest run's artifact.
- **Code changes** (the owner's standing workflow): make the change, run the unit tests and `--demo --no-email`
  (see README.md); only when every test passes, commit and push to `main` of aishwaryarevalli/jobportal. If a
  test fails, fix it or report it — never commit failing code.
- **Resume changed**: update `skills.have` / `skills.gaps` in the config (never print the resume or secret values).

## Rules
- No AI scoring and no new API keys or paid/new subscriptions: the rating stays rule-based. The only outside
  services are the free JSearch plan (RAPIDAPI_KEY), the keyless public career-site feeds, and Gmail.
- Never delete or overwrite anything in the output `data/` folders (seen_jobs.csv is the memory of what
  was shown).
- Never print or echo secret values or the resume's contact details. Never commit `.env` or
  `config/resume*.md`. Keep the GitHub repo private.
- The owner is on initial OPT: `h1b.mode: opt` (needs a NEW H-1B petition; transfers don't count). H-1B evidence
  is evidence, not a guarantee. Always tell the user to confirm with the recruiter that they'll sponsor a new
  H-1B (lottery) for someone on OPT. Never suggest putting skills on a resume that it doesn't show.
- Job sources: Google for Jobs via JSearch, plus companies' public career-site feeds (Greenhouse, Lever, Ashby,
  SmartRecruiters). Never scrape LinkedIn, Indeed, Dice or Glassdoor directly.
