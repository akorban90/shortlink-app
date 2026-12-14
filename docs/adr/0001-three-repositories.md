# ADR 0001 — Three repositories: app, infra, gitops

**Status:** accepted · **Date:** 2026-12-14

## Context
The platform has three kinds of change with different owners, cadences and blast radius:
application code (many times a day), cloud infrastructure (weekly, high blast radius),
and deployment state (every release, needs an audit trail).

## Decision
- `shortlink-app` — service code, Dockerfiles, CI that produces signed images.
- `shortlink-infra` — Terraform for cloud resources, with its own plan/apply pipeline.
- `shortlink-gitops` — Helm charts and per-environment values; Argo CD reconciles clusters from it.

## Consequences
- ✅ Least privilege: app CI can push images but cannot touch infra or deploy directly.
- ✅ Git history of `shortlink-gitops` is the deployment audit log; rollback = `git revert`.
- ✅ Infra changes get a separate, slower review path.
- ❌ Cross-repo changes (e.g. a new env var) need coordinated PRs.
- ❌ CI must open a PR in another repo to promote an image (solved in phase 4).
