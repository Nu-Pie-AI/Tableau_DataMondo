# Tableau Builder

An agent on the DataMondo agent platform, contract v1. People open it from DataMondo's Agents menu at `/agents/tableau-builder`; its screen is served at `/agent-apps/tableau-builder/`.

It starts as the agent template: a working example feature (team notes, with an AI title and tags) that shows every platform pattern. Replace the example with this agent's own feature, following `docs/plan.md`.

## Stay in this folder

Everything needed to build this agent is here:
- `docs/spec.md`: what the agent does (data, rules, AI steps, screens). **The source of truth.** Write it first.
- `docs/platform.md`: how the agent connects to DataMondo through the agent kit. All you need about the platform.
- `docs/plan.md`: the steps, in order, and what is done.

Don't read DataMondo's code, other agents or other repositories to work out what to build. The only outside dependency is the agent kit, in `../datamondo-agent-kit` (Python `python/`, screen `web/`, local stand-in `standin/`). Read its files only when you need a function's exact signature.

## Layout

| Path | What | Change it? |
|---|---|---|
| `agent.json` | Manifest registered in DataMondo's Platform Admin | Name, description, icon, capabilities |
| `backend/app/main.py` | FastAPI app: health, platform events, routers | Rarely |
| `backend/app/auth.py` | Signed pass → `Viewer` (org, user, admin) | Only if the agent works per project or for personal accounts |
| `backend/app/core/ai_step.py` | **Every AI call**: one checked tool call, repairs, usage in `ai_usage` | No: use `AiStep` + `run_ai_step` |
| `backend/app/core/` | Settings, errors, the table base and `ai_usage` | Rarely |
| `backend/app/tableau_builder/` | **The feature**: `models.py`, `ai.py` (its AI steps), `service.py` (rules), `router.py` (routes), `events.py` (deletion events) | Yes: replace the example |
| `backend/migrations/` | Alembic, own schema `agent_tableau_builder` | Add a migration per table change |
| `backend/tests/` | pytest. `test_platform.py` checks the contract basics: keep it | Yes |
| `frontend/` | React + Vite screen (`src/App.tsx` is the example) | Yes |
| `deploy/` | Contract check, deploy recipe (draft), setup list | Names only |

## Run and test (Windows, PowerShell or Git Bash)

Local database: a PostgreSQL in Docker (the workspace uses container `wd-uat-pg`, port 55462). Once, as the database owner:

```sql
CREATE ROLE agent_tableau_builder_app LOGIN PASSWORD 'local-test-only';
CREATE SCHEMA agent_tableau_builder AUTHORIZATION agent_tableau_builder_app;
CREATE SCHEMA agent_tableau_builder_test AUTHORIZATION agent_tableau_builder_app;
ALTER ROLE agent_tableau_builder_app SET search_path = agent_tableau_builder;
```

```bash
cd backend
uv venv --python 3.12 .venv
uv pip install --python .venv -e "../../datamondo-agent-kit/python[db]" -e ".[dev]"
cp .env.example .env
.venv/Scripts/python -m alembic upgrade head
.venv/Scripts/python -m ruff check app tests migrations
.venv/Scripts/python -m pytest -q
.venv/Scripts/python -m app.main      # serves on 127.0.0.1:8120
```

Screen (`frontend/`, bun):

```bash
cd frontend
bun install
bun run typecheck
bun test ./src
bun run build
bun run dev            # 127.0.0.1:4480; open /dev-host (plays DataMondo's page) or /agent-apps/tableau-builder/?person=bea&theme=dark
```

Through the stand-in (port 8090, `STANDIN_AGENTS` must include `tableau-builder=http://127.0.0.1:8120`), calls go to `http://127.0.0.1:8090/api/v1/agents/tableau-builder/...`. See `docs/platform.md`.

Image and contract check (Docker): see `deploy/README.md`.

## Rules

- **Every query is scoped to the pass's organization** (`viewer.org_id`). One organization never sees another's rows; another organization's row is "not found" (404), never "forbidden".
- **Access is checked on the server**, never just by hiding things in the screen.
- **No hardcoded meaning rules.** The AI decides what text and data mean. Code checks the AI's answer against evidence (quoted words must really be in the text, numbers must match the data). No word lists or keyword matching.
- **Every AI call goes through `app/core/ai_step.py`** (an `AiStep` with one tool and a `check`). Never call a model provider directly; the kit's `PlatformClient` reaches DataMondo's AI gateway, which bills the organization.
- **Work without AI.** When `run_ai_step` answers `None` (no credits, no model, repairs exhausted), the feature still does something sensible and says so.
- New tables or columns: an Alembic migration in `backend/migrations/versions/`, named `YYYYMMDD_tableau_builder_<what>.py`, chained on the latest. Every table has `org_id`, and `events.py` deletes it.
- Tests come with every change. Commits: `feat:`/`fix:`/`docs:` + what and why. Commit locally; push only when asked.
- Plain language in user-facing text and docs: short sentences, the server's error messages written for the person.
