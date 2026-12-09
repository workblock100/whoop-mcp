<#
.SYNOPSIS
    Write a short morning WHOOP note with Codex or Claude Code, non-interactively.

.DESCRIPTION
    Runs `codex exec` or `claude -p` with the prompt in prompt.txt (next to this script). The
    agent calls two read-only WHOOP MCP tools, get_today and get_baseline_check, and the note
    is saved as Markdown in OutDir, as whoop-morning-YYYY-MM-DD.md
    (whoop-morning-demo-YYYY-MM-DD.md with -Demo). Errors and Codex's progress output go to
    OutDir\logs. Notes and logs hold health data; the default folder is inside your user
    profile, which only you can read.

    Setup, scheduling and privacy: docs/recipes/morning-readiness.md in the whoop-mcp
    repository. Not affiliated with WHOOP, Inc.

.PARAMETER Agent
    codex or claude.

.PARAMETER Demo
    Use the whoop-demo server: sample data for a fictional person, no WHOOP account needed.

.PARAMETER Server
    The server's name in your Codex or Claude Code config. Default: whoop, or whoop-demo with -Demo.

.PARAMETER OutDir
    Where notes and logs go. Default: $env:WHOOP_REPORT_DIR, else whoop-reports in your user folder.

.PARAMETER PromptFile
    The prompt. Default: prompt.txt next to this script.

.PARAMETER AgentArgs
    Extra options for codex exec or claude, for example: -AgentArgs '--model', 'sonnet'

.EXAMPLE
    .\morning-note.ps1 -Agent codex -Demo

.EXAMPLE
    .\morning-note.ps1 -Agent claude
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('codex', 'claude')]
    [string]$Agent,

    [switch]$Demo,

    [ValidatePattern('^[A-Za-z0-9_-]+$')]
    [string]$Server,

    [string]$OutDir,

    [string]$PromptFile,

    [string[]]$AgentArgs = @()
)

Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'

function Stop-Note([string]$Message, [int]$Code) {
    [Console]::Error.WriteLine($Message)
    exit $Code
}

if (-not $Server) {
    $Server = if ($Demo) { 'whoop-demo' } else { 'whoop' }
}
if (-not $OutDir) {
    $OutDir = if ($env:WHOOP_REPORT_DIR) { $env:WHOOP_REPORT_DIR } else { Join-Path $HOME 'whoop-reports' }
}
if (-not $PromptFile) {
    $PromptFile = Join-Path $PSScriptRoot 'prompt.txt'
}

# The .exe, or the .cmd that npm installs. Not the .ps1 shim, so arguments pass the same way.
$exe = Get-Command $Agent -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $exe) {
    Stop-Note "$Agent not found on PATH. Install it, or add its folder to your user PATH." 127
}

$today = Get-Date -Format 'yyyy-MM-dd'
# One line: drop comments, join lines, fill in the server name and the date.
$lines = @(Get-Content -LiteralPath $PromptFile -Encoding UTF8 | Where-Object { $_ -notmatch '^\s*#' })
$prompt = (($lines -join ' ') -replace '\s+', ' ').Trim().Replace('SERVER_NAME', $Server).Replace('TODAY_DATE', $today)
if (-not $prompt) {
    Stop-Note "The prompt in $PromptFile is empty." 2
}
if ($Demo) {
    $prompt += ' This server returns made-up sample data for a fictional person, so say that in the first line of the note.'
}

$logDir = Join-Path $OutDir 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$name = 'whoop-morning-' + $(if ($Demo) { 'demo-' } else { '' }) + $today
$note = Join-Path $OutDir "$name.md"
$partial = Join-Path $logDir "$name.$Agent.partial.md"
$log = Join-Path $logDir "$name.$Agent.log"
Remove-Item -LiteralPath $partial -Force -ErrorAction SilentlyContinue
Add-Content -LiteralPath $log -Encoding UTF8 -Value "=== $(Get-Date -Format o) $Agent, server $Server"

if ($Agent -eq 'codex') {
    # --sandbox read-only        shell commands may read but not write (the note needs neither)
    # --skip-git-repo-check      the notes folder is not a Git repository
    # --ephemeral                keep no session files on disk (they would hold your data)
    # --output-last-message, -o  write Codex's final message, the note, to this file
    $agentArgList = @('exec', '--sandbox', 'read-only', '--skip-git-repo-check', '--ephemeral',
        '--color', 'never', '--output-last-message', $partial) + $AgentArgs + @($prompt)
} else {
    # Windows PowerShell 5.1 drops an empty-string argument to a native command, and passes '""'
    # through as an empty string. PowerShell 7.3 and later keep '' in Standard mode.
    $psv = $PSVersionTable.PSVersion
    if ($psv.Major -gt 7 -or ($psv.Major -eq 7 -and $psv.Minor -ge 3)) {
        $PSNativeCommandArgumentPassing = 'Standard'
        $noTools = ''
    } else {
        $noTools = '""'
    }
    $allowed = "mcp__${Server}__get_today,mcp__${Server}__get_baseline_check"
    # --allowedTools               run these two MCP tools without a permission prompt
    # --tools ""                   no built-in tools (no shell, no file reads or edits)
    # --permission-mode dontAsk    deny anything else that would need a prompt
    # --no-session-persistence     keep no session files on disk (they would hold your data)
    $agentArgList = @('-p', $prompt, '--allowedTools', $allowed, '--tools', $noTools,
        '--permission-mode', 'dontAsk', '--no-session-persistence', '--output-format', 'text') + $AgentArgs
}

try {
    # Read the agent's output as UTF-8. Fails harmlessly when the task runs without a console.
    [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
} catch {
    Write-Verbose 'No console to set the output encoding on.'
}

Set-Location -LiteralPath $OutDir
# Stderr lines arrive as error records; 'Continue' keeps Windows PowerShell 5.1 from stopping
# on the first one. Stdin gets an empty line so the agent never waits for input.
$ErrorActionPreference = 'Continue'
$output = @('' | & $exe.Source @agentArgList 2>&1)
$status = $LASTEXITCODE
$ErrorActionPreference = 'Stop'

$stderrLines = @($output | Where-Object { $_ -is [System.Management.Automation.ErrorRecord] } | ForEach-Object { $_.ToString() })
$stdoutLines = @($output | Where-Object { $_ -isnot [System.Management.Automation.ErrorRecord] } | ForEach-Object { "$_" })
if ($stderrLines.Count -gt 0) {
    Add-Content -LiteralPath $log -Encoding UTF8 -Value $stderrLines
}
if ($Agent -eq 'claude') {
    # The note is Claude's stdout. A failure inside the run, such as a missing sign-in, is too.
    Set-Content -LiteralPath $partial -Encoding UTF8 -Value ($stdoutLines -join "`n")
}

$ok = ($status -eq 0) -and (Test-Path -LiteralPath $partial) -and ((Get-Item -LiteralPath $partial).Length -gt 3)
if (-not $ok) {
    if ($Agent -eq 'claude' -and (Test-Path -LiteralPath $partial)) {
        Get-Content -LiteralPath $partial -Encoding UTF8 | Add-Content -LiteralPath $log -Encoding UTF8
    }
    Remove-Item -LiteralPath $partial -Force -ErrorAction SilentlyContinue
    Stop-Note "WHOOP morning note failed: $Agent exited with status $status. See $log" $(if ($status -ne 0) { $status } else { 1 })
}
Move-Item -LiteralPath $partial -Destination $note -Force
Write-Output "Wrote $note"
