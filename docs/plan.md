# Tableau Builder: plan

The template's steps, cut into the five phases of the plan doc (https://claude.ai/artifact/HXqDjh7WCtVamTyyctJgdn): 1 foundation (steps 1 to 3 without AI), 2 Tableau writer, 3 preview and AI first dashboard (steps 4 and 5), 4 editing, 5 full chart set and release (steps 6 to 8).

Each step ends with tests passing and a local commit. Nothing is pushed until asked. Mark a step done here when it is.

| Step | What | State |
|---|---|---|
| 0. Start | Created from the agent template. The example feature (team notes) runs: backend tests, screen tests, the contract check | **Done** |
| 1. Spec | Write `docs/spec.md` for this agent: who uses it, data, routes and rules, AI steps (what the model decides and what code checks), deletion events, screens. Same sections, as concretely as the example. Fill in `agent.json` (name, description, icon, capabilities) | **Done** (14 Dec 2026) |
| 2. Data | Replace `app/tableau_builder/models.py` with the spec's tables (each with `org_id`). Replace the initial migration in `backend/migrations/versions/` (nothing is deployed yet), or add one chained on it. List every table in `events.py` | **Done** (14 Dec 2026) |
| 3. Rules and routes | `service.py` (rules, organization-scoped queries), `router.py` (routes, `get_viewer` / `get_admin`), with tests in `backend/tests/`. Keep `test_platform.py`, updating its event tests to the new tables | **Done** for upload, profile, DuckDB data, rule-based dashboard, click edits, undo and redo (14 Dec 2026). Chat and export come with phases 2 to 4 |
| 4. AI steps | One `AiStep` per decision in `ai.py`: a tool, instructions, and a `check` that verifies the answer against evidence. Test the checks, a repair, and the no-AI path. Try it through the stand-in with a real model | **Done** (14 Dec 2026): `dashboard_create` (3 to 6 charts, checked against the profile, rules dashboard when AI is off or fails) and `dashboard_edit` (reply + up to 10 edit operations, checked by the same code as click edits) |
| 5. Screen | Replace `frontend/src/App.tsx` and `types.ts`, add calls to `api.ts`. Loading, error and empty states; light and dark; phone width. Check it in `/dev-host` | **Done** (14 Dec 2026): upload, Vega-Lite preview, chart menu with click-to-filter, chat, undo/redo, download. Checked in `/dev-host` in Chromium: light, dark, 390 px phone width, no console errors |
| 6. Ready for dev | Update the feature checks in `deploy/contract_check.py` (one write, one read, another organization, deletion). Build the image and run the check (`deploy/README.md`) | **Done** (14 Dec 2026): 11 of 11 checks pass with `--agent-url` against the local backend. Image built and checked with `--image` the same day: 12 of 12 pass (the image runs its own migrations) |
| 7. Self-review | Review the whole agent against the list below and fix what you find, with tests. Write what you checked in the open points | **Done** (14 Dec 2026), see below |
| 8. Deploy and ready check | Deploy with the recipe (`deploy/README.md`). Run `deploy/ready_check.py` until it says "Ready for registration". Hand over: its summary, `agent.json`, the backend address, the owner and a test organization | **Done** (14 Dec 2026): deployed to project `agent-tableau-builder-dev` with `deploy/setup_project.sh`; ready check 23 of 23, "Ready for registration". Handover in `deploy/handover-dev.md` (test organization Nu-Pie AI); waiting for DataMondo to register it |

## Self-review list

- **Organizations:** every query filters by `viewer.org_id`; another organization's row is 404. A test shows one organization can't read or change another's data.
- **Access:** every admin or role-only route checks on the server; a test calls it as an ordinary member and gets 403.
- **Points, money and limits:** balances can't go below zero; the same points can't be spent twice (rewards, payouts, transfers); paid or final records can't be changed back; amounts and their units agree. Tests cover two requests at once.
- **People:** colleagues are checked to be active members of the organization; long lists are looked up in batches of 20; a restricted directory is explained, not shown as "Former member".
- **Deletion:** `events.py` handles every table for `organization.deleted` and follows the spec for `user.deleted`; running it twice is safe.
- **Input:** text lengths and list sizes are limited; numbers have sensible ranges; the screen shows text as text (no raw HTML).
- **Secrets:** none in the code, the repository's history, the screen files or plain Cloud Run settings.

## Open points

Self-review, 14 Dec 2026:

- **Organizations:** every dashboard query filters by `org_id` and `owner_user_id` (`service.load`); `test_dashboards_are_private` shows another person and another organization get 404 and an empty list. The contract check repeats it through the stand-in.
- **Access:** no admin routes in v1 (spec: admins have no extra rights). Dashboards are private to their owner.
- **Two requests at once:** edits lock the dashboard row and check `base_version`; `test_two_edits_at_once_save_one_version` sends two together and gets one 200 and one 409.
- **Deletion:** `organization.deleted` and `user.deleted` remove rows and files, tested twice in a row; the contract check confirms the files are gone.
- **Input:** upload 50 MB, 1M rows, 200 columns; chat 1 to 1000 characters; up to 20 operations per edit, 10 per AI answer; titles, field names, filter values (50) and filters (10) are limited by the spec models. The screen renders text as text (no raw HTML).
- **Secrets:** none in the code or history (checked with grep); `DATABASE_URL` only through Secret Manager in the recipe.
- Fixed during review: the chat panel crashed the editor in current Chromium (`scrollIntoView` now returns a Promise, which an effect returned); clicking a bar did not offer "Filter to"; horizontal bars sorted upside down; long bar names were clipped; KPI cards were too tall on phones; the chat scrolled the whole page.

Still open:

- **Tableau Desktop test:** done 14 Dec 2026 in Tableau Desktop 2026.3. The workbooks as first built did not open (version 26.1 with `ManifestByVersion`; error D2E8DA72), though they passed the XSD. Fixed by writing them as Tableau writes its own (version 18.1, a list of format features, layout percentages, the map's country and background map); `validate.format_problems` now fails a build that drifts back. All 11 chart types open and each sheet's marks and totals match DuckDB. Still to do: open one in Tableau 2026.1 itself.
- **Layout in Tableau:** 14 Dec 2026. The dashboard has automatic size and a tiled layout: it fills the Tableau window and every chart keeps its place and share of the grid (checked at 1258×850 and 778×670 in Tableau 2026.3 by exporting the dashboard image). A table fits its zone's width and scrolls. Pies can't follow the window (Tableau draws them at a fixed size): each is sized for a 1200×700 dashboard from measured diameters, so it fits a laptop window and has room to spare on a bigger one. Color legends sit where the preview shows them, and the heatmap uses the preview's color ramp (checked in Tableau 2026.3).
- **Download inside DataMondo:** the screen saves the file with a link click; DataMondo's frame needs `allow-downloads` in its sandbox (works in `/dev-host`).
- **Proxy upload size:** DataMondo's proxy limit for request bodies is unknown; uploads near 50 MB may be refused there first.
- **Retention:** files stay until deleted; no 30-day expiry (the platform has no timers). A bucket lifecycle rule can do it (deploy/README.md step 2b).
- **Maps:** country and state only; city and postal code not supported.
- **People, sharing, history, models from DataMondo:** done 14 Dec 2026. A dashboard is private until its owner shares it with picked colleagues (DataMondo's member directory, capability `org_shared_resources`) or the whole organization; shared people view, download and copy; admins see and delete all. A history panel lists every version with who made it and lets the owner restore one. The chat's model picker lists the organization's enabled DataMondo models. Every change registers the dashboard's title with DataMondo for Platform Admin. Tried through the stand-in as Ana and Bea (share, read-only view, history, copy). The stand-in can't issue an admin pass, so admin rights are checked by the backend tests only. A directory closed to members blocks picking people (sharing with everyone still works); DataMondo's real directory and `register_items` aren't tried yet.
- **Image:** done 14 Dec 2026. `docker build` succeeded and `contract_check.py --image agent-tableau-builder-api:local` passed 12 of 12, including upload, chart numbers, a click edit and the `.twbx` download from inside the non-root image.
