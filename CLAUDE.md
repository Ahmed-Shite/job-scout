# CLAUDE.md

Guide for AI coding assistants working in this repository. Human contributors
start with [CONTRIBUTING.md](CONTRIBUTING.md).

## What this project is

job-scout finds jobs for one person (a *profile*), filters them with free
rules, ranks the best matches with an AI, and writes a digest that explains
each match. It can prepare a tailored CV and fill an application form in a
visible browser, but it never submits one. A human always decides.

## Source of truth

- `ARCHITECTURE.md`: pipeline, CLI, file layout, profile and `.env` schema,
  source template, scoring rubric. Read the relevant section before changing code.
- `src/job_scout/interfaces.py`: shared models, enums, protocols and errors.
  It wins over `ARCHITECTURE.md`. Fix the document in the same change.
- `DECISIONS.md`: why things are the way they are. Do not reverse a decision
  without a new entry.
- `KNOWN_LIMITATIONS.md`: sources flagged off and why.

Source status today: working by default are Remotive, RemoteOK, We Work Remotely,
Arbeitnow, Jobicy and Himalayas (Remotive is not health-checked live, to save its tiny request allowance). `jobspy` (third-party scraper for Indeed, LinkedIn and Glassdoor) is an optional
extra, off by default, and the one documented exception to the polite-access rule:
it does its own HTTP and ignores `robots.txt` (see KNOWN_LIMITATIONS.md). Welcome to the
Jungle, Rekrute, Emploi.ma and The Muse are switched off because the sites block
automated clients. Every source must be listed (disabled) in
`profiles/_example/profile.yaml`, which stays fully offline (only `demo` on).

## Pipeline

`pipeline.run_pipeline` is the only place that knows the stage order:

1. Fetch: sources run in parallel. One failing source never stops the run.
2. Normalize: fill in language, remote type, country, contract and seniority.
3. Dedupe: by URL id and by a fuzzy company/title/city key. Seen jobs are skipped.
   The fuzzy key is skipped for unknown or placeholder companies, and across runs it
   only matches jobs first seen in the last 30 days (URL-id matching has no limit).
4. Hard filter: rules only, no AI. Missing data never removes a job. With `remote_from` set, remote jobs limited to places that exclude it are dropped (`normalize.remote_regions`, `regions.py`). `strict_remote` also rejects jobs open only to a place in `countries`; otherwise the digest lists them last as "Needs relocation or local work rights".
5. Pre-rank: weighted keyword overlap. Keeps the top K (default 40).
6. AI score: cached, one retry on bad JSON, optional per-run budget. Scoring stops
   after a fatal AI error (rejected key, unknown model) or 3 errors in a row; jobs not
   attempted stay unseen and are retried next run. `run` exits 1 if every scoring
   attempt or every source failed.
7. Digest: HTML and Markdown in `reports/`. Notifications are off by default.
   A run that scores no new jobs leaves `latest.*` untouched.

Stages never call each other.

## Key files

| File | Role |
|---|---|
| `src/job_scout/cli.py` | Typer commands and error display |
| `src/job_scout/pipeline.py` | Runs the stages in order |
| `src/job_scout/interfaces.py` | Contract: models, enums, protocols, errors |
| `src/job_scout/profile_loader.py` | Loads and validates profiles |
| `src/job_scout/config.py` | Reads `.env` (does not change `os.environ`) |
| `src/job_scout/sources/registry.py` | Finds, selects and runs sources |
| `src/job_scout/sources/_http.py` | The HTTP client every first-party source must use (`jobspy` is the one exception) |
| `src/job_scout/sources/<name>.py` | One module per source, exposes `SOURCE` |
| `src/job_scout/filters.py`, `prerank.py`, `dedupe.py` | Free stages |
| `src/job_scout/regions.py` | Region membership table for remote eligibility (data only) |
| `src/job_scout/scoring/` | Prompts, JSON parsing, scoring loop |
| `src/job_scout/llm/` | Provider factory, LiteLLM, Claude CLI (`claude-cli`, no API key), mock, cache, cost |
| `src/job_scout/storage.py` | SQLite storage for jobs, scores and status |
| `src/job_scout/tailor*.py`, `cv_markdown.py` | Tailored CV folder (md, html, `<First>-<Last>-CV.pdf`, titled with the candidate's name, never the employer), cover letter, notes, "nothing invented" guard |
| `src/job_scout/apply/` | Apply assistant: `answers.yaml`, form planning (pure), `FormDriver` (no submit method), `browser.py` (the only Playwright import) |
| `src/job_scout/report/` | Digest rendering (Jinja2 templates) |

## Commands

```bash
uv sync                                  # install
uv run ruff check .                      # lint
uv run ruff format .                     # format (CI: uv run ruff format --check .)
uv run mypy src/                         # strict types on src/
uv run pytest                            # tests, offline (no browser)
uv sync --extra apply && uv run playwright install chromium   # optional: PDFs and the apply assistant
uv run pytest tests/sources/test_<name>.py   # one source's tests
uv run job-scout run --profile _example --dry-run   # full pipeline, no key, no writes
```

Tests must never touch the network. Use `httpx.MockTransport` for HTTP and
`monkeypatch` for LiteLLM and SMTP. Mark a test that truly needs the network
with `@pytest.mark.network`.

## Conventions

- Python 3.11+, type hints everywhere, mypy strict, ruff line length 100.
- Functions stay short (about 50 lines). Public functions have docstrings.
- Logging: `logging.getLogger(__name__)`, `event key=value` messages.
- Errors: subclasses of `JobScoutError` with `message` and `hint`. No bare `except:`.
  `except Exception` only at the isolation boundaries listed in ARCHITECTURE.md 5.2.
- No `print` outside `cli.py` and doctor output.
- Profile fields must match the `Profile` model. It forbids unknown keys.
- Do not add `models.py` or `llm/base.py`. Shared types belong in `interfaces.py`.
- Each source module is about 150 lines or less (a guideline; `jobspy_source.py` is a known
  exception) and imports only core dependencies.
  Optional packages (`jobspy`) are imported inside `fetch` or `health_check`.

## How to add a source

Use the `/add-source <name>` command, or follow the walkthrough in
CONTRIBUTING.md. Short version:

1. Check the site is public, with no login, CAPTCHA or evasion needed.
2. Copy the template in ARCHITECTURE.md section 4.6 to `src/job_scout/sources/<name>.py`.
3. Implement `parse` (pure), `fetch` (through `HttpClient`) and `health_check` (never raises).
4. List it with `enabled: false` in `profiles/_example/profile.yaml` (a test checks).
   Feeds without server-side search filter with `normalize.matches_search_terms`.
5. Add `tests/fixtures/<name>/` (trimmed, fictional personal data) and `tests/sources/test_<name>.py`.
6. Run the checks above. Registration is automatic.

## Privacy rules (hard)

- Never read, print, copy or commit anything under `profiles/` except
  `profiles/_example/`. That includes `cv.md`, `profile.yaml`, `answers.yaml`, `.env`,
  `data/` and `reports/`.
- Exception: the `/scout <name>` command runs the user's own profile on their
  request. It reads only the digest that the run has just written.
- Never create a file named `.env`. Only `.env.example` is allowed in the repo.
- Never commit `.env`, `*.db` files or profile folders. The pre-commit hook
  `block-private-profiles` checks this. Do not bypass it with `--no-verify`.
- Fixtures, tests and docs use fictional personal data only.

## Product guardrails

- May fill application forms in a visible browser; never submits, never logs in,
  never bypasses CAPTCHAs, never messages employers. The human presses the final button.
  `FormDriver` has no submit method and a test scans `src/job_scout/apply/` for clicks.
- Legal and sensitive form answers (work authorisation, visa, salary, gender, disability,
  ...) come only from `answers.yaml`; otherwise the field is left for the human.
- `profiles/<name>/answers.yaml` and `data/browser/` are private, like the CV.
- No login scraping, cookies from a browser, CAPTCHA solving, proxies or
  anti-bot evasion. New first-party sources must use `HttpClient`; the optional
  `jobspy` extra is the one documented exception.
- AI scores are estimates. Keep the "verify before applying" wording in the digest.
- Never log API keys, CV text, full prompts or full AI responses.
- The `claude-cli` provider runs the local `claude` binary on untrusted job text. Keep it
  locked down: no tools, no MCP, no settings, empty temp cwd, prompt via stdin, never a
  "skip permissions" flag, no API keys in its environment.
