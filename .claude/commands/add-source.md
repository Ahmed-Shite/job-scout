Scaffold a new job source named "$ARGUMENTS" for job-scout.

Follow CONTRIBUTING.md ("Add a source plugin") and the source template in
ARCHITECTURE.md section 4.6. Do these steps in order.

1. Check the name. It must be lowercase snake_case, for example `example_board`.
   If `$ARGUMENTS` is empty or not valid, ask the user for a name and stop.
2. Read ARCHITECTURE.md sections 4.1, 4.4 and 4.6, and `src/job_scout/sources/_http.py`.
   Read one existing source module for style. Do not invent flags or helpers.
3. Ask the user for the site URL and the response format (JSON, RSS or HTML),
   and for a saved sample response if they have one. Do not guess an endpoint.
   Do not fetch anything from the network without the user's permission.
4. Refuse if the site needs a login, cookies, a CAPTCHA or any kind of evasion.
   Say why and stop.
5. Create:
   - `src/job_scout/sources/$ARGUMENTS.py` from the template: `parse` (pure),
     a class with `fetch` and `health_check`, and `SOURCE = ...`. Aim for about 150 lines or fewer.
   - `tests/fixtures/$ARGUMENTS/` with one trimmed sample (at most 10 jobs,
     200 KB), with personal data replaced by fictional values.
   - `tests/sources/test_$ARGUMENTS.py` covering: `parse` on the fixture, `fetch`
     through `httpx.MockTransport` (answer `/robots.txt` with 404), one malformed
     item skipped, and `health_check` returning FAILING on HTTP 500.
6. Run the checks: `uv run ruff check .`, `uv run ruff format .`,
   `uv run mypy src/`, and `uv run pytest tests/sources/test_$ARGUMENTS.py`.
   Fix what fails.
7. Summarise for the user: the files created, the check results, and what is
   still missing (for example a real fixture). Do not commit. Do not touch `profiles/`.
