# ADR 0003 - Scan before push, sign with Sigstore, immutable tags

**Status:** accepted · **Date:** 2026-12-14

## Context
We need confidence that whatever runs in the cluster was built by our CI from a reviewed commit
and had no known, fixable critical vulnerabilities at build time.

## Decision
1. **Scan before push.** Trivy gates on fixable HIGH/CRITICAL findings; nothing reaches the registry otherwise.
   Full results (incl. MEDIUM) go to the GitHub Security tab for visibility without blocking.
2. **Immutable tags.** Images are tagged `sha-<commit>`; the registry rejects overwriting a tag. No `latest`.
3. **Keyless signing** with cosign. The signature binds the image digest to this repository's workflow identity.
4. **SBOM + SLSA provenance** attached to every pushed image via BuildKit.

## Consequences
- ✅ In phase 6, Kyverno admits only images signed by this workflow - a stolen registry credential is not enough to deploy.
- ✅ Any running image traces back to an exact commit and CI run.
- ❌ A new CVE in a base image can block unrelated merges until it's patched. Mitigated by `ignore-unfixed`,
  Dependabot digest updates and, as a last resort, a time-boxed `.trivyignore` entry with a justification.
