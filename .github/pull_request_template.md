## What changed

<!-- One or two sentences in plain words. -->

## Why

<!-- The problem this solves, or a link to the issue. -->

## How it was tested

<!-- Commands you ran and what they showed. Example: `uv run pytest tests/sources` passed. -->

## Checklist

- [ ] `uv run ruff check .` and `uv run ruff format --check .` pass
- [ ] `uv run mypy src/` passes
- [ ] `uv run pytest` passes, and no test makes a network call
- [ ] New behaviour has tests. A new source has a fixture and `tests/sources/test_<name>.py`
- [ ] Docs updated if behaviour changed (README, ARCHITECTURE.md, KNOWN_LIMITATIONS.md)
- [ ] No personal data in code, fixtures, tests, docs or logs
- [ ] Nothing under `profiles/` (except `_example`), no `.env` file and no `.db` file is included
- [ ] Logs do not contain keys, CV text, prompts or AI responses
- [ ] The change keeps the guardrails: no auto-apply, no login scraping, no proxies or evasion

Architecture contract: if `interfaces.py` or `ARCHITECTURE.md` changed, both are updated in this pull request.
