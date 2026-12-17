#!/usr/bin/env bash
# Builds and deploys Winnowbox to Cloud Run, then checks it. GitHub Actions runs this; it also works from a computer
# signed in to gcloud.
#
# Needs PROJECT_ID, REGION, RUNTIME_SA, BUILDER_SA and WIF_PROVIDER (`terraform output deploy_settings` shows them;
# the last gives the project number the service's address contains).
# Optional: GMAIL_MODE (demo|real, default demo), RUNNER_MODE (demo|disabled|routine|local, default demo),
# RUNNER_DELIVERY (callback|connector, default callback), SKIP_CHECK=1,
# CHECK_DELAY (seconds between check tries, default 3).
#
# Nothing here prints the service's address: it contains the project number, which must stay out of public logs.
set -euo pipefail
cd "$(dirname "$0")/.."

: "${PROJECT_ID:?}" "${REGION:?}" "${RUNTIME_SA:?}" "${BUILDER_SA:?}" "${WIF_PROVIDER:?}"
GMAIL_MODE="${GMAIL_MODE:-demo}"
RUNNER_MODE="${RUNNER_MODE:-demo}"
RUNNER_DELIVERY="${RUNNER_DELIVERY:-callback}"
SERVICE="winnowbox"

case "$GMAIL_MODE" in demo | real) ;; *) echo "GMAIL_MODE must be demo or real." >&2; exit 2 ;; esac
case "$RUNNER_MODE" in demo | disabled | routine | local) ;; *) echo "RUNNER_MODE must be demo, disabled, routine or local." >&2; exit 2 ;; esac
case "$RUNNER_DELIVERY" in callback | connector) ;; *) echo "RUNNER_DELIVERY must be callback or connector." >&2; exit 2 ;; esac
if [ "$GMAIL_MODE" = real ] && [ "$RUNNER_MODE" = demo ]; then
  echo "GMAIL_MODE=real with RUNNER_MODE=demo is refused: a fake runner must never seem to act on real mail." >&2
  exit 2
fi

# Cloud Run's address is https://SERVICE-PROJECTNUMBER.REGION.run.app. The number is the second part of the provider path.
PROJECT_NUMBER="$(cut -d/ -f2 <<<"$WIF_PROVIDER")"
case "$PROJECT_NUMBER" in '' | *[!0-9]*) echo "WIF_PROVIDER should look like projects/NUMBER/locations/..." >&2; exit 2 ;; esac
echo "::add-mask::$PROJECT_NUMBER"
BASE_URL="https://${SERVICE}-${PROJECT_NUMBER}.${REGION}.run.app"

# The three secrets are Secret Manager references, not values. The names of the variables the app reads are in
# app/core/config.py.
SECRETS="WINNOWBOX_CORE=winnowbox-core:latest,WINNOWBOX_GMAIL=winnowbox-gmail:latest,WINNOWBOX_CLAUDE=winnowbox-claude:latest"
ENV_VARS="GMAIL_MODE=${GMAIL_MODE},RUNNER_MODE=${RUNNER_MODE},RUNNER_DELIVERY=${RUNNER_DELIVERY},PUBLIC_BASE_URL=${BASE_URL}"

gcloud run deploy "$SERVICE" --source . --quiet \
  --project "$PROJECT_ID" --region "$REGION" \
  --build-service-account "projects/$PROJECT_ID/serviceAccounts/$BUILDER_SA" --service-account "$RUNTIME_SA" \
  --no-invoker-iam-check --min-instances 0 --max-instances 1 --concurrency 40 --cpu 1 --memory 512Mi --timeout 60 \
  --set-env-vars "$ENV_VARS" --set-secrets "$SECRETS" >/dev/null

# If Cloud Run's real address differs from the one worked out above (a custom address, or a changed format), say so
# without printing it: the app's Origin check needs the right one.
ACTUAL_URL="$(gcloud run services describe "$SERVICE" --project "$PROJECT_ID" --region "$REGION" --format 'value(status.url)')"
if [ "$ACTUAL_URL" != "$BASE_URL" ]; then
  echo "The service's address is not the one PUBLIC_BASE_URL was set to; updating it." >&2
  gcloud run services update "$SERVICE" --quiet --project "$PROJECT_ID" --region "$REGION" \
    --update-env-vars "PUBLIC_BASE_URL=${ACTUAL_URL}" >/dev/null
  BASE_URL="$ACTUAL_URL"
fi

[ "${SKIP_CHECK:-0}" = 1 ] && { echo "Deployed. Check skipped."; exit 0; }

# The post-deploy check. It never signs in, and it prints no address and no body.
fetch() { # path -> "status body-has-root-div"
  curl --silent --show-error --location --max-time 30 --output /dev/null --write-out '%{http_code}' "$BASE_URL$1"
}
wait_for() { # path expected-status
  for _ in $(seq 1 10); do
    [ "$(fetch "$1" 2>/dev/null || true)" = "$2" ] && return 0
    sleep "${CHECK_DELAY:-3}"
  done
  echo "Check failed: $1 did not answer $2." >&2
  return 1
}
wait_for /api/health 200
wait_for / 200
wait_for /api/inbox 401
curl --silent --show-error --location --max-time 30 "$BASE_URL/" | grep -q '<div id="root">' || { echo "Check failed: / is not the app page." >&2; exit 1; }
echo "Deployed and checked: /api/health, / and /api/inbox answered as expected."
