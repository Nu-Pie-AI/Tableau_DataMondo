Subject: Tableau Builder agent ready for registration on DataMondo dev

Hi DataMondo team,

The Tableau Builder agent is deployed to its own Google Cloud project and its screen is in your screens bucket (`tableau-builder/`; thanks for the folder). The ready check says "Ready for registration".

**1. Please register it in Platform Admin**

| Field | Value |
|---|---|
| Slug | `tableau-builder` |
| Name | Tableau Builder |
| Description | Drop a data file (CSV, Excel, JSON or Parquet), shape a dashboard by chat or by clicking, and download it as a Tableau workbook. |
| Icon | `chart` |
| Contract version | 1 |
| Backend address | `https://agent-tableau-builder-api-rui62qkwqq-uc.a.run.app` |
| Screen address | `/agent-apps/tableau-builder/` |
| Health path | `/health` |
| Capabilities | `ai.invoke`, `org_shared_resources` (the member directory, used for sharing dashboards with colleagues) |
| Owner | Nu-Pie AI |
| Test organization | Nu-Pie AI (publish here first; everyone later, when we say so) |

The full manifest is `agent.json` in the repository (branch `tableau-builder` of Nu-Pie-AI/Tableau_DataMondo).

**2. Where it runs**
- Google Cloud project `agent-tableau-builder-dev`, region `us-central1`, in the nu-pie.com organization.
- The Cloud Run service is private. Only `datamondo-api-development-v2@datamondo-compassrouter.iam.gserviceaccount.com` has `run.invoker`.
- It has its own Cloud SQL for PostgreSQL database (schema `agent_tableau_builder`), connected over the local socket. The connection string is only in Secret Manager.
- Files go in its own private bucket, mounted at `/srv/data`.
- It runs as its own runtime account, which can reach only its secret, its bucket and its database.
- It holds no DataMondo secret: it checks passes with your public signing keys, and its AI calls go through your gateway with the person's pass.

**3. Ready check (`deploy/ready_check.py`, 14 Dec 2026): 23 passed, 0 warnings, 0 failed. Ready for registration**
```
PASS  agent.json slug is 'tableau-builder'
PASS  agent.json has a name
PASS  agent.json has a description
PASS  agent.json asks only for known capabilities
PASS  AGENT_SLUG is set correctly
PASS  PLATFORM_BASE_URL is DataMondo's address
PASS  APP_ENV is staging
PASS  DATABASE_URL comes from Secret Manager
PASS  runs as its own account agent-tableau-builder@agent-tableau-builder-dev.iam.gserviceaccount.com
PASS  files are kept in bucket agent-tableau-builder-dev-tableau-builder-data, mounted at /srv/data
PASS  the service is private
PASS  DataMondo's API account may call the service
PASS  a call without a token is refused
PASS  /health reports contract v1
PASS  health: settings ok
PASS  health: signing_keys ok
PASS  health: database ok
PASS  database link: local socket
PASS  the screen loads at /agent-apps/tableau-builder/
PASS  assets/index-DjydnLTo.js loads
PASS  no source map for assets/index-DjydnLTo.js
PASS  assets/index-NE6ZzOlZ.css loads
PASS  backend address for registration: https://agent-tableau-builder-api-rui62qkwqq-uc.a.run.app
```

The contract check (`deploy/contract_check.py`) on the same image passed 12 of 12 through the stand-in. It covers sign-in, the AI gateway, upload, reading the numbers, a click edit, the `.twbx` download, another organization seeing nothing, and an organization deletion.

**4. What it does, in short**
Someone drops a data file and gets a dashboard right away. They shape it by chat or by clicking, download it as a Tableau `.twbx`, and can share it with chosen colleagues or the whole organization; those people can view, download and copy it. Organization owners and admins see and delete all dashboards. Key findings come from the numbers, and the optional AI summary may only repeat numbers that are in those findings. Deletion events remove an organization's or a person's data and files.

Thanks!
