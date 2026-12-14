# Tableau Builder: design

How the Tableau Builder agent is built on the DataMondo agent kit. `docs/spec.md` says **what** the agent does (routes, rules, messages); this file says **how** the parts fit, and the shapes they share. Where the two differ, `docs/spec.md` wins and this file is fixed.

Plan doc (why, phases, risks): https://claude.ai/artifact/HXqDjh7WCtVamTyyctJgdn

Status: draft, 14 Dec 2026. Nothing built yet.

## 1. Goal

A person drops one data file (CSV or other delimited text, Excel, OpenDocument, JSON or Parquet) and gets a dashboard on screen in one step. They change it by chat or by clicking a chart, then download a Tableau `.twbx` that opens in Tableau Desktop 2026.1 or later and shows the same charts with the same numbers.

## 2. Design rules

1. **One spec.** The dashboard is one JSON document, the *dashboard spec* (section 4). The preview and the `.twbx` are both built from it by code. Nothing else holds dashboard state.
2. **The AI never writes Tableau XML or numbers.** It returns edit operations (section 5) on the spec. Code checks each one against the dataset profile.
3. **Every number comes from DuckDB.** The preview shows query results; the `.twbx` carries the same data as a `.hyper` extract, aggregated by Tableau with the same functions.
4. **Click edits need no AI.** They send operations directly: instant and free.
5. **Works without AI.** Rules build a default dashboard; click editing works fully; chat says it is unavailable.
6. **Template rules stand**: every query scoped to `viewer.org_id`, every AI call through `app/core/ai_step.py`, a migration per table change, tests with every change.

## 3. Parts

```
Screen (React, kit web) ──createAgentApi──► DataMondo proxy ──signed pass──► Agent API (FastAPI)
                                                                              │
   upload ──► ingest.py ──► Parquet in bucket ──► profile.py ──► profile JSON │
                                                     │                        │
                                   rules.py / ai.py ─┴─► dashboard spec ◄── ops.py ◄── chat (ai.py) / click
                                                              │
                                      query.py (DuckDB) ◄─────┼─────► tableau/ (twb + hyper ──► twbx)
                                              │               │
                                   chart data ▼               ▼
                                 Screen: vegalite.ts      download
```

| Module | Job | Notes |
| --- | --- | --- |
| `app/tableau_builder/ingest.py` | Read `.csv`/`.tsv`/`.txt`, `.xlsx`/`.xlsm`/`.xlsb`/`.xls`/`.ods`, `.json`/`.jsonl`/`.ndjson`, `.parquet`; pick the sheet; clean headers; write Parquet | Text: DuckDB `read_csv` with sniffing. Spreadsheets: `python-calamine` via pandas. JSON and Parquet: DuckDB, types mapped to the six, nested values refused. Headers trimmed, blank ones named `Column N`, duplicates suffixed `(2)` |
| `profile.py` | Column profile (section 4.1) | Pure code, DuckDB `SUMMARIZE` + type checks. No AI |
| `rules.py` | Default dashboard from the profile | Used when AI is unavailable and as the AI's fallback |
| `ai.py` | `AiStep`s `dashboard_create`, `dashboard_edit` (section 6) | Each returns operations; `check` validates them with `ops.py` |
| `ops.py` | Apply and validate operations on a spec | The only code that changes a spec |
| `query.py` | Spec chart → SQL → rows | DuckDB on the Parquet, parameters bound, never string-built from user text |
| `tableau/` | Spec + Parquet → `.twb` + `.hyper` → `.twbx` | Section 7 |
| `service.py`, `router.py`, `models.py`, `events.py` | Template roles | Replace the example |
| `frontend/src/` | Upload, dashboard grid, chart menu, chat, download | Sections 8 and 9 |

Storage: one Cloud Storage bucket in our project, paths `org/<org_id>/datasets/<id>/source.<ext>`, `.../data.parquet`, `org/<org_id>/exports/<dashboard_id>/<version>.twbx`. Service account has access only to this bucket.

## 4. Shared shapes

### 4.1 Dataset profile

```json
{
  "dataset_id": "uuid",
  "file_name": "sales.xlsx",
  "sheet": "Orders",
  "row_count": 9994,
  "columns": [
    {
      "name": "Order Date",
      "type": "date",
      "role": "dimension",
      "nulls": 0,
      "distinct": 1237,
      "min": "2023-01-03",
      "max": "2026-12-30",
      "top_values": null,
      "geo": null
    },
    {
      "name": "Sales",
      "type": "number",
      "role": "measure",
      "nulls": 0,
      "distinct": 5825,
      "min": 0.44,
      "max": 22638.48,
      "top_values": null,
      "geo": null
    }
  ]
}
```

- `type`: `text`, `integer`, `number`, `date`, `datetime`, `boolean`.
- `role`: numbers are `measure` unless they look like ids or codes (distinct = row count, or integer with few distinct values); everything else `dimension`. The person can flip a role by click.
- `geo`: `country`, `state`, `city`, `postal` or null. Set only when at least 90% of distinct values match a built-in list (code check, no AI).
- `top_values`: up to 20 most common values for text columns.

### 4.2 Dashboard spec (version 1)

```json
{
  "spec_version": 1,
  "title": "Sales overview",
  "dataset_id": "uuid",
  "grid": { "columns": 12, "row_height": 80 },
  "filters": [
    { "id": "f1", "field": "Region", "op": "in", "values": ["West", "East"] }
  ],
  "charts": [
    {
      "id": "c1",
      "title": "Sales by month",
      "type": "line",
      "x": { "field": "Order Date", "date_part": "month" },
      "y": { "field": "Sales", "agg": "sum" },
      "color": { "field": null, "value": null },
      "sort": null,
      "filters": [],
      "position": { "col": 0, "row": 0, "w": 8, "h": 4 }
    },
    {
      "id": "c2",
      "title": "Total profit",
      "type": "kpi",
      "x": null,
      "y": { "field": "Profit", "agg": "sum" },
      "color": { "field": null, "value": null },
      "sort": null,
      "filters": [],
      "position": { "col": 8, "row": 0, "w": 4, "h": 2 }
    }
  ],
  "theme": { "palette": "tableau10", "font_size": "normal" }
}
```

- Chart `type`: `bar`, `bar_horizontal`, `bar_stacked`, `line`, `area`, `scatter`, `pie`, `kpi`, `table`, `heatmap`, `map`.
- `agg`: `sum`, `avg`, `count`, `countd`, `min`, `max`, `none` (scatter, table).
- `date_part`: `year`, `quarter`, `month`, `week`, `day`, or null.
- `sort`: `{ "by": "x" | "y", "dir": "asc" | "desc" }` or null.
- Filter `op`: `in`, `not_in`, `between` (numbers, dates), `last_n` (`{ "n": 12, "unit": "month" }`).
- Limits: 1 to 12 charts; positions inside 12 columns; charts don't overlap; titles at most 80 characters.
- A JSON Schema for this lives in `app/tableau_builder/spec_schema.json` and in `frontend/src/spec.ts` (generated from it).

### 4.3 Chart data (screen)

`GET /dashboards/{id}/data` answers `{ "charts": { "c1": { "rows": [...], "truncated": false } } }`. Rows are aggregated; at most 5,000 per chart (top N by the y value when more, and `truncated: true`).

## 5. Edit operations

The only way a spec changes, from chat, click or the first build.

| Op | Fields | Checks |
| --- | --- | --- |
| `add_chart` | `chart` (full chart minus `id`) | Fields exist; agg fits the type; fits the grid (code places it if `position` is missing) |
| `remove_chart` | `chart_id` | Exists; at least one chart left |
| `set_chart_type` | `chart_id`, `type` | Type works with the chart's fields (e.g. `map` needs a `geo` field) |
| `set_field` | `chart_id`, `axis` (`x`, `y`), `field`, `agg`?, `date_part`? | Field exists; `agg` on a text field only `count`/`countd` |
| `set_color` | `chart_id`, `field` or `value` | Field is a dimension with at most 20 values, or value is a palette color |
| `set_sort` | `chart_id`, `sort` | |
| `add_filter` / `remove_filter` | `scope` (`dashboard` or chart id), filter | Field exists; values exist in `top_values` or range |
| `set_title` | `chart_id` or `dashboard`, `title` | 1 to 80 characters |
| `move_chart` / `resize_chart` | `chart_id`, `position` | Inside grid, no overlap |
| `set_theme` | `theme` | Known palette |

`ops.apply(spec, ops, profile) -> (new_spec, problems)`: all or nothing. Each successful apply saves a new row in `dashboard_versions` with `source` = `ai_create`, `rules`, `chat` or `click`.

## 6. AI steps

Both go through `run_ai_step`. The "text" sent is a JSON block: the profile (names, types, roles, ranges, top values; never raw rows) plus, for edits, the current spec and the person's message.

**`dashboard_create`** (tool `submit_dashboard`): input profile. Answer: `title` and a list of `add_chart` ops (3 to 6). Check: `ops.apply` on an empty spec; problems go back for repair. Fails → `rules.py` dashboard.

**`dashboard_edit`** (tool `submit_edit`): input profile, spec, selected chart id (if any), message. Answer: `reply` (one sentence for the person) and `ops` (0 or more). Zero ops with a question in `reply` is allowed ("Which chart do you mean?"). Check: `ops.apply`. Fails → chat answers "I couldn't make that change. Try the chart menu." and the spec is unchanged.

Only these fields go to the model; uploaded rows never do. Every call is recorded in `ai_usage` by the template.

## 7. Tableau writer (`app/tableau_builder/tableau/`)

```
tableau/
  golden/            # one .twb per chart type, saved from Tableau Desktop 2026.1 on sample.hyper
  templates/         # Jinja2 XML pieces made from golden/: datasource, worksheet_<type>, dashboard, zone
  xsd/twb_2026.1.0.xsd   # from github.com/tableau/tableau-document-schemas
  hyper.py           # Parquet -> .hyper (tableauhyperapi), table Extract.Extract
  twb.py             # spec -> .twb XML (lxml)
  package.py         # .twb + .hyper -> .twbx zip
  validate.py        # XSD check + reference check
```

- `<workbook>` `version` and `original-version` match the XSD (`26.1` for 2026.1).
- Datasource: one extract connection to `Data/Extracts/<dataset>.hyper`; one `<column>` per profile column with `datatype` (`string`, `integer`, `real`, `date`, `datetime`, `boolean`) and `role` (`dimension`, `measure`).
- Each chart → one `<worksheet>` named by the chart title (made unique), with rows, columns, mark class, encodings, sort and filters from its template.
- Dashboard: one `<dashboard>` with automatic size (it fills the Tableau window). The grid becomes Tableau's tiled layout: nested row and column containers, gaps as blank zones. Containers of equal parts distribute evenly; a part smaller than its biggest sibling keeps its grid size in pixels (`row_height` per row, 100 px per column) and runs of biggest parts share the rest evenly. Tableau would otherwise size each sheet to its content. A layout that can't be cut into rows and columns keeps those charts floating. A chart whose preview shows a color legend (a color field, a pie, a heatmap) gets Tableau's color legend at its right, 140 px wide. The heatmap carries the preview's color ramp (`HEAT_RAMP`, two colors shared by `twb.py` and `vegalite.ts`), so Tableau doesn't pick its own. Dashboard filters become quick filters on every sheet using that field.
- Filters in the spec become Tableau filters, not extract filters: the full data ships, so people can change them in Tableau.
- `validate.py` runs on every build: XSD, then every `<column>` reference, worksheet name and zone name resolves. A failed check is a 500 with code `export_failed` and is logged; it is never shown as a download.
- `.twbx` layout: `<name>.twb` at the root, `Data/Extracts/<dataset>.hyper`.

CI (`tests/test_tableau_roundtrip.py`, marked slow): build every chart type from `tests/data/sample.csv`, validate, and when `TABLEAU_VALIDATE_URL` is set, send the `.twb` to Tableau's REST validation. A manual check per chart type in Tableau Desktop before the type ships: it opens, and totals match DuckDB.

## 8. Preview (`frontend/src/preview/`)

- `vegalite.ts`: chart → Vega-Lite spec, one function per chart type, paired with its Tableau template. Data comes from section 4.3.
- `theme.ts`: Tableau 10 palette, axis and grid look, follows DataMondo light and dark (kit `applyTheme`).
- Grid: CSS grid with 12 columns; `position` maps directly.
- Map type: Vega-Lite geoshape with bundled world and US state outlines (no map tiles, no outside calls).
- The screen says "Preview: Tableau may differ slightly in fonts and spacing."

## 9. Screen

One page, three areas:

```
┌───────────────────────────────────────────────────────────────┐
│ Title (click to rename)        Undo  Redo   [Download .twbx]  │
├───────────────────────────────────────────────┬───────────────┤
│                                               │ Chat          │
│   Dashboard grid (charts)                     │  messages     │
│   click a chart → selected + menu             │               │
│                                               │ [ type here ] │
└───────────────────────────────────────────────┴───────────────┘
```

- **Empty state**: a drop zone, "Drop a data file", accepted types and size limit. Multi-sheet Excel: a sheet picker appears only then.
- **Building**: progress lines ("Reading file", "Choosing charts") then the dashboard.
- **Chart menu** (on click): Type, X, Y (with aggregation), Color, Sort, Filter, Title, Remove. Field lists come from the profile. Clicking a bar or point offers "Filter to West".
- **Chat**: when a chart is selected, the input says "Ask about: Sales by month". Replies show what changed ("Changed Sales by month to a line chart").
- **Download**: builds the `.twbx` for the current version, then downloads. How the file reaches the person from the sandboxed screen is an open point (section 12).
- Loading, error ("Try again"), light and dark, phone width (chat below the grid).

## 10. Data (schema `agent_tableau_builder`)

| Table | Columns |
| --- | --- |
| `datasets` | `id`, `org_id`, `owner_user_id`, `file_name`, `sheet`, `size_bytes`, `row_count`, `profile` (JSON), `storage_path`, `created_at`, `expires_at` |
| `dashboards` | `id`, `org_id`, `owner_user_id`, `dataset_id`, `title`, `current_version`, `latest_version`, `shared_with_org`, `created_at`, `updated_at` |
| `dashboard_shares` | `id`, `org_id`, `dashboard_id`, `user_id`, `created_at` |
| `people` | `org_id`, `user_id`, `name`, `updated_at` |
| `dashboard_versions` | `id`, `org_id`, `dashboard_id`, `version`, `spec` (JSON), `source`, `user_id`, `created_at` |
| `chat_messages` | `id`, `org_id`, `dashboard_id`, `user_id`, `role` (`person`, `agent`), `text`, `version_after`, `created_at` |
| `ai_usage` | template |

Deletion events: `organization.deleted` deletes all rows and the org's bucket folder. `user.deleted` deletes that person's datasets, dashboards (with their shares) and files, the shares naming them and their `people` row; colleagues' copies stay, each with its own data file.

Sharing and history (spec sections 2 and 4): `service.visible(viewer)` is the one rule for what a person sees (own, shared with them or with everyone, or everything for an admin), and `service.load(..., need="view" | "edit" | "delete")` applies it to every route. Names come from DataMondo (the pass on the start page and on every change, the member directory when sharing) into `people`; emails are never stored. Every change calls `register_items` so Platform Admin shows AI usage per dashboard; a failure there is only logged.

## 11. Routes (summary; exact rules in `docs/spec.md`)

| Route | What |
| --- | --- |
| `POST /datasets` (multipart `file`, `sheet`?) | Upload, profile, build first dashboard. 201 `{dataset, dashboard}` |
| `GET /dashboards`, `GET /dashboards/{id}` | Own dashboards; one with its current spec and profile |
| `GET /dashboards/{id}/data` | Chart rows (4.3) |
| `POST /dashboards/{id}/ops` `{ops, base_version}` | Click edits. 409 `version_conflict` if `base_version` is old |
| `POST /dashboards/{id}/chat` `{message, chart_id?, base_version}` | Chat edit. `{reply, version, spec}` |
| `POST /dashboards/{id}/undo`, `/redo` | Move `current_version` |
| `POST /dashboards/{id}/export` | Build `.twbx` for the current version. `{download_url, expires_at}` |
| `DELETE /dashboards/{id}` | Delete dashboard and its exports |

Limits (proposed): file 50 MB, 1 million rows, 200 columns, 12 charts, chat message 1,000 characters.

## 12. Open points

- Users' Tableau version: design targets 2026.1 and later.
- Upload size the DataMondo proxy accepts.
- File download from the sandboxed screen: needs either `allow-downloads` on DataMondo's frame or a bridge message (none exists today).
- Tableau Cloud or Server for CI validation.
- How long uploads are kept (proposal: 30 days).
- `cwtwb` is AGPL-3.0: not a dependency without legal sign-off.
