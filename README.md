# YouTube Link Cleaner

[![Container image](https://github.com/yasuoiwakura/discord-matrix-link-cleaner/actions/workflows/docker.yml/badge.svg)](https://github.com/yasuoiwakura/discord-matrix-link-cleaner/actions/workflows/docker.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](pyproject.toml)
[![Discord: tested](https://img.shields.io/badge/Discord-tested-5865F2?logo=discord&logoColor=white)](#platform-status)
[![Matrix: planned](https://img.shields.io/badge/Matrix-planned-000000?logo=matrix&logoColor=white)](#platform-status)

A stateless container that removes YouTube tracking parameters from links
posted in Discord and replies with the clean URL. One container, one job: no
database, no YouTube API and no persisted message content.

> **Status:** Discord is implemented and tested. The Matrix adapter is
> **planned/preview**: the code exists, but it has not been validated against a
> real homeserver yet. See [Platform status](#platform-status).

![A Discord user posts a YouTube Shorts link with an `si` tracking parameter; the bot replies with the cleaned URL](docs/img/discord_youtube_cleaned.png)

## The problem

The YouTube share button produces links like this:

```text
https://www.youtube.com/shorts/93yh7RFkVPY?is=hrcCk7nR6bLU
```

`is` / `si`, `feature=share`, `utm_*` and similar parameters are tracking noise.
They make messages harder to read, leak where a link was shared, and break when
someone copies only part of the URL. Cleaning them by hand is tedious and
inconsistent.

A bot cannot simply edit the message away: **Discord and Matrix only allow the
original author to edit a message**. Deletion and reposting are possible with
elevated permissions, but they are destructive. The reliable, non-destructive
fix is a single reply with the cleaned link.

## The fix (KISS)

**Parse, allow-list, reply.** That is the whole product.

1. Find URLs in the message whose host is exactly on the allow-list.
2. Keep only query parameters that change what is played; drop everything else.
3. Reply once with the cleaned link(s). Leave the original message untouched.

The cleaner is deterministic and stateless. It never calls the YouTube API,
never guesses at shorteners, and never stores message content. URLs that are not
clearly supported YouTube URLs stay byte-for-byte unchanged.

| Kept | Dropped |
| --- | --- |
| `v`, `list`, `index`, `t`, `start`, `listType` | `si`, `is`, `feature`, `utm_*` and every other parameter |

An allow-list is deliberate: tracking parameters come and go, while playback
parameters are stable. A block-list would need constant maintenance and would
still miss the next `?wtf=...` that a platform invents.

## Platform status

| Platform | Status | Notes |
| --- | --- | --- |
| **Discord** | ✅ Tested | Default action is `reply`. `repost` and `off` are available. |
| **Matrix** | 🚧 Planned / preview | Adapter and unit tests exist, but no end-to-end run against a real homeserver has happened. E2EE is not supported. Do not treat it as production-ready. |

Roadmap:

- [x] Stateless URL cleaner with allow-listed parameters
- [x] Discord adapter and reply/repost/off actions
- [x] Container image, CI, GHCR publishing and GitOps deploy branch
- [x] Kubernetes manifests with probes, resource limits and hardening
- [ ] Matrix adapter validated against a real homeserver (planned)

## What it does

```text
https://www.youtube.com/watch?v=ABC123&utm_source=discord&si=XYZ987&feature=shared
-> https://www.youtube.com/watch?v=ABC123

https://youtu.be/ABC123?si=XYZ987
-> https://youtu.be/ABC123
```

Supported hosts are exact matches only:

- `youtube.com`, `www.youtube.com`, `m.youtube.com`, `music.youtube.com`
- `youtube-nocookie.com`, `www.youtube-nocookie.com`
- `youtu.be` (one path segment)

Supported content paths are `/watch`, `/playlist`, `/shorts/<id>`,
`/embed/<id>`, `/live/<id>` and `/clip/<id>`. Unknown YouTube paths and all
non-YouTube URLs are left untouched. Multiple links per message are supported.

Replies are a newline-separated bullet list of cleaned links with an optional
header line controlled by `REPLY_HEADER`. Leave it empty to show only the links,
or set a custom line such as `REPLY_HEADER=f*ck tracking 😊`.

The cleaner keeps the original parameter order and leaves already-clean URLs
byte-for-byte unchanged. Fragments such as `#t=30` are preserved. Look-alike
hosts, userinfo tricks, non-standard ports, malformed URLs and other URL
schemes are rejected without raising an exception.

### What happens to a message

Neither platform lets a bot edit a message written by someone else, so the
adapters implement a configurable fallback:

| Action | Discord | Matrix | Default |
| --- | --- | --- | --- |
| `reply` | Replies with the cleaned link(s), no ping | Replies with the cleaned link(s) | yes |
| `repost` | Posts a cleaned copy, then deletes the original (needs `Manage Messages`) | Posts a cleaned copy, then redacts the original (needs a moderator power level) | no |
| `off` | Detect and log only (IDs, no content) | Detect and log only (IDs, no content) | no |

`repost` is destructive: it changes authorship, can lose attachments (Discord)
and needs elevated permissions. Use it only if that behaviour is explicitly
wanted. The default `reply` leaves the original untouched.

## Architecture

```mermaid
flowchart LR
  push["Push to dev / main / v* tag"] --> test

  subgraph ci["GitHub Actions"]
    direction LR
    test["ruff + pytest"] --> build["Build image<br/>SBOM + provenance"]
    build --> pin["Pin image digest"]
  end

  build --> ghcr[("GHCR<br/>immutable sha-* tags")]
  pin --> deploy["deploy branch<br/>main only · gitops/"]

  subgraph cluster["Kubernetes"]
    direction LR
    argo["Argo CD / Flux"] --> dep["Deployment<br/>replicas: 1 · Recreate"]
    dep --> pod["Pod<br/>non-root · read-only · no caps"]
    pod --- probes["startup / liveness / readiness<br/>/healthz · /readyz"]
  end

  deploy --> argo
  ghcr -.->|image pull| pod

  discord["Discord Gateway"] <-->|messages / replies| pod
  matrix["Matrix homeserver<br/>planned, untested"] -.-> pod
  cm["ConfigMap<br/>non-secret settings"] -.-> pod
  eso["External Secrets<br/>Discord token"] -.-> pod
```

At runtime the process runs each enabled adapter as an asyncio task and serves
`/healthz`, `/readyz` and `/status` from a small background HTTP thread. The Pod
only needs outbound access to the Discord Gateway and (later) the Matrix
homeserver; there is no Service or Ingress in front of it.

### Deployment model

The manifests under `gitops/apps/youtube-cleaner/` are intentionally small:

| Concern | Implementation |
| --- | --- |
| Workload | One `Deployment`, `replicas: 1`, `Recreate` |
| Health | startup/liveness on `/healthz`, readiness on `/readyz` |
| Resources | requests `10m` / `64Mi`, limits `250m` / `256Mi` |
| Hardening | non-root `10001`, read-only root filesystem, all capabilities dropped, `RuntimeDefault` seccomp, no privilege escalation |
| Writable state | `/tmp` `emptyDir` with a `32Mi` limit; no PVC |
| Configuration | `ConfigMap` injected with `envFrom` |
| Secrets | External Secrets Operator -> `Secret` -> `envFrom.secretRef` |
| Identity | `automountServiceAccountToken: false` |
| Networking | No Service or Ingress; outbound Discord/Matrix connections only |
| Image | Digest-pinned on the generated `deploy` branch |

## Quick start with Docker Compose

```bash
cp .env.example .env
# Edit .env: set DISCORD_TOKEN. Matrix is disabled by default.
docker compose up -d --build
docker compose logs -f
```

The image runs as UID/GID `10001`, with a read-only root filesystem, dropped
capabilities, `no-new-privileges` and a 256 MiB memory limit in Compose. Health
checks use the container-internal HTTP endpoint.

To expose the health endpoint locally for debugging, uncomment the `ports`
block in `compose.yml` and open <http://127.0.0.1:8080/status>.

## Configuration

All settings are environment variables. At least one platform must be enabled.
Matrix settings apply only when `MATRIX_ENABLED=true` (planned adapter).

| Variable | Default | Description |
| --- | --- | --- |
| `REPLY_HEADER` | empty | Optional line above the cleaned links; empty = disabled, for example `f*ck tracking 😊` |
| `DISCORD_ENABLED` | `false` | Enable the Discord adapter |
| `DISCORD_TOKEN` | empty | Bot token; required when Discord is enabled |
| `DISCORD_ACTION` | `reply` | `reply`, `repost` or `off` |
| `MATRIX_ENABLED` | `false` | Enable the planned Matrix adapter |
| `MATRIX_HOMESERVER` | empty | Base URL, for example `https://matrix.example.org` |
| `MATRIX_USER` | empty | Full MXID, for example `@cleaner:example.org` |
| `MATRIX_ACCESS_TOKEN` | empty | Recommended Matrix credential |
| `MATRIX_PASSWORD` | empty | Alternative to an access token |
| `MATRIX_DEVICE_ID` | empty | Optional stable device ID for password login |
| `MATRIX_DEVICE_NAME` | `youtube-cleaner` | Device display name |
| `MATRIX_ACTION` | `reply` | `reply`, `repost` or `off` |
| `MATRIX_SYNC_TIMEOUT_MS` | `30000` | Matrix long-poll timeout (1000-300000 ms) |
| `HEALTH_HOST` | `0.0.0.0` | Health endpoint bind address |
| `HEALTH_PORT` | `8080` | Health endpoint port |
| `LOG_LEVEL` | `INFO` | Application log level |

Secrets are read only from the environment. `Settings` hides token/password
fields from its `repr`, and the logging filter redacts configured secrets,
`access_token` query values and bearer tokens. Message bodies are never logged.

## Discord setup

1. Create an application and bot in the Discord Developer Portal.
2. Enable the privileged **Message Content Intent** under *Bot -> Privileged
   Gateway Intents*. Without it the bot receives empty message content.
3. Invite the bot with the `bot` scope and these channel permissions:
   - View Channels
   - Send Messages
   - Read Message History
   - Send Messages in Threads (if threads should be covered)
   - Manage Messages only for `DISCORD_ACTION=repost`
4. Set `DISCORD_TOKEN` through `.env` or a Kubernetes Secret.

The install link must contain the `bot` scope. An install link with only
`applications.commands` installs the app integration but does **not** add the
bot user to the server. After a successful install, the startup log reports
`guilds: 1` (or more) and a `Discord: joined guild ...` line.

No Members or Presence privileged intents are requested. The bot ignores its own
messages and all other bot/webhook messages to avoid loops. Only new messages
are processed; edited Discord messages are not re-processed.

## Matrix (planned)

The Matrix adapter exists and has unit tests, but it is **not yet tested against
a real homeserver**. Treat it as a preview. If you want to experiment:

1. Create a dedicated Matrix account for the bot.
2. Invite it to the rooms it should watch. The bot does not auto-join rooms.
3. Prefer an access token (`MATRIX_ACCESS_TOKEN`). Password login is supported
   as a fallback, but without a stable `MATRIX_DEVICE_ID` every restart creates
   a new device.
4. Set `MATRIX_ENABLED=true` and `MATRIX_USER` to the full MXID, for example
   `@youtube-cleaner:example.org`.

Known limitations:

- **End-to-end encrypted rooms are not supported.** `matrix-nio` is installed
  without E2EE dependencies and no cryptographic store is created.
- There is no persistent sync token. On the first sync the bot skips events
  older than process start, so links posted while it was offline are missed.
- `MATRIX_ACTION=repost` needs a power level that allows redacting other users'
  events. If redaction fails, the cleaned copy is already posted and the
  original remains.

## Kubernetes / GitOps

The files under `gitops/apps/youtube-cleaner/` are standalone and intentionally
make no assumptions about namespace, Argo CD or Flux conventions.

The `deploy` branch is generated by CI. On every push to `main`, the workflow
copies `gitops/` from `main` to `deploy` and pins the image to the immutable
digest of the image it just built:

```yaml
image: ghcr.io/yasuoiwakura/discord-matrix-link-cleaner@sha256:...
```

The branch is created by the first successful `main` build and contains only the
`gitops/` tree. Change manifests on `main` (or `dev`), never on `deploy`. Point
Argo CD or Flux at branch `deploy`, path `gitops/apps/youtube-cleaner`. Pushes
made with `GITHUB_TOKEN` do not trigger another workflow, so there is no loop.
If `deploy` is protected, allow GitHub Actions to push to it. A separate GitOps
repository gives a stronger separation; the deploy branch keeps this small
project self-contained.

The Deployment is deliberately a single replica with the `Recreate` strategy:
two bot instances would post duplicate corrections, and old and new Pods should
not overlap during a rollout. The three probes all use the same pod-local HTTP
endpoint:

- `startupProbe` -> `/healthz`
- `livenessProbe` -> `/healthz`
- `readinessProbe` -> `/readyz`

Before applying:

1. Make the GHCR package public in the package settings or create an image pull
   secret and reference it in `deployment.yaml`. The manifests contain no
   registry credentials.
2. The ConfigMap enables Discord only. Matrix is disabled until the adapter has
   been validated.
3. Set the External Secrets store name in `externalsecret.yaml`; use
   `ClusterSecretStore` or a namespaced `SecretStore` as appropriate. The
   default remote secret only needs `DISCORD_TOKEN`. Add `MATRIX_ACCESS_TOKEN`
   (or `MATRIX_PASSWORD`) when enabling Matrix.
4. Create the remote secret named `youtube-cleaner` with the required keys.
5. Add the namespace through your existing overlay. The manifests intentionally
   omit `metadata.namespace`.
6. `kustomization.yaml` is included as a convenience. If the existing GitOps
   repository already manages the app with its own kustomization, integrate the
   three resources there instead.

Notes:

- The image on `main` is a readable fallback (`:main`). Use the digest pinned on
  `deploy` for production.
- The `ExternalSecret` uses `external-secrets.io/v1` (ESO >= 0.17). On older
  installations change it to `external-secrets.io/v1beta1`.
- If External Secrets is not used, remove `externalsecret.yaml` and provide a
  plain Secret named `youtube-cleaner-secrets` through your normal mechanism.
  Never commit that Secret. The pod template carries
  `example.com/required-secrets: youtube-cleaner-secrets` as a GitOps UI hint;
  the required keys and concrete `kubectl` examples are documented as comments
  at the `secretRef` in `gitops/apps/youtube-cleaner/deployment.yaml`.
- Secret or ConfigMap changes do not update environment variables in a running
  Pod. Restart the Deployment after changing tokens or settings (or use a
  reloader controller).
- The container runs non-root, with a read-only root filesystem, all
  capabilities dropped, `seccompProfile: RuntimeDefault` and a small writable
  `/tmp` `emptyDir`.
- No Service, Ingress or database is required. Probes talk to the pod-local
  health endpoint.

## CI/CD

`.github/workflows/docker.yml` runs `ruff` and `pytest`, builds the image and
publishes it to GitHub Container Registry (GHCR). It needs no repository
secrets: it uses the short-lived `GITHUB_TOKEN` and grants only the permissions
each job needs.

| Trigger | Image tags |
| --- | --- |
| push to `dev` | `dev`, `sha-<short>` |
| push to `main` | `main`, `latest`, `sha-<short>` |
| push tag `v0.1.3` | `0.1.3`, `0.1`, `sha-<short>` |
| pull request | build only, not pushed (`pr-<number>`, `sha-<short>`) |

Images are published as
`ghcr.io/yasuoiwakura/discord-matrix-link-cleaner`. The build uses the GitHub
Actions cache, is pinned to full action commit SHAs and publishes SLSA
provenance plus an SBOM (pull requests build without pushing). Dependabot keeps
the action pins current. The Python base image uses the moving
`python:3.12-slim-bookworm` tag and is pulled fresh for every build, so Debian
and Python patches are picked up automatically. Only `linux/amd64` is built;
add `platforms` and `docker/setup-qemu-action` to the workflow for `arm64`.

`latest` follows `main`; release tags create versioned images but do not move
`latest` or the `deploy` branch. To publish a release, keep `__version__` in
`src/linkcleaner/__init__.py` and the tag in sync:

```bash
# Bump __version__, commit and push to main first.
git tag v0.1.3
git push origin v0.1.3
```

The tag build fails when `v<tag>` and `linkcleaner.__version__` differ.

The GHCR package is private by default. Make it public once in the package
settings, or create an image pull secret and reference it in `deployment.yaml`.
No registry credentials are stored in this repository.

## Local development

Python 3.12 is used by the container.

On Windows, `start.bat` can be used directly (double-click or run from a
terminal). It creates `.venv` if needed, installs the pinned runtime
dependencies, loads `.env`, and starts the bot:

```bat
start.bat
start.bat debug
```

`start.bat debug` sets `LOG_LEVEL=DEBUG` for the current process; values already
present in the environment take precedence over `.env`.

Do not run `start.bat` and the Compose container at the same time: both would
connect with the same bot token.

Manual setup:

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
pytest
```

Run locally:

```bash
cp .env.example .env
# Windows
$env:PYTHONPATH = "src"
python -m linkcleaner

# Linux/macOS
PYTHONPATH=src python -m linkcleaner
```

The app loads `.env` from the working directory for local development; existing
environment variables take precedence. Docker Compose and Kubernetes inject
environment variables directly.

After changing `requirements.txt`, regenerate `requirements.lock` from a clean
virtual environment (`pip freeze`) so the container continues to use the pinned
runtime tree.

## Health and status

- `GET /healthz` - liveness; HTTP 200 while the process is running.
- `GET /readyz` - readiness; HTTP 200 only when every enabled adapter is ready.
- `GET /status` - JSON with version, uptime and per-platform readiness. It
  contains no secrets or message content.

The Docker image contains a `HEALTHCHECK`; Kubernetes probes use the same
endpoints.

## Tests and quality

```bash
pytest
ruff check src tests
```

The suite has 54 tests covering normal watch URLs, `youtu.be`, removal of `si`,
`utm_*` and `feature`, preservation of playlist/start parameters, multiple links,
non-YouTube URLs, malformed input, idempotence, path handling, look-alike
domains, HTML-escaped Matrix bodies, configuration validation and the health
endpoints. CI runs the same `ruff` and `pytest` checks before every image build.

## Project layout

```text
.
├── .github/
│   ├── workflows/docker.yml  # test, build/push and deploy branch
│   └── dependabot.yml
├── src/linkcleaner/
│   ├── main.py
│   ├── config.py
│   ├── health.py
│   ├── logging_setup.py
│   ├── cleaner/youtube.py
│   └── adapters/
│       ├── discord_adapter.py
│       └── matrix_adapter.py   # planned/preview
├── tests/
├── docs/
│   ├── IMPLEMENTATION.md
│   └── img/discord_youtube_cleaned.png
├── Dockerfile
├── compose.yml
├── start.bat                 # Windows local start + .venv bootstrap
├── requirements.txt          # direct dependencies
├── requirements.lock         # full pinned runtime tree used by Docker
├── requirements-dev.txt
├── .env.example
└── gitops/apps/youtube-cleaner/
    ├── deployment.yaml
    ├── configmap.yaml
    ├── externalsecret.yaml
    └── kustomization.yaml
```

The proposed folder name `src/discord/` is deliberately not used: a top-level
package called `discord` would shadow the `discord.py` library. The cleaner is
platform-independent and lives in `linkcleaner.cleaner.youtube`.

## Security and privacy decisions

- No database, no persistent message state, no YouTube metadata requests.
- Exact host allow-list; suffix/typo domains are not modified.
- Query parameters use an allow-list rather than a block-list.
- URLs are parsed with `urllib.parse`; malformed values are returned unchanged.
- Message content is never written to logs by the application; logs contain
  message/event IDs, channel/room IDs and error status codes only.
- Tokens and passwords are never logged and are filtered from log messages.
- Secrets belong in `.env` locally or a secret manager/External Secrets in
  Kubernetes. `.env` is ignored by Git and excluded from the Docker context.
- CI uses the ephemeral `GITHUB_TOKEN` with per-job least privilege; no
  long-lived registry token is stored. The `deploy` branch pins images by
  digest and pushed images carry provenance and SBOM attestations.
- The container runs unprivileged and with a minimal, pinned dependency tree.

## Limitations and next steps

- **Matrix is not production-ready.** The next step is an end-to-end test
  against a real homeserver, including room invite, sync and reply behaviour.
- Matrix end-to-end encrypted rooms are not supported.
- There is no persistent sync token. On restart, events older than process start
  are ignored to avoid duplicate corrections; links posted during downtime are
  therefore missed.
- `repost` modes are destructive and need elevated permissions. `reply` is the
  default.
- Only `linux/amd64` is built. Multi-arch support needs QEMU and a `platforms`
  entry in the workflow.
- Only unit tests ran locally. A staging test against a real Discord server (and,
  once enabled, a Matrix homeserver) is still required before a production
  rollout.
- Planned follow-ups: Matrix integration test, staging rollout, and container
  vulnerability scanning (for example Trivy) in CI.

Phase-by-phase notes are in [docs/IMPLEMENTATION.md](docs/IMPLEMENTATION.md).

## License

MIT. See [LICENSE](LICENSE).
