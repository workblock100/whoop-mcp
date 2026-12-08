"""Checks that a file holding secrets is readable only by its owner, in each system's own terms.

POSIX: the mode is 0600. Windows has no mode bits (os.chmod only sets the read-only flag), so
there the file's access list must be cut off from its folder and allow only you and SYSTEM.
"""
import base64
import os
import stat
import subprocess
from pathlib import Path

SYSTEM_SID = "S-1-5-18"

# Reads the access list with .NET rather than the ctypes code under test, and prints account
# SIDs rather than names, which vary with the machine's language.
ACL_SCRIPT = r"""
$acl = Get-Acl -LiteralPath $env:WHOOP_MCP_ACL_PATH
"protected=$($acl.AreAccessRulesProtected)"
"me=$([Security.Principal.WindowsIdentity]::GetCurrent().User.Value)"
foreach ($rule in $acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])) {
  "rule=$($rule.IdentityReference.Value),$($rule.AccessControlType),inherited:$($rule.IsInherited)"
}
"""


def windows_access(path: Path) -> tuple[bool, str, set[str]]:
    """Return (cut off from the folder's entries, your SID, the access rules) for a file."""
    script = base64.b64encode(ACL_SCRIPT.encode("utf-16-le")).decode("ascii")
    output = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", script],
        env=dict(os.environ, WHOOP_MCP_ACL_PATH=str(path)),
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout
    fields = [line.strip().partition("=") for line in output.splitlines() if "=" in line]
    protected = any(key == "protected" and value == "True" for key, _, value in fields)
    me = next(value for key, _, value in fields if key == "me")
    rules = {value for key, _, value in fields if key == "rule"}
    return protected, me, rules


def assert_owner_only(test, path) -> None:
    path = Path(path)
    if os.name == "nt":
        protected, me, rules = windows_access(path)
        test.assertTrue(protected, f"{path} still takes access entries from its folder: {rules}")
        expected = {f"{me},Allow,inherited:False", f"{SYSTEM_SID},Allow,inherited:False"}
        test.assertEqual(rules, expected)
    else:
        test.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
