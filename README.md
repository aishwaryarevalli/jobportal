# 💼 Job Portal — daily job briefing

> Setting this up in your own GitHub account? Follow **SETUP.md**. The config in this repo is a worked
> example (a senior Salesforce developer who needs H-1B sponsorship, plus a part-time "partner" profile) —
> you will replace the searches, rules and skills with your own.

Every weekday morning it finds **new Senior / Lead Salesforce Developer jobs in the US, outside California,
at employers that sponsor H-1B visas**, from Google Jobs (which covers LinkedIn, Dice, Glassdoor and more). Each one is rated against your skills by fixed rules (no AI, no API key, no cost).
You get a PDF by email.

```
collect   Google for Jobs (JSearch API): LinkedIn · Dice · Glassdoor · Indeed · ZipRecruiter · company sites
          + company career sites you list (Greenhouse · Lever · Ashby · SmartRecruiters feeds, no key)
screen    title → company → age → location (US, not California; remote is fine) → H-1B → duplicates
new only  jobs already shown in an earlier briefing are skipped (data/seen_jobs.csv)
rate      fit score 0–100 (standard rating, no AI), why you fit, gaps, level check, H-1B note, resume tips
deliver   Job Matches YYYY-MM-DD HH-MM-SS.html + .pdf  →  Gmail
```

The design: Python collects, screens and rates the jobs, Chrome makes the PDF and Gmail sends it.

---

## Running it — entirely in the cloud

It runs on GitHub Actions (`.github/workflows/jobs.yml`) every weekday at **6:00am Pacific**, so nothing on your Mac
is needed. GitHub sometimes drops scheduled triggers, or delivers them hours late, so it is triggered every 30 minutes until 7:59am
plus backups every two hours into the afternoon, and `scripts/should_run.py` runs only the first one that arrives
between 6:00am and 8:00pm; "(test run)" runs don't count as the day's briefing. The PDF arrives by email, and each run's HTML + PDF can also be downloaded from the run page for 90 days.

* **Run it now:** GitHub → this repo → **Actions** → **Job Briefing** → **Run workflow**. This works from a phone.
  Tick "Test run" to collect, screen and rate without sending an email or marking jobs as seen.
* **Cost:** nothing. The rating is plain Python rules (`jobportal/rating.py`); the only outside service is the
  free JSearch plan (200 requests a month).
* **Memory:** which jobs were already shown (`data/seen_jobs.csv`) is kept on the `job-data` branch. Delete a
  row there to see that job again.

**Secrets** (repo → Settings → Secrets and variables → Actions): `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD`, `EMAIL_TO`
and `RAPIDAPI_KEY`. GitHub encrypts them
and never shows them again, not even to you. To change one, overwrite it with a new value.

**Testing a code change** (no keys, no network, no cost):
```bash
python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt
.venv/bin/python run.py --demo --no-email --open
.venv/bin/python -c "import tests.test_pipeline as t; [getattr(t,n)() for n in dir(t) if n.startswith('test_')]; print('ok')"
```

## What's in the briefing

| Section | What it tells you |
|---|---|
| **1 · Today in 30 seconds** | Summary and a 3–5 step plan for today |
| **2 · New jobs, best fit first** | An overview table (resume match, job, location, **work mode**, **salary**, H-1B), then each job: fit score, verdict, apply priority, why you fit, gaps, level check, H-1B note, resume tips, link |
| **3 · Skills these jobs ask for** | What's in demand across today's jobs, and whether your resume shows it |
| **4 · More new jobs** | New jobs with H-1B evidence beyond today's 30-job limit (not rated) |
| **5 · New, but no H-1B evidence** | Counted but hidden unless `h1b.show_unverified` is on |
| **6 · Earlier good matches, still open** | Jobs scored 70+ on earlier days that are still listed |
| **7 · How this list was made** | Each source's status, what was filtered out and why, postings that said they won't sponsor, and how the score works |

## How the rating works (no AI)

`jobportal/rating.py` scores each new job from 0 to 100 with fixed rules, so the same posting always gets the
same score, and every job card shows the breakdown:

| Part | Points |
|---|---|
| Skills | 0–45: the share of your `skills.have` (weighted) the posting asks for; half of them counts as full marks |
| Gaps | −6 for each `skills.gaps` item the posting asks for (up to 3) |
| Level | 15, minus 10 if it asks for more years than `rating.years_experience` (blank = not checked) |
| Work authorization | posting says it sponsors / H-4 EAD = 20; USCIS history = 15, or 20 with 50+ approvals |
| Details | 5 each: salary stated, posted in the last 3 days (3 within a week), full description, work mode stated |
| Scam signs | pay to start, buy equipment, deposit a check, interviews on Telegram/WhatsApp: capped at 20 |

85+ = strong match, 70–84 = good, 50–69 = stretch, below 50 = weak. "Apply today" needs a strong match with
sponsorship evidence. Resume tips only suggest moving up skills the posting and your skill list share; a gap is
never suggested as something to claim.

## How the H-1B check works

**Set `h1b.mode` for your situation** (the repo is set to `opt`):

| Mode | For | What counts as sponsorship |
|---|---|---|
| `opt` | On (STEM) OPT, needs a **new** H-1B petition (lottery) | The posting says it sponsors, or the employer had **new** H-1B petitions approved (`h1b.min_new_petitions`). "H-1B transfers welcome" doesn't count; "transfers only", "no new H-1B" and "No OPT/CPT" postings are dropped. Notes remind you to ask about the lottery and E-Verify (needed for a STEM OPT extension). |
| `h1b` | Already on an H-1B, needs a transfer | Transfers welcome, sponsorship wording, or any approvals (`h1b.min_approvals`) |
| `ead` | H-4 EAD | No sponsorship needed; only citizens / green-card / clearance jobs are dropped |

The details below describe `h1b` mode; `opt` mode works the same way with the differences above.

1. **The posting's own words decide first** (title and description). "H-1B transfers welcome" or "visa sponsorship
   available" counts as a yes. A job is **dropped** when the posting says it won't sponsor in any wording
   ("does not offer sponsorship", "not able to offer visa transfer or sponsorship", "without sponsorship"…), asks for
   US citizens or green-card holders only ("USC/GC", "US Citizens and Green Card holders"), or needs a security
   clearance, Public Trust or DoD work. The phrases are regexes in `h1b:` in `config/settings.yaml`.
2. **The employer's history.** USCIS's [H-1B Employer Data Hub](https://www.uscis.gov/tools/reports-and-studies/h-1b-employer-data-hub)
   counts approved petitions per employer. The newest yearly files USCIS offers as plain downloads are
   FY2021–FY2023, and the briefing uses those. An employer needs at least **5 approvals** (`h1b.min_approvals`)
   to count. Names are matched loosely ("Pure Storage" = "PURE STORAGE INC"); if only a longer legal name
   matches, at least 10 are required. When a company files under a different legal name, add it to `h1b.aliases`.
3. **No evidence either way?** The job is not shown, only counted (`h1b.show_unverified: false`).

Past sponsorship doesn't guarantee this role. Always confirm with the recruiter that they support an H-1B transfer.

## Where the jobs come from

Two sources run side by side, and a job found by both is shown once (listed as *via LinkedIn · also on Acme careers
site*):

1. **Google for Jobs**, read through the [JSearch API](https://rapidapi.com/letscrape-6bRBa3QguO5/api/jsearch)
   on RapidAPI (the `RAPIDAPI_KEY` secret). LinkedIn, Dice, Indeed and Glassdoor have no public job-search APIs and
   are never scraped directly, but Google lists their postings.
2. **Company career sites** (`jobportal/careers.py`), read from the public job feeds of the hiring systems most
   companies use: **Greenhouse, Lever, Ashby and SmartRecruiters**. No key, no account, no limit, and the postings
   come straight from the company, so they're often the freshest. Which companies:
   * **Every big H-1B sponsor, found automatically.** Once a week (`scripts/discover_boards.py`, run by the
     workflow) the tool takes every employer in the USCIS H-1B data with 20+ approvals (`sources.careers.scan`),
     checks whether it has a career site on these systems, and saves what it finds in `data/career_boards.csv`
     on the `job-data` branch. Every daily run reads all of them. A board is kept only when it's the same
     company: Greenhouse and SmartRecruiters boards must carry the employer's name; Lever and Ashby boards must be
     named exactly after it. There is no list of every US company on these systems, so companies that never
     sponsored H-1Bs are only checked if you list them yourself.
   * **Companies you list** in `sources.careers.companies`, always checked. To add one, find its board:
   ```bash
   python scripts/find_board.py "Capital One" "Workiva"
   ```
   and paste the line it prints into the list. The scan can also miss a company whose board name differs from its
   legal name; add those this way. Companies on Workday, iCIMS or Taleo aren't covered by this
   source (JSearch still finds their jobs through Google). A board that stops working is reported in the
   briefing's "How this list was made" section, and the rest still run.

Turn either source off with `sources.jsearch.enabled` / `sources.careers.enabled`. With JSearch off, no key is
needed at all. Work mode is **Hybrid** when the posting says so ("hybrid", "3 days a week in the office"), **Remote** when Google or the
posting says remote, **On-site** when it says on-site / in-office, otherwise **Likely on-site**.
Salary comes from Google or the career site's own pay range when there is one, otherwise from the pay range
stated in the posting ("Not stated" when there is none). Each job shows the site it was found on and any other
sites listing it (e.g. *via LinkedIn · also on Dice, Glassdoor*).

* **Free Basic plan:** 200 requests/month. A weekday run uses 8 (5 for the main briefing, 3 for the partner profile; one per
  search phrase, 10 jobs each), so about 176 a month, which leaves room for about 3 manual runs. More phrases or
  `sources.jsearch.num_pages` > 1 would go over the free limit (requests just stop; there's no charge).

## Which roles

**Senior and above only**, plus first-line managers. Search phrases: senior / lead Salesforce developer, senior Salesforce
engineer, Salesforce technical lead, staff Salesforce engineer / developer, Salesforce engineering manager. A title must
name Salesforce (or SFDC / Apex / LWC), a role (developer, engineer, lead, architect, DevOps, manager) and a level
(Senior, Sr, Lead, Staff, Principal, Architect, Manager, III/IV, Tech Lead). Plain "Salesforce Developer", "Engineer II",
junior and associate roles are skipped. Engineering/development managers are kept, including "Associate Manager", but
senior managers, directors, VPs and non-engineering managers (product, project, program, account, release, business
systems…) are skipped. The rules are in `search:` in `config/settings.yaml`.
* **No key, no jobs:** without the `RAPIDAPI_KEY` secret the run stops and emails you that the source was skipped.

## Locations

US only. A job is dropped when every place it lists is in **California** (`location.exclude_states`). That
covers "Irvine, CA", "Los Angeles, California" and bare names like "San Diego". A job that also lists another
US city is kept, and so is a **remote** job, even when the company itself is in California.

## Your skills

The rating reads your skills from `skills.have` (with weights) and `skills.gaps` in `config/settings.yaml`, not from
a resume file, so no resume secret is needed. When your resume changes, update those two lists.

## Two briefings: main and partner

The same code can run two briefings each weekday, one after the other, both emailed to the same inbox.
The second one ("partner") is an example profile — edit it for a second person, or delete it and its
workflow step to run only one:

| | Main (`config/settings.yaml`) | Partner (`config/profiles/partner.yaml`) |
|---|---|---|
| Roles | Senior-and-above Salesforce roles, first-line managers | .NET/C# and QA roles for a returner, AI code evaluation, non-IT part-time remote work |
| How full-time / part-time / contract is decided | The title when it says so ("Contract", "C2C", "Part-Time"…), then clear contract wording in the description ("12-month contract", "W2 contract", "Duration: 6 months"), then Google's job type | same |
| Work mode | Anywhere in the US except California-only; remote, hybrid or on-site | Fully remote only |
| Hours | **Full-time only** (no contract or part-time) | **Part-time only** (no contract or full-time) |
| Work authorization | H-1B: needs sponsorship evidence | H-4 EAD: no sponsorship needed; only citizens / green-card / clearance jobs are dropped |
| Searches per run | 5 | 3 |
| Output / history | `data/` | `partner/data/` |

A profile file holds only the settings that differ from `config/settings.yaml`; everything else is inherited.
Run one locally with `python run.py --profile partner`. Together they use about 176 of the 200 free JSearch
requests a month.

## Making it your own (`config/settings.yaml`)

| I want to… | Edit |
|---|---|
| Change the titles it looks for | `search.title_must_match`, `title_role`, `title_exclude` (regexes) and `search.queries` |
| Skip a company (e.g. my current employer) | `search.exclude_companies` |
| Exclude more states / places | `location.exclude_states` (e.g. `["CA", "WA"]`), `location.exclude_areas` |
| Get more jobs per run | `search.queries`, `sources.jsearch.num_pages`, `date_posted` (watch the 200/month limit) |
| Watch a company's own careers site | `sources.careers.companies` (find the board with `scripts/find_board.py`) |
| Scan more or fewer H-1B sponsors | `sources.careers.scan.min_approvals`, `max_employers` (rescan now: `python scripts/discover_boards.py --force`) |
| Change how jobs are pre-ranked | `skills.have` (resume skills, weighted), `skills.gaps` |
| Rate more or fewer jobs per day | `rating.max_jobs` |
| Mark jobs asking for more years than you have | `rating.years_experience` |

## Tests

```bash
.venv/bin/python -c "import tests.test_pipeline as t; [getattr(t,n)() for n in dir(t) if n.startswith('test_')]; print('ok')"
```
