# Job Portal — notes for whoever maintains this code

Daily job briefing. Python collects and screens jobs from Google for Jobs (via the JSearch API), Claude
(API) scores the new ones against the resume, Chrome makes a PDF, Gmail sends it. See README.md, and
SETUP.md for first-time setup.

## Where things are
- Runs ONLY in the cloud: GitHub Actions `.github/workflows/jobs.yml`, weekdays ~6:00am Pacific (cron every
  30 min across 6:00–7:59am PT plus backups every 2 hours into the afternoon; `scripts/should_run.py` runs
  only the first trigger that arrives between 6:00am and 8:00pm PT, because GitHub sometimes drops scheduled
  triggers or delivers them hours late). An external timer (e.g. a Google Apps Script, see SETUP.md) can
  dispatch the workflow with `from_timer` ticked for an on-time start; GitHub's schedule is the backup.
- Secrets (GitHub Actions): ANTHROPIC_API_KEY, GMAIL_ADDRESS, GMAIL_APP_PASSWORD, EMAIL_TO, RAPIDAPI_KEY,
  RESUME_TEXT, and RESUME_TEXT_PARTNER if the second profile is used. Secrets live only in GitHub —
  never recreate a local `.env` or commit `config/resume*.md`.
- Data kept between runs: the `job-data` branch (`data/seen_jobs.csv`, `data/usage_log.csv`, `data/h1b/`,
  run JSON), written by `scripts/push_job_data.py`. The PDF is emailed and attached to each run as an
  artifact (90 days).
- TWO example briefings run each weekday: the main profile (`config/settings.yaml`) and a second profile
  (`--profile partner`, `config/profiles/partner.yaml`). A profile file holds only the settings that
  differ; everything else is inherited. Each profile has its own resume secret and its own data folder.

## When asked…
- **"run today's jobs"**: start the workflow (Actions → Job Briefing → Run workflow, or the
  workflow_dispatch API), wait for it, then summarize from the run log / artifact. It only scores jobs not
  seen yet, so a second run on the same day is cheap but usually empty.
- **"show today's jobs"**: the PDF is in the email inbox and in the latest run's artifact.
- **Code changes**: edit, test with `--demo --no-email` and the unit tests (see README.md), then commit.
- **Resume changed**: update the RESUME_TEXT secret (never print the resume or secret values).

## Rules
- Never delete or overwrite anything in the output `data/` folders (seen_jobs.csv is the memory of what
  was shown).
- Never print or echo secret values or the resume's contact details. Never commit `.env` or
  `config/resume*.md`. Keep the GitHub repo private.
- H-1B evidence is evidence, not a guarantee. Always tell the user to confirm transfer support with the
  recruiter. Never suggest putting skills on a resume that it doesn't show.
- Job sources: ONLY Google for Jobs via JSearch. Don't scrape LinkedIn, Dice or Glassdoor directly.
