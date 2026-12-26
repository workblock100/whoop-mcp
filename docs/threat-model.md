# Threat model

What whoop-mcp protects, where an attacker could get in, what the code does about it today, and what is left. It covers both modes: local (stdio) and hosted (Streamable HTTP with a connector key). For how to report a problem, see the [security policy](security.md).

whoop-mcp is an independent project, not affiliated with or endorsed by WHOOP, Inc.

References are `file:line` on `main` at commit `b3a8bbf` (2026-12-09). Lines move as the code changes; the function names next to them don't. Every mitigation named here is in the code or CI today. Missing ones are under [Known gaps](#known-gaps).

## Assets

| Asset | Where it lives | Why it matters |
|---|---|---|
| WHOOP refresh token and access token | `tokens.json`: in local mode under the config folder (`config.py:16-35`), in hosted mode at `TOKEN_STORE_PATH` (`/data/tokens.json` in Docker and Fly.io). Hosted mode can also start from `WHOOP_REFRESH_TOKEN` in the environment (`hosted.py:219`). | Read access to the linked WHOOP account for as long as the refresh token keeps rotating. |
| WHOOP client secret (with the client ID) | Local: `credentials.json` next to the tokens, or `WHOOP_CLIENT_ID` and `WHOOP_CLIENT_SECRET` in the environment (`config.py:92-117`). Hosted: the environment or `.env` (`hosted.py:196-205`). | Needed to redeem an authorization code or a refresh token (`client.py:222-233`, `client.py:303-313`). |
| Connector secret (`MCP_SECRET`, hosted only) | The environment. The password for `/auth` and the key sent in the path or the Authorization header. | Anyone holding it can call every tool and can start a new WHOOP sign-in. |
| Health data | WHOOP's records, fetched per tool call, held in memory, returned to the MCP client. The server writes nothing to disk but `tokens.json`, `credentials.json` and the lock file (`config.py:46`, `client.py:129`, `client.py:173`). | Recovery, HRV, sleep, heart rate, body measurements and profile details. |
| Authorization code and OAuth `state` | In flight during a sign-in only. | A code plus the client secret yields tokens. |

## Trust boundaries

1. **MCP client to server.** Local: the client launches `whoop-mcp` as a child process under the same OS user, so the server trusts it as much as the user does. Hosted clients send the connector secret over HTTPS in the path or a Bearer header.
2. **Server to WHOOP.** HTTPS to the fixed host `api.prod.whoop.com` (`client.py:33-35`).
3. **Server to the file system.** The token and credential files against other local users and other processes.
4. **Browser to the sign-in endpoints.** The short-lived localhost listener (local) and `/auth` and `/auth/callback` (hosted).
5. **Tool results to the model.** Text that came from WHOOP lands in the model's context.
6. **Build and release.** Dependencies from PyPI, GitHub Actions, and publishing to PyPI, GHCR and the MCP Registry.

## Entry points

| Entry point | Mode | What it takes before acting | Code |
|---|---|---|---|
| MCP over stdio | Local | Nothing: the parent process owns the pipes | `cli.py:68-80` |
| `/<MCP_SECRET>/mcp` (POST, GET, DELETE) | Hosted, path mode only | The secret path, no `Origin` header or an allowed one, a `Host` header naming `PUBLIC_URL`'s host or an `EXTRA_ALLOWED_HOSTS` entry, then a live `Mcp-Session-Id` from `initialize` | `hosted.py:168`, `hosted.py:186`, `host_patterns`, `_CheckOrigin` |
| `/mcp` (POST, GET, DELETE) | Hosted, bearer mode only | A single valid Bearer header on every request with the same Host, Origin and session requirements | `_BearerMCP`, `test_hosted_bearer.py` |
| `GET /`, `GET /auth` | Hosted | No `Origin` header or an allowed one; a static form | `hosted.py:89-90`, `_CheckOrigin` |
| `POST /auth` | Hosted | No `Origin` header or an allowed one, then the connector secret in the form body | `hosted.py:92-124`, `_CheckOrigin` |
| `GET /auth/callback` | Hosted | A live `state` that matches this browser's cookie | `hosted.py:126-163` |
| `GET /health` | Hosted | Nothing; returns `{"ok": true}` | `hosted.py:165-166` |
| `http://localhost:<port>/callback` during `whoop-mcp auth` | Local | This sign-in's `state` | `local_auth.py:63-161` |
| Settings and files read at start | Both | Write access to the environment, `.env` or the config folder | `config.py:82-111`, `hosted.py:192-220` |

## Threats

<a id="1-a-stolen-connector-url-hosted"></a>

### 1. A stolen connector key (hosted)

What the code does today:

- Bearer mode keeps the key out of request paths. It refuses missing, duplicate or incorrect credentials before handing a request to the SDK. A proxy that records Authorization headers can still expose it.
- In path mode the MCP app is mounted only under `/{MCP_SECRET}`. Wrong, shortened, lengthened, case-swapped and prefixed paths get 404 without touching WHOOP (`test_hosted_e2e.py:508`).
- `app_from_env` refuses a secret shorter than 24 characters or holding `{` or `}`, which Starlette would read as a path wildcard (`hosted.py:208-212`, `hosted.py:61-64`, `test_hosted_hardening.py:88-102`), and one with fewer than 8 different characters, such as a typed placeholder (`MIN_SECRET_CHARACTERS`, `test_a_hand_typed_secret_is_refused`).
- The MCP endpoint answers only a `Host` header naming `PUBLIC_URL`'s host, on any port, or an `EXTRA_ALLOWED_HOSTS` entry, through the MCP SDK's `TransportSecuritySettings`; anything else gets 421. A web page that points its own domain at the server (DNS rebinding) is refused without reaching a tool (`host_patterns`, `HostHeaderTests` in `test_hosted_e2e.py`). `/health` and the sign-in pages answer any host, for platform health checks and proxies.
- A request with an `Origin` header, which browsers add to what a web page sends, is answered only if that origin is `PUBLIC_URL`'s, `https://claude.ai` or an `EXTRA_ALLOWED_ORIGINS` entry, compared as scheme, host and port. `https://claude.ai` is allowed without any setting because hosted mode is for claude.ai connectors; allowing Anthropic's own origin doesn't weaken the DNS-rebinding protection, which is about pages on origins an attacker controls (`CLAUDE_ORIGINS`). Any other, `null` and an empty value included, gets 403 `Invalid Origin header` on every path but `/health` and `/auth/callback`. The check runs before the routes, so the answer is the same for the connector URL and a wrong one. A request without `Origin` doesn't come from a web page and is answered as before. This is what the MCP spec asks of a Streamable HTTP server: it "MUST validate the `Origin` header on all incoming connections to prevent DNS rebinding attacks", and "If the `Origin` header is present and invalid, servers MUST respond with HTTP 403 Forbidden" ([Transports, Security Warning](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports#security-warning), revision 2025-11-25, the newest the server speaks; the same words are in [revision 2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http)). The setup page sends `Referrer-Policy: same-origin`, because under `no-referrer` browsers send its form with `Origin: null` (`_CheckOrigin`, `origin_of`, `OriginHeaderTests` in `test_hosted_e2e.py`).
- `POST /auth` compares the secret with `secrets.compare_digest` (`hosted.py:95-97`). The form uses a password field (`hosted.py:46`).
- Guessing the secret is slowed down. Each `POST /auth`, incorrect secret path in path mode or rejected key in bearer mode counts as an attempt. After 20 from one client address within 15 minutes, that address gets 429 with `Retry-After` on every path but `/health` and `/auth/callback`, the right connector URL included, until the 15 minutes are up. Attempts are counted before the request is handled, so a burst of parallel requests can't get past the check before any is counted. An IPv6 client counts as its /64, and at most 10,000 addresses are tracked: past that, the one whose window ends first is forgotten (`AttemptLimiter`, `_LimitAttempts`, `test_hosted_limits.py`).
- The client address is the connection's, or the one in a header the deployment names in `CLIENT_IP_HEADER`: `Fly-Client-IP` (used without the setting when `FLY_APP_NAME` shows the server runs on Fly.io), `CF-Connecting-IP` (set by `start.sh` for its tunnel) or the last `X-Forwarded-For` entry, the one Caddy or nginx adds. A header the deployment didn't name is ignored, so a client can't choose the address it is counted against (`client_address`).
- `app_from_env` refuses an `http://` `PUBLIC_URL` unless its host is `localhost`, `127.0.0.1` or `[::1]`, so outside local development the secret, the WHOOP code and the state cookie cross the network only over HTTPS (`LOCAL_HOSTS`, `test_hosted_limits.py`).
- uvicorn's access log is off, so the path isn't logged by the app (`hosted.py:232`). [Hosted mode from the Docker image](hosted-docker.md) tells you to keep full paths out of the proxy's log too.
- Setup pages send `Cache-Control: no-store` and `Referrer-Policy: no-referrer` (`hosted.py:28-33`); the page with the form sends `same-origin`, which also keeps the `Referer` from other sites (`SETUP_PAGE_HEADERS`).
- The connector gives tool results, never the tokens or the client secret: a test walks sign-in, refreshes, rejected tokens and failed refreshes and finds none of them in any response or log record (`test_hosted_e2e.py:724-748`).

Residual risk: whoever holds the connector key reads all linked data and can re-link the server to another WHOOP account through `/auth` until you rotate `MCP_SECRET`; there is no per-client login, expiry or revocation short of that. The attempt limit is kept in memory, per instance, and a restart clears it. It slows down each address, not an attacker with many. Behind a proxy with `CLIENT_IP_HEADER` unset, every client counts as the proxy, so someone guessing can lock the owner out for 15 minutes; with it set to a header the proxy doesn't overwrite, or on a server also reachable around the proxy, a client can name a new address for each guess. The `Origin` check stops web pages, not programs, which can send any header or none, so against them the connector key stays the gate. Anthropic's connector docs warn that a strict `Origin` check can make Claude's connections fail without saying which `Origin` Claude's requests carry. The server allows `https://claude.ai`, the value developers of other MCP servers report; if Claude's requests ever carry another, an owner would have to list it in `EXTRA_ALLOWED_ORIGINS` ([Hosted mode from the Docker image](hosted-docker.md#3-put-it-behind-https)).

### 2. The token file read by another local user

What the code does today:

- `write_private_json` creates the file through `mkstemp` (new, randomly named, `O_EXCL`, mode 0600), sets an owner-and-SYSTEM-only access list on Windows before writing, flushes and `fsync`s, then renames it over the target (`config.py:63-79`, `config.py:120-170`). A symlink at the target is replaced, not written through (`test_signin_hardening.py:137-146`).
- A folder it creates is 0700, and the whoop-mcp config folder is tightened to 0700 even if it exists (`config.py:55-62`, `test_signin_hardening.py:112-130`).
- `credentials.json` uses the same writer (`config.py:114-117`). The client secret prompt doesn't echo (`cli.py:100-102`).
- The refresh lock file holds no tokens; on POSIX it is opened with `O_NOFOLLOW` and mode 0600 (`client.py:171-173`).
- An existing `tokens.json` or `credentials.json` that group or others can open (copied in, restored from a backup, unzipped) is checked the first time it is loaded, in local and hosted mode: on POSIX one you own is set to 0600, and one you don't own or can't change gets a warning with the `chmod` to run; on Windows the access list is read, one you own is reset to your account and SYSTEM, and one you don't own gets a warning with the `icacls` command to run. Both go to stderr, never to stdout, the MCP channel. `whoop-mcp doctor` reports both files, and `doctor --json` as `tokens_file` and `credentials_file` (`config.py` `ensure_private`, called from `saved_credentials` and from `TokenStore` in `client.py`; `test_config_safety.py`).
- A relative `WHOOP_MCP_HOME`, `XDG_CONFIG_HOME` or `APPDATA` is ignored, as the [XDG Base Directory spec](https://specifications.freedesktop.org/basedir/latest/) says for its variables, so the config folder can't end up in whatever folder the MCP client starts the server in. (A relative `TOKEN_STORE_PATH` is still used as given, as hosted local development does.) The variable is named once on stderr and in `doctor --json` as `ignored_settings` (`config.py` `_resolve_config_dir`; `test_config_safety.py`).
- `.gitignore` lists `.env`, `tokens.json` and `credentials.json`; the Docker image copies only `requirements-lock.txt`, `whoop_mcp`, `server.py` and `docker-entrypoint.sh` (`Dockerfile`, `.dockerignore`).

Residual risk: root or an administrator, and any process running as the same user (every MCP client included), can read the plaintext tokens and client secret; if `WHOOP_MCP_HOME` or `TOKEN_STORE_PATH` points into a folder that other users can write to, they can't read the file but can delete or replace it.

### 3. A malicious MCP client, or prompt injection through tool results

What the code does today:

- Every tool is read-only and annotated so (`tools.py:43`, `test_tools_and_stdio.py:87`). The sign-in asks WHOOP for read scopes plus `offline` only (`client.py:47-55`), so a hijacked model can't change WHOOP data through this server.
- Every tool's WHOOP call is a GET to `api.prod.whoop.com`. A path that doesn't start with `/` is refused, so the bearer token can't be steered to another host (`client.py:335-339`, `test_token_rotation.py:212`).
- Numeric arguments are bounded before any WHOOP call. `limit` is clamped to 1..25 (`client.py:391`). A summary tool's `days`, `nights`, `baseline_days` or `weeks` outside its range (up to 90, or 26 weeks), or a list tool's `days` below 1, is refused with an error that names the tool, the argument and the range (`_check_range`, `tools.py:58-72`).
- IDs are checked before they go into a URL path. `sleep_id` and `workout_id` must be UUIDs and `cycle_id` a whole number from 1 to 2^63-1, WHOOP's v2 formats; anything else gets an error that names the argument and shows at most 40 characters of what was sent, and no request is made (`_check_uuid` and `_check_cycle_id` in `tools.py`). As a second line, `WhoopClient.request` sends only paths made of `/`-separated segments of letters, digits and `-._~` with no `.` or `..` segment, so `?`, `#`, `%` and traversal can't reach the URL (`client.py`). Tests: `test_id_validation.py`.
- Tool descriptions and server instructions are fixed strings in the code (`tools.py:30-41`), not text from WHOOP.
- WHOOP error text that reaches a tool result is cut to 300 printable characters with tokens and the client secret blanked out (`client.py:62-85`, `test_token_rotation.py:171`).
- In local mode the client already runs as you and could read `tokens.json` itself; the server adds no boundary there and doesn't try to.

Free text in results (profile name and email, `sport_name`, the `by_sport` keys of `get_trends` at `summary.py:117-121`, WHOOP error messages) comes from WHOOP or from the account owner and is returned as data.

Residual risk: the server can't stop a model from passing health data to other tools the same client has (web, mail, files), so the client's tool approvals are the control there.

### 4. CSRF on the OAuth callback

Hosted (`hosted.py`):

- Starting a sign-in takes the connector secret (`hosted.py:92-102`), so a cross-site form can't link an attacker's WHOOP account.
- `state` is `secrets.token_urlsafe(16)`, kept in memory for 600 s and removed on first use (`hosted.py:26`, `104-109`, `129`).
- The state is also set in a `__Host-` cookie that is `Secure`, `HttpOnly`, `SameSite=Lax` and `Path=/` (`hosted.py:68-72`, `115-123`). Only a local-development `PUBLIC_URL` may be `http://`, and only then is the cookie neither `Secure` nor `__Host-`. The callback needs a code and a cookie that matches the state, compared in constant time (`hosted.py:130-132`, `145`). A stray or forged callback leaves a running sign-in's cookie alone (`hosted.py:134-143`).
- Callback pages are fixed text and echo nothing from the query. Setup pages can't be framed (`X-Frame-Options: DENY`, `hosted.py:28-33`).
- Tests: another browser's callback is refused (`test_hosted_hardening.py:63`), a state works once (`:71`), missing, forged, truncated and reused states are refused without a token request (`test_hosted_e2e.py:435`), and the cookie attributes are checked (`test_hosted_hardening.py:55`).

Local (`local_auth.py`, `cli.py`):

- `state` is `secrets.token_urlsafe(16)` (`cli.py:112`). The listener binds `127.0.0.1` only and accepts only an `http://localhost` or `http://127.0.0.1` redirect URI (`local_auth.py:48-55`).
- A request with a missing or wrong state gets a 400 page and doesn't end the wait; the first matching reply wins and later ones get 409 (`local_auth.py:93-106`, `test_signin_hardening.py:65-91`).
- The listener is up before the browser opens, so a busy port fails before anyone is sent to WHOOP; on Windows it binds the port exclusively (`local_auth.py:32-45`, `137-148`, `test_local_auth.py:60`, `73`).
- Pages are HTML-escaped and WHOOP's `error` value is cut to printable ASCII before it reaches the terminal (`local_auth.py:58-60`, `125`, `test_signin_hardening.py:93`).

The authorize URL carries no PKCE challenge (`client.py:396-404`); redeeming a code takes the client secret (`client.py:222-233`).

Residual risk: a code intercepted on loopback or in a browser history is useless without the client secret, and anyone who already has the connector secret can start their own hosted sign-in.

### 5. Token refresh races

WHOOP rotates the refresh token on every refresh, and of two simultaneous refreshes with the same token the second fails ([WHOOP's OAuth docs](https://developer.whoop.com/docs/developing/oauth/)).

What the code does today:

- In one process, all callers share one refresh task and wait on it through `asyncio.shield`, so a cancelled tool call still saves the new token (`client.py:267-279`, `test_token_rotation.py:86`, `test_hosted_e2e.py:666`).
- Across processes, the file is the source of truth: the store re-reads it whenever its mtime, size or inode changes (`client.py:104-126`). A refresh holds a lock on `tokens.json.lock` (`flock` on POSIX, `msvcrt.locking` on Windows), then re-reads and uses another process's fresh token if there is one (`client.py:161-193`, `292-297`, `test_token_rotation.py:111`, `152`). `test_windows_lock.py` runs two processes that refresh at once, on Windows and macOS in CI too, and checks they send one refresh request.
- A 401 drops the access token only if no newer one has replaced it (`client.py:146-152`, `349-352`, `test_token_rotation.py:128`). A refresh reply without a refresh token keeps the current one (`client.py:255-265`).
- New tokens are written at once, `fsync`ed and renamed into place (`config.py:74-77`). A stored rotated token wins over a stale `WHOOP_REFRESH_TOKEN` after a restart (`client.py:299`, `test_hosted_e2e.py:651`).
- `whoop-mcp logout` waits for the refresh lock before deleting tokens (`cli.py:213-274`).

Residual risk: on a file system that can't lock files, after the 45 s lock timeout (`client.py:45`, `180-190`), or with two hosted instances on separate volumes, two refreshes can still race and one tool call fails; a crash between WHOOP's reply and the write loses the rotated token and needs a new sign-in.

### 6. Supply chain through dependencies and CI

What the repository does today:

- Direct dependencies are pinned to exact versions in `requirements.txt`, which CI and the release build (`release.yml:26`) install. An install of the package itself (`uvx mcp-whoop`) resolves the ranges in `pyproject.toml:26-34` instead.
- The Docker image installs `requirements-lock.txt`: every package, dependencies of dependencies included, at an exact version with the SHA-256 hashes of its files, through `pip install --require-hashes --only-binary=:all:`. A file that doesn't match its hash fails the build, and no package's build code runs. The base image is `python:3.15-slim` pinned by digest (`Dockerfile`). The Docker workflow checks that the lock file has the versions `requirements.txt` pins (`docker-publish.yml`).
- Dependabot proposes pip updates (both files) and Docker updates weekly, and Actions updates monthly (`.github/dependabot.yml`).
- `pip-audit -r requirements.txt` runs on pushes to `main`, on pull requests and weekly (`tests.yml:3-8`, `101-110`). CodeQL and OpenSSF Scorecard run on pushes to `main` and weekly (`codeql.yml`, `scorecard.yml`).
- Workflows default to `contents: read`. Write access is granted per job only where something is published: `packages: write` (`docker-publish.yml:65-67`), `id-token: write` for PyPI Trusted Publishing in the `pypi` environment and for the MCP Registry (`release.yml:48-53`, `66-71`), `contents: write` for the bundle on a release (`mcpb.yml:55-56`), `pages: write` (`docs.yml:52-54`), plus `security-events: write` where CodeQL and Scorecard upload results to code scanning (`codeql.yml`, `scorecard.yml`). No PyPI token is stored. No workflow uses `pull_request_target`, so code from a fork's pull request runs without secrets. Every checkout sets `persist-credentials: false`, so the job's token isn't left in the git configuration for later steps, a pull request's code included.
- Every workflow and the composite action pin each action to a full commit SHA, with its release in a comment (`# v7.0.1`). Dependabot's `github-actions` entry covers `.github/workflows` and `.github/actions` and moves the SHA and the comment together. The `mcp-publisher` binary is a pinned release whose Sigstore bundle is verified against the registry's own release workflow (`.github/actions/setup-mcp-publisher/action.yml`).
- Before anything is published, the release checks that the tag matches every version in the repository (`release.yml`, `docker-publish.yml`, `.github/scripts/check_release_metadata.py`).

Residual risk: a malicious release of a transitive dependency or of any dependency within the `pyproject.toml` ranges is picked up by the next CI run or package install, before Dependabot, `pip-audit` or Scorecard can flag it. A new package version or base image reaches the Docker image, and a new release of an action reaches CI, only when a commit moves its pin, normally in a Dependabot pull request, so each is only as safe as that pull request's review. The image's `apt-get` step still installs whatever `ca-certificates` Debian has at build time.

## Known gaps

None open.

Fixed since this page was first written: an MCP endpoint that ignored the `Origin` header (it is now checked on every path but `/health` and `/auth/callback`; see [threat 1](#1-a-stolen-connector-key-hosted)), IDs that went into the request path unchecked (the four by-id tools now check them, and `WhoopClient.request` refuses unsafe paths; see [threat 3](#3-a-malicious-mcp-client-or-prompt-injection-through-tool-results)), no refresh lock on Windows, a hosted listener that answered any `Host`, no check of an existing token file's permissions in local mode, workflow actions pinned by tag, an `http://` `PUBLIC_URL` accepted for any host, nothing slowing down guesses at the connector secret, `start.sh` running the server on every interface, a container that ran the server as root (it now runs as the user `whoop`; `docker-entrypoint.sh` gives that user `/data` and drops root), and an image build that resolved dependencies of dependencies and the base image at build time (see [threat 6](#6-supply-chain-through-dependencies-and-ci)), and existing token and credential files checked only in local mode and only on POSIX (`TokenStore` now checks its file in both modes, and on Windows whoop-mcp compares the file's access list).
