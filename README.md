# 💼 Job Portal — daily job briefing

> Setting this up in your own GitHub account? Follow **SETUP.md**. The config in this repo is a worked
> example (a senior Salesforce developer who needs H-1B sponsorship, plus a part-time "partner" profile) —
> you will replace the searches, rules and skills with your own.

Every weekday morning it finds **new Senior / Lead Salesforce Developer jobs in the US, outside California,
at employers that sponsor H-1B visas**, from Google Jobs (which covers LinkedIn, Dice, Glassdoor and more). Claude reads each one against your resume and explains how well it fits.
You get a PDF by email.

```
collect   Google for Jobs (JSearch API): LinkedIn · Dice · Glassdoor · Indeed · ZipRecruiter · company sites
screen    title → company → age → location (US, not California; remote is fine) → H-1B → duplicates
new only  jobs already shown in an earlier briefing are skipped (data/seen_jobs.csv)
Claude    fit score 0–100, why you fit, gaps, level check, H-1B note, resume tips, interview prep
deliver   Job Matches YYYY-MM-DD HH-MM-SS.html + .pdf  →  Gmail
```

The design: Python collects the data, Claude writes the analysis, Chrome makes the PDF and Gmail sends it.

---

## Running it — entirely in the cloud

It runs on GitHub Actions (`.github/workflows/jobs.yml`) every weekday at **6:00am Pacific**, so nothing on your Mac
is needed. GitHub sometimes drops scheduled triggers, or delivers them hours late, so it is triggered every 30 minutes until 7:59am
plus backups every two hours into the afternoon, and `scripts/should_run.py` runs only the first one that arrives
between 6:00am and 8:00pm; free "(no AI)" test runs don't count as the day's briefing. The PDF arrives by email, and each run's HTML + PDF can also be downloaded from the run page for 90 days.

* **Run it now:** GitHub → this repo → **Actions** → **Job Briefing** → **Run workflow**. This works from a phone.
  Tick "Collect + screen only" for a free run with no Claude and no email.
* **Cost:** Claude costs roughly **$0.20–0.70 per run**, depending on how many new jobs there are; days with no
  new jobs that have H-1B evidence cost nothing. The cost of each run is logged in `data/usage_log.csv` on the
  `job-data` branch.
* **Memory:** which jobs were already shown (`data/seen_jobs.csv`) is kept on the `job-data` branch. Delete a
  row there to see that job again.

**Secrets** (repo → Settings → Secrets and variables → Actions): `ANTHROPIC_API_KEY`, `GMAIL_ADDRESS`,
`GMAIL_APP_PASSWORD`, `EMAIL_TO`, `RAPIDAPI_KEY` and `RESUME_TEXT` (your resume as plain text). GitHub encrypts them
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
| **4 · Interview prep** | A likely technical question, what they want to hear, a sample answer from your experience |
| **5 · More new jobs** | New jobs with H-1B evidence beyond today's 30-job limit (not scored) |
| **7 · Earlier good matches, still open** | Jobs scored 70+ on earlier days that are still listed |
| **8 · How this list was made** | Each source's status, what was filtered out and why, and postings that said they won't sponsor |

## How the H-1B check works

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

Only **Google for Jobs**, read through the [JSearch API](https://rapidapi.com/letscrape-6bRBa3QguO5/api/jsearch)
on RapidAPI (the `RAPIDAPI_KEY` secret). LinkedIn, Dice and Glassdoor have no public job-search APIs, but Google
lists their postings. Work mode is **Hybrid** when the posting says so ("hybrid", "3 days a week in the office"), **Remote** when Google or the
posting says remote, **On-site** when it says on-site / in-office, otherwise **Likely on-site**.
Salary comes from Google when it has one, otherwise from the pay range stated in the posting ("Not stated"
when there is none). Each job shows the site Google found it on and any other sites listing it (e.g. *via
LinkedIn · also on Dice, Glassdoor*). Google also lists jobs from Indeed, ZipRecruiter and company career sites,
and those are kept too.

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

## Your resume

Claude reads the `RESUME_TEXT` secret (your resume as plain text). It is never committed. When your resume
changes, overwrite that secret with the new text.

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
| Resume secret | `RESUME_TEXT` | `RESUME_TEXT_PARTNER` |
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
| Change how jobs are pre-ranked | `skills.have` (resume skills, weighted), `skills.gaps` |
| Score more or fewer jobs per day | `ai_analysis.max_jobs` (cost scales with it) |

## Tests

```bash
.venv/bin/python -c "import tests.test_pipeline as t; [getattr(t,n)() for n in dir(t) if n.startswith('test_')]; print('ok')"
```
