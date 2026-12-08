#!/usr/bin/env bash
# Write a weekly WHOOP report with Codex, non-interactively (`codex exec`).
#
# Usage:
#   codex-weekly-report.sh [--demo] [--server NAME] [--out-dir DIR] [--prompt FILE] [-- OPTIONS...]
#
#   --demo          Use the whoop-demo server: sample data for a fictional person, no WHOOP account.
#   --server NAME   The server's name in ~/.codex/config.toml. Default: whoop (whoop-demo with --demo).
#   --out-dir DIR   Where reports and logs go. Default: $WHOOP_REPORT_DIR, else ~/whoop-reports.
#   --prompt FILE   The prompt. Default: prompt.txt next to this script.
#   -- OPTIONS...   Passed on to `codex exec`, for example: -- --model MODEL
#
# Writes DIR/whoop-weekly-YYYY-MM-DD.md (whoop-weekly-demo-YYYY-MM-DD.md with --demo) and
# appends Codex's progress output to DIR/logs/. Both hold health data, so files are created
# readable by you only. Setup, scheduling and privacy: docs/recipes/weekly-report.md.
# Not affiliated with WHOOP, Inc.
set -euo pipefail

usage() { sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'; }

script_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
demo=0
server=""
out_dir="${WHOOP_REPORT_DIR:-$HOME/whoop-reports}"
prompt_file="$script_dir/prompt.txt"
extra=()
while [ $# -gt 0 ]; do
  case "$1" in
    --demo) demo=1; shift ;;
    --server) server="${2:?--server needs a name}"; shift 2 ;;
    --out-dir) out_dir="${2:?--out-dir needs a folder}"; shift 2 ;;
    --prompt) prompt_file="${2:?--prompt needs a file}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    --) shift; extra=("$@"); break ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done
if [ -z "$server" ]; then
  if [ "$demo" -eq 1 ]; then server=whoop-demo; else server=whoop; fi
fi
case "$server" in
  *[!A-Za-z0-9_-]*) echo "--server takes letters, digits, - and _ only" >&2; exit 2 ;;
esac

# cron starts jobs with a short PATH. Add the usual install folders for codex and uvx; set
# PATH in your crontab if yours live elsewhere (`command -v codex uvx` shows where).
PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
if ! command -v codex >/dev/null 2>&1; then
  echo "codex not found on PATH ($PATH). Install the Codex CLI or add its folder to PATH." >&2
  exit 127
fi

# One line: drop comments, join lines, fill in the server name.
prompt=$({ grep -v '^[[:space:]]*#' "$prompt_file" || true; } | tr -s '[:space:]' ' ')
prompt=${prompt# }
prompt=${prompt% }
prompt=${prompt//SERVER_NAME/$server}
if [ "$demo" -eq 1 ]; then
  prompt="$prompt This server returns made-up sample data for a fictional person, so say that in the first line of the report."
fi
if [ -z "$prompt" ]; then
  echo "The prompt in $prompt_file is empty." >&2
  exit 2
fi

umask 077  # reports and logs hold health data: owner-only files and folders
mkdir -p "$out_dir/logs"
name="whoop-weekly-$(date +%Y-%m-%d)"
if [ "$demo" -eq 1 ]; then name="whoop-weekly-demo-$(date +%Y-%m-%d)"; fi
report="$out_dir/$name.md"
partial="$out_dir/logs/$name.codex.partial.md"
log="$out_dir/logs/$name.codex.log"
rm -f "$partial"
printf '=== %s codex exec, server %s\n' "$(date)" "$server" >>"$log"

cd "$out_dir"
status=0
# --sandbox read-only        shell commands may read but not write (the report needs neither)
# --skip-git-repo-check      the reports folder is not a Git repository
# --ephemeral                keep no session files on disk (they would hold your data)
# --output-last-message, -o  write Codex's final message, the report, to this file
codex exec \
  --sandbox read-only \
  --skip-git-repo-check \
  --ephemeral \
  --color never \
  --output-last-message "$partial" \
  ${extra[@]+"${extra[@]}"} \
  "$prompt" </dev/null >/dev/null 2>>"$log" || status=$?

if [ "$status" -ne 0 ] || [ ! -s "$partial" ]; then
  echo "WHOOP weekly report failed: codex exec exited with status $status. See $log" >&2
  exit $((status == 0 ? 1 : status))
fi
mv -f "$partial" "$report"
echo "Wrote $report"
