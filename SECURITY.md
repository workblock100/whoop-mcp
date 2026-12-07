# Security policy

## Reporting a vulnerability

Please report security problems privately through GitHub's
[private vulnerability reporting](https://github.com/workblock100/whoop-mcp/security/advisories/new)
rather than a public issue. Include what you found, how to reproduce it with synthetic data, and the
version or commit. Do not include real WHOOP tokens, connector URLs or health records.

You should get a first reply within 7 days. Fixes for confirmed issues are released as soon as they
are ready and credited in the changelog unless you ask otherwise.

## Supported versions

The latest release and `main` receive security fixes.

## Design notes

- **Read-only.** The server requests WHOOP read scopes plus `offline` and exposes no write tools.
- **No data at rest.** WHOOP records are fetched per request and returned to the MCP client. Only OAuth
  tokens (and, in local mode, the user's own app credentials) are written to disk, atomically and with
  owner-only permissions on macOS and Linux. On Windows they rely on the user profile folder's permissions.
- **No credentials in the repo.** Every user registers their own WHOOP developer app. CI scans the
  pinned dependencies with `pip-audit` on every push and weekly.
- **Local mode** listens only on `127.0.0.1` during the one-time sign-in, checks the OAuth `state`
  value, and stops listening as soon as WHOOP redirects back.
- **Hosted mode** mounts the MCP endpoint under a long random path (`MCP_SECRET`, at least 24
  characters) and requires the same secret to start OAuth. Anyone holding the full connector URL can
  read the linked account's data, so treat it as a password and rotate it if exposed.
- **Untrusted text.** Tool results are WHOOP JSON passed through unchanged. Free-text fields (for
  example a workout's sport name or your profile name) come from WHOOP and are returned as data, not
  instructions.
