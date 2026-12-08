# job-scout

job-scout finds jobs for one person, ranks them against that person's CV and
preferences, and explains in plain words why each one fits.

**It never applies for you. You decide.**

## Why it works this way

- **Quality over volume.** Cheap rules remove the bad matches first (wrong
  country, too old, excluded company). Only the most promising jobs reach the
  AI, and the AI's scores are cached so you never pay twice for the same job.
- **You decide.** job-scout gives you a score, a short summary and the red
  flags. It does not apply, message recruiters or click anything on job sites.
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
   git clone https://github.com/job-scout/job-scout.git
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
     limits. In your copy, switch the demo source off and the live sources you
     want on. The example turns live sources off so it runs offline.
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
strength. The jobs and scores below are made up for illustration. Your real
digest shows the same kinds of details.

```markdown
# job-scout digest: yourname (2026-12-08 09:14 UTC)

> AI assessment, verify before applying.
> Provider: anthropic (claude-haiku-4-5). Fetched 25, new 9, scored 3, cost $0.01.

## Strong (80+)

### Backend Engineer, Python (Acme Data Labs), Paris
- Score 84 | hybrid | source: remotive | posted 2026-12-05
- Fit: Strong Python and PostgreSQL match, plus the Docker and REST API work
  the role asks for. Seniority fits five years of experience.
- Matched: Python, PostgreSQL, Docker, REST APIs
- Missing: Kafka
- Red flags: none
- ID `3f9a1c2e` (copy it into `job-scout mark` or `job-scout tailor`)

## Good (65-79)

### Data Engineer (Medina Cloud Co.), Casablanca
- Score 71 | onsite | source: arbeitnow | posted 2026-12-03
- Fit: Good data pipeline background. The job expects Airflow, which is not on your CV.
- Matched: Python, PostgreSQL
- Missing: Airflow
- Red flags: salary not stated
- ID `b07d44aa`
```

<!-- DIGEST_SCREENSHOT -->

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
| `job-scout tailor JOB_ID --profile NAME` | Writes a draft CV summary and cover letter for one job. Always review and edit it. | |
| `job-scout sources` | Lists the job sources, which are on or off, and why. | `--profile NAME`, `--no-check` (skips the live check) |
| `job-scout doctor` | Checks Python, packages, your profile, `.env` and the network. | `--profile NAME`, `--no-network`, `--check-llm` |

Job IDs show as 8 characters. You can type any unique start of at least 4 characters.

## Supported job sources

Run `job-scout sources` to see which sources are on right now. Some sources
can be switched off by the project when a site starts blocking automated
access. The table shows what each one reads.

| Source name | Where it reads from | Notes |
|---|---|---|
| `jobspy` | LinkedIn, Indeed, Google Jobs | Needs the extra: `uv sync --extra jobspy` |
| `remotive` | Remotive public job API | Remote jobs |
| `remoteok` | RemoteOK public API | Remote jobs |
| `weworkremotely` | We Work Remotely public RSS feeds | Remote jobs |
| `arbeitnow` | Arbeitnow public job board API | Europe and remote |
| `wttj` | Welcome to the Jungle (France and EU) | Only if it works without login |
| `rekrute` | Rekrute.com job search (Morocco) | HTML page reader |
| `emploi_ma` | Emploi.ma job search (Morocco) | HTML page reader |
| `demo` | Built-in fictional jobs | Off by default. Used by the example and by tests |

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
| `anthropic` | Pay per use | `ANTHROPIC_API_KEY` | `anthropic/claude-haiku-4-5` |
| `openai` | Pay per use | `OPENAI_API_KEY` | `openai/gpt-4o-mini` |
| `gemini` | Pay per use | `GEMINI_API_KEY` | `gemini/gemini-2.5-flash` |
| `openrouter` | Pay per use | `OPENROUTER_API_KEY` | `openrouter/openai/gpt-4o-mini` |

How to choose:

- **Just trying it out:** keep `mock`. Its scores are fake, so do not make decisions from them.
- **Free and private:** use `ollama`. Nothing leaves your computer, but scores depend on the model you run and on your computer's speed.
- **Best quality:** use a cloud provider with your own key. Set `JOB_SCOUT_MAX_COST_USD` to cap what one run can spend.

## Privacy

- Profiles (`profiles/<name>/`) are never committed to git. `.gitignore` covers them.
- A pre-commit guard, `block-private-profiles`, refuses to commit profile
  folders, `.env` files and databases. Install it once with
  `uv run pre-commit install`.
- Only `profiles/_example/` is in the repository, and it contains only fictional data.
- Your CV and keys are sent only to the AI provider you chose. Logs never
  contain your CV, prompts or keys.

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

## FAQ

**What does it cost?**
Fetching, filtering and ranking are free. Only the top jobs (default 40 per
run, `prerank_top_k`) reach the AI, and every score is cached, so running
again costs nothing for jobs already scored. `mock` and `ollama` are free.
Cloud providers bill you directly. Set `JOB_SCOUT_MAX_COST_USD` to stop a run
at a spending limit.

**Is scraping allowed? Is it polite?**
job-scout reads public job pages and public APIs only. It checks `robots.txt`,
waits between requests, and identifies itself honestly. It does not log in,
solve CAPTCHAs, use proxies or disguise itself. Each site has its own terms of
use, and job-scout does not read them for you. Check them before you turn a
source on.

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
  `profiles/<name>/data/jobs.db`. Your paid AI scores are kept.
- To forget the AI scores too, also delete `profiles/<name>/data/llm_cache.db`.
  The next run pays for those scores again.
- To remove a profile completely, delete `profiles/<name>/`. Copy your CV and
  `.env` somewhere safe first if you want them.

## Contributing

Pull requests are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) for setup,
checks and the guardrails. The design is in [ARCHITECTURE.md](ARCHITECTURE.md).

## License

MIT. See [LICENSE](LICENSE).
