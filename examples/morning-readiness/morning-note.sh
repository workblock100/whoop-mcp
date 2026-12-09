#!/usr/bin/env bash
# Write a short morning WHOOP note with Codex (`codex exec`) or Claude Code (`claude -p`).
#
# Usage:
#   morning-note.sh --agent codex|claude [--demo] [--server NAME] [--out-dir DIR] [--prompt FILE] [-- OPTIONS...]
#
#   --agent AGENT   codex or claude.
#   --demo          Use the whoop-demo server: sample data for a fictional person, no WHOOP account.
#   --server NAME   The server's name in the agent's config. Default: whoop (whoop-demo with --demo).
#   --out-dir DIR   Where notes and logs go. Default: $WHOOP_REPORT_DIR, else ~/whoop-reports.
#   --prompt FILE   The prompt. Default: prompt.txt next to this script.
#   -- OPTIONS...   Passed on to `codex exec` or `claude`, for example: -- --model MODEL
#
# Writes DIR/whoop-morning-YYYY-MM-DD.md (whoop-morning-demo-YYYY-MM-DD.md with --demo) and
# appends errors and Codex's progress output to DIR/logs/. Both hold health data, so files
# are created readable by you only. Setup, scheduling and privacy:
# docs/recipes/morning-readiness.md. Not affiliated with WHOOP, Inc.
set -euo pipefail

usage() { sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; }

script_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
agent=""
demo=0
server=""
out_dir="${WHOOP_REPORT_DIR:-$HOME/whoop-reports}"
prompt_file="$script_dir/prompt.txt"
extra=()
while [ $# -gt 0 ]; do
  case "$1" in
    --agent) agent="${2:?--agent needs codex or claude}"; shift 2 ;;
    --demo) demo=1; shift ;;
    --server) server="${2:?--server needs a name}"; shift 2 ;;
    --out-dir) out_dir="${2:?--out-dir needs a folder}"; shift 2 ;;
    --prompt) prompt_file="${2:?--prompt needs a file}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    --) shift; extra=("$@"); break ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done
case "$agent" in
  codex|claude) ;;
  *) echo "--agent must be codex or claude" >&2; usage >&2; exit 2 ;;
esac
if [ -z "$server" ]; then
  if [ "$demo" -eq 1 ]; then server=whoop-demo; else server=whoop; fi
fi
case "$server" in
  *[!A-Za-z0-9_-]*) echo "--server takes letters, digits, - and _ only" >&2; exit 2 ;;
esac

# cron and launchd start jobs with a short PATH. Add the usual install folders for the agent
# and uvx; set PATH in the job if yours live elsewhere (`command -v codex claude uvx`).
PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
if ! command -v "$agent" >/dev/null 2>&1; then
  echo "$agent not found on PATH ($PATH). Install it or add its folder to PATH." >&2
  exit 127
fi

today=$(date +%Y-%m-%d)
# One line: drop comments, join lines, fill in the server name and the date.
prompt=$({ grep -v '^[[:space:]]*#' "$prompt_file" || true; } | tr -s '[:space:]' ' ')
prompt=${prompt# }
prompt=${prompt% }
prompt=${prompt//SERVER_NAME/$server}
prompt=${prompt//TODAY_DATE/$today}
if [ -z "$prompt" ]; then
  echo "The prompt in $prompt_file is empty." >&2
  exit 2
fi
if [ "$demo" -eq 1 ]; then
  prompt="$prompt This server returns made-up sample data for a fictional person, so say that in the first line of the note."
fi

umask 077  # notes and logs hold health data: owner-only files and folders
mkdir -p "$out_dir/logs"
name="whoop-morning-$today"
if [ "$demo" -eq 1 ]; then name="whoop-morning-demo-$today"; fi
note="$out_dir/$name.md"
partial="$out_dir/logs/$name.$agent.partial.md"
log="$out_dir/logs/$name.$agent.log"
rm -f "$partial"
printf '=== %s %s, server %s\n' "$(date)" "$agent" "$server" >>"$log"

cd "$out_dir"
status=0
if [ "$agent" = codex ]; then
  # --sandbox read-only        shell commands may read but not write (the note needs neither)
  # --skip-git-repo-check      the notes folder is not a Git repository
  # --ephemeral                keep no session files on disk (they would hold your data)
  # --output-last-message, -o  write Codex's final message, the note, to this file
  codex exec \
    --sandbox read-only \
    --skip-git-repo-check \
    --ephemeral \
    --color never \
    --output-last-message "$partial" \
    ${extra[@]+"${extra[@]}"} \
    "$prompt" </dev/null >/dev/null 2>>"$log" || status=$?
else
  # --allowedTools               run these two MCP tools without a permission prompt
  # --tools ""                   no built-in tools (no shell, no file reads or edits)
  # --permission-mode dontAsk    deny anything else that would need a prompt
  # --no-session-persistence     keep no session files on disk (they would hold your data)
  claude -p "$prompt" \
    --allowedTools "mcp__${server}__get_today,mcp__${server}__get_baseline_check" \
    --tools "" \
    --permission-mode dontAsk \
    --no-session-persistence \
    --output-format text \
    ${extra[@]+"${extra[@]}"} \
    </dev/null >"$partial" 2>>"$log" || status=$?
fi

if [ "$status" -ne 0 ] || [ ! -s "$partial" ]; then
  # Claude Code prints a failure inside the run, such as a missing sign-in, on stdout.
  if [ "$agent" = claude ]; then cat "$partial" >>"$log" 2>/dev/null || true; fi
  rm -f "$partial"
  echo "WHOOP morning note failed: $agent exited with status $status. See $log" >&2
  exit $((status == 0 ? 1 : status))
fi
mv -f "$partial" "$note"
echo "Wrote $note"
