# Implementation notes

## Phase 1 - Analysis

- The repository contained only `README.md`, `LICENSE` and `.gitignore`; there
  were no existing GitOps, Kubernetes, Compose or CI conventions to follow.
- Because of that, `gitops/apps/youtube-cleaner/` is a standalone Kustomize
  directory. It deliberately omits a namespace and uses placeholder values for
  the image and External Secrets store.
- Discord API: a bot may only edit messages it authored. `Manage Messages`
  permits deletion of foreign messages, not editing. The fallback therefore
  uses replies by default and optional delete/repost.
- Matrix API: `m.replace` edits are only accepted from the original sender.
  Moderators can redact foreign events. The fallback therefore uses replies by
  default and optional redact/repost.
- `matrix-nio` writes no store when `store_path` is empty and E2EE is disabled;
  this satisfies the no-database requirement.
- The proposed `src/discord/` directory was renamed to
  `src/linkcleaner/adapters/discord_adapter.py` so it cannot shadow the
  `discord.py` package.

## Phase 2 - Implementation

- Central cleaner: `src/linkcleaner/cleaner/youtube.py`.
- Discord adapter: `src/linkcleaner/adapters/discord_adapter.py`.
- Matrix adapter: `src/linkcleaner/adapters/matrix_adapter.py`.
- Configuration, health endpoint, secret-redacting logging and supervision in
  `config.py`, `health.py`, `logging_setup.py` and `main.py`.
- Container and Compose files at the repository root.
- Windows local launcher `start.bat`, which creates `.venv`, installs the
  pinned runtime dependencies, loads `.env` and starts the app.
- Reply header is configurable via `REPLY_HEADER` (shared by Discord and
  Matrix); empty disables the line above the cleaned links.
- Kubernetes resources under `gitops/apps/youtube-cleaner/`.

## Phase 3 - Quality checks

- `pytest`: 54 tests passing.
- Regression tests cover the `discord.py` event handler names (`on_ready`,
  `on_message`, ...): discord.py dispatches by exact method name, so an
  underscore-prefixed handler is never called.
- `ruff check src tests`: passing.
- Kubernetes Deployment and ConfigMap validated with kubeconform. The
  ExternalSecret CRD and Kustomization were skipped by kubeconform because the
  CRD schema is cluster-specific; their YAML was syntax-checked.
- `compose.yml` validated against the official Compose JSON schema.
- Docker was not on the initial shell `PATH`; Docker Desktop was used later for
  diagnostic container runs against the existing image. The image was not
  rebuilt in this environment. CI should build it before the first rollout.
- `start.bat` was executed end-to-end with an intentionally invalid token to
  verify `.venv` creation, dependency installation, `.env` loading and the
  error path.

## Phase 4 - Deployment preparation

Prepared, but not applied to a cluster:

- `compose.yml` for a local/standalone deployment.
- `deployment.yaml`, `configmap.yaml`, `externalsecret.yaml` and
  `kustomization.yaml` for the existing GitOps repository.

Required before rollout:

1. Make the GHCR package public or add an image pull secret; the `deploy`
   branch pins the image by digest (see Phase 5).
2. The ConfigMap enables Discord only. Before enabling the planned Matrix
   adapter, validate it and set the real homeserver and MXID in
   `configmap.yaml`.
3. Set the External Secrets store name and remote secret properties. Only
   `DISCORD_TOKEN` is required by default; add the Matrix credential when the
   adapter is enabled.
4. Integrate the directory into the existing GitOps namespace/overlay.

## Phase 5 - CI/CD

- `.github/workflows/docker.yml` runs `ruff` and `pytest`, builds the image and
  publishes it to GHCR. It uses the ephemeral `GITHUB_TOKEN`; no repository
  secrets are required.
- Tags: `dev` for the dev branch, `main` and `latest` for main, semver tags on
  `v*` releases and an immutable `sha-*` tag for every build.
- Pull requests build without pushing.
- Every push to `main` creates or updates the generated `deploy` branch and
  pins the new image by digest in `gitops/apps/youtube-cleaner/deployment.yaml`.
- Actions are pinned to full commit SHAs and updated by Dependabot. The Python
  base image uses the moving `3.12-slim-bookworm` tag and is pulled on every
  build. Only `linux/amd64` is built.

## Open points and deliberate limitations

- The Matrix adapter is **planned/preview**: it is implemented and unit-tested,
  but it has not been validated end-to-end against a real homeserver. Discord is
  the tested platform and is enabled by default in the manifests.
- Matrix end-to-end encrypted rooms are not supported. No E2EE dependencies or
  crypto store are included.
- `repost` modes are destructive and need elevated permissions. `reply` is the
  default.
- There is no persistent sync token. On restart, events older than process start
  are ignored to avoid duplicate corrections; links posted during downtime are
  therefore missed.
- Password login can create a new Matrix device on every restart unless
  `MATRIX_DEVICE_ID` is stable. An access token is the recommended mode.
- Only unit tests ran locally. A staging test against real Discord and Matrix
  accounts is still required before production rollout.
- The manifests assume External Secrets Operator >= 0.17 (`v1` API). Older
  clusters need `v1beta1`.
