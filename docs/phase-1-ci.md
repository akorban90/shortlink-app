# Phase 1 — Secure CI pipeline

**Goal:** every change is linted, tested, integration-tested, built into a container, scanned
for vulnerabilities, and — on `main` only — pushed to Google Artifact Registry and signed.
No cloud keys are stored anywhere.

This page explains *what* each piece does, *why* it's done that way in production, and what
you should be able to say about it in an interview.

---

## 1. The application (`services/`)

Three services, deliberately shaped like a real system rather than a single "hello world":

| | Pattern it demonstrates |
|---|---|
| **api** | Stateless HTTP service — can scale horizontally behind a load balancer |
| **worker** | Background consumer — decoupled from request latency via a queue |
| **frontend** | Static assets + reverse proxy — the edge of the system |

**Why a queue for clicks?** A redirect must be fast. If every click did `UPDATE links SET clicks = clicks + 1`,
Postgres would sit on the hot path and a slow database would slow down every redirect. Instead the API
does an O(1) `LPUSH` to Redis and returns; the worker drains the queue in batches of 100 and writes
aggregated counts. This is the same idea as SQS/PubSub + consumer in bigger systems.

**Cache-aside:** redirects first check Redis (`link:<code>`), fall back to Postgres, then populate the cache
with a 1-hour TTL.

### Health endpoints — liveness vs readiness

| Endpoint | Question it answers | Checks dependencies? | Used for |
|---|---|---|---|
| `/healthz` | "Is the process alive?" | **No** | Kubernetes *liveness* probe → restart if failing |
| `/readyz` | "Can I serve traffic right now?" | **Yes** (Postgres + Redis) | Kubernetes *readiness* probe → remove from load balancer |

> 💡 **Interview point:** never check the database in a liveness probe. If Postgres blips, every pod's liveness
> fails, Kubernetes restarts all of them at once, and a small outage becomes a big one.

### Observability hooks (used properly in phase 5)
- **`/metrics`** exposes Prometheus counters/histograms. Labels use the *route template* (`/r/{code}`), not the
  raw path — otherwise each short code creates a new time series (a "cardinality explosion").
- **JSON logs** to stdout, one event per line. Containers should never write log files; the platform collects stdout.

### Graceful shutdown
The worker handles `SIGTERM`: it finishes the current batch and exits. Kubernetes sends `SIGTERM` on every
rollout, then `SIGKILL` after 30 s. Without this, deploys would drop in-flight events.

---

## 2. Dockerfiles

Open [`services/api/Dockerfile`](../services/api/Dockerfile) alongside this section.

| Technique | Why |
|---|---|
| **Multi-stage build** | Stage 1 installs dependencies; stage 2 copies only the virtualenv. Build tools and caches never reach production. |
| **Base image pinned by digest** (`python:3.13-slim@sha256:…`) | A tag like `3.13-slim` changes under you. A digest is immutable → reproducible builds. Dependabot proposes digest updates as PRs. |
| **`apt-get upgrade` in the runtime stage** | Base images lag behind security fixes. This applies Debian's patches published since the base was built. |
| **pip removed from the runtime image** | The app doesn't need it, and pip *vendors* libraries (urllib3, msgpack…) that had HIGH CVEs. Less software = less attack surface. |
| **`USER 10001:10001`** (numeric) | Never run as root. Numeric so Kubernetes' `runAsNonRoot` can verify it without reading `/etc/passwd`. |
| **`HEALTHCHECK`** | Used by Docker/Compose. (Kubernetes ignores it and uses probes instead.) |
| **`.dockerignore`** | Keeps tests, caches and secrets out of the build context and the image. |
| **`nginx-unprivileged` on port 8080** | Ports < 1024 require root. The unprivileged image runs as UID 101 on 8080. |

### 🔎 What actually happened while building this

The first Trivy scan **failed the gate**:

- api/worker: 9 HIGH (glibc, OpenSSL in the Debian base) + 5 HIGH in Python packages
- frontend: 70 HIGH + 1 CRITICAL (Alpine base on nginx 1.29)

Fixes, in order:
1. The Python findings were all in libraries **vendored inside pip** → removed pip from runtime images.
2. Debian findings had fixes published → `apt-get upgrade` in the runtime stage.
3. Frontend: moved to nginx **mainline 1.31** (nginx's recommended branch, no nginx CVEs), plus `apk upgrade` of the
   other Alpine packages, and removed `curl`, which nothing used.

> 💡 This is a good interview story: *"The gate caught it on the first run. Here's how I triaged:
> which layer is the CVE in, is a fix available, is the package even needed?"*

---

## 3. Docker Compose (`compose.yaml`)

- **`depends_on: condition: service_healthy`** — the API waits until Postgres *accepts connections*, not
  just until its container has started. This removes a whole class of "works on second try" bugs.
- **YAML anchor** (`x-app-env: &app-env`) — shared env vars defined once.
- The same Compose file runs in CI (integration job), so "works on my machine" = "works in CI".

---

## 4. The CI workflow (`.github/workflows/ci.yml`)

### Job graph

```
lint ─┐
      ├─► integration ─► build (api | worker | frontend, in parallel)
test ─┘
```

Each stage only runs if the previous one passed. Cheap/fast checks first, expensive ones last.

### Workflow-level hardening

| Setting | Why |
|---|---|
| `permissions: contents: read` at the top | `GITHUB_TOKEN` gets read-only by default; only the `build` job asks for `id-token: write` and `security-events: write`. Least privilege. |
| Actions pinned to **commit SHAs** with a `# vX.Y.Z` comment | Tags can be force-moved: in March 2025 the `tj-actions/changed-files` tags were repointed to code that dumped CI secrets into build logs. A SHA can't be moved. |
| `persist-credentials: false` on checkout | Doesn't leave the token in `.git/config` for later steps to abuse. |
| `concurrency` | A new push to a PR cancels the outdated run (saves minutes); runs on `main` always complete. |

### Linting — four linters, four languages
`ruff` (Python, incl. bandit security rules) · `hadolint` (Dockerfiles) · `shellcheck` (bash) · `actionlint` (the workflows themselves).

### Build → scan → push → sign

1. **Build locally** (`load: true`) — the image stays on the runner.
2. **Scan (report)** — Trivy, MEDIUM and above → SARIF → GitHub **Security tab**. Never fails.
3. **Scan (gate)** — Trivy, HIGH/CRITICAL, `ignore-unfixed: true`, `exit-code: 1`.
   `ignore-unfixed` means "fail only if a fix exists" — you can't action a CVE nobody has patched yet,
   and failing on those would train people to ignore the gate.
4. **Authenticate to GCP** — see section 5.
5. **Push** with tag `sha-<full commit>`. BuildKit also attaches an **SBOM** (list of every package in the image)
   and **SLSA provenance** (who built it, from which commit, with which workflow).
6. **Sign** with **cosign keyless**: no private key to manage. Sigstore issues a short-lived certificate bound to
   *this workflow's identity*, and records the signature in a public transparency log (Rekor).

> **Why scan before push?** If you push first and scan later, a vulnerable image is already in the registry and can be
> deployed. Gate first, publish second.

> **Why only `sha-<commit>` tags, no `latest`?** The registry is configured with **immutable tags**: once `sha-abc` exists
> it can never point to different content. `latest` is mutable by definition and makes it impossible to know what's running.
> Human-friendly version tags (`v1.2.0`) come in phase 4, created by *re-tagging* the already-tested image ("build once, promote").

### 🔎 What actually happened: the build cache froze our security updates

A week after the first green run, CI ran again on the **same commit** and the Trivy gate blocked all three images:

| Image | Package | CVE | Fixed in |
|---|---|---|---|
| api, worker | `passwd`, `login.defs` (shadow-utils) | CVE-2026-150246 (local privilege escalation) | `1:4.17.5-0+deb13u1` |
| frontend | `busybox`, `busybox-binsh`, `ssl_client` | CVE-2026-124747, CVE-2026-38754 | `1.37.0-r35` |

The Dockerfiles already run `apt-get upgrade` / `apk upgrade`, so why weren't the fixes installed? The build log said:

```
#11 [stage-1 2/5] RUN apt-get update && apt-get upgrade -y ...
#11 CACHED
```

**Docker's cache key is the instruction text plus its parent layer and the build args it uses. It never looks at
what the command would download.** The line hadn't changed, so BuildKit reused last week's layer from the GitHub
Actions cache. An "upgrade" step therefore only helps on the first build after its line changes.

**Fix:** a build arg that is part of that layer's cache key and changes once a day.

```dockerfile
ARG UPGRADE_DATE=unset
RUN echo "OS package refresh: ${UPGRADE_DATE}" && apt-get update && apt-get upgrade -y ...
```

CI computes `date -u +%F` **once per job** and passes it to both Build and Push. Push relies on the cache to push
*exactly* the image that was scanned. Computing the date twice could give two different dates if a job crosses
midnight, and Push would then build a new image that was never scanned.

Options considered (see the PR for the full comparison): `no-cache-filters` on the runtime stage (always fresh, but
slower on every PR), relying only on base-image updates (reproducible, but blocked until upstream rebuilds), or
`.trivyignore` (wrong for fixable CVEs). The daily cache-bust keeps fixes at most a day old and PR builds fast.

**What this does *not* cover:** images already in the registry are never rebuilt or rescanned while the repo is
quiet. Planned follow-ups: a scheduled rebuild/rescan (phase 4, with versioned tags) and minimal base images
(distroless or Wolfi) so there's less to patch at all (phase 6).

---

## 5. Keyless authentication: GitHub OIDC → GCP Workload Identity Federation

The old way: create a service-account JSON key, paste it into a GitHub secret. That key never expires,
can be exfiltrated by any compromised step, and is a top cause of cloud breaches.

The new way — **no secret exists at all**:

```mermaid
sequenceDiagram
    participant GH as GitHub Actions job
    participant OIDC as GitHub OIDC issuer
    participant STS as Google STS
    participant IAM as Google IAM
    participant AR as Artifact Registry
    GH->>OIDC: request ID token (id-token: write)
    OIDC-->>GH: signed JWT {repository, ref, sha, actor…}
    GH->>STS: exchange JWT
    STS->>STS: verify signature + attribute condition<br/>repo == akorban90/shortlink-app && ref == main
    STS-->>GH: federated token
    GH->>IAM: impersonate github-ci@ service account
    IAM-->>GH: access token (valid ~1 hour)
    GH->>AR: docker push
```

The **attribute condition** in [`scripts/gcp-bootstrap.sh`](../scripts/gcp-bootstrap.sh) is the security boundary:
a token from another repo, a fork, or a PR branch is rejected by Google before it can impersonate anything.
And the service account can only write to *one* Artifact Registry repository — nothing else in the project.

The four values CI needs (`GCP_PROJECT_ID`, `GCP_REGION`, `GCP_WIF_PROVIDER`, `GCP_SERVICE_ACCOUNT`) are stored as
GitHub **variables**, not secrets, because none of them is sensitive. Knowing them gets an attacker nothing without
a valid GitHub token for this repo's `main` branch.

> 🔒 Further hardening (phase 6): match on `assertion.repository_id` instead of the repo name, so a deleted-and-recreated
> repo with the same name can't inherit access.

### 🔎 What actually happened while running the bootstrap

The first run created the service account and then failed **less than a second later**:

```
Created service account [github-ci].
ERROR: (gcloud.artifacts.repositories.add-iam-policy-binding) INVALID_ARGUMENT:
Service account github-ci@foo-it2.iam.gserviceaccount.com does not exist.
```

Both lines were true. **IAM is eventually consistent:** a new identity is written in one place and reaches the other
Google services seconds to a minute later. Artifact Registry checked before the account had reached it.
(The `lint-condition` hint gcloud prints alongside is generic and a red herring; this binding has no condition.)

- **Immediate fix:** re-run the script. It's idempotent (`describe` before `create`), so it skips what already
  exists and finishes the rest.
- **Permanent fix:** a `retry` helper with exponential backoff (5s, 10s, 20s, 30s, 30s) around both IAM bindings.
  A persistent error still fails after the last attempt, so real mistakes aren't hidden.
- **Why `set -e` mattered:** the script stopped at the first error instead of carrying on to build a WIF setup on
  top of a service account with no permissions.

AWS IAM behaves the same way (a new role can't always be assumed immediately). That's one more reason to move this
into Terraform in phase 2: the Google provider already retries IAM calls that fail because of this delay.

---

## 6. Dependabot and CodeQL

- **Dependabot** (`.github/dependabot.yml`) opens weekly PRs for GitHub Actions SHAs, pip packages, base-image digests
  and Compose images. Minor/patch updates are grouped to reduce noise. CI proves each update is safe.
- **CodeQL** (`.github/workflows/codeql.yml`) is SAST — it analyses *our* code (Python, JavaScript and the workflows)
  for injection, unsafe deserialisation etc. Trivy covers *dependencies*; CodeQL covers *our code*. You need both.

---

## 7. Repository settings (do these by hand in GitHub)

Settings → **Rules → Rulesets → New branch ruleset** for `main`:
- Require a pull request before merging
- Require status checks to pass: `Lint`, `Unit tests (api)`, `Unit tests (worker)`, `Integration (docker compose)`,
  `Build, scan & publish (api|worker|frontend)`
- Block force pushes

Settings → **Code security**: enable *Dependabot alerts*, *Secret scanning* and *Push protection*.

---

## 8. Verify it yourself

```bash
# Run everything locally
docker compose up --build -d --wait && ./scripts/smoke-test.sh

# After a push to main: verify the signature of a published image
IMAGE=europe-west1-docker.pkg.dev/<project>/shortlink/api@sha256:<digest>   # from the run summary
cosign verify "$IMAGE" \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  --certificate-identity-regexp '^https://github.com/akorban90/shortlink-app/'

# Inspect the SBOM BuildKit attached
docker buildx imagetools inspect "$IMAGE" --format '{{ json .SBOM }}' | head
```

## 9. Exercises (do these — they're how it sticks)

1. **Break the gate.** In a branch, change the api base image to an old one (e.g. `python:3.11-slim-bullseye`). Open a PR. Watch Trivy fail. Read the table. Revert.
2. **Break the tests.** Make `validate_url` accept `ftp://`. Which job fails? Does `build` run?
3. **Prove the trust boundary.** Push to a non-main branch with the build job forced to `PUBLISH=true`. The GCP auth step should be **denied** — read the error.
4. **Tamper test.** Pull a signed image, re-tag and push it under a different name, then run `cosign verify` on the new name. What happens and why?
5. **Liveness vs readiness.** `docker compose stop postgres`, then curl `/healthz` and `/readyz`. Explain the difference to someone.

## 10. Questions you can now answer in an interview

- How do you authenticate CI to a cloud provider without storing credentials?
- What's the difference between SAST, SCA and image scanning? Where does each run in your pipeline?
- Why pin GitHub Actions to SHAs? What's the trade-off and how do you manage it?
- What is an SBOM and what is provenance? Who consumes them?
- How does keyless signing work if there's no key? What stops someone signing their own image as you?
- Why `ignore-unfixed` on the vulnerability gate?
- Liveness vs readiness — what goes wrong if you get them backwards?
- Your Dockerfile runs `apt-get upgrade`, yet a scan finds CVEs that were fixed weeks ago. Why, and how do you fix it
  without giving up the build cache?
- A script creates a cloud identity and then fails on the next line with "does not exist". What's going on, and how
  do you make the script robust to it?

---

**Next — phase 2:** move everything `gcp-bootstrap.sh` created into Terraform, then add the VPC, GKE cluster,
Cloud SQL and Memorystore, with remote state and a CI pipeline that posts `terraform plan` on every PR.
