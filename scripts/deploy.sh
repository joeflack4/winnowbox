#!/usr/bin/env bash
# Builds and deploys Winnowbox to Cloud Run, then checks it. GitHub Actions runs this; it also works from a computer
# signed in to gcloud.
#
# Needs PROJECT_ID, REGION, RUNTIME_SA, BUILDER_SA and WIF_PROVIDER (`terraform output deploy_settings` shows them;
# the last gives the project number the service's address contains).
# Optional: GMAIL_MODE (demo|real, default demo), RUNNER_MODE (demo|disabled|routine|local, default demo),
# RUNNER_DELIVERY (callback|connector, default callback), SIGNUPS_OPEN (1 lets anyone make an account, default 0),
# CONNECTED_GMAIL_AI (off|clicks|all, default off: may an AI read a Gmail somebody else connected; see docs/SETUP.md),
# SKILLS_AI (0|1, default 0: the owner's library skills are answered by that model),
# HOSTED_AI (0|1, default 0: 1 lets every account switch on the hosted AI, paid with our Hugging Face token; needs
# LLM_MODE=huggingface),
# HOSTED_AI_DAILY_USD and HOSTED_AI_DAILY_USD_ALL (dollars a day of hosted AI for one person and for everyone; the app's
# default is 10 for each),
# LLM_MODE (off|huggingface, default off: who suggests labels in Fresh Start), LLM_MODEL,
# GOOGLE_SIGN_IN (1 turns on "Sign in with Google" and needs the secret winnowbox-google, default 0),
# GMAIL_CONNECT (1 lets people connect their own Gmail and needs the secret winnowbox-gmail-connect; paused keeps the
# secret, so that people can still disconnect, but uses no connected mailbox; default 0),
# TURNSTILE (1 turns on the bot check on sign-up and needs the secret winnowbox-turnstile, default 0),
# SIGNUP_ALERT_PER_HOUR (alert the owner above this many new accounts in an hour; the app's default is 10),
# DB_LOGINS (single|split, default single; split means the database has separate logins: the migrations run here,
# first, as the owner, and DATABASE_OWNER_URL is needed: docs/runbooks/separate-db-logins.md),
# HELP_URL (the help assistant's service; turns it on and needs the secret winnowbox-agents-app-key), SKIP_CHECK=1,
# CHECK_DELAY (seconds between check tries, default 3).
#
# Nothing here prints the service's address: it contains the project number, which must stay out of public logs.
set -euo pipefail
cd "$(dirname "$0")/.."

: "${PROJECT_ID:?}" "${REGION:?}" "${RUNTIME_SA:?}" "${BUILDER_SA:?}" "${WIF_PROVIDER:?}"
GMAIL_MODE="${GMAIL_MODE:-demo}"
RUNNER_MODE="${RUNNER_MODE:-demo}"
RUNNER_DELIVERY="${RUNNER_DELIVERY:-callback}"
SIGNUPS_OPEN="${SIGNUPS_OPEN:-0}"
LLM_MODE="${LLM_MODE:-off}"
LLM_MODEL="${LLM_MODEL:-}"
GOOGLE_SIGN_IN="${GOOGLE_SIGN_IN:-0}"
DB_LOGINS="${DB_LOGINS:-single}"
TURNSTILE="${TURNSTILE:-0}"
GMAIL_CONNECT="${GMAIL_CONNECT:-0}"
SIGNUP_ALERT_PER_HOUR="${SIGNUP_ALERT_PER_HOUR:-}"
HELP_URL="${HELP_URL:-}"
SKILLS_AI="${SKILLS_AI:-0}"
CONNECTED_GMAIL_AI="${CONNECTED_GMAIL_AI:-off}"
HOSTED_AI="${HOSTED_AI:-0}"
HOSTED_AI_DAILY_USD="${HOSTED_AI_DAILY_USD:-}"
HOSTED_AI_DAILY_USD_ALL="${HOSTED_AI_DAILY_USD_ALL:-}"
SERVICE="winnowbox"

case "$GMAIL_MODE" in demo | real) ;; *) echo "GMAIL_MODE must be demo or real." >&2; exit 2 ;; esac
case "$RUNNER_MODE" in demo | disabled | routine | local) ;; *) echo "RUNNER_MODE must be demo, disabled, routine or local." >&2; exit 2 ;; esac
case "$RUNNER_DELIVERY" in callback | connector) ;; *) echo "RUNNER_DELIVERY must be callback or connector." >&2; exit 2 ;; esac
case "$SIGNUPS_OPEN" in 0 | 1) ;; *) echo "SIGNUPS_OPEN must be 0 or 1." >&2; exit 2 ;; esac
case "$GOOGLE_SIGN_IN" in 0 | 1) ;; *) echo "GOOGLE_SIGN_IN must be 0 or 1." >&2; exit 2 ;; esac
case "$DB_LOGINS" in single) ;; split) : "${DATABASE_OWNER_URL:?DB_LOGINS=split needs DATABASE_OWNER_URL}" ;; *) echo "DB_LOGINS must be single or split." >&2; exit 2 ;; esac
case "$TURNSTILE" in 0 | 1) ;; *) echo "TURNSTILE must be 0 or 1." >&2; exit 2 ;; esac
case "$GMAIL_CONNECT" in 0 | 1 | paused) ;; *) echo "GMAIL_CONNECT must be 0, 1 or paused." >&2; exit 2 ;; esac
[[ "$SIGNUP_ALERT_PER_HOUR" =~ ^([1-9][0-9]{0,4})?$ ]] || { echo "SIGNUP_ALERT_PER_HOUR must be a whole number above 0." >&2; exit 2; }
[[ "$HELP_URL" =~ ^(https://[A-Za-z0-9.-]+(:[0-9]+)?/?)?$ ]] || { echo "HELP_URL must be an https address without a path." >&2; exit 2; }
case "$CONNECTED_GMAIL_AI" in off | clicks | all) ;; *) echo "CONNECTED_GMAIL_AI must be off, clicks or all." >&2; exit 2 ;; esac
case "$SKILLS_AI" in 0 | 1) ;; *) echo "SKILLS_AI must be 0 or 1." >&2; exit 2 ;; esac
case "$HOSTED_AI" in 0 | 1) ;; *) echo "HOSTED_AI must be 0 or 1." >&2; exit 2 ;; esac
if [ "$HOSTED_AI" = 1 ] && [ "$LLM_MODE" != huggingface ]; then
  echo "HOSTED_AI=1 needs LLM_MODE=huggingface." >&2
  exit 2
fi
for limit in HOSTED_AI_DAILY_USD HOSTED_AI_DAILY_USD_ALL; do
  [[ "${!limit}" =~ ^([0-9]{1,5}(\.[0-9]{1,6})?)?$ ]] || { echo "$limit must be a number of dollars." >&2; exit 2; }
done
case "$LLM_MODE" in off | huggingface) ;; *) echo "LLM_MODE must be off or huggingface." >&2; exit 2 ;; esac
[[ "$LLM_MODEL" =~ ^[A-Za-z0-9._:/-]*$ ]] || { echo "LLM_MODEL has unexpected characters." >&2; exit 2; }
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
ENV_VARS="GMAIL_MODE=${GMAIL_MODE},RUNNER_MODE=${RUNNER_MODE},RUNNER_DELIVERY=${RUNNER_DELIVERY},PUBLIC_BASE_URL=${BASE_URL},SIGNUPS_OPEN=${SIGNUPS_OPEN},LLM_MODE=${LLM_MODE}"
[ -n "$LLM_MODEL" ] && ENV_VARS="$ENV_VARS,LLM_MODEL=$LLM_MODEL"
[ "$SKILLS_AI" = 1 ] && ENV_VARS="$ENV_VARS,SKILLS_AI=1"
[ "$CONNECTED_GMAIL_AI" != off ] && ENV_VARS="$ENV_VARS,CONNECTED_GMAIL_AI=$CONNECTED_GMAIL_AI"
[ "$HOSTED_AI" = 1 ] && ENV_VARS="$ENV_VARS,HOSTED_AI=1"
[ -n "$HOSTED_AI_DAILY_USD" ] && ENV_VARS="$ENV_VARS,HOSTED_AI_DAILY_USD=$HOSTED_AI_DAILY_USD"
[ -n "$HOSTED_AI_DAILY_USD_ALL" ] && ENV_VARS="$ENV_VARS,HOSTED_AI_DAILY_USD_ALL=$HOSTED_AI_DAILY_USD_ALL"
[ -n "$SIGNUP_ALERT_PER_HOUR" ] && ENV_VARS="$ENV_VARS,SIGNUP_ALERT_PER_HOUR=$SIGNUP_ALERT_PER_HOUR"
# Named only when it is used, because a deploy fails when a secret it names doesn't exist.
[ "$LLM_MODE" = huggingface ] && SECRETS="$SECRETS,WINNOWBOX_HF=winnowbox-hf:latest"
[ "$GOOGLE_SIGN_IN" = 1 ] && SECRETS="$SECRETS,WINNOWBOX_GOOGLE=winnowbox-google:latest"
[ "$TURNSTILE" = 1 ] && SECRETS="$SECRETS,WINNOWBOX_TURNSTILE=winnowbox-turnstile:latest"
if [ -n "$HELP_URL" ]; then
  ENV_VARS="$ENV_VARS,HELP_URL=$HELP_URL"
  SECRETS="$SECRETS,HELP_APP_KEY=winnowbox-agents-app-key:latest"
fi
if [ "$GMAIL_CONNECT" != 0 ]; then
  SECRETS="$SECRETS,WINNOWBOX_GMAIL_CONNECT=winnowbox-gmail-connect:latest"
  [ "$GMAIL_CONNECT" = 1 ] && ENV_VARS="$ENV_VARS,GMAIL_CONNECT=1"
fi

# With separate logins the app can't migrate, so it happens here, before the new version starts. The owner's address
# stays in this step: it is never passed to Cloud Run.
if [ "$DB_LOGINS" = split ]; then
  venv="$(mktemp -d)"
  python3 -m venv "$venv"
  "$venv/bin/pip" install --quiet --disable-pip-version-check -r requirements.txt
  "$venv/bin/python" -m app.core.migrate
  rm -rf "$venv"
fi

gcloud run deploy "$SERVICE" --source . --quiet \
  --project "$PROJECT_ID" --region "$REGION" \
  --build-service-account "projects/$PROJECT_ID/serviceAccounts/$BUILDER_SA" --service-account "$RUNTIME_SA" \
  --no-invoker-iam-check --min-instances 0 --max-instances 1 --concurrency 40 --cpu 1 --memory 512Mi --timeout 60 \
  --set-env-vars "$ENV_VARS" --set-secrets "$SECRETS" >/dev/null

# Cloud Run gives a service two addresses, and `gcloud run services describe` may report the other one (with a random
# part). Keep the one above: the app's Origin check accepts a single address, and this is the one the owner is given.
# If its format ever changes, the checks below fail.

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
