# Contributing to job-scout

Thanks for helping. job-scout is small on purpose: one profile per person,
free rules first, AI only for the best matches, and a human makes every
decision. Please keep it that way.

Read [ARCHITECTURE.md](ARCHITECTURE.md) first. It is the contract: the
pipeline, the CLI, the file layout and the profile schema. The shared models
live in `src/job_scout/interfaces.py`. If the two disagree, `interfaces.py` wins
and the architecture document must be fixed in the same pull request.

## Development setup

Requirements: git and [uv](https://docs.astral.sh/uv/) (it installs Python 3.11+ for you).

```bash
git clone https://github.com/Ahmed-Shite/job-scout.git
cd job-scout
uv sync                      # installs the project and dev tools
uv sync --extra jobspy       # optional: also install the third-party jobspy source
uv run pre-commit install    # runs the checks before every commit
```

Try it without any key or network:

```bash
uv run job-scout run --profile _example --dry-run
```

## Running the checks

Run these before you open a pull request. CI runs the same commands.

```bash
uv run ruff check .          # lint
uv run ruff format .         # format (CI uses: uv run ruff format --check .)
uv run mypy src/             # strict type checks
uv run pytest                # unit tests, fully offline
```

Tests never touch the network. A test that really needs the internet must be
marked `@pytest.mark.network`. Those tests are skipped unless you pass
`--run-network`, and CI does not run them.

## Add a source plugin

A source is one module in `src/job_scout/sources/`. It fetches jobs from one
site or API and turns them into `Job` objects. The full template is in
[ARCHITECTURE.md section 4.6](ARCHITECTURE.md#46-source-template). Here is the
walkthrough. We use `example_board` as the name.

1. **Check the site first.** It must be public: no login, no cookies, no
   CAPTCHA. Read its terms and `robots.txt`. If it blocks automated access,
   stop here. Do not work around it.
2. **Copy the template.** Create `src/job_scout/sources/example_board.py` and paste
   the template from ARCHITECTURE.md section 4.6. The module name is the source name.
3. **Rename and fill in the three methods:**
   - `parse(payload)`: a pure function. It takes the raw response and returns
     `list[Job]`. Skip a malformed item with a debug log. Never fail the whole batch.
   - `fetch(profile, limit)`: calls the site through `HttpClient` only. Never use
     `httpx` or `requests` directly.
   - `health_check()`: returns a `SourceHealth`. It must never raise.
4. **Keep it small.** Aim for about 150 lines or fewer (a guideline, not a hard limit;
   `jobspy_source.py` is a known exception). Use the helpers in
   `normalize.py` (`html_to_text`, `parse_datetime`, `parse_salary`). If the
   feed has no search of its own, filter with `matches_search_terms` there
   instead of writing your own matcher. Check the site's request limits and
   make as few requests per run as you can (Remotive allows about 4 a day).
5. **Flag it off if needed.** If the site is blocked for automated access, set
   `enabled_by_default = False` and a `disabled_reason`, and add a line to
   `KNOWN_LIMITATIONS.md`. The source is still discovered, so users can see
   the reason. Sources that work today are Remotive, RemoteOK, We Work
   Remotely, Arbeitnow, Jobicy and Himalayas; `jobspy` is an optional third-party
   extra (off by default, see Guardrails); four sites are switched off because they
   block automated clients.
   `job-scout init` switches on every source with `enabled_by_default = True`.
   **Add the source to `profiles/_example/profile.yaml` with `enabled: false`**
   (a test fails if you forget), so the example stays fully offline.
6. **Record a fixture.** Save one real response to
   `tests/fixtures/example_board/search.json`. Trim it to at most 10 jobs and keep
   the file well under 100 KB (cut long descriptions). Replace names, e-mail
   addresses and phone numbers with fictional values (`jobs@example.com`,
   `+00 000 000 000`).
7. **Write the test** in `tests/sources/test_example_board.py`. `load_fixture` is a
   pytest fixture from `tests/conftest.py`: ask for it as a test argument. It
   returns the file as a `str`, so decode JSON yourself (`json.loads(...)`) or pass
   HTML and XML as `text=`. Cover:
   - `parse` on the fixture returns the expected jobs.
   - `fetch` works through a fake transport:

     ```python
     import json

     import httpx

     from job_scout.interfaces import Profile, SourceConfig
     from job_scout.sources._http import HttpClient
     from job_scout.sources.example_board import ExampleBoardSource


     def make_source(handler):
         http = HttpClient(
             "example_board",
             transport=httpx.MockTransport(handler),
             sleep=lambda _: None,
             respect_robots=False,  # the mock server has no robots.txt
             min_interval_s=0,
         )
         return ExampleBoardSource(http)


     def test_fetch(load_fixture):
         payload = json.loads(load_fixture("example_board", "search.json"))
         source = make_source(lambda request: httpx.Response(200, json=payload))
         profile = Profile(
             name="test",
             target_titles=["Engineer"],
             sources={"example_board": SourceConfig(search_terms=["python"])},
         )
         assert source.fetch(profile, limit=10)
     ```

     For an HTML or XML source, return `httpx.Response(200, text=load_fixture(...))`
     instead of `json=`. To keep `robots.txt` checking on in a test, answer
     `/robots.txt` with `httpx.Response(404)` (404 means "allowed").
   - A malformed item is skipped.
   - `health_check` returns `FAILING` when the server answers with HTTP 500.
8. **Run the checks** (see above) and then confirm the registration:

   ```bash
   uv run pytest tests/sources/test_example_board.py
   uv run job-scout sources
   ```

   You do not register the source anywhere else. Discovery is automatic.

Shortcut for AI assistants: the `/add-source` command in `.claude/commands/`
does these steps.

## Code style

- Python 3.11+. Type hints everywhere. `mypy --strict` must pass on `src/`.
- ruff with line length 100. Run `ruff format` before you commit.
- Short functions (about 50 lines at most). Public functions get a docstring.
- No `print` outside `cli.py` and the doctor output. Use `logging`.
- No bare `except:`. Use `except Exception` only at the isolation boundaries
  the architecture names (per source, per job, per channel, health checks, CLI).
- Errors are subclasses of `JobScoutError` with a clear `message` and a `hint`.

### Logging rules

- Every module: `logger = logging.getLogger(__name__)`.
- Messages use `event key=value` style, for example
  `source failed source=remotive error=SourceError: HTTP 503`.
- **Never log** API keys, SMTP passwords, bot tokens, CV text, full prompts or
  full AI responses. Sizes and token counts are fine.

## Pull request checklist

The pull request template has this list. Tick it before you ask for review.

- [ ] `ruff check`, `ruff format --check` and `mypy src/` pass.
- [ ] `pytest` passes and makes no network calls.
- [ ] New behaviour has tests. New sources have a fixture and a test.
- [ ] No personal data in code, fixtures, tests, docs or logs.
- [ ] No file from `profiles/` (except `_example`), no `.env`, no `.db` file.
- [ ] Docs updated (README, ARCHITECTURE.md, KNOWN_LIMITATIONS.md) if behaviour changed.
- [ ] The change keeps the guardrails below.

## Guardrails

These are design rules, not style choices. A pull request that breaks one will
not be merged.

- **Fill, never submit.** The apply assistant may fill application forms in a
  visible browser. It never submits or sends, never sends messages to employers
  and never clicks buttons on job sites; the human presses the final button.
  Keep `FormDriver` free of any submit-like method (a test scans for it).
- **No login automation.** No cookies taken from a browser, no stored passwords,
  no automated logins. If a login wall or CAPTCHA appears, the human handles it.
- **Never guess legal answers.** Work authorisation, visa, salary and sensitive
  questions are filled only from `answers.yaml`, else left to the human.
- **No evasion.** No proxies, rotating user agents, CAPTCHA solving or
  anti-bot tricks. If a site says no, the source fails and can be flagged off.
- **Polite access.** Go through `HttpClient`: rate limit, `robots.txt`,
  honest user agent. New first-party sources must use it. The optional `jobspy`
  extra (third-party library, off by default) is the one documented exception:
  it does its own HTTP and does not check `robots.txt`.
- **The human decides.** AI scores are estimates and must be shown as such.
- **Privacy first.** Profiles stay on the user's machine. Never commit them.

## Getting help

Open a GitHub issue with the bug report or new source template. Never paste
your CV, your `.env` file or API keys into an issue.
