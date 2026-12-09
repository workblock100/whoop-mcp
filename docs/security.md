<!-- This page is SECURITY.md from the repository root, included when the site is built (scripts/docs_hooks.py), followed by the section below. -->
<!-- include: SECURITY.md -->

## Sign-in files and the config folder

whoop-mcp writes `tokens.json` and `credentials.json` readable only by you. Two checks cover
files and settings that whoop-mcp didn't make itself. Both print only to stderr, never to stdout,
which carries the MCP messages.

- **An existing file that other users can open.** A copy, a restore from a backup or an unzip can
  leave `tokens.json` or `credentials.json` readable by your group or by everyone. whoop-mcp
  checks each file the first time it loads it, in local and hosted mode (`TOKEN_STORE_PATH`
  included). On macOS and Linux, if group or others have any access and the file is yours, it
  sets the file to 0600 and says so; if the file belongs to another account, or the change fails,
  it leaves the file as it is and prints a warning with the `chmod 600` command to run. On
  Windows it reads the file's access list: a file you own that others can open gets the list a
  new file gets (your account and SYSTEM only), and a file someone else owns gets a warning with
  the `icacls` command to run.
- **A relative config folder.** A `WHOOP_MCP_HOME`, `XDG_CONFIG_HOME` or `APPDATA` that isn't a
  full path would put your tokens in whatever folder the MCP client starts whoop-mcp in.
  whoop-mcp ignores such a value, as the
  [XDG Base Directory spec](https://specifications.freedesktop.org/basedir/latest/) says to do
  for its variables, names it once and uses the next folder in line: for `WHOOP_MCP_HOME`, the
  usual config folder. A `WHOOP_MCP_HOME` that starts with `~/` still counts as a full path.

`whoop-mcp doctor` runs both checks and prints what they find. `whoop-mcp doctor --json` also
reports them in its JSON: `ignored_settings` lists the variables it ignored, and `tokens_file` and
`credentials_file` are `private`, `tightened` (it set the file to 0600, or on Windows to your account and SYSTEM only), `exposed` (other users
can still open it), `unchecked` (Windows couldn't read the access list) or `null` (no file). Neither check changes its exit
status.

## Verifying a release

For each version tag, the release workflows sign a build provenance attestation with GitHub's
[artifact attestations](https://docs.github.com/en/actions/security-guides/using-artifact-attestations-to-establish-provenance-for-builds)
for the wheel, the sdist, the SBOM and the Docker image. It ties the file's or image's digest to
this repository, the tag and the workflow that built it. Check one with the
[GitHub CLI](https://cli.github.com/), using your version in place of 0.2.0:

```bash
# The wheel (the same command checks the sdist, mcp_whoop-0.2.0.tar.gz)
python -m pip download mcp-whoop==0.2.0 --no-deps --dest .
gh attestation verify mcp_whoop-0.2.0-py3-none-any.whl \
  --repo workblock100/whoop-mcp \
  --signer-workflow workblock100/whoop-mcp/.github/workflows/release.yml \
  --source-ref refs/tags/v0.2.0

# The CycloneDX SBOM attached to the GitHub Release
gh release download v0.2.0 --repo workblock100/whoop-mcp --pattern '*.cdx.json'
gh attestation verify mcp-whoop-0.2.0.cdx.json \
  --repo workblock100/whoop-mcp \
  --signer-workflow workblock100/whoop-mcp/.github/workflows/release.yml \
  --source-ref refs/tags/v0.2.0

# The Docker image (gh reads its digest from ghcr.io, so run docker login ghcr.io first)
gh attestation verify oci://ghcr.io/workblock100/whoop-mcp:0.2.0 \
  --repo workblock100/whoop-mcp \
  --signer-workflow workblock100/whoop-mcp/.github/workflows/docker-publish.yml \
  --source-ref refs/tags/v0.2.0
```

Verification fails if the file or image was changed, or wasn't built by that workflow from that
tag. PyPI also keeps a [PEP 740](https://peps.python.org/pep-0740/) attestation for each file,
made when the release workflow uploads it with Trusted Publishing.

## What the debug logs never contain

The debug logs are off unless `WHOOP_MCP_LOG` is set to `info` or `debug`
([how to turn them on](troubleshooting.md#turn-on-debug-logs)). Even then they go to stderr
only, so in stdio mode they can't mix with the MCP messages on stdout.

The logs never contain:

- WHOOP access or refresh tokens, including `WHOOP_REFRESH_TOKEN`
- the WHOOP Client Secret
- OAuth authorization codes or the OAuth `state`
- the hosted connector secret (`MCP_SECRET`), which is also the secret part of the connector URL
- `Authorization` headers
- the records WHOOP returns: recovery, sleep, workouts, profile and the rest

whoop-mcp never logs those values in the first place: its log lines name tools, arguments, API
paths, status codes, record counts and timings. As a second line of defence, every record passes
through a filter in `whoop_mcp/log.py` before it is written, message, traceback and stack alike.
The filter replaces with `[redacted]`:

- each value whoop-mcp knows to be secret: the Client Secret, `WHOOP_REFRESH_TOKEN` and the
  connector secret from the start, and each token and code as it is read, saved or received,
  in plain and URL-encoded form
- anything shaped like a credential: the word after `Bearer`, and the value after a name such
  as `access_token`, `refresh_token`, `client_secret`, `code`, `state`, `password` or
  `Authorization`

These records also stay out of the handlers other libraries put on the root logger, so they
appear only where whoop-mcp writes them. `tests/test_logging.py` turns logs on and runs tool
calls, token refreshes, a refused refresh, hosted sign-in and a stdio launch with random
secrets shaped like real ones, then checks that none of them appears in what was written.

The logs do contain tool arguments, record ids in API paths, dates, WHOOP's error messages and,
in hosted mode, your server's public URL. Read a log before you share it.
