# Shortlink - a production-style DevOps platform

[![CI](https://github.com/akorban90/shortlink-app/actions/workflows/ci.yml/badge.svg)](https://github.com/akorban90/shortlink-app/actions/workflows/ci.yml)
[![CodeQL](https://github.com/akorban90/shortlink-app/actions/workflows/codeql.yml/badge.svg)](https://github.com/akorban90/shortlink-app/actions/workflows/codeql.yml)

A small URL shortener used as the workload for an **end-to-end, production-style DevOps platform**:
secure CI/CD, infrastructure as code, Kubernetes, GitOps, observability, policy and disaster recovery -
built first on **Google Cloud**, then ported to **AWS**.

The app is intentionally simple. The platform around it is the point.

## Architecture

```mermaid
flowchart TB
    fe["frontend<br/>nginx, static UI"] -- "/api, /r" --> api["api<br/>FastAPI"]
    api -- "queue click" --> redis[("Redis<br/>cache, queue")]
    redis -- "drain" --> worker["worker<br/>click counter"]
    worker -- "batch" --> pg[("Postgres")]
    api -- "links" --> pg

    classDef step fill:#e0e7ff,stroke:#4f46e5,color:#1e1b4b
    classDef store fill:#fef3c7,stroke:#d97706,color:#78350f
    class fe,api,worker step
    class redis,pg store
```

| Service | What it does | Why it exists (platform-wise) |
|---|---|---|
| `frontend` | Static UI behind unprivileged nginx; proxies `/api` and `/r` | Ingress/routing, security headers |
| `api` | Creates links, redirects, reports stats. `/healthz`, `/readyz`, `/metrics` | Probes, autoscaling, SLOs |
| `worker` | Drains the Redis click queue, batches counts into Postgres | Async processing, graceful shutdown, queue-depth alerting |

## CI/CD pipeline (phase 1)

```mermaid
flowchart TB
    subgraph every["On every push and pull request"]
        direction LR
        pr(["Push or PR"]) --> lint["Lint<br/>ruff, hadolint,<br/>shellcheck, actionlint"] & test["Unit tests<br/>pytest"]
        lint & test --> int["Integration<br/>compose + smoke test"] --> build["Build image"] --> gate{{"Trivy gate<br/>fixable HIGH<br/>or CRITICAL?"}}
    end

    subgraph onmain["Only on main"]
        direction LR
        auth["Log in to GCP<br/>OIDC, no keys"] --> push["Push to Artifact Registry<br/>+ SBOM, provenance"] --> sign["Sign<br/>cosign keyless"]
    end

    blocked["Blocked<br/>nothing is pushed"]
    every -- "Trivy: clean" --> onmain
    every -- "Trivy: found" --> blocked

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
    style every fill:transparent,stroke:#94a3b8,stroke-dasharray:4 3
    style onmain fill:transparent,stroke:#16a34a,stroke-dasharray:4 3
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

## Roadmap: the full platform

```mermaid
flowchart TB
    subgraph p1["1 · App CI (built)"]
        direction LR
        a1(["Push or PR<br/>shortlink-app"]) --> a2["Lint, tests,<br/>integration"] --> a3["Build image<br/>Trivy gate"] --> a4["Push + sign<br/>SBOM, provenance"]
    end

    subgraph p2["2 · Infrastructure as code"]
        direction LR
        b1(["Terraform PR<br/>shortlink-infra"]) --> b2["Plan posted<br/>on the PR"] --> b3["Approve"] --> b4["Apply<br/>VPC, GKE, SQL, Redis"]
    end

    subgraph p4["4 · GitOps delivery"]
        direction LR
        c1["New digest in<br/>shortlink-gitops"] --> c2["Argo CD<br/>syncs dev"] --> c3["Promotion PR<br/>dev to prod"] --> c4["Canary rollout<br/>in prod"]
    end

    subgraph run["3, 5, 6 · Running on GKE"]
        direction LR
        d1["Admission:<br/>signed images only"] --> d2["Helm releases<br/>ingress, TLS, secrets"] --> d3["Metrics, logs,<br/>traces, SLO alerts"]
    end

    subgraph p7["7 · Reliability"]
        direction LR
        e1["Backups,<br/>DR drill"] ~~~ e2["Chaos and<br/>load tests"] ~~~ e3["Postmortem"]
    end

    p8(["8 · Port to AWS<br/>EKS, ECR, RDS, ElastiCache"])

    p1 ~~~ p2 ~~~ p4
    p1 -- "signed image" --> p4
    p2 -- "cluster, databases" --> run
    p4 -- "deploy" --> run
    run -- "tested by" --> p7
    p7 -. "port" .-> p8

    classDef built fill:#dcfce7,stroke:#16a34a,color:#14532d
    classDef planned fill:#e0e7ff,stroke:#4f46e5,color:#1e1b4b
    classDef aws fill:#ffedd5,stroke:#ea580c,color:#7c2d12
    class a1,a2,a3,a4 built
    class b1,b2,b3,b4,c1,c2,c3,c4,d1,d2,d3,e1,e2,e3 planned
    class p8 aws
    style p1 fill:transparent,stroke:#16a34a
    style p2 fill:transparent,stroke:#94a3b8,stroke-dasharray:4 3
    style p4 fill:transparent,stroke:#94a3b8,stroke-dasharray:4 3
    style run fill:transparent,stroke:#94a3b8,stroke-dasharray:4 3
    style p7 fill:transparent,stroke:#94a3b8,stroke-dasharray:4 3
```

Green is built and verified. Blue, in dashed boxes, is planned.

1. ✅ **App CI.** Every push is linted, tested, integration-tested and scanned. `main` publishes signed images with an SBOM and provenance, logging in to GCP without any stored key.
2. ⏳ **Infrastructure as code.** Terraform in `shortlink-infra` creates the VPC, GKE, Cloud SQL and Memorystore. Every PR shows the plan; apply runs only after approval. State lives in GCS.
3. ⏳ **Kubernetes platform.** Helm charts with probes, limits, autoscaling and disruption budgets. Ingress with TLS (cert-manager), DNS (external-dns) and secrets from Secret Manager (External Secrets).
4. ⏳ **GitOps delivery.** Argo CD deploys whatever `shortlink-gitops` says. A new image goes to dev first, promotion to prod is a PR, and prod rolls out as a canary (Argo Rollouts). The same tested image is promoted, never rebuilt.
5. ⏳ **Observability.** Metrics (Prometheus, Grafana), logs (Loki) and traces (Tempo, OpenTelemetry). SLOs with alerts on what users actually feel.
6. ⏳ **Policy and security.** Kyverno admits only images signed by this repo's CI. NetworkPolicies deny traffic by default. Workload Identity instead of keys inside the cluster.
7. ⏳ **Reliability.** Backups that are actually restored, a disaster-recovery drill, chaos and k6 load tests, and a written postmortem.
8. ⏳ **AWS.** The same platform on EKS, ECR, RDS and ElastiCache, with GitHub OIDC to IAM roles.

Related repositories (added in later phases): `shortlink-infra` (Terraform) · `shortlink-gitops` (Helm + Argo CD).

## Documentation

- [Phase 1 walkthrough - what was built and why](docs/phase-1-ci.md)
- Architecture decision records: [docs/adr](docs/adr)
