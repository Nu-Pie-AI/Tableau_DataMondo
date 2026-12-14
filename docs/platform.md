# How Tableau Builder connects to DataMondo

The agent is a separate service. DataMondo shows its screen and forwards its API calls. The agent kit (`../datamondo-agent-kit`) does the platform parts. This page is all you need about the platform.

```
DataMondo page ──(sandboxed frame + bridge)──► Screen (React)
      │                                             │  token + X-DM-* headers (kit: createAgentApi)
      ▼                                             ▼
DataMondo agent proxy ──(signed pass)──► Agent API (FastAPI)  ──► own schema agent_tableau_builder
DataMondo AI gateway  ◄──(ai.invoke, kit PlatformClient)──┘
```

## Backend

| Need | How | Code |
|---|---|---|
| Who is calling | DataMondo forwards `/api/v1/agents/tableau-builder/<path>` to `/<path>` with `Authorization: Bearer <signed pass>`. `PassVerifier(KeySet(jwks_url), "tableau-builder").verify(token, require_project=False)` gives an `AgentPass`: `user_id`, `email`, `name`, `account_type`, `org_id`, `roles` (the person's org role: `owner`, `admin`, `member`; `user` for personal accounts), `capabilities` | `app/auth.py` |
| Admins and roles | The pass's `roles` hold the person's organization role. Organization `owner` and `admin` are the agent's admins (`viewer.is_admin`); nothing to set up. Roles DataMondo doesn't have (HR, manager, reviewer...) and any hierarchy are stored and checked by the agent | `app/auth.py` |
| Colleague search (optional) | `PlatformClient.list_members(pass, search="an")` (2+ characters) or `ids=[...]`: **at most 20 people per call**, active members only (someone who left comes back with no name: show "Former member"). Needs capability `org_shared_resources` in `agent.json`. **Restricted by default:** each organization's directory starts as admins-only, and ordinary members get `GatewayError("member_directory_restricted")` until an organization admin lets members see the directory. Say so in plain words, with that action | not in the example |
| Email | DataMondo sends only two fixed emails for agents, both for outside links (capability `public_links`): "someone shared this with you" (`email_share_link`, links to the agent's own public page only) and a one-time code (`email_link_code`). **There is no general email to members yet.** Show news inside the screen. Don't add your own email provider and don't store email addresses. A DataMondo notification email is planned | `datamondo_agent_kit/platform.py` |
| Time-based work | No timers or scheduled jobs. Work things out when they are asked for (a month's totals on the first request after the month closes) |  |
| AI | Define an `AiStep` (name, one `Tool`, instructions, a `check`) and call `run_ai_step(session, viewer, platform, step, text, model=...)`. It picks the model (`PlatformClient.list_models`), sends one tool call (`PlatformClient.send`), repairs malformed answers, records usage, and answers `None` when the AI can't be asked. Gateway errors: `CreditsInsufficient`, `ModelNotEnabled`, `RateLimited`, `ProviderFailed`, `GatewayUnavailable` (all `GatewayError`) | `app/core/ai_step.py`, example `app/tableau_builder/ai.py` |
| Database | `datamondo_agent_kit.db.create_agent_engine(url, schema)` pins `search_path` to the agent schema. Alembic uses `alembic_options(schema)` | `app/main.py`, `migrations/env.py` |
| Deletion events | `POST /platform/events`, header `X-DM-Event-Signature`. `EventVerifier(keys, "tableau-builder").verify(body, signature)` gives `type` and `subject_id`. `organization.deleted`: delete every row of that organization. `user.deleted` (applies in every organization): delete rows only about that person, keep shared history with their ID replaced (shown as "Former member"); say which per table in `docs/spec.md` section 6. Safe to receive twice | `app/main.py`, `app/tableau_builder/events.py` |
| Capabilities | Ask in `agent.json` only for what the agent uses: `ai.invoke` (AI gateway), `org_shared_resources` (colleague search), `public_links` (outside links and their emails), `projects` (the agent works inside a DataMondo project, like Web Dashboard: every pass then carries a project). `files`, `teams`, `usage` and `notifications` are in DataMondo's list but do nothing for agents yet |  |
| Health | `GET /health` answers `{"status": "ok", "contract_version": 1, "checks": {...}}`, or 503 when something a deploy can get wrong fails: the settings (`AGENT_SLUG`, `PLATFORM_BASE_URL`), DataMondo's signing keys, the database, or (deployed) an unencrypted database link. Keep these checks. Register `/health`, not `/healthz` (Cloud Run reserves paths ending in "z") | `app/main.py` |
| Errors | `{"error": {"code", "message", "request_id"}}`, the same shape as DataMondo | `app/core/exceptions.py` |

## Screen

| Need | How |
|---|---|
| Account and token | `connectHost()` from `@datamondo/agent-kit` (in `../datamondo-agent-kit/web`). The page sends `dm.init` (user, organization, theme). The screen asks for short-lived tokens with `dm.token.request`. Outside DataMondo (local dev) use `standaloneHost()` |
| API calls | `createAgentApi({ host, slug: "tableau-builder" })` adds the token and `X-DM-*` headers and calls `/api/v1/agents/tableau-builder/...` |
| Theme | `loadLiveTheme` / `applyTheme` follow DataMondo's light and dark mode |

## Locally: the stand-in plays DataMondo

`../datamondo-agent-kit/standin` (port 8090) issues test passes, serves test keys, answers the member search with three test people (Ana, Bea, Ben) and plays the AI gateway: by default a scripted provider that makes no calls (it echoes; good for checking wiring), or a real model (`STANDIN_PROVIDER=openai_compatible`, `STANDIN_PROVIDER_BASE_URL`, `STANDIN_MODELS`, and a key in `standin/.env`, never committed). See the stand-in's README. Settings:
- `STANDIN_AGENTS=tableau-builder=http://127.0.0.1:8120` (comma-separate several agents)
- Passes are organization passes with role `member` by default (`STANDIN_ORG_ID` sets the organization). The stand-in can't issue an `admin` role yet, so admin screens are tested with the backend tests, which mint their own passes

A request with `Authorization: Bearer person:bea` acts as Bea.

## On DataMondo dev (full steps in `deploy/README.md`)

1. In your own Google Cloud project: a PostgreSQL database (Cloud SQL, or another hosted PostgreSQL with an encrypted connection; `deploy/README.md` "Database" lists what to check), login `agent_tableau_builder_app`, schema `agent_tableau_builder`; the Cloud Run service `agent-tableau-builder-api` (private: only DataMondo's API service account may call it) and the migration job `agent-tableau-builder-migrate`.
2. The screen files go to the folder `tableau-builder/` in DataMondo's shared screens bucket, served at `/agent-apps/tableau-builder/`. DataMondo makes the folder when it gives you access to the kit. DataMondo forwards `/api/v1/agents/tableau-builder/*` to your service once it is registered.
3. Run `deploy/ready_check.py` until it says "Ready for registration", then hand over (plan step 8). The DataMondo team registers `agent.json` in Platform Admin, runs the health check, publishes for a test organization, then for everyone.

## Something missing?

If the agent needs something from DataMondo that this page doesn't list, write it in the open points of `docs/spec.md` and ask the DataMondo team. Don't work around it: if a second agent would need it too, it may belong in DataMondo.
