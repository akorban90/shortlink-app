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
    user((User)) --> fe[frontend<br/>nginx, static UI]
    fe -- /api, /r --> api[api<br/>FastAPI]
    api -- links --> pg[(Postgres)]
    api -- cache + click queue --> redis[(Redis)]
    worker[worker<br/>click counter] -- drain queue --> redis
    worker -- batch update --> pg
```

| Service | What it does | Why it exists (platform-wise) |
|---|---|---|
| `frontend` | Static UI behind unprivileged nginx; proxies `/api` and `/r` | Ingress/routing, security headers |
| `api` | Creates links, redirects, reports stats. `/healthz`, `/readyz`, `/metrics` | Probes, autoscaling, SLOs |
| `worker` | Drains the Redis click queue, batches counts into Postgres | Async processing, graceful shutdown, queue-depth alerting |

## CI/CD pipeline (phase 1)

```mermaid
flowchart LR
    pr[Push / PR] --> lint[Lint<br/>ruff · hadolint<br/>shellcheck · actionlint]
    pr --> test[Unit tests<br/>pytest]
    lint --> int[Integration<br/>docker compose<br/>+ smoke test]
    test --> int
    int --> build[Build image]
    build --> scan{Trivy gate<br/>HIGH/CRITICAL}
    scan -- fail --> stop[❌ blocked]
    scan -- pass, main only --> auth[OIDC → GCP<br/>no stored keys]
    auth --> push[Push to<br/>Artifact Registry<br/>+ SBOM + provenance]
    push --> sign[cosign keyless<br/>signature]
```

**Security highlights**
- **No long-lived cloud credentials anywhere.** GitHub's OIDC token is exchanged for a short-lived GCP token via Workload Identity Federation, restricted to this repo's `main` branch.
- **Scan before push.** Images with fixable HIGH/CRITICAL CVEs never reach the registry; full results land in the GitHub Security tab.
- **Signed, attested images.** Every pushed image has a Sigstore signature, an SBOM and SLSA provenance. Tags are immutable (`sha-<commit>`).
- **Supply chain hygiene.** Actions pinned to commit SHAs, base images pinned to digests, Dependabot for all of them, CodeQL for our own code.
- **Hardened containers.** Multi-stage builds, non-root numeric UIDs, no pip in runtime images, OS packages patched at build time.

## Run it locally

```bash
docker compose up --build          # http://localhost:8080
./scripts/smoke-test.sh            # end-to-end check: create → redirect → click counted
make test lint                     # unit tests and linters (needs Python 3.13 + Docker)
```

## Roadmap

| Phase | Topic | Status |
|---|---|---|
| 1 | CI: tests, scanning, SBOM, signing, keyless auth to GCP | ✅ |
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
