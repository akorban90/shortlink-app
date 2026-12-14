#!/usr/bin/env bash
# End-to-end smoke test: create a link through the frontend, follow it, and
# check that the worker counted the click. Used locally and in CI.
set -euo pipefail

BASE_URL="${BASE_URL:-http://localhost:8080}"
TARGET="https://example.com/smoke-$(date +%s)"

echo "→ creating short link for ${TARGET}"
resp=$(curl -fsS -X POST "${BASE_URL}/api/links" -H 'Content-Type: application/json' -d "{\"url\":\"${TARGET}\"}")
code=$(echo "$resp" | python3 -c 'import json,sys; print(json.load(sys.stdin)["code"])')
echo "  code=${code}"

echo "→ following /r/${code}"
location=$(curl -fsS -o /dev/null -w '%{redirect_url}' "${BASE_URL}/r/${code}")
[[ "$location" == "$TARGET" ]] || { echo "✗ redirect went to '${location}'"; exit 1; }
echo "  redirected to ${location}"

echo "→ waiting for the worker to count the click"
for _ in $(seq 1 20); do
  clicks=$(curl -fsS "${BASE_URL}/api/links/${code}" | python3 -c 'import json,sys; print(json.load(sys.stdin)["clicks"])')
  if [[ "$clicks" -ge 1 ]]; then echo "✓ smoke test passed (clicks=${clicks})"; exit 0; fi
  sleep 1
done
echo "✗ click was never counted"; exit 1
