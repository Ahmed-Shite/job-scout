# Decisions

One line per decision: what was decided and why.

- Python is managed by `uv` (installs 3.11+ automatically); pip + venv documented as fallback. Why: the build machine has no system Python 3.11.
- Storage uses plain `sqlite3` (no ORM). Why: fewer dependencies, simpler for contributors, easy to type-check.
- The `mock` AI provider is the default when no API key is configured. Why: the demo and tests must run for free with zero setup.
- Final verification used the mock provider. Why: no AI API keys were present in the build environment and Ollama was not running.
- Sources return `Job` directly via helpers in `normalize.py`; no `RawJob` type. Why: one model, less glue.
- `job_id` = first 16 hex chars of SHA-256 of the canonical URL. Why: stable across runs and sources.
- Fuzzy dedupe = normalised `company|title|city` plus a `difflib` title similarity check (>= 0.92). Why: no extra dependency.
- "Seen" means fully processed; jobs whose AI scoring failed stay unseen and are retried. Why: never lose a job to a transient error.
- Missing job data never excludes a job in the hard filter; seniority is not a hard filter. Why: job ads are incomplete; let the AI judge.
- Pre-rank is weighted keyword overlap (title 0.40, must-have 0.45, nice-to-have 0.15), no embeddings in v1. Why: free and dependency-light.
- LLM cache lives in a separate `data/llm_cache.db`, keyed by (job content hash, profile hash, model, prompt version). Why: deleting `jobs.db` keeps paid-for scores.
- Profile hash covers the CV and only the fields the AI sees. Why: changing sources or digest size must not invalidate the cache.
- One job per LLM call, exactly one retry on bad JSON, optional `JOB_SCOUT_MAX_COST_USD` budget. Why: predictable cost.
- Unset `JOB_SCOUT_PROVIDER` means `mock`; a real provider with a missing key is an error. Why: never silently fake scores.
- `.env` is read without mutating `os.environ`; shell values win. Why: profiles must not leak into each other.
- Secrets are `SecretStr` and scrubbed from logs; CV text, prompts and responses are never logged. Why: privacy.
- Each source is one module exposing `SOURCE`, auto-discovered with `pkgutil`; disabled via `enabled_by_default = False` + `disabled_reason`. Why: copy-one-file contributor flow.
- The registry isolates source failures and runs four sources in parallel. Why: one broken site never stops a run.
- All HTTP goes through one `HttpClient` (rate limit, backoff, timeout, honest user agent, robots.txt); no proxies. Why: polite scraping only.
- `python-jobspy` is an optional extra (`uv sync --extra jobspy`). Why: heavy dependency; the rest works without it.
- `jobspy` is kept as an opt-in extra (off by default, no proxies) although it ignores `robots.txt` and our `HttpClient`. Why: the original spec required it; the user decides whether to enable it (see KNOWN_LIMITATIONS.md).
- HTML parsing uses BeautifulSoup + `html.parser`; RSS uses stdlib XML; language detection is a stop-word check. Why: minimal dependencies.
- A bundled offline `demo` source (off by default) powers tests and CI. Why: full pipeline without network.
- Dry run = full pipeline with the mock provider, no DB/cache writes, digest in `reports/dry-run/`. Why: safe preview.
- Digest shows this run's jobs scoring 50+, tiers strong 80+ / good 65-79 / stretch 50-64. Why: quality over volume.
- Job ids are shown as 8-char prefixes; commands accept any unique prefix of 4+ chars. Why: easy to type.
- `init` copies `profiles/_example/`. Why: single source of truth for the template.
- SMTP module is `notify/email_smtp.py`. Why: avoid shadowing the stdlib `email` package.
- Scoring prompt wraps CV, preferences and job in tags and treats them as data; a dealbreaker caps the score at 30. Why: defence against prompt injection in job ads.
- Default Gemini model is `gemini/gemini-2.5-flash`. Why: LiteLLM no longer prices 2.0-flash, which would disable cost tracking.
- Added Jobicy, Himalayas and The Muse sources beyond the original list. Why: Rekrute, Emploi.ma and Welcome to the Jungle block automated clients, and we need enough working sources without evading protections.
- Scoring stops early after a fatal AI error (rejected key, unknown model) or 3 AI errors in a row. Why: a bad key must not burn 40 slow calls, and it must fail loudly for cron.
- `run` exits 1 when every AI call failed or every source failed. Why: cron and scripts must be able to see that nothing useful happened.
- A robots.txt that cannot be read (5xx or network error) means the site is disallowed for that run; 4xx means allowed. Why: that is what RFC 9309 says.
- `tenacity` is a direct dependency. Why: LiteLLM needs it for retries with real providers.
- The HTTP user agent names the tool but carries no repository URL or contact. Why: the repo is private and no personal identifier should be sent to job sites.
