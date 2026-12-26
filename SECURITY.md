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
  owner-only permissions: mode 0600 on macOS and Linux, and on Windows an access list that lets only the
  user's account and SYSTEM open the file (set where the file system supports access lists).
- **Token file.** The token file is the source of truth: each server process re-reads it when it
  changes, before using or updating it, and a refresh also holds a lock file (on Windows, macOS and
  Linux), so two processes don't refresh with the same refresh token.
- **No credentials in the repo.** Every user registers their own WHOOP developer app. CI scans the
  pinned dependencies with `pip-audit` on every push and weekly.
- **Local mode** listens only on loopback during the one-time sign-in: `127.0.0.1`, and `::1` as well
  when the redirect URL says `localhost`, so another program can't catch a browser that tries IPv6
  first. It accepts only the reply that carries this sign-in's OAuth `state` (other requests get an
  error page and it keeps waiting), then stops listening.
- **Hosted mode** requires a random `MCP_SECRET` of at least 24 characters. The default sends it in
  the URL path. Set `MCP_AUTH_MODE=bearer` on `main` to send it in the Authorization header and keep it
  out of URL logs. Only one mode works at a time. The same key starts OAuth, and a short-lived cookie
  ties the OAuth state to the browser that entered the key. Anyone holding the key can read the
  linked account's data. Rotate it on exposure or when switching away from a logged path.
- **Untrusted text.** Tool results are WHOOP JSON passed through unchanged. Free-text fields (for
  example a workout's sport name or your profile name) come from WHOOP and are returned as data, not
  instructions.
