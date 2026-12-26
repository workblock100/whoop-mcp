# Hosted mode from the Docker image

Hosted mode is the HTTPS server that claude.ai web and mobile connect to as a custom connector (see [Hosted mode](../README.md#hosted-mode-claudeai-web-and-mobile) in the README). You can run it from a ready-made image instead of building one:

```
ghcr.io/workblock100/whoop-mcp
```

The image is built for `linux/amd64` and `linux/arm64`, so the same name works on most cloud VMs, Apple silicon and 64-bit Raspberry Pi OS. Docker picks the right one. It runs only the hosted server (`python server.py`); local mode for Codex, Claude Desktop and other local clients doesn't need Docker.

This is an independent project, not affiliated with or endorsed by WHOOP, Inc.

## When the image exists

A workflow publishes the image when a version tag such as `v0.2.0` is pushed. Each release gets its version as a tag (`:0.2.0`) and moves `:latest` to it. Pre-releases get only their own tag.

Until the first release with that workflow, `docker pull` fails with "not found" or "denied". Meanwhile, build the same image from a clone with `docker build -t whoop-mcp .` and use `whoop-mcp` wherever this page says `ghcr.io/workblock100/whoop-mcp:0.2.0`.

A build from the same commit gets the same base image and the same Python packages: the Dockerfile pins `python:3.15-slim` by digest, and pip installs only wheels whose versions and SHA-256 hashes are in [`requirements-lock.txt`](../requirements-lock.txt), dependencies of dependencies included. Dependabot proposes new digests and versions as pull requests.

Pin a version tag for a server you rely on, so it changes only when you choose.

## What you need

- A machine with Docker that the internet can reach on ports 80 and 443, and a domain name whose DNS points at it. This page uses `whoop.example.com`; replace it with yours. claude.ai connects to remote servers only over HTTPS on port 443.
- A WHOOP developer app, created as in step 1 of the [Quickstart](../README.md#1-create-your-whoop-developer-app), with the redirect URL `https://whoop.example.com/auth/callback` instead of the localhost one.

## 1. Write the settings file

The server reads these environment variables:

| Variable | Required | Meaning |
|---|---|---|
| `WHOOP_CLIENT_ID` | yes | Your WHOOP app's Client ID |
| `WHOOP_CLIENT_SECRET` | yes | Your WHOOP app's Client Secret |
| `PUBLIC_URL` | yes | The public HTTPS address, no trailing slash: `https://whoop.example.com`. The server tells WHOOP to send you back to `PUBLIC_URL/auth/callback`, so it must match your app's redirect URL exactly. The server refuses an `http://` address unless its host is `localhost`, `127.0.0.1` or `[::1]` |
| `MCP_SECRET` | yes | A random string of at least 24 characters, using only URL-safe characters. It protects `/auth` and, in the default path mode, becomes part of the connector URL. The server refuses one with fewer than 8 different characters, such as a typed placeholder |
| `MCP_AUTH_MODE` | no | The steps below use `path`. When building from `main`, use `bearer` with a [compatible client](clients/claude-ai.md) to keep the key out of URL logs. Version 0.2.1 only supports path mode. |
| `TOKEN_STORE_PATH` | no | Where WHOOP tokens are saved. The image sets `/data/tokens.json`; keep it inside the volume. The server stops at start if it can't save a file in that folder |
| `WHOOP_REFRESH_TOKEN` | no | A refresh token from an earlier sign-in, used only while the token file holds none, so a fresh volume can skip `/auth` |
| `EXTRA_ALLOWED_HOSTS` | no | Other host names the connector URL is reached at, comma-separated, such as a second domain: `whoop.example.org,whoop-mcp.internal`. A name matches on any port; `name:8080` matches that port only. See [step 3](#3-put-it-behind-https) |
| `EXTRA_ALLOWED_ORIGINS` | no | Origins of other web clients that may send requests, comma-separated, each `https://` or `http://`, a host and an optional port, with no path: `https://app.example.org,http://localhost:3000`. `PUBLIC_URL`'s origin and claude.ai's (`https://claude.ai`) are always allowed. A request whose `Origin` header names any other gets 403. See [step 3](#3-put-it-behind-https) |
| `CLIENT_IP_HEADER` | no | The header your HTTPS proxy puts the client's address in, so the limit on attempts at the connector secret counts each client on its own: `X-Forwarded-For` behind Caddy or nginx as in [step 3](#3-put-it-behind-https), `CF-Connecting-IP` behind a Cloudflare tunnel. Empty, every request counts against the address it came from, here the proxy's |
| `HOST` | no | Address the server binds inside the container. Default `0.0.0.0` |
| `PORT` | no | Port the server listens on inside the container. Default `8080` |

Make a secret:

```bash
openssl rand -hex 32
# or: python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

Put the settings in a file, say `whoop-mcp.env`. Docker reads each line as `NAME=value` and keeps quotes as part of the value, so write no quotes:

```
WHOOP_CLIENT_ID=your-client-id
WHOOP_CLIENT_SECRET=your-client-secret
PUBLIC_URL=https://whoop.example.com
MCP_SECRET=paste-the-random-string-here
CLIENT_IP_HEADER=X-Forwarded-For
```

The file holds two secrets, so make it readable only by you: `chmod 600 whoop-mcp.env`.

## 2. Run the container

```bash
docker run -d --name whoop-mcp --restart unless-stopped \
  --env-file whoop-mcp.env \
  -v whoop-mcp-data:/data \
  -p 127.0.0.1:8080:8080 \
  ghcr.io/workblock100/whoop-mcp:0.2.0
```

- `-v whoop-mcp-data:/data` keeps the token file in a named volume, so WHOOP stays connected across restarts and upgrades. Mount a whole directory at `/data`, not the single `tokens.json` file: the server replaces the file atomically by writing a new one beside it.
- `-p 127.0.0.1:8080:8080` publishes the plain-HTTP port to this machine only. The HTTPS proxy in the next step is what the internet sees. If you change `PORT`, change the second number to match.

Check it started:

```bash
curl -s http://127.0.0.1:8080/health   # {"ok":true}
docker logs whoop-mcp                   # a missing or bad setting is named here
```

The image also has a Docker health check that requests `/health` inside the container every 30 seconds, so `docker ps` shows the container as `healthy` once the server answers, or `unhealthy` if it stops answering. Docker only reports this: `--restart unless-stopped` restarts the container when it exits, not when it is unhealthy.

### Who the server runs as

The server runs as the user `whoop`, user and group ID 10001, not as root. The container starts as root only to make `/data` and the token file in it that user's, because a volume can be mounted there owned by root: a host folder Docker created, a Fly.io volume, or a volume written by an older image that ran the server as root. [`docker-entrypoint.sh`](../docker-entrypoint.sh) then drops root for good, so the server has no root user or group ID and no capabilities, and can't gain any.

- **A host folder instead of a named volume** (`-v /srv/whoop-mcp:/data`): the first start makes the folder and its `tokens.json` and `tokens.json.lock` owned by 10001:10001 on the host. Other files in it are left alone.
- **To keep a host folder yours,** add `--user "$(id -u):$(id -g)"`. The entrypoint then changes nothing and the server runs with your IDs, so it can write only to a folder you can. A new named volume starts as a copy of the image's `/data`, which belongs to 10001, so use a host folder with this option.

## 3. Put it behind HTTPS

Serve HTTPS on port 443 and pass the request path and `Host` header unchanged. Path mode requires private paths. In bearer mode forward the `Authorization` header unchanged and keep it out of logs.

The MCP endpoint answers only requests whose `Host` header is `PUBLIC_URL`'s host, on any port, or a name in `EXTRA_ALLOWED_HOSTS`. Anything else gets `421 Invalid Host header`, so a web page that points its own domain at your server (DNS rebinding) can't use the connector. `/health` and the sign-in pages answer any host, so health checks that ask `127.0.0.1` or an internal name keep working. If the connector gets 421 through your proxy, make the proxy pass the client's `Host` through, or add the name it sends to `EXTRA_ALLOWED_HOSTS`.

Browsers add an `Origin` header to what a web page sends. The server answers such a request only if that origin is `PUBLIC_URL`'s (`https://whoop.example.com`), claude.ai's (`https://claude.ai`) or one in `EXTRA_ALLOWED_ORIGINS`; anything else gets `403 Invalid Origin header` on every path but `/health` and `/auth/callback`. That is the check the MCP spec requires of a Streamable HTTP server, against the same DNS rebinding. Requests without `Origin` are answered as before: MCP clients that run as programs, `curl`, and your browser opening `/auth`. Any other MCP client that runs as a web page and connects straight to the server sends its page's origin, so list that origin in `EXTRA_ALLOWED_ORIGINS`.

Anthropic's connector docs warn that a strict `Origin` check can make Claude's connections fail, but don't say which `Origin`, if any, Claude's requests carry. `https://claude.ai` is the value developers of other MCP servers report, so the server allows it without any setting. If claude.ai still can't connect, start the server with `WHOOP_MCP_LOG=info`: each refused request logs a line starting `origin: refused` that names the origin to add to `EXTRA_ALLOWED_ORIGINS`.

The server also slows down guessing the connector secret. Each secret entered at `/auth` and each incorrect key sent in the configured path or header counts as an attempt. After 20 attempts from one client address within 15 minutes, that address gets `429 Too Many Requests`, with a `Retry-After` header, on every path but `/health` and `/auth/callback` until the 15 minutes are up. The server reads the client's address from the header named in `CLIENT_IP_HEADER`, which must be one your proxy sets. Without it, every request seems to come from the proxy, so someone guessing at your URL would lock you out too. The counts are kept in memory, so a restart clears them.

With [Caddy](https://caddyserver.com/) installed on the same machine, this whole `Caddyfile` is enough:

```
whoop.example.com {
	reverse_proxy 127.0.0.1:8080
}
```

Caddy gets and renews the certificate itself once the domain's A/AAAA records point at the machine and ports 80 and 443 are open. It writes no access log unless you add a `log` directive, so leave that out. It passes the `Host` header and streamed responses straight through. It sets `X-Forwarded-For` to the client's address itself and, unless you configure `trusted_proxies`, ignores any value the client sends, so `CLIENT_IP_HEADER=X-Forwarded-For` works as it is.

With nginx, add `proxy_set_header Host $host;`, since nginx otherwise sends the upstream address (`127.0.0.1:8080`) as the host. Add `proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;` too: it adds the client's address at the end of the header, which is the entry the server reads. Without it nginx passes on whatever the client sent, and a client could name a new address for each guess. Turn off `proxy_buffering` for this site so streamed responses aren't held back, and keep the path out of its access log.

Then check from anywhere: `curl -s https://whoop.example.com/health`.

## 4. Connect WHOOP

Open `https://whoop.example.com/auth`, enter your `MCP_SECRET`, and approve access on WHOOP's page. You should see "Connected." The tokens are now in the volume. Do this again only if WHOOP access is revoked or the volume is deleted.

## 5. Add it in claude.ai

If you built from source with `MCP_AUTH_MODE=bearer`, use `https://whoop.example.com/mcp` and follow the [API key instructions](clients/claude-ai.md). The steps below apply only to the default path mode.

```
https://whoop.example.com/<MCP_SECRET>/mcp
```

In claude.ai, go to **Customize** > **Connectors**, click **+ Add**, then **Add custom connector**, paste the full URL, choose **No sign-in**, and click **Add**. [docs/clients/claude-ai.md](clients/claude-ai.md) has the steps for each plan and how to turn the connector on in a chat.

Treat the connector URL as a password: anyone holding it can read the linked account's WHOOP data. Keep it out of screenshots, logs and issues.

## Upgrade, rotate, remove

- **Upgrade:** `docker pull` the new version tag, `docker rm -f whoop-mcp`, then run step 2 again with the new tag. The volume keeps WHOOP connected, also when an older image that ran the server as root wrote its token file.
- **Rotate the secret:** put a new `MCP_SECRET` in the settings file, recreate the container as above, then remove the connector in claude.ai and add it again with the new URL.
- **Remove everything:** `docker rm -f whoop-mcp && docker volume rm whoop-mcp-data` deletes the server and its tokens. Revoke the app's access in WHOOP too if you like.

Sources: [Working with the Container registry](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry) (GitHub Docs), [Start containers automatically](https://docs.docker.com/engine/containers/start-containers-automatically/) (Docker docs), [Secure installs](https://pip.pypa.io/en/stable/topics/secure-installs/) (pip docs), [Automatic HTTPS](https://caddyserver.com/docs/automatic-https), [log directive](https://caddyserver.com/docs/caddyfile/directives/log) and [reverse_proxy directive](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy) (Caddy docs), [proxy_set_header](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_set_header) (nginx docs), checked Dec 2026.
