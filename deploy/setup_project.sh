#!/usr/bin/env bash
# One-time setup of Tableau Builder's own Google Cloud project and a first deploy from this
# machine (deploy/README.md steps 1 to 5 and 8, by hand). Safe to run again: each step skips
# what already exists.
#
#   PROJECT_ID=agent-tableau-builder-dev BILLING_ACCOUNT=XXXXXX-XXXXXX-XXXXXX \
#     ORG_ID=417189274483 bash deploy/setup_project.sh
#
# Needs: gcloud signed in as someone who may create projects in the organization and link the
# billing account, Docker running, and the agent kit next to this repository.
# Costs: Cloud SQL db-f1-micro (about USD 10 a month while it exists), Cloud Run per use,
# a few cents of storage. Delete the project to stop all of it.
#
# The database password is made here and goes straight into Secret Manager: it is never
# printed, written to a file, or put in a Cloud Run setting.

set -euo pipefail
# Git Bash on Windows rewrites arguments like volume=data,mount-path=/srv/data into Windows
# paths: keep just those as written (turning it off for all breaks gcloud's own launcher).
export MSYS2_ARG_CONV_EXCL="volume="

: "${PROJECT_ID:?Set PROJECT_ID}"
: "${BILLING_ACCOUNT:?Set BILLING_ACCOUNT}"
ORG_ID="${ORG_ID:-}"
REGION="${REGION:-us-central1}"
PLATFORM_BASE_URL="${PLATFORM_BASE_URL:-https://datamondo-api-development-v2-gkql7whnaa-uc.a.run.app}"
DATAMONDO_SA="${DATAMONDO_SA:-datamondo-api-development-v2@datamondo-compassrouter.iam.gserviceaccount.com}"
SCREENS_BUCKET="${SCREENS_BUCKET:-datamondo-agent-screens-dev-us-central1}"

SLUG=tableau-builder
SERVICE=agent-tableau-builder-api
MIGRATE_JOB=agent-tableau-builder-migrate
SCHEMA_JOB=agent-tableau-builder-schema
INSTANCE=agent-tableau-builder-db
DATABASE=agents
DB_USER=agent_tableau_builder_app
SECRET=agent-tableau-builder-database-url
DATA_BUCKET="$PROJECT_ID-tableau-builder-data"
RUNTIME_SA="agent-tableau-builder@$PROJECT_ID.iam.gserviceaccount.com"
IMAGE="$REGION-docker.pkg.dev/$PROJECT_ID/agents/$SERVICE"
TAG="$(git rev-parse --short HEAD)"
CONNECTION="$PROJECT_ID:$REGION:$INSTANCE"
HERE="$(cd "$(dirname "$0")/.." && pwd)"
g() { gcloud --project "$PROJECT_ID" --quiet "$@"; }
step() { printf '\n== %s\n' "$*"; }

step "1. Project, billing and APIs"
if ! gcloud projects describe "$PROJECT_ID" >/dev/null 2>&1; then
  gcloud projects create "$PROJECT_ID" --name "Tableau Builder" ${ORG_ID:+--organization "$ORG_ID"}
fi
# Linking again counts against the billing account's project quota, so only when not linked.
if [ "$(gcloud billing projects describe "$PROJECT_ID" --format 'value(billingEnabled)')" != "True" ]; then
  gcloud billing projects link "$PROJECT_ID" --billing-account "$BILLING_ACCOUNT" >/dev/null
fi
g services enable run.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com \
  iamcredentials.googleapis.com sqladmin.googleapis.com storage.googleapis.com

step "2. Database (Cloud SQL for PostgreSQL)"
if ! g sql instances describe "$INSTANCE" >/dev/null 2>&1; then
  g sql instances create "$INSTANCE" --database-version POSTGRES_16 --edition ENTERPRISE \
    --tier db-f1-micro --region "$REGION" --storage-size 10 --storage-auto-increase \
    --backup-start-time 03:00
fi
g sql databases describe "$DATABASE" --instance "$INSTANCE" >/dev/null 2>&1 \
  || g sql databases create "$DATABASE" --instance "$INSTANCE"

step "3. Login and secret (the password never leaves this pipe)"
if ! g secrets describe "$SECRET" >/dev/null 2>&1; then
  PASSWORD="$(openssl rand -hex 24)"
  if g sql users list --instance "$INSTANCE" --format 'value(name)' | grep -qx "$DB_USER"; then
    g sql users set-password "$DB_USER" --instance "$INSTANCE" --password "$PASSWORD"
  else
    g sql users create "$DB_USER" --instance "$INSTANCE" --password "$PASSWORD"
  fi
  printf '%s' "postgresql://$DB_USER:$PASSWORD@/$DATABASE?host=/cloudsql/$CONNECTION" \
    | g secrets create "$SECRET" --data-file=- --replication-policy automatic
  unset PASSWORD
fi

step "2b. Data bucket"
gcloud storage buckets describe "gs://$DATA_BUCKET" >/dev/null 2>&1 \
  || gcloud storage buckets create "gs://$DATA_BUCKET" --project "$PROJECT_ID" --location "$REGION" \
       --uniform-bucket-level-access --public-access-prevention

step "4. Runtime account: this secret, this bucket, the database. Nothing else"
g iam service-accounts describe "$RUNTIME_SA" >/dev/null 2>&1 \
  || g iam service-accounts create agent-tableau-builder --display-name "Tableau Builder runtime"
g secrets add-iam-policy-binding "$SECRET" --member "serviceAccount:$RUNTIME_SA" \
  --role roles/secretmanager.secretAccessor >/dev/null
gcloud storage buckets add-iam-policy-binding "gs://$DATA_BUCKET" \
  --member "serviceAccount:$RUNTIME_SA" --role roles/storage.objectUser >/dev/null
g projects add-iam-policy-binding "$PROJECT_ID" --member "serviceAccount:$RUNTIME_SA" \
  --role roles/cloudsql.client --condition None >/dev/null

step "5. Image repository, build and push"
g artifacts repositories describe agents --location "$REGION" >/dev/null 2>&1 \
  || g artifacts repositories create agents --repository-format docker --location "$REGION"
gcloud auth configure-docker "$REGION-docker.pkg.dev" --quiet
(cd "$HERE/backend" && docker build --build-context agent-kit=../../datamondo-agent-kit/python \
  -t "$IMAGE:$TAG" .)
docker push "$IMAGE:$TAG"

CLOUD=(--image "$IMAGE:$TAG" --service-account "$RUNTIME_SA" --set-cloudsql-instances "$CONNECTION"
       --set-secrets "DATABASE_URL=$SECRET:latest")

step "The agent's schema, owned by its login, and its search path (one-off job)"
SCHEMA_SQL='import asyncio, os, asyncpg
async def main():
    con = await asyncpg.connect(os.environ["DATABASE_URL"].replace("+asyncpg", ""))
    await con.execute("CREATE SCHEMA IF NOT EXISTS agent_tableau_builder AUTHORIZATION CURRENT_USER")
    await con.execute("ALTER ROLE CURRENT_USER SET search_path = agent_tableau_builder")
    await con.close()
asyncio.run(main())'
g run jobs deploy "$SCHEMA_JOB" --region "$REGION" "${CLOUD[@]}" --command python \
  --args "^~^-c~$SCHEMA_SQL" --max-retries 0 --task-timeout 300
g run jobs execute "$SCHEMA_JOB" --region "$REGION" --wait

step "Migrations"
g run jobs deploy "$MIGRATE_JOB" --region "$REGION" "${CLOUD[@]}" --args migrate \
  --max-retries 0 --task-timeout 600
g run jobs execute "$MIGRATE_JOB" --region "$REGION" --wait

step "8. The backend service (private: only DataMondo may call it)"
g run deploy "$SERVICE" --region "$REGION" "${CLOUD[@]}" \
  --ingress all --no-allow-unauthenticated --execution-environment gen2 \
  --add-volume name=data,type=cloud-storage,bucket="$DATA_BUCKET" \
  --add-volume-mount volume=data,mount-path=/srv/data \
  --cpu 2 --memory 2Gi --concurrency 8 --timeout 300 --min-instances 0 --max-instances 5 \
  --set-env-vars "^;^APP_ENV=staging;AGENT_SLUG=$SLUG;PLATFORM_BASE_URL=$PLATFORM_BASE_URL"
g run services add-iam-policy-binding "$SERVICE" --region "$REGION" \
  --member "serviceAccount:$DATAMONDO_SA" --role roles/run.invoker >/dev/null

step "The screen (DataMondo must have given you write access to its folder)"
if gcloud storage ls "gs://$SCREENS_BUCKET/$SLUG/" >/dev/null 2>&1; then
  (cd "$HERE/frontend" && bun run build \
    && gcloud storage rsync dist/assets "gs://$SCREENS_BUCKET/$SLUG/assets" --recursive \
         --exclude '.*\.map$' --cache-control "public, max-age=31536000, immutable" \
    && gcloud storage cp dist/index.html "gs://$SCREENS_BUCKET/$SLUG/index.html" --cache-control "no-cache")
else
  echo "No access to gs://$SCREENS_BUCKET/$SLUG/ yet: ask DataMondo for it, then run this again."
fi

step "Done"
echo "Service: $(g run services describe "$SERVICE" --region "$REGION" --format 'value(status.url)')"
echo "Next: python deploy/ready_check.py --project $PROJECT_ID"
