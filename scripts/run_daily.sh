#!/usr/bin/env bash
# Run job-scout for one profile and append the output to
# profiles/<name>/reports/cron.log. Safe to call from cron (minimal PATH).
#
# Usage: scripts/run_daily.sh <profile-name>
set -euo pipefail

if [ "$#" -ne 1 ]; then
    echo "Usage: $0 <profile-name>" >&2
    exit 2
fi

profile="$1"
# Same rule as the CLI (PROFILE_NAME_RE in profile_loader.py): lowercase letters,
# numbers, '_' and '-', starting with a letter or number, at most 40 characters.
# The built-in example profile "_example" is also accepted.
if [ "$profile" != "_example" ] && ! [[ "$profile" =~ ^[a-z0-9][a-z0-9_-]{0,39}$ ]]; then
    echo "Invalid profile name '$profile': use lowercase letters, numbers, '_' and '-' (max 40, start with a letter or number)." >&2
    exit 2
fi

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo_dir="$(dirname -- "$script_dir")"
cd -- "$repo_dir"

# cron runs with a tiny PATH; add the usual uv install locations.
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
    echo "uv not found. Install it from https://docs.astral.sh/uv/ and try again." >&2
    exit 127
fi

# Check the profile exists BEFORE creating any directory (a typo must not leave junk behind).
if [ ! -f "profiles/$profile/profile.yaml" ]; then
    echo "Profile '$profile' not found: profiles/$profile/profile.yaml does not exist. Create it with: uv run job-scout init $profile" >&2
    exit 2
fi

log_dir="profiles/$profile/reports"
mkdir -p -- "$log_dir"
log_file="$log_dir/cron.log"

{
    echo "=== $(date '+%Y-%m-%d %H:%M:%S %z') run --profile $profile ==="
    status=0
    uv run job-scout run --profile "$profile" || status=$?
    echo "=== finished with exit code $status ==="
    exit "$status"
} >>"$log_file" 2>&1
