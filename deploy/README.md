# Deploying Tableau Builder

The agent runs in its own Google Cloud project, with its own database, from its own repository. DataMondo is never rebuilt or redeployed for an agent change.

| Piece | What | Where |
| --- | --- | --- |
| Backend | Docker image (`backend/Dockerfile`), Cloud Run service `agent-tableau-builder-api` | Your project. Private: only DataMondo's API account may call it |
| Migrations | Same image with the `migrate` command, as Cloud Run job `agent-tableau-builder-migrate`, before each release | Schema `agent_tableau_builder` in your database |
| Database | PostgreSQL: Cloud SQL in your project, or another hosted PostgreSQL (see "Database" below) | DataMondo never connects to it |
| Files | Cloud Storage bucket, mounted into the service at `/srv/data` (`STORAGE_DIR`) | Your project. Only the runtime account can read or write it |
| Screen | Static files from `frontend/` (`bun run build`) | DataMondo's shared screens bucket, folder `tableau-builder/`, served at `/agent-apps/tableau-builder/` |

Use a Google Cloud project owned by your company's Google Cloud organization, not a personal account: the agent stores customers' data. A personal project is fine for trying things with test data.

Tableau Builder stores files (uploads, their Parquet copies, Tableau extracts and built workbooks), so it needs a data bucket in your project (step 2b). It does all its work inside the request, so no `--no-cpu-throttling`.

## Files

| File | Use |
| --- | --- |
| `github-actions/agent-tableau-builder.yml` | The deploy recipe for your repository's `.github/workflows/`: tests, contract check, deploy |
| `ready_check.py` | Run after deploying: checks the live service, its settings, who may call it, its health and the screen, the way DataMondo will. Send its summary with the handover |
| `setup_project.sh` | Steps 1 to 5 and 8 by hand from this machine, for a first deploy: project, Cloud SQL, secret (the password never leaves the pipe), data bucket, runtime account, image, schema, migrations, service, DataMondo's access, and the screen when its folder exists. Safe to run again |
| `contract_check.py` | Starts the built image with PostgreSQL and the platform stand-in and checks it the way DataMondo calls it. Makes no paid AI calls. Update its feature checks (one write, one read) when you replace the example |
| `../backend/Dockerfile` | Backend image (Python 3.12 slim, non-root, listens on `$PORT`). Pinned packages in `../backend/requirements.lock`: add a line there for every new runtime package |

Build and check locally (Docker running, the stand-in's `.venv` set up as in its README):

```bash
cd backend
docker build --build-context agent-kit=../../datamondo-agent-kit/python -t agent-tableau-builder-api:local .
cd ..
backend/.venv/Scripts/python deploy/contract_check.py --image agent-tableau-builder-api:local --standin ../datamondo-agent-kit/standin
```

Without Docker, run the same checks against the backend started on this machine (`uvicorn` on port 18120 with `PLATFORM_BASE_URL=http://127.0.0.1:18091`, `APP_ENV=development` and its migrations applied):

```bash
backend/.venv/Scripts/python deploy/contract_check.py --agent-url http://127.0.0.1:18120 --standin ../datamondo-agent-kit/standin
```

The feature checks upload a small CSV, read the dashboard and its numbers, make one click edit, download the `.twbx`, check another organization sees nothing, and send an organization deletion.

## Setup (once per environment)

You do steps 1 to 9 in your own project. Values for DataMondo's dev environment:

| Value | Dev |
| --- | --- |
| DataMondo's API address (`PLATFORM_BASE_URL`) | `https://datamondo-api-development-v2-gkql7whnaa-uc.a.run.app` |
| DataMondo's API service account | `datamondo-api-development-v2@datamondo-compassrouter.iam.gserviceaccount.com` |
| Screens bucket | `datamondo-agent-screens-dev-us-central1` |
| Region | `us-central1` (same as DataMondo, for speed) |

1. **Project and APIs**: turn on Cloud Run, Artifact Registry, Secret Manager and IAM Credentials (and Cloud SQL Admin if you use Cloud SQL).
2. **Database**: Cloud SQL for PostgreSQL, or another hosted PostgreSQL (read "Database" below first). In it, as the database owner:
   ```sql
   CREATE ROLE agent_tableau_builder_app LOGIN PASSWORD '<a long random password>';
   CREATE SCHEMA agent_tableau_builder AUTHORIZATION agent_tableau_builder_app;
   ALTER ROLE agent_tableau_builder_app SET search_path = agent_tableau_builder;
   ```
2b. **Data bucket**: a Cloud Storage bucket in the same region, for example `<project>-tableau-builder-data`, with uniform access, public access prevention on, and no other readers. Give only the runtime account (step 4) `roles/storage.objectUser` on it. Set its name as the GitHub variable `DATA_BUCKET` (step 7). The recipe mounts it at `/srv/data`. Files are kept until the dashboard, the person or the organization is deleted; add a lifecycle rule if the company wants a fixed retention (the spec suggests 30 days, not decided).
3. **Secret**: Secret Manager secret `agent-tableau-builder-database-url` holding the connection string. Cloud SQL: the socket form `postgresql://agent_tableau_builder_app:<password>@/<database>?host=/cloudsql/<project>:<region>:<instance>`. Another provider: its connection string with `sslmode=require`, or better `sslmode=verify-full`, which also checks the server's certificate. Never put it in the code, the repository, a plain Cloud Run setting or a chat.
4. **Runtime service account** `agent-tableau-builder@<project>.iam.gserviceaccount.com`: can read that one secret (`roles/secretmanager.secretAccessor` on it), read and write the data bucket (`roles/storage.objectUser` on that bucket only), and with Cloud SQL connect to the database (`roles/cloudsql.client`). Nothing else. Never run the service as the project's default compute account: it can change most of the project.
5. **Artifact Registry**: a Docker repository named `agents` in your region.
6. **Deploy account for GitHub**: workload identity federation for your repository (no stored keys) and a deploy service account that can push images, deploy Cloud Run services and jobs, and act as the runtime account.
7. **GitHub settings** in your repository (an environment per DataMondo environment, e.g. `dev`):
   - variables `GCP_PROJECT_ID`, `GCP_REGION`, `GCP_WORKLOAD_IDENTITY_PROVIDER`, `GCP_DEPLOY_SERVICE_ACCOUNT`, `PLATFORM_BASE_URL`, `SCREENS_BUCKET`, `DATA_BUCKET`, and with Cloud SQL `CLOUDSQL_INSTANCE` (`<project>:<region>:<instance>`)
   - secret `KIT_READ_TOKEN`: a fine-grained GitHub token with read-only "Contents" access to `Nu-Pie-AI/datamondo-agent-kit` only, so the recipe can check out the kit
8. **Deploy once** (push to `main`, or run the workflow by hand). Then let DataMondo call the service, and only DataMondo:
   ```bash
   gcloud run services add-iam-policy-binding agent-tableau-builder-api --project <project> --region <region> \
     --member serviceAccount:<DataMondo's API service account> --role roles/run.invoker
   ```
   DataMondo sends a Google token made for this service's address alone in `X-Serverless-Authorization`, and its signed pass in `Authorization`.
9. **Ready check**: run it, signed in to gcloud with your own account. Fix every FAIL line, deploy, and run it again until it says "Ready for registration":
   ```bash
   python deploy/ready_check.py --project <project>
   ```

**Deploying by hand** instead of with the recipe: use the recipe's own `gcloud` commands, and set the settings in one value split on `;` so none run together (a space between them joins two settings into one, and sign-in then fails for everyone):
```bash
--set-env-vars "^;^APP_ENV=staging;AGENT_SLUG=tableau-builder;PLATFORM_BASE_URL=<DataMondo's API address>"
```
Never pass the database address with `--set-env-vars`: always `--set-secrets`.

### What DataMondo does

- **At the start**, when it gives you access to the kit: makes the screen folder `tableau-builder/` in the screens bucket and lets only your Google account write there (and later your GitHub deploy account, if you send its address). Nobody else's agent can write to your folder, and you can't write to theirs.
- **After your handover** (about 10 minutes): registers the agent in Platform Admin with the values in `agent.json` (backend address, screen address `/agent-apps/tableau-builder/`, health path `/health`; Cloud Run reserves paths ending in "z", such as `/healthz`), runs DataMondo's health check, publishes it for a test organization, then for everyone when you're ready. Deletion events reach every registered agent; nothing to subscribe.

## Database

Cloud SQL in your project is the simplest safe choice: the connection never leaves Google Cloud and the ready check sees it as a local socket. Another hosted PostgreSQL (Neon, Supabase, AWS RDS and others) works too. Before customers' data goes into one, check each point; the first three are security:

- **Encrypted connection.** Use `sslmode=require` or stricter. The health check fails, and DataMondo hides the agent, when a deployed agent's database link isn't encrypted.
- **Reachable from the internet.** Cloud Run has no fixed address, so the database usually can't limit who connects by address: the password is the only lock. Use a long random password, a login that owns only the agent's schema, and keep the connection string only in Secret Manager.
- **Owned by the company.** The provider account must be the company's (a company email, at least two admins), not a personal one, so access can be removed when someone leaves.
- **Customers' data with another company.** The provider stores your customers' data: choose a region that fits your customers (for example India for Indian customers), and confirm the company accepts that provider.
- **Backups.** Free plans keep little history (Neon Free: 6 hours) and may suspend at their limits. Use a paid plan or your own backups before production.

## Good to know

- **Who is an admin**: a person whose DataMondo organization role is `owner` or `admin`.
- **The agent holds no DataMondo secret.** It checks passes with DataMondo's public signing keys and calls the AI gateway with the person's pass.
- **Screens are public files**: anyone who knows the address can download them, so never put data or keys in the screen. They run sandboxed and can talk to DataMondo only through the page's bridge.
- **Hosting outside Google Cloud** is not possible yet: DataMondo calls only Cloud Run addresses (`*.run.app`). Any Google Cloud project works.
- **Source maps** are built but not uploaded.

## Automatic deploys

Every push to the `tableau-builder` branch runs `.github/workflows/deploy-dev.yml` on GitHub: tests, contract check, then image, migrations, service and screen files to DataMondo dev. It can also be started by hand from the Actions tab ("Deploy to dev", "Run workflow").

- Google Cloud (`agent-tableau-builder-dev`): keyless sign-in pool `github`, provider `tableau-datamondo`, trusting only `Nu-Pie-AI/Tableau_DataMondo`. It acts as `agent-tableau-builder-deploy`, which can deploy Cloud Run (service and migration job), push images to `agents`, run as the runtime account, and write only `tableau-builder/` in the screens bucket.
- GitHub environment `dev`: variables `GCP_PROJECT_ID`, `GCP_REGION`, `SCREENS_BUCKET`, `GCP_DEPLOY_SERVICE_ACCOUNT`, `GCP_WORKLOAD_IDENTITY_PROVIDER`, and the secret `KIT_READ_TOKEN` (fine-grained token, read-only "Contents" on `Nu-Pie-AI/datamondo-agent-kit` only).
- The service and job keep their settings; a deploy only changes the image.
