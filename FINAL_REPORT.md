# job-scout: final build report

Built on 2026-12-08.

## 1. What was built

job-scout finds jobs for a person, ranks them against their CV with an AI of
their choice, and explains each match in an HTML and Markdown digest. It never
applies to anything: the human decides.

- A pipeline of small modules: fetch, normalize, dedupe, hard filter, cheap
  pre-rank, AI scoring with a cache, SQLite storage, digest, optional email and
  Telegram delivery, and optional `tailor` drafts.
- Eleven job-source plugins plus an offline demo source, all behind one
  `Source` interface and discovered automatically.
- AI through LiteLLM (Anthropic, OpenAI, Gemini, OpenRouter, Ollama) and a
  free deterministic `mock` provider.
- CLI: `init`, `run`, `report`, `list`, `mark`, `tailor`, `sources`, `doctor`.
- Docker image and compose file, daily-run scripts for macOS, Linux and
  Windows, scheduling guide, CI, pre-commit hooks, contributor docs.
- 1,376 tests, none of them touching the network.

## 2. Where it is

- GitHub (private): https://github.com/Ahmed-Shite/job-scout
- CI is green on Python 3.11 and 3.12, and `main` requires both checks to pass.
- A local copy also sits in the folder the app made for this session.

## 3. Onboarding a friend in 5 steps

1. Clone: `git clone https://github.com/Ahmed-Shite/job-scout.git && cd job-scout`
2. Install: get [uv](https://docs.astral.sh/uv/), then `uv sync`. Try the demo
   with `uv run job-scout run --profile _example`.
3. Create a profile: `uv run job-scout init <name>`
4. Fill it in: paste the CV into `profiles/<name>/cv.md`, edit
   `profiles/<name>/profile.yaml`, and set the AI provider and key in
   `profiles/<name>/.env`. Check with `uv run job-scout doctor --profile <name>`.
5. Run and schedule: `uv run job-scout run --profile <name>`, then follow
   `docs/scheduling.md` (cron, launchd or Windows Task Scheduler).

Everything under `profiles/<name>/` stays on their machine. Git ignores it, and
a pre-commit hook plus a CI step refuse it if someone force-adds it.

## 4. Inviting collaborators on GitHub

No one was invited, because usernames were not known.

- In the browser: repository **Settings → Collaborators → Add people**, enter
  the GitHub username, choose the **Write** role.
- From a terminal:
  `gh api -X PUT repos/Ahmed-Shite/job-scout/collaborators/<username> -f permission=push`
- Each friend then accepts the invitation email, clones, and runs
  `uv run pre-commit install` once.

## 5. AI providers tested and cost per run

- **Tested end to end: `mock` only.** The build machine had no
  `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY` or
  `OPENROUTER_API_KEY`, and Ollama was not running.
- Measured cost per run with `mock`: $0.00. A demo run made 14 AI calls and
  about 30,000 tokens (28,900 in, 1,100 out); a live run on real job sites made
  11 calls and about 36,700 tokens. A rerun made 0 calls.
- Not measured: the cost with a real provider. The token counts above are what
  a real provider would be billed for at its own prices; the run prints the
  real figure at the end.
- Real providers were exercised only through unit tests with a stubbed LiteLLM,
  plus one live call with an invalid OpenAI key, which failed fast with a clear
  message after a single call.

## 6. Source health (checked live on 2026-12-08)

| Source | State | Notes |
|---|---|---|
| Arbeitnow | Working | 15 jobs in the live run |
| Himalayas | Working | 15 jobs |
| Jobicy | Working | 15 jobs |
| Remotive | Working | 4 jobs; one request per run, as the site asks |
| We Work Remotely | Working | 5 jobs |
| RemoteOK | Working | 2 jobs after keyword matching |
| JobSpy (Indeed, LinkedIn, Glassdoor) | Working, opt-in | Needs `uv sync --extra jobspy`. Google Jobs returned nothing. Off by default: the library does not follow this project's polite-scraping rules |
| Welcome to the Jungle | Disabled | Job pages answer HTTP 403 to non-browser clients |
| Rekrute.com | Disabled | HTTP 403, and robots.txt disallows the search page for AI agents |
| Emploi.ma | Disabled | Cloudflare challenge (HTTP 403) |
| The Muse | Disabled | Cloudflare challenge (HTTP 403) |
| Demo | Offline sample | Used by the example profile and the tests |

Six sources return real jobs by default, seven with JobSpy. The disabled ones
block automated requests, and the project does not bypass site protections.
Their parsers were written against reconstructed sample pages, so they are
unverified against live markup.

Jobicy, Himalayas and The Muse were added beyond the original list to make up
for the blocked sites.

## 7. Key decisions and known limitations

All decisions are in [DECISIONS.md](DECISIONS.md), limitations in
[KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md). The ones worth knowing:

- Both Moroccan boards (Rekrute, Emploi.ma) are blocked. For Morocco, the
  practical route today is the opt-in JobSpy source with `country: MA`.
- JobSpy is kept because the brief required it, but it is opt-in and described
  honestly: it presents itself as a browser and skips robots.txt.
- The Welcome to the Jungle source uses public pages only. Reusing the search
  key embedded in the site's own pages was refused by a safety check and was
  not done.
- A run with a rejected AI key stops after the first failure, says why, and
  exits non-zero, so scheduled runs fail visibly.
- Cached AI scores survive changes to sources, exclusions and digest settings.
  Changing the CV or the preferences sent to the AI re-scores.
- Not tested: Windows (`run_daily.ps1`), email and Telegram delivery against
  real servers, Docker on Linux with a bind-mounted `profiles/` folder.

The independent code review found no critical issue. Its five "should fix"
findings and most smaller ones were fixed; the rest are documented. Left open:
container base images and CI actions are pinned to version tags, not to digests.

A separate design review of the digest led to an email-safe version (plain
colours that survive Gmail and Outlook). It was not tested in a real mail client.

## 8. Suggested next contributions (good first issues)

1. Verify the Rekrute and Emploi.ma parsers against a real page saved from a
   browser, and replace the reconstructed fixtures.
2. Add a Morocco-friendly source that allows automated access (a public API or
   RSS feed).
3. Run once with a real provider and add measured cost per run to the README.
4. Move Jobicy to its newer API endpoint before the old one is retired.
5. Add local embeddings as an optional pre-rank mode.
6. Add a `job-scout stats` command: applications by status, scores over time.
7. Test and fix `scripts/run_daily.ps1` on Windows.
8. Pin Docker base images and GitHub Actions to digests.

## 9. Added after the first report (same day, at the owner's request)

- **Remote jobs you can do from your country.** `remote_from: MA` in the
  profile drops remote jobs closed to that country, tells the AI it is a
  dealbreaker, and shows who each job is open to in the digest. On a live run of
  102 real jobs it rejected 66 as closed to Morocco.
- **Claude subscription instead of an API key.** `JOB_SCOUT_PROVIDER=claude-cli`
  runs the local `claude` command with every tool switched off. Not yet proven
  with a real call: the CLI on the build machine was not logged in.
- **Full tailored CV as PDF.** `job-scout tailor <job-id>` writes a tailored
  CV (Markdown, print page, PDF), a cover letter and review notes, and flags
  anything in the rewrite that is not in the original CV. Checked only with the
  fake AI, which leaves the CV text unchanged.
- **Apply assistant: it fills, you send.** `job-scout apply <job-id>` opens a
  visible browser, fills the application form from `answers.yaml` and uploads
  the tailored CV, then stops. It never presses the final button, never logs
  in and never handles CAPTCHAs. Checked on local copies of Greenhouse, Lever,
  Ashby and Workable forms only; on a real Greenhouse page the custom
  dropdowns and the "Attach" button are left to the human.
