# Scheduling job-scout

Run `job-scout` once a day so a fresh digest is waiting for you. All examples
use a profile called `alice` and a repo at `/path/to/job-scout`; replace both.

The helper scripts do the same thing on every platform: go to the repo, run
`uv run job-scout run --profile <name>`, and append the output to
`profiles/<name>/reports/cron.log`. The profile name may only contain letters,
digits, `_` and `-`.

Try it by hand first:

```bash
scripts/run_daily.sh alice          # Linux / macOS
tail -n 20 profiles/alice/reports/cron.log
```

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_daily.ps1 alice
```

## Linux and macOS: cron

```bash
crontab -e
```

Add this line (every day at 07:30):

```cron
30 7 * * * /path/to/job-scout/scripts/run_daily.sh alice
```

Cron has a minimal `PATH`; the script adds `~/.local/bin`, `~/.cargo/bin` and
Homebrew locations so `uv` is found. If your path has spaces, quote it:
`30 7 * * * "/path/with spaces/job-scout/scripts/run_daily.sh" alice`.

On macOS, cron may need Full Disk Access (System Settings > Privacy & Security)
if the repo is in Documents or Desktop. launchd (below) is the more reliable
choice on a Mac, and it runs a missed job when the Mac wakes up.

## macOS: launchd

Save as `~/Library/LaunchAgents/com.job-scout.alice.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.job-scout.alice</string>

    <key>ProgramArguments</key>
    <array>
        <string>/bin/bash</string>
        <string>/path/to/job-scout/scripts/run_daily.sh</string>
        <string>alice</string>
    </array>

    <key>WorkingDirectory</key>
    <string>/path/to/job-scout</string>

    <key>StartCalendarInterval</key>
    <dict>
        <key>Hour</key>
        <integer>7</integer>
        <key>Minute</key>
        <integer>30</integer>
    </dict>

    <key>RunAtLoad</key>
    <false/>

    <!-- The script writes profiles/alice/reports/cron.log itself; these catch
         anything that fails before the script starts. -->
    <key>StandardOutPath</key>
    <string>/tmp/com.job-scout.alice.out.log</string>
    <key>StandardErrorPath</key>
    <string>/tmp/com.job-scout.alice.err.log</string>
</dict>
</plist>
```

Load it (and test it right away):

```bash
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.job-scout.alice.plist
launchctl kickstart -k gui/$(id -u)/com.job-scout.alice
```

## Windows: Task Scheduler

One command (every day at 07:30, as the current user):

```bat
schtasks /Create /TN "job-scout alice" /SC DAILY /ST 07:30 ^
  /TR "powershell.exe -NoProfile -ExecutionPolicy Bypass -File \"C:\path\to\job-scout\scripts\run_daily.ps1\" alice"
```

Run it once now: `schtasks /Run /TN "job-scout alice"`.

Or with the GUI:

1. Open **Task Scheduler** > **Create Basic Task...**.
2. Name: `job-scout alice`. Trigger: **Daily**, time 07:30.
3. Action: **Start a program**. Program: `powershell.exe`.
4. Arguments:
   `-NoProfile -ExecutionPolicy Bypass -File "C:\path\to\job-scout\scripts\run_daily.ps1" alice`
5. Finish. Then open the task's **Properties** and tick **Run task as soon as
   possible after a scheduled start is missed** (Settings tab) so a laptop that
   was asleep still runs it.

## Docker

If you use the Docker image, schedule `docker compose run` instead of the
scripts. The compose file mounts `./profiles` so your CV, `.env` and database
stay on your machine.

```bash
docker compose build
docker compose run --rm job-scout run --profile _example --dry-run   # smoke test
```

cron (Linux/macOS), every day at 07:30:

```cron
30 7 * * * cd /path/to/job-scout && docker compose run --rm -T job-scout run --profile alice >> profiles/alice/reports/cron.log 2>&1
```

The `-T` flag turns off the terminal, which cron does not have. On Windows,
use the Task Scheduler steps above with program `docker` and arguments
`compose run --rm -T job-scout run --profile alice`, and set **Start in** to the
repo folder.

The container runs as user id 1000. If it cannot write to `profiles/alice` on
Linux, run `chown -R 1000:1000 profiles/alice` once.

## Checking the logs

```bash
tail -n 50 profiles/alice/reports/cron.log      # Linux / macOS
Get-Content profiles\alice\reports\cron.log -Tail 50   # Windows PowerShell
```

Every run starts with `=== <date> run --profile alice ===` and ends with
`=== finished with exit code N ===`; `0` means success. The newest digest is
`profiles/alice/reports/latest.html`. On macOS also look at
`/tmp/com.job-scout.alice.err.log`.

## Stopping the schedule

- cron: `crontab -e`, delete the line.
- launchd: `launchctl bootout gui/$(id -u)/com.job-scout.alice`, then delete the
  plist file.
- Windows: `schtasks /Delete /TN "job-scout alice" /F`.
- Docker: remove the cron line or Task Scheduler entry; `docker compose down`
  cleans up any leftover container.
