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

## Which requests a hosted server answers

A [hosted server](hosted-docker.md) checks the connector key in the path by default. With
`MCP_AUTH_MODE=bearer` it requires a single `Authorization: Bearer` header on every MCP
request, even with a session ID. Both modes check two additional headers to guard against
DNS rebinding.

- **`Host`.** The connector URL answers only `PUBLIC_URL`'s host, on any port, or a name in
  `EXTRA_ALLOWED_HOSTS`. Anything else gets `421 Invalid Host header`.
- **`Origin`.** Browsers add this header to what a web page sends. A request that carries one is
  answered only if it is `PUBLIC_URL`'s origin, `https://claude.ai` or one listed in
  `EXTRA_ALLOWED_ORIGINS`, compared as scheme, host and port. Anything else, `null` included,
  gets `403 Invalid Origin header`, on every path but `/health` and `/auth/callback`. A request
  without `Origin` isn't from a web page and is answered as before: MCP clients that run as
  programs, `curl`, and your browser opening `/auth`. The MCP spec requires this of a Streamable
  HTTP server: it "MUST validate the `Origin` header on all incoming connections" and answer 403
  "if the `Origin` header is present and invalid" ([Transports, Security Warning](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports#security-warning),
  revision 2025-11-25).

Neither header stops a program, which can send any headers it likes, so the connector secret
stays the gate. Anthropic's connector docs list a strict `Origin` check among the causes of a
failed connection ([Test your connector](https://claude.com/docs/connectors/building/testing#debug-connection-failures))
but don't say which `Origin`, if any, Claude's requests carry. Developers of other MCP servers
report `https://claude.ai`, so the server allows it without any setting. Hosted mode is there for
claude.ai, and allowing Anthropic's own origin doesn't weaken the DNS-rebinding protection, which
is about pages on origins an attacker controls. [Hosted mode from the Docker image](hosted-docker.md#3-put-it-behind-https)
says how to find the origin of a refused request.

## Verifying a release

Each release puts files on PyPI, on the GitHub Release and on GHCR. For 0.2.0, this is what
carries a signed attestation:

| What | Where | Attestation |
|---|---|---|
| Wheel, `mcp_whoop-0.2.0-py3-none-any.whl` | PyPI | Build provenance from `release.yml`, and a PEP 740 attestation on PyPI |
| Source distribution, `mcp_whoop-0.2.0.tar.gz` | PyPI | Build provenance from `release.yml`, and a PEP 740 attestation on PyPI |
| CycloneDX SBOM, `mcp-whoop-0.2.0.cdx.json` | GitHub Release | Build provenance from `release.yml` |
| Docker image, `ghcr.io/workblock100/whoop-mcp:0.2.0` | GHCR | Build provenance from `docker-publish.yml` |
| Claude Desktop extension, `whoop-mcp-0.2.0.mcpb` | GitHub Release | None |

Build provenance is a GitHub
[artifact attestation](https://docs.github.com/en/actions/security-guides/using-artifact-attestations-to-establish-provenance-for-builds):
a SLSA v1 provenance statement, signed through Sigstore with a short-lived certificate issued for
one GitHub Actions workflow run, naming the SHA-256 digest of each file or image the run built,
this repository, the workflow and the tag. Checking it shows that what you have is what that
workflow built from that tag. It doesn't show that the code is safe.

Check it with the [GitHub CLI](https://cli.github.com/), signed in (`gh auth login`). The
downloads go to the current folder. For the image, gh reads the digest from ghcr.io and pulls
nothing; the image is public, so no `docker login` is needed. For a later release, use its
version in place of 0.2.0.

```bash
# The wheel and the source distribution, from PyPI
curl -fLO https://files.pythonhosted.org/packages/py3/m/mcp-whoop/mcp_whoop-0.2.0-py3-none-any.whl
gh attestation verify mcp_whoop-0.2.0-py3-none-any.whl \
  --repo workblock100/whoop-mcp \
  --signer-workflow workblock100/whoop-mcp/.github/workflows/release.yml \
  --source-ref refs/tags/v0.2.0

curl -fLO https://files.pythonhosted.org/packages/source/m/mcp-whoop/mcp_whoop-0.2.0.tar.gz
gh attestation verify mcp_whoop-0.2.0.tar.gz \
  --repo workblock100/whoop-mcp \
  --signer-workflow workblock100/whoop-mcp/.github/workflows/release.yml \
  --source-ref refs/tags/v0.2.0

# The SBOM, from the GitHub Release
gh release download v0.2.0 --repo workblock100/whoop-mcp --pattern '*.cdx.json'
gh attestation verify mcp-whoop-0.2.0.cdx.json \
  --repo workblock100/whoop-mcp \
  --signer-workflow workblock100/whoop-mcp/.github/workflows/release.yml \
  --source-ref refs/tags/v0.2.0

# The Docker image
gh attestation verify oci://ghcr.io/workblock100/whoop-mcp:0.2.0 \
  --repo workblock100/whoop-mcp \
  --signer-workflow workblock100/whoop-mcp/.github/workflows/docker-publish.yml \
  --source-ref refs/tags/v0.2.0
```

Each check that passes exits with status 0 and, in a terminal, prints `✓ Verification succeeded!`.
For the wheel the whole output is:

```text
Loaded digest sha256:a43266abac54bde56199569e200341dc3814bac06514b9170e3a5bc2b3f27272 for file://mcp_whoop-0.2.0-py3-none-any.whl
Loaded 1 attestation from GitHub API

The following policy criteria will be enforced:
- Predicate type must match:................ https://slsa.dev/provenance/v1
- Source Repository Owner URI must match:... https://github.com/workblock100
- Source Repository URI must match:......... https://github.com/workblock100/whoop-mcp
- Source repo ref must match:............... refs/tags/v0.2.0
- Subject Alternative Name must match regex: ^https://github\.com/workblock100/whoop-mcp/\.github/workflows/release\.yml(@(refs/.*|[0-9a-fA-F]+))?$
- OIDC Issuer must match:................... https://token.actions.githubusercontent.com

✓ Verification succeeded!

The following 1 attestation matched the policy criteria

- Attestation #1
  - Build repo:..... workblock100/whoop-mcp
  - Build workflow:. .github/workflows/release.yml@refs/tags/v0.2.0
  - Signer repo:.... workblock100/whoop-mcp
  - Signer workflow: .github/workflows/release.yml@refs/tags/v0.2.0
```

When the output isn't a terminal, as in a script, gh prints nothing on success, so go by the exit
status. A check that fails exits with a non-zero status. A file that no attestation in this
repository names, a changed one for example, stops at `✗ Loading attestations from GitHub API
failed` and `HTTP 404`.

For the image, the first line names the digest of the image index that holds the linux/amd64 and
linux/arm64 images: `Loaded digest sha256:ba5898937670ecad439f463e04209861fc435970d4063ababdbd73a83ea0337b for oci://ghcr.io/workblock100/whoop-mcp:0.2.0`.
A tag can be moved to another image later; a digest can't. To run exactly the image you checked,
use `ghcr.io/workblock100/whoop-mcp@sha256:ba5898937670ecad439f463e04209861fc435970d4063ababdbd73a83ea0337b`
in place of `ghcr.io/workblock100/whoop-mcp:0.2.0`.

What isn't attested:

- **The Claude Desktop extension.** `mcpb.yml` attaches the `.mcpb` to the release with no
  attestation, so `gh attestation verify` stops at the `HTTP 404` above. If you want files you can
  check, use the [manual setup](clients/claude-desktop.md#manual-setup), which runs the PyPI
  package, whose files are attested.
- **The GitHub Release itself.** v0.2.0 wasn't published as an immutable release, so GitHub made
  no release attestation: `gh release verify v0.2.0` answers `no attestations for tag v0.2.0`,
  and `gh release verify-asset` answers `no attestations found for tag v0.2.0`. Check the SBOM
  with `gh attestation verify` as above.
- **The MCP Registry entry**, `io.github.workblock100/whoop-mcp`. It has no attestation of its
  own; it points to the PyPI package `mcp-whoop` 0.2.0, whose files you check above.

PyPI's [PEP 740](https://peps.python.org/pep-0740/) attestation for each of the two PyPI files
records that `release.yml` in this repository uploaded it with Trusted Publishing, from the `pypi`
environment. PyPI serves it at
`https://pypi.org/integrity/mcp-whoop/0.2.0/<file name>/provenance`. The commands above don't
read it.

## What the debug logs never contain

The debug logs are off unless `WHOOP_MCP_LOG` is set to `info` or `debug`
([how to turn them on](troubleshooting.md#turn-on-debug-logs)). Even then they go to stderr
only, so in stdio mode they can't mix with the MCP messages on stdout.

The logs never contain:

- WHOOP access or refresh tokens, including `WHOOP_REFRESH_TOKEN`
- the WHOOP Client Secret
- OAuth authorization codes or the OAuth `state`
- the hosted connector secret (`MCP_SECRET`), sent in the path or a Bearer header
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
