# ADR 0002 — Keyless CI authentication with OIDC and Workload Identity Federation

**Status:** accepted · **Date:** 2026-12-14

## Context
CI must push images to Google Artifact Registry. The traditional approach is a service-account
JSON key stored as a GitHub secret. Such keys never expire, are easy to exfiltrate from a
compromised build step, and are a leading cause of cloud credential leaks.

## Decision
Use GitHub's OIDC token, exchanged through GCP Workload Identity Federation for a ~1-hour
access token impersonating a dedicated `github-ci` service account.

- Provider attribute condition: `repository == 'akorban90/shortlink-app' && ref == 'refs/heads/main'`.
- The service account has `artifactregistry.writer` on the `shortlink` repository only.
- No service-account keys are created. (Phase 6: enforce with the org policy `iam.disableServiceAccountKeyCreation`.)

## Consequences
- ✅ Nothing to rotate, nothing to leak; credentials expire on their own.
- ✅ Pull requests and forks cannot publish images, by construction.
- ❌ Slightly more setup (pool, provider, binding) — automated in `scripts/gcp-bootstrap.sh`, moved to Terraform in phase 2.
- The AWS equivalent (phase 8) is an IAM OIDC identity provider + `AssumeRoleWithWebIdentity` with a `sub` condition.
