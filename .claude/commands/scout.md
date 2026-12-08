Run job-scout for the profile named "$ARGUMENTS" and summarise the top results.

0. Validate the profile name before it goes into any shell command. It must
   match `^[a-z0-9][a-z0-9_-]{0,39}$` (the literal `_example` is also allowed).
   If it does not, refuse, say the name is invalid, and stop. Never run a
   command with an unvalidated name.
1. If `$ARGUMENTS` is empty, ask the user which profile to run. Use the folder
   names under `profiles/` as options, not the file contents. Stop until they answer.
2. Run the pipeline: `uv run job-scout run --profile $ARGUMENTS`.
   If it fails, show only the `Error:` and `Hint:` lines. Do not print `.env`,
   `cv.md` or any key. If the error says a key is missing, tell the user which
   variable to set in `profiles/$ARGUMENTS/.env` and stop.
3. Read the digest as Markdown, without opening the browser:
   `uv run job-scout report --profile $ARGUMENTS --markdown --no-open`.
   This command is the only place that reads the user's profile data. Do not
   open `cv.md`, `profile.yaml`, `.env` or the databases.
4. Summarise the top results from the Strong and Good sections (up to 5 jobs).
   For each job give:
   - title, company, location
   - score and tier
   - one line on why it fits
   - the main red flag, if any
   - the 8-character ID
5. Close with two lines:
   - AI scores are estimates. Check each job before you apply.
   - job-scout never submits an application for you. To track a job, use
     `uv run job-scout mark <ID> shortlisted --profile $ARGUMENTS`; the user can later
     run `job-scout apply <ID>` themselves (it fills the form, they press send).

Do not commit anything under `profiles/`.
