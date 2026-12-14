# Tableau Builder: plan

The template's steps, cut into the five phases of the plan doc (https://claude.ai/artifact/HXqDjh7WCtVamTyyctJgdn): 1 foundation (steps 1 to 3 without AI), 2 Tableau writer, 3 preview and AI first dashboard (steps 4 and 5), 4 editing, 5 full chart set and release (steps 6 to 8).

Each step ends with tests passing and a local commit. Nothing is pushed until asked. Mark a step done here when it is.

| Step | What | State |
|---|---|---|
| 0. Start | Created from the agent template. The example feature (team notes) runs: backend tests, screen tests, the contract check | **Done** |
| 1. Spec | Write `docs/spec.md` for this agent: who uses it, data, routes and rules, AI steps (what the model decides and what code checks), deletion events, screens. Same sections, as concretely as the example. Fill in `agent.json` (name, description, icon, capabilities) | **Done** (14 Dec 2026) |
| 2. Data | Replace `app/tableau_builder/models.py` with the spec's tables (each with `org_id`). Replace the initial migration in `backend/migrations/versions/` (nothing is deployed yet), or add one chained on it. List every table in `events.py` | **Done** (14 Dec 2026) |
| 3. Rules and routes | `service.py` (rules, organization-scoped queries), `router.py` (routes, `get_viewer` / `get_admin`), with tests in `backend/tests/`. Keep `test_platform.py`, updating its event tests to the new tables | **Done** for upload, profile, DuckDB data, rule-based dashboard, click edits, undo and redo (14 Dec 2026). Chat and export come with phases 2 to 4 |
| 4. AI steps | One `AiStep` per decision in `ai.py`: a tool, instructions, and a `check` that verifies the answer against evidence. Test the checks, a repair, and the no-AI path. Try it through the stand-in with a real model | Not started |
| 5. Screen | Replace `frontend/src/App.tsx` and `types.ts`, add calls to `api.ts`. Loading, error and empty states; light and dark; phone width. Check it in `/dev-host` | Not started |
| 6. Ready for dev | Update the feature checks in `deploy/contract_check.py` (one write, one read, another organization, deletion). Build the image and run the check (`deploy/README.md`) | Not started |
| 7. Self-review | Review the whole agent against the list below and fix what you find, with tests. Write what you checked in the open points | Not started |
| 8. Deploy and ready check | Deploy with the recipe (`deploy/README.md`). Run `deploy/ready_check.py` until it says "Ready for registration". Hand over: its summary, `agent.json`, the backend address, the owner and a test organization | Not started |

## Self-review list

- **Organizations:** every query filters by `viewer.org_id`; another organization's row is 404. A test shows one organization can't read or change another's data.
- **Access:** every admin or role-only route checks on the server; a test calls it as an ordinary member and gets 403.
- **Points, money and limits:** balances can't go below zero; the same points can't be spent twice (rewards, payouts, transfers); paid or final records can't be changed back; amounts and their units agree. Tests cover two requests at once.
- **People:** colleagues are checked to be active members of the organization; long lists are looked up in batches of 20; a restricted directory is explained, not shown as "Former member".
- **Deletion:** `events.py` handles every table for `organization.deleted` and follows the spec for `user.deleted`; running it twice is safe.
- **Input:** text lengths and list sizes are limited; numbers have sensible ranges; the screen shows text as text (no raw HTML).
- **Secrets:** none in the code, the repository's history, the screen files or plain Cloud Run settings.

## Open points

- (none yet)
