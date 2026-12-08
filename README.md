# job-scout

job-scout finds jobs for one person, ranks them against that person's CV and
preferences, and explains in plain words why each one fits.

**It fills application forms for you. You check and press send.**

## Why it works this way

- **Quality over volume.** Cheap rules remove the bad matches first (wrong
  country, too old, excluded company). Only the most promising jobs reach the
  AI, and the AI's scores are cached so you never pay twice for the same job.
- **You decide.** job-scout gives you a score, a short summary and the red
  flags. It can prepare a tailored CV and fill an application form in a window
  you can see, but you review it and press the final button yourself. It never
  submits, never logs in for you and never messages recruiters.
- **Your data stays with you.** Your CV, preferences, API keys and results
  live in `profiles/<name>/` on your computer. That folder is never committed.
- **Bring your own AI.** Use a cloud provider with your own key, or a free
  model that runs on your own computer with Ollama.
- **Polite scraping only.** Public pages and public APIs, rate-limited,
  `robots.txt` respected, honest user agent. No logins, no CAPTCHA solving,
  no proxies.

## Quickstart (5 minutes, no API key)

You need [git](https://git-scm.com) and [uv](https://docs.astral.sh/uv/), a tool
that installs Python for you.

Install uv:

```bash
# macOS and Linux
curl -LsSf https://astral.sh/uv/install.sh | sh

# Windows (PowerShell)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

1. Get the code and install it:

   ```bash
   git clone https://github.com/Ahmed-Shite/job-scout.git
   cd job-scout
   uv sync
   ```

2. Run the example profile. It is fictional and fully offline, so it is free:

   ```bash
   uv run job-scout run --profile _example
   ```

3. Open the digest (your ranked list) in your browser:

   ```bash
   uv run job-scout report --profile _example
   ```

4. Make your own profile:

   ```bash
   uv run job-scout init yourname
   ```

   Names use lowercase letters, digits, `-` or `_` (up to 40 characters).

   Then:

   - Paste your CV into `profiles/yourname/cv.md`.
   - Edit `profiles/yourname/profile.yaml`: your job titles, skills, places and
     limits. `init` already switched the demo source off and the working live
     sources on (see "Supported job sources"). The example profile keeps them
     off so it runs offline.
   - Choose an AI in `profiles/yourname/.env`, for example
     `JOB_SCOUT_PROVIDER=anthropic` and `ANTHROPIC_API_KEY=` followed by your key.
     Skip this step if you only want to try the tool with the free `mock` AI.
   - Check the setup:

     ```bash
     uv run job-scout doctor --profile yourname
     ```

   - Run it:

     ```bash
     uv run job-scout run --profile yourname
     uv run job-scout report --profile yourname
     ```

### Alternative install with pip and a virtual environment

If you do not want uv, use Python 3.11 or newer:

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e .
job-scout run --profile _example
```

## What the digest looks like

The digest is a page (and a Markdown copy) with the best jobs grouped by
strength. Below is the start of the real Markdown digest that
`job-scout run --profile _example` writes (offline demo jobs, fake `mock` scores).
Every card names its source, which some job boards require.

```markdown
# Job digest for \_example

2026-12-08 19:12 UTC | fetched 31 | new 31 | scored 16 | shown 14

Not shown: 15 filtered out by your rules, 2 scored below 50.

AI model mock/deterministic, 38,702 tokens, cost $0.00

> AI assessment, verify before applying. Scores are a guide, not a verdict.

## Strong matches (6)

Score 80 and above. Worth applying to soon.

### 90 - [Senior Backend Engineer (Python)](https://jobs.example.com/lumenfield-systems/001)

- Company: Lumenfield Systems
- Location: Paris, France (Hybrid)
- Salary: EUR 65,000 - 85,000 / year
- Via Demo, posted 2026-12-06

This is a mock score based on keyword overlap between your skills and the posting. Switch to a real AI provider for a genuine assessment.

Matched skills: Python, PostgreSQL, Docker, REST APIs, FastAPI, AWS

Shortlist: `job-scout mark 94c43b8a shortlisted --profile _example`. Draft: `job-scout tailor 94c43b8a --profile _example`

### 84 - [Backend Developer (Node.js)](https://jobs.example.com/pinecone-parcel/013)

- Company: Pinecone Parcel
- Remote eligibility: Open worldwide
- Salary: USD 55,000 - 75,000 / year
- Via Demo, posted 2026-12-06

This is a mock score based on keyword overlap between your skills and the posting. Switch to a real AI provider for a genuine assessment.

Matched skills: Python, PostgreSQL, Docker, REST APIs, AWS

Shortlist: `job-scout mark adac2d48 shortlisted --profile _example`. Draft: `job-scout tailor adac2d48 --profile _example`

## Good matches (4)

Score 65 to 79. Solid fit with some gaps.

(more jobs follow in the real digest)
```

![Sample digest: jobs ranked by score, grouped into strong, good and stretch matches](docs/digest-sample.png)

## Remote jobs you can do from your country

Many "remote" ads are limited to a place ("US only", "Americas", "must be based in
the UK", "EU work permit required"). Set `remote_from` in `profile.yaml` to the
country you work from (ISO code, for example `MA` for Morocco) and job-scout:

- drops remote jobs whose location field or description limits them to places that
  exclude your country (worldwide jobs and regions that contain it, such as EMEA or
  Africa for Morocco, stay);
- tells the AI, which caps a closed remote job at 30 and flags unclear eligibility
  or a far-away required timezone;
- shows a small chip on each remote card: "Open worldwide", "Open to EMEA",
  "Limited to United States" or "Region unclear".

A job limited to a region that excludes your country but includes another country in
`countries` (for example "Europe only" for someone in Morocco who also accepts France) is
kept, but the digest does not call it a match: it adds "Not open to remote work from
Morocco: Europe only" and lists it last under "Needs relocation or local work rights".
Set `strict_remote: true` to drop those jobs instead.

Missing information never removes a job. Leave `remote_from` out to switch this off.
`job-scout doctor` warns when you want remote jobs but have not set it.

## Command reference

Every command takes `--profile NAME` (or `-p NAME`) when it works on one
profile. Global options go before the command, for example
`uv run job-scout -v run --profile yourname`.

| Command | What it does | Useful options |
|---|---|---|
| `job-scout init NAME` | Creates `profiles/NAME/` from the example. Refuses if the folder exists. | |
| `job-scout run --profile NAME` | Runs the whole pipeline: fetch, filter, rank, score, digest. | `--dry-run` (no saved data), `--sources a,b`, `--limit N` (per source) |
| `job-scout report --profile NAME` | Opens the latest digest. | `--markdown` prints it, `--no-open` skips opening |
| `job-scout list --profile NAME` | Table of jobs with score, tier and status. | `--status S` (repeatable), `--min-score N`, `--limit N` (default 50), `--all` |
| `job-scout mark JOB_ID STATUS --profile NAME` | Sets your own status for a job: `new`, `shortlisted`, `applied`, `interviewing`, `rejected`, `ignored`. | `--note TEXT` |
| `job-scout tailor JOB_ID --profile NAME` | Writes a tailored CV (Markdown, HTML, PDF), a cover letter and `notes.md` for one job, in `reports/tailored/<id>-<time>/`. Always review it. | |
| `job-scout apply JOB_ID --profile NAME` | Tailors the CV (if not done yet), opens the application form in a visible browser, fills it and stops. You review and submit. Then asks "Did you submit it?" and marks the job `applied` on yes. Needs the `apply` extra. | `--no-browser` / `--dry-run` (only write `application_plan.md`), `--shortlisted` (walk through all shortlisted jobs, with a confirmation before each) |
| `job-scout sources` | Lists the job sources, which are on or off, and why. Live health checks are skipped for sources that are switched off, unless you pass `--all`. | `--profile NAME`, `--no-check` (skips the live check), `--all` (also check switched-off sources) |
| `job-scout doctor` | Checks Python, packages, your profile, `.env`, `answers.yaml`, the `apply` extra and the network. | `--profile NAME`, `--no-network`, `--check-llm` |

Job IDs show as 8 characters. You can type any unique start of at least 4 characters.

`job-scout run` exits with code 1 when every scoring attempt failed or every
source failed, so a cron job or script can tell that nothing useful happened.
If the AI provider rejects your key or the model does not exist, scoring stops
at once (it also stops after 3 AI errors in a row). The jobs not scored stay
unseen and are tried again on the next run.

## Tailored CV

`job-scout tailor JOB_ID --profile NAME` writes a folder
`profiles/NAME/reports/tailored/<jobid>-<timestamp>/` with:

- `cv.md`: your full CV, re-ordered and re-worded for the job. The AI may only
  use facts that are in your CV: no new employers, titles, dates, degrees,
  skills, numbers or languages. It writes in the language of the job ad
  (English or French).
- `cv.html` and `<First>-<Last>-CV.pdf`: a clean A4 layout, one or two pages. The
  document title is your name, never the employer.
- `cover_letter.md` and `<First>-<Last>-Cover-Letter.pdf`.
- `notes.md`: what was emphasised, which job requirements your CV does not
  cover, a list "Check: not found in your CV" and a "verify before sending"
  checklist.

A simple automatic check compares organisation names, years, emails, phone
numbers and links in the tailored CV with your original and lists anything new
in `notes.md`; the command prints a warning count. It is a safety net, not a
proof: read the CV before you send it. With the `mock` provider no AI rewrite
happens: `cv.md` is a copy of your CV and `notes.md` says so.

The PDF uses Playwright's Chromium. Without the optional extra you still get
`cv.html`: open it and print to PDF, or run
`uv sync --extra apply && uv run playwright install chromium`.

## Apply assistant: it fills, you send

```bash
uv sync --extra apply && uv run playwright install chromium   # once
cp profiles/_example/answers.yaml profiles/yourname/answers.yaml   # `init` does this; edit it
uv run job-scout apply JOB_ID --profile yourname
```

What happens:

1. The tailored folder is reused, or created first.
2. A Chromium window opens on the application page (if the job page only
   links to the employer's form, it follows that one external "Apply" link).
3. The assistant reads the form, prints its plan (field, value, what it leaves
   to you), types the answers, selects options, ticks nothing legal and
   uploads the CV PDF and the cover letter. Filled fields get a green outline,
   fields that need you get an orange one.
4. It stops. You review everything, solve any CAPTCHA, press the form's final
   button yourself, then close the window or press Enter in the terminal.
5. It asks "Did you submit it? [y/N]". Yes marks the job `applied` with the date.

Rules it keeps:

- Legal and sensitive questions (work authorisation, visa sponsorship, salary,
  gender, ethnicity, disability, veteran status, criminal record, date of
  birth) are filled only from `answers.yaml`; with no answer they are left for
  you. Consent and privacy checkboxes are always yours.
- Free-text questions ("Why do you want to work here?") get an AI draft based
  on your CV and the job, shown as "AI draft - review". The mock provider writes none.
- It never clicks submit or send, never logs in, never solves or bypasses a
  CAPTCHA (it tells you to do it in the window and waits), and uses no proxy or
  stealth tricks. The window stays open until you close it.
- `--no-browser` / `--dry-run` only write `application_plan.md` (a preview from
  the typical fields of the detected system) and open nothing.

Supported hiring systems (detected by URL): Greenhouse, Lever, Ashby, Workable,
and any other form (generic). Labels are matched in English and French. Custom
dropdowns (for example Greenhouse's country list) and unlabelled "Attach"
buttons are left to you. See KNOWN_LIMITATIONS.md.

`answers.yaml` (your name, contact details, work-authorisation statements,
notice period, optional salary, extra question/answer pairs) and the browser
profile in `profiles/NAME/data/browser/` (so your own manual logins persist)
stay on your computer. Neither is committed (the pre-commit guard blocks them)
or put in the Docker image, and `answers.yaml` is never sent to the AI as a whole.

## Supported job sources

Run `job-scout sources` to see which sources are on right now. A profile
made with `job-scout init NAME` switches on every source that works out of the
box. The digest shows each job's source name, as Remotive's terms require.

**Working by default (no key, no account):**

| Source name | Where it reads from | Notes |
|---|---|---|
| `remotive` | Remotive public job API | Remote jobs. Remotive asks for at most about 4 requests a day, so each run makes exactly one request and filters locally. `job-scout sources` does not check it live for the same reason |
| `remoteok` | RemoteOK public API | Remote jobs |
| `weworkremotely` | We Work Remotely public RSS feed | Remote jobs |
| `arbeitnow` | Arbeitnow public job board API | Europe and remote |
| `jobicy` | Jobicy public API | Remote jobs worldwide |
| `himalayas` | Himalayas public API | Remote jobs worldwide |

**Optional extra:**

| Source name | Where it reads from | Notes |
|---|---|---|
| `jobspy` | Indeed, LinkedIn, Glassdoor (third-party `python-jobspy`) | Optional and off by default: use at your own discretion and check each site's terms. Install with `uv sync --extra jobspy`, then set `enabled: true`. It does its own web requests, so it does **not** use job-scout's polite client, does not check `robots.txt` and presents itself as an ordinary browser. See [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md) |

**Switched off because the site blocks automated clients** (we do not work
around that; details in [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md)):
`wttj` (Welcome to the Jungle), `rekrute` (Rekrute.com, Morocco), `emploi_ma`
(Emploi.ma, Morocco) and `themuse` (The Muse).

`demo` is a built-in set of fictional jobs. It is the only source the example
profile uses, so the example runs fully offline.

To turn a source on or off for one profile, set it in `profile.yaml`:

```yaml
sources:
  remotive:
    enabled: true
```

## Supported AI providers and how to choose

Set the provider with `JOB_SCOUT_PROVIDER` in `profiles/NAME/.env`.

| Provider | Cost | Needs | Default model |
|---|---|---|---|
| `mock` (the default) | Free | Nothing | none, fake scores |
| `ollama` | Free, runs on your computer | Ollama installed and a model downloaded | `ollama/llama3.1` |
| `claude-cli` | Uses your Claude plan, no API charge | Claude Code installed and logged in | `claude-cli/haiku` |
| `anthropic` | Pay per use | `ANTHROPIC_API_KEY` | `anthropic/claude-haiku-4-5` |
| `openai` | Pay per use | `OPENAI_API_KEY` | `openai/gpt-4o-mini` |
| `gemini` | Pay per use | `GEMINI_API_KEY` | `gemini/gemini-2.5-flash` |
| `openrouter` | Pay per use | `OPENROUTER_API_KEY` | `openrouter/openai/gpt-4o-mini` |

How to choose:

- **Just trying it out:** keep `mock`. Its scores are fake, so do not make decisions from them.
- **Free and private:** use `ollama`. Your CV and the job text go nowhere: the AI runs on your computer. (The job sites you fetch from still see ordinary search requests.) Scores depend on the model you run and on your computer's speed.
- **Have a Claude subscription, no API key:** use `claude-cli` (see below).
- **Best quality:** use a cloud provider with your own key. Set `JOB_SCOUT_MAX_COST_USD` to cap what one run can spend.

### Use your Claude subscription instead of an API key

If you have a Claude plan and the Claude Code command-line tool, job-scout can use
it for scoring, with no API key:

1. Install Claude Code (https://claude.com/claude-code).
2. Run `claude` once in a terminal and log in.
3. Put `JOB_SCOUT_PROVIDER=claude-cli` in `profiles/NAME/.env`. Optional:
   `JOB_SCOUT_MODEL=sonnet` (default: `haiku`) and `CLAUDE_CLI_PATH=/path/to/claude`.
4. Check it with `uv run job-scout doctor --profile NAME --check-llm`.

Good to know:

- Calls count against your plan's usage limits, not an API bill. The run summary says
  "plan usage via Claude CLI (no API charge)". The default `haiku` model keeps usage low;
  use `--limit` for a first run. Scores are cached, so reruns cost nothing.
- It is slower than the API: each job starts the `claude` program once (several seconds).
- Each call runs with all tools, MCP servers and project settings switched off, in an
  empty temporary folder, so job ads cannot make it read files or run commands.
- It works only where the `claude` command is installed and logged in. The Docker image
  does not have it, so use it from a normal install, or install and log in inside the container.

## Privacy

- Profiles (`profiles/<name>/`) are never committed to git. `.gitignore` covers them.
- A pre-commit guard, `block-private-profiles`, refuses to commit profile
  folders, `.env` files and databases. Install it once with
  `uv run pre-commit install`.
- Only `profiles/_example/` is in the repository, and it contains only fictional data.
- `answers.yaml` and the browser profile (`data/browser/`) stay local, like the CV.
- Your CV and the job text are sent only to the AI provider you chose (with
  `ollama`: nowhere, it runs on your computer). Job sites only see ordinary
  search requests. Logs never contain your CV, prompts or keys.

## Scheduling

To run job-scout every morning, see [`docs/scheduling.md`](docs/scheduling.md).
It has examples for cron, launchd (macOS) and Windows Task Scheduler.

## Docker

If you prefer containers, the image has everything installed. Your
`profiles/` folder is mounted into the container:

```bash
docker compose run --rm job-scout run --profile _example --dry-run
```

`--dry-run` runs the whole pipeline with the free `mock` AI. It saves nothing,
sends nothing and writes the digest to `reports/dry-run/`.

The container runs as user id 1000. On Linux, the mounted `./profiles` folder
must be writable by that user, or the run cannot save its database and
reports. If your own user id is different, run the container as yourself:

```bash
docker compose run --rm --user "$(id -u):$(id -g)" job-scout run --profile alice
```

## FAQ

**What does it cost?**
Fetching, filtering and ranking are free. Only the top jobs (default 40 per
run, `prerank_top_k`) reach the AI, and scores are cached, so running
again costs nothing for jobs already scored (as long as your CV and AI-related
preferences have not changed). `mock` and `ollama` are free.
Cloud providers bill you directly. Set `JOB_SCOUT_MAX_COST_USD` to stop a run
at a spending limit.

**Why does a remote job say "Region unclear"?**
The ad (and the job board's location field) did not say where candidates may live,
so job-scout keeps it instead of guessing. Check the posting before you apply.

**Is scraping allowed? Is it polite?**
job-scout reads public job pages and public APIs only. It checks `robots.txt`
(also on redirects; if a site's `robots.txt` cannot be read because of a server
error or a network failure, the site is skipped for that run), waits between
requests, and identifies itself honestly. It does not log in,
solve CAPTCHAs, use proxies or disguise itself. Each site has its own terms of
use, and job-scout does not read them for you. Check them before you turn a
source on.

**Is the optional `jobspy` source polite?**
No, not in the way the other sources are. It is a third-party library
(`python-jobspy`) that does its own web requests. It does not go through
job-scout's rate-limited client, does not check `robots.txt`, and presents
itself as an ordinary browser to the sites it reads. For example, LinkedIn's
`robots.txt` disallows generic bots. That is why it is an optional extra, off
by default, and never set up with proxies. Use it at your own discretion and
check each site's terms first.

**Why does Remotive return so few jobs?**
Remotive asks API users to make at most about 4 requests a day, so job-scout
fetches its list once per run and filters it on your computer. Running more
than a few times a day is not useful; jobs are also published with a delay.

**A source is broken. What now?**
A broken source never stops the run. The run summary lists the failed source.
Run `job-scout sources` to see its health. You can turn it off in
`profile.yaml` with `enabled: false`, or open a bug report on GitHub.

**How do I add a source?**
Follow [CONTRIBUTING.md](CONTRIBUTING.md). Each source is one small Python file
built from a template, plus a test that uses a saved sample of the site.

**Where does my data live?**
All of it is in `profiles/<name>/`: `cv.md`, `profile.yaml`, `.env`, the job
database and AI cache in `data/`, and the digests in `reports/`.

**How do I reset?**
- To re-check every job after you change your profile, delete
  `profiles/<name>/data/jobs.db`. Your paid AI scores are reused, but only while
  the CV and the preferences the AI sees (target titles, skills, seniority,
  dealbreakers and the like) are unchanged and you use the same model.
  Changing sources, exclusion lists, notification or digest settings keeps the
  scores. Changing the CV or those preferences scores the jobs again (and costs
  money again).
- To forget the AI scores too, also delete `profiles/<name>/data/llm_cache.db`.
  The next run pays for those scores again.
- To remove a profile completely, delete `profiles/<name>/`. Copy your CV and
  `.env` somewhere safe first if you want them.

## Contributing

Pull requests are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) for setup,
checks and the guardrails. The design is in [ARCHITECTURE.md](ARCHITECTURE.md).

## License

MIT. See [LICENSE](LICENSE).
