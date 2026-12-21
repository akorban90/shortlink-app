# Shortlink — a production-style DevOps platform

[![CI](https://github.com/akorban90/shortlink-app/actions/workflows/ci.yml/badge.svg)](https://github.com/akorban90/shortlink-app/actions/workflows/ci.yml)
[![CodeQL](https://github.com/akorban90/shortlink-app/actions/workflows/codeql.yml/badge.svg)](https://github.com/akorban90/shortlink-app/actions/workflows/codeql.yml)

A small URL shortener used as the workload for an **end-to-end, production-style DevOps platform**:
secure CI/CD, infrastructure as code, Kubernetes, GitOps, observability, policy and disaster recovery —
built first on **Google Cloud**, then ported to **AWS**.

The app is intentionally simple. The platform around it is the point.

## Architecture

```mermaid
flowchart LR
    user(["User"])

    subgraph app["Shortlink services"]
        direction LR
        fe["frontend<br/>nginx, static UI"]
        api["api<br/>FastAPI"]
        worker["worker<br/>click counter"]
    end

    subgraph data["Data"]
        direction TB
        redis[("Redis<br/>cache + click queue")]
        pg[("Postgres<br/>links + click counts")]
    end

    user --> fe
    fe -- "/api, /r" --> api
    api -- "read / write links" --> pg
    api -- "cache, queue clicks" --> redis
    worker -- "drain queue" --> redis
    worker -- "batch update" --> pg

    classDef start fill:#f1f5f9,stroke:#64748b,color:#0f172a
    classDef svc fill:#e0e7ff,stroke:#4f46e5,color:#1e1b4b
    classDef store fill:#fef3c7,stroke:#d97706,color:#78350f
    class user start
    class fe,api,worker svc
    class redis,pg store
    style app fill:transparent,stroke:#94a3b8,stroke-dasharray:4 3
    style data fill:transparent,stroke:#94a3b8,stroke-dasharray:4 3
```

| Service | What it does | Why it exists (platform-wise) |
|---|---|---|
| `frontend` | Static UI behind unprivileged nginx; proxies `/api` and `/r` | Ingress/routing, security headers |
| `api` | Creates links, redirects, reports stats. `/healthz`, `/readyz`, `/metrics` | Probes, autoscaling, SLOs |
| `worker` | Drains the Redis click queue, batches counts into Postgres | Async processing, graceful shutdown, queue-depth alerting |

## CI/CD pipeline (phase 1)

```mermaid
flowchart TB
    pr(["Push or pull request"])

    subgraph s1["1. Check: every push and PR"]
        direction LR
        lint["Lint<br/>ruff, hadolint,<br/>shellcheck, actionlint"]
        test["Unit tests<br/>pytest"]
        int["Integration test<br/>docker compose<br/>+ smoke test"]
        lint --> int
        test --> int
    end

    subgraph s2["2. Build and scan"]
        build["Build image"] --> gate{"Trivy gate<br/>fixable HIGH<br/>or CRITICAL?"}
    end

    blocked["Blocked<br/>nothing is pushed"]

    subgraph s3["3. Publish: main only"]
        direction LR
        auth["Log in to GCP<br/>OIDC, no stored keys"] --> push["Push to<br/>Artifact Registry<br/>+ SBOM, provenance"] --> sign["Sign<br/>cosign keyless"]
    end

    pr --> s1
    s1 --> s2
    gate -- "found" --> blocked
    gate -- "clean" --> s3

    classDef start fill:#f1f5f9,stroke:#64748b,color:#0f172a
    classDef step fill:#e0e7ff,stroke:#4f46e5,color:#1e1b4b
    classDef gate fill:#fef3c7,stroke:#d97706,color:#78350f
    classDef ok fill:#dcfce7,stroke:#16a34a,color:#14532d
    classDef bad fill:#fee2e2,stroke:#dc2626,color:#7f1d1d
    class pr start
    class lint,test,int,build step
    class gate gate
    class auth,push,sign ok
    class blocked bad
    style s1 fill:transparent,stroke:#94a3b8,stroke-dasharray:4 3
    style s2 fill:transparent,stroke:#94a3b8,stroke-dasharray:4 3
    style s3 fill:transparent,stroke:#16a34a,stroke-dasharray:4 3
```

**Security highlights**
- **No long-lived cloud credentials anywhere.** GitHub's OIDC token is exchanged for a short-lived GCP token via Workload Identity Federation, restricted to this repo's `main` branch.
- **Scan before push.** Images with fixable HIGH/CRITICAL CVEs never reach the registry; full results land in the GitHub Security tab.
- **Signed, attested images.** Every pushed image has a Sigstore signature, an SBOM and SLSA provenance. Tags are immutable (`sha-<commit>`).
- **Supply chain hygiene.** Actions pinned to commit SHAs, base images pinned to digests, Dependabot for all of them, CodeQL for our own code.
- **Hardened containers.** Multi-stage builds, non-root numeric UIDs, no pip in runtime images, OS packages patched at build time.
- **Protected `main`.** Changes land only through pull requests with all 10 CI checks green; no force pushes, no bypass. Secret scanning and push protection are on.

**Verify it yourself:** every image on `main` is signed by this repo's CI workflow, and anyone can check:

```bash
cosign verify europe-west1-docker.pkg.dev/foo-it2/shortlink/api:sha-<commit> \
  --certificate-oidc-issuer=https://token.actions.githubusercontent.com \
  --certificate-identity=https://github.com/akorban90/shortlink-app/.github/workflows/ci.yml@refs/heads/main
```

### Lessons from real runs

- **The Trivy gate blocked a release, and found a caching bug.** A week after the first green run, the same commit failed on newly published CVEs, even though the Dockerfiles run `apt-get upgrade`. Docker's cache key is the instruction text, not what it downloads, so the upgrade layer had been reused for a week. Fixed with a daily cache-bust build arg ([#2](https://github.com/akorban90/shortlink-app/pull/2), [write-up](docs/phase-1-ci.md#-what-actually-happened-the-build-cache-froze-our-security-updates)).
- **IAM eventual consistency broke the bootstrap.** A newly created service account "did not exist" one second later. Fixed with retry and exponential backoff that still fails on real errors ([#1](https://github.com/akorban90/shortlink-app/pull/1), [write-up](docs/phase-1-ci.md#-what-actually-happened-while-running-the-bootstrap)).
- **One identity, two trust systems, zero keys.** The same GitHub OIDC token is trusted by Google Cloud (login through Workload Identity Federation) and by Sigstore (keyless signing). Nothing secret is stored anywhere ([write-up](docs/phase-1-ci.md#5-keyless-authentication-github-oidc--gcp-workload-identity-federation)).

## Run it locally

```bash
docker compose up --build          # http://localhost:8080
./scripts/smoke-test.sh            # end-to-end check: create → redirect → click counted
make test lint                     # unit tests and linters (needs Python 3.13 + Docker)
```

## Roadmap

| Phase | Topic | Status |
|---|---|---|
| 1 | CI: tests, scanning, SBOM, signing, keyless auth to GCP | ✅ verified (Dec 2026) |
| 2 | Terraform: VPC, GKE, Cloud SQL, Memorystore, remote state, CI for IaC | ⏳ |
| 3 | Kubernetes platform: ingress, cert-manager, External Secrets, Helm charts, autoscaling | ⏳ |
| 4 | GitOps with Argo CD, environment promotion, canary releases (Argo Rollouts), semantic versioning | ⏳ |
| 5 | Observability: Prometheus, Grafana, Loki, Tempo, OpenTelemetry, SLOs & alerting | ⏳ |
| 6 | Policy & security: Kyverno (signed images only), NetworkPolicies, Workload Identity | ⏳ |
| 7 | Reliability: backups, DR drill, chaos test, load test, postmortem | ⏳ |
| 8 | Port the platform to AWS (EKS, RDS, ElastiCache, ECR, IRSA) | ⏳ |

Related repositories (added in later phases): `shortlink-infra` (Terraform) · `shortlink-gitops` (Helm + Argo CD).

## Documentation

- [Phase 1 walkthrough — what was built and why](docs/phase-1-ci.md)
- Architecture decision records: [docs/adr](docs/adr)
