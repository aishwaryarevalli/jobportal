# Setup — run your own daily job briefing

This code runs entirely on GitHub: a scheduled GitHub Actions workflow searches Google for Jobs,
screens the results against your rules, rates the new ones against your skills (fixed rules, no AI), and emails
you a PDF briefing on weekday mornings. Nothing runs on your computer.

**The config in this repo is a worked example** — a senior Salesforce developer in the US who needs
H-1B sponsorship (`config/settings.yaml`), plus an optional second profile (`config/profiles/partner.yaml`)
for a partner looking for part-time remote work. You will replace the searches, title rules and skills
with your own; the machinery (screening, H-1B evidence check, dedupe, PDF, email) stays the same.

## What you need

- A GitHub account.
- A free RapidAPI account and the JSearch API (https://rapidapi.com/letscrape-6bRBa3QguO5/api/jsearch) —
  the free Basic plan's 200 requests/month is enough (two profiles use ~176/month).
- A Gmail account with an **app password** (Google Account → Security → 2-Step Verification →
  App passwords). Your normal password will not work.

## Steps

1. **Create your repo.** On GitHub: New repository → name it e.g. `job-portal` → **Private** → Create.
   (Keep it private: the workflow and config describe your job search.)
2. **Add this code.** Unzip the export, then from inside the folder:
   ```bash
   git init && git add -A && git commit -m "Job Portal"
   git branch -M main
   git remote add origin https://github.com/<your-username>/job-portal.git
   git push -u origin main
   ```
   (Or use GitHub Desktop / the web upload — the code is what matters, not the history.)
3. **Make the config yours.** Edit `config/settings.yaml`:
   - `search.queries` — the phrases to search for, and the `title_*` regexes that decide which titles count.
   - `search.exclude_companies` — e.g. your current employer.
   - `sources.careers` — company career sites, read directly (no key). A weekly scan finds the career sites of
     every employer with 20+ H-1B approvals by itself (`scan.min_approvals`); add other companies to `companies`
     with `python scripts/find_board.py "Company Name"`. The first run of the week takes 10–20 minutes longer
     while the scan runs.
   - `location.exclude_states` / `exclude_areas` — places to skip (delete the section's values if none).
   - `skills.have` / `skills.gaps` — your skills (used to pre-rank postings).
   - `briefing.candidate` — your work-authorization situation, in your own words.
   - `h1b.mode` — `h1b` if you need sponsorship evidence, `ead` if you have a work permit and don't.
4. **The second profile (optional).** `config/profiles/partner.yaml` is a complete example of a second
   person's briefing (own searches, own skills, own data). Edit it for your second person, or delete
   the file **and** the "Run the partner briefing" step in `.github/workflows/jobs.yml`.
5. **Add your secrets.** Repo → Settings → Secrets and variables → Actions → New repository secret:
   | Secret | Value |
   |---|---|
   | `RAPIDAPI_KEY` | your JSearch key from RapidAPI |
   | `GMAIL_ADDRESS` | the Gmail address to send from |
   | `GMAIL_APP_PASSWORD` | the app password for that account |
   | `EMAIL_TO` | where briefings go (can be the same address; comma-separate for several) |
6. **Enable Actions.** Open the repo's **Actions** tab and enable workflows if GitHub asks. Scheduled
   workflows in a brand-new repo can need one manual run before the schedule activates.
7. **Test it.** Actions → **Job Briefing** → **Run workflow**:
   - First tick **"Test run: collect, screen and rate, but no email and nothing marked as seen"** — a free run that proves
     the plumbing and creates the `job-data` branch (where seen-jobs history lives).
   - Then run it unticked: the real briefing, emailed to `EMAIL_TO`.
8. **Check the timing.** The workflow asks to run every 30 minutes from 6:00–7:59am Pacific with
   backups into the afternoon, and a built-in gate makes sure only the first trigger of the day does
   the work. GitHub sometimes delivers scheduled triggers hours late — if that bothers you, add the
   optional timer below.

## Optional: an on-time 6am trigger (Google Apps Script)

GitHub's own scheduler is the backup; this timer makes the 6:00am start reliable. It lives outside
GitHub, in your own Google account:

1. Go to https://script.google.com → New project, paste the code below.
2. Create a **fine-grained personal access token** on GitHub (Settings → Developer settings →
   Personal access tokens → Fine-grained tokens): repository access = only your job-portal repo,
   permissions → **Actions: Read and write**. Paste it into the script.
3. In Apps Script: Triggers (clock icon) → Add trigger → `startJobBriefing`, time-driven,
   minutes timer — or an hour timer at 6am in your timezone.

```js
const OWNER = "YOUR_GITHUB_USERNAME";
const REPO  = "YOUR_REPO_NAME";
const TOKEN = "github_pat_...";  // fine-grained token, this repo only, Actions: Read and write

function startJobBriefing() {
  UrlFetchApp.fetch(
    "https://api.github.com/repos/" + OWNER + "/" + REPO +
      "/actions/workflows/jobs.yml/dispatches",
    {
      method: "post",
      contentType: "application/json",
      headers: {
        Authorization: "Bearer " + TOKEN,
        Accept: "application/vnd.github+json",
      },
      payload: JSON.stringify({ ref: "main", inputs: { from_timer: true } }),
      muteHttpExceptions: true,
    });
}
```

The workflow's gate checks whether today's briefing already ran, so an extra trigger is harmless.

## Good to know

- **State:** which jobs were already shown (`data/seen_jobs.csv`) and the H-1B data are
  kept on a `job-data` branch that the workflow creates and updates itself. Delete a row from
  seen_jobs.csv there to see that job again.
- **Cost:** JSearch free plan = 200 requests/month. Each search phrase = 1 request per run, so keep
  (phrases × ~22 weekdays) under 200 across all profiles. The rating is plain Python, so nothing else costs
  anything.
- **Local test** (no keys, no network, no cost):
  ```bash
  python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt
  .venv/bin/python run.py --demo --no-email --open
  .venv/bin/python -c "import tests.test_pipeline as t; [getattr(t,n)() for n in dir(t) if n.startswith('test_')]; print('ok')"
  ```
- H-1B evidence is evidence, not a promise — always confirm sponsorship with the recruiter.
