#!/usr/bin/env bash
# One-time Google Cloud setup so GitHub Actions can push images WITHOUT any stored key.
#
# Run it in Cloud Shell (https://shell.cloud.google.com), where you are already logged in:
#   PROJECT_ID=my-project GITHUB_REPO=owner/shortlink-app ./scripts/gcp-bootstrap.sh
#
# It is idempotent: safe to re-run. In phase 2 these resources move into Terraform.
#
# What it creates:
#   1. Artifact Registry repo "shortlink" (Docker, immutable tags)
#   2. Service account "github-ci" that may ONLY write to that repo
#   3. Workload Identity Federation: a pool + OIDC provider that trusts GitHub's token issuer,
#      restricted to pushes on the main branch of ONE repository
#   4. A binding letting that repository impersonate the service account
set -euo pipefail

PROJECT_ID="${PROJECT_ID:?set PROJECT_ID, e.g. PROJECT_ID=my-project}"
GITHUB_REPO="${GITHUB_REPO:?set GITHUB_REPO, e.g. GITHUB_REPO=owner/shortlink-app}"
REGION="${REGION:-europe-west1}"
AR_REPO="shortlink"
SA_NAME="github-ci"
POOL="github"
PROVIDER="shortlink-app"

SA_EMAIL="${SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"
step() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }

step "Using project ${PROJECT_ID}, region ${REGION}, repo ${GITHUB_REPO}"
gcloud config set project "${PROJECT_ID}" >/dev/null
PROJECT_NUMBER="$(gcloud projects describe "${PROJECT_ID}" --format='value(projectNumber)')"

step "Enabling APIs (Artifact Registry, IAM, STS, IAM Credentials)"
gcloud services enable \
  artifactregistry.googleapis.com \
  iam.googleapis.com \
  iamcredentials.googleapis.com \
  sts.googleapis.com

step "Artifact Registry repository '${AR_REPO}' (immutable tags: a tag can never be overwritten)"
if ! gcloud artifacts repositories describe "${AR_REPO}" --location="${REGION}" >/dev/null 2>&1; then
  gcloud artifacts repositories create "${AR_REPO}" \
    --repository-format=docker \
    --location="${REGION}" \
    --immutable-tags \
    --description="Shortlink container images (pushed by GitHub Actions)"
fi

step "Service account '${SA_NAME}'"
if ! gcloud iam service-accounts describe "${SA_EMAIL}" >/dev/null 2>&1; then
  gcloud iam service-accounts create "${SA_NAME}" --display-name="GitHub Actions CI (shortlink-app)"
fi

step "Least privilege: writer on THIS registry repo only (not project-wide)"
gcloud artifacts repositories add-iam-policy-binding "${AR_REPO}" \
  --location="${REGION}" \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/artifactregistry.writer" >/dev/null

step "Workload Identity pool '${POOL}'"
if ! gcloud iam workload-identity-pools describe "${POOL}" --location=global >/dev/null 2>&1; then
  gcloud iam workload-identity-pools create "${POOL}" --location=global --display-name="GitHub Actions"
fi

step "OIDC provider '${PROVIDER}' — trusts GitHub tokens only from ${GITHUB_REPO} on main"
# The attribute condition is the security boundary: a token from any other repo, a fork,
# or a pull request branch is rejected by Google before it can impersonate anything.
CONDITION="assertion.repository == '${GITHUB_REPO}' && assertion.ref == 'refs/heads/main'"
MAPPING="google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.ref=assertion.ref,attribute.actor=assertion.actor"
if gcloud iam workload-identity-pools providers describe "${PROVIDER}" \
  --location=global --workload-identity-pool="${POOL}" >/dev/null 2>&1; then
  gcloud iam workload-identity-pools providers update-oidc "${PROVIDER}" \
    --location=global --workload-identity-pool="${POOL}" \
    --attribute-mapping="${MAPPING}" --attribute-condition="${CONDITION}"
else
  gcloud iam workload-identity-pools providers create-oidc "${PROVIDER}" \
    --location=global --workload-identity-pool="${POOL}" \
    --issuer-uri="https://token.actions.githubusercontent.com" \
    --attribute-mapping="${MAPPING}" --attribute-condition="${CONDITION}"
fi

step "Allow ${GITHUB_REPO} to impersonate ${SA_EMAIL}"
gcloud iam service-accounts add-iam-policy-binding "${SA_EMAIL}" \
  --role="roles/iam.workloadIdentityUser" \
  --member="principalSet://iam.googleapis.com/projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/${POOL}/attribute.repository/${GITHUB_REPO}" >/dev/null

WIF_PROVIDER="projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/${POOL}/providers/${PROVIDER}"

cat <<EOF

✅ Done. Add these as GitHub *variables* (not secrets — none of them is sensitive):
   Repo → Settings → Secrets and variables → Actions → Variables tab → New repository variable

   GCP_PROJECT_ID       = ${PROJECT_ID}
   GCP_REGION           = ${REGION}
   GCP_WIF_PROVIDER     = ${WIF_PROVIDER}
   GCP_SERVICE_ACCOUNT  = ${SA_EMAIL}

Or with the GitHub CLI:
   gh variable set GCP_PROJECT_ID      --repo ${GITHUB_REPO} --body '${PROJECT_ID}'
   gh variable set GCP_REGION          --repo ${GITHUB_REPO} --body '${REGION}'
   gh variable set GCP_WIF_PROVIDER    --repo ${GITHUB_REPO} --body '${WIF_PROVIDER}'
   gh variable set GCP_SERVICE_ACCOUNT --repo ${GITHUB_REPO} --body '${SA_EMAIL}'
EOF
