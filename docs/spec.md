# Tableau Builder: what it does

The source of truth for this agent. `docs/design.md` says how the parts fit; where the two differ, this file wins. Plan doc (why, phases, risks): https://claude.ai/artifact/HXqDjh7WCtVamTyyctJgdn

## 1. In one paragraph

A person drops one data file (CSV or other delimited text, Excel, OpenDocument, JSON or Parquet) and gets a dashboard on screen in one step. They change it by chat or by clicking a chart, then download a Tableau `.twbx` that opens in Tableau Desktop 2026.1 or later and shows the same charts with the same numbers. The AI only chooses charts and edits (as checked edit operations on a JSON dashboard spec). It never writes Tableau XML and never computes a number: DuckDB computes every number on screen, and the `.twbx` carries the same data for Tableau to aggregate with the same functions.

## 2. Who uses it

- **Members** of a DataMondo organization: upload files, build dashboards, download them. Dashboards and datasets are private to the person who made them (v1).
- **Admins** have no extra rights in v1.
- Personal accounts (no organization) get `403 organization_required`.

## 3. Data (schema `agent_tableau_builder`)

Every table has `org_id`. Files live under `STORAGE_DIR` (a Cloud Storage bucket mounted into Cloud Run when deployed, a local folder in development), at `org/<org_id>/...`.

| Table | Columns | Notes |
|---|---|---|
| `datasets` | `id` (uuid), `org_id`, `owner_user_id`, `file_name`, `sheet`, `size_bytes`, `row_count`, `profile` (JSON, section 5.1), `storage_path`, `created_at`, `expires_at` | `storage_path` is the folder holding `source.<ext>` and `data.parquet`. `expires_at` = created + 30 days (proposal) |
| `dashboards` | `id` (uuid), `org_id`, `owner_user_id`, `dataset_id`, `title`, `current_version`, `latest_version`, `created_at`, `updated_at` | `current_version` moves with undo and redo; a new edit after an undo drops the versions above it |
| `dashboard_versions` | `id`, `org_id`, `dashboard_id`, `version`, `spec` (JSON, section 5.2), `source` (`rules`, `ai_create`, `click`, `chat`), `user_id`, `created_at` | Unique (`dashboard_id`, `version`) |
| `chat_messages` | `id`, `org_id`, `dashboard_id`, `user_id`, `role` (`person`, `agent`), `text`, `version_after`, `created_at` | |
| `ai_usage` | template | |

## 4. Routes and rules

All routes need DataMondo's signed pass. Errors are `{"error": {"code", "message", "request_id"}}`. Every query filters by `viewer.org_id` and `owner_user_id`; someone else's dataset or dashboard is `404 dashboard_not_found` / `dataset_not_found`.

| Route | What |
|---|---|
| `GET /me` | `{"person", "access"}` (template) |
| `GET /models` | Enabled AI models (template) |
| `POST /datasets` multipart `file`, `sheet`? | Reads the file, profiles it, builds the first dashboard. 201 `{"dataset", "dashboard"}`. A multi-sheet Excel file without `sheet` uses the first sheet with data; the answer lists `dataset.sheets` so the screen can offer the others |
| `GET /dashboards` | The person's dashboards, newest first: `{"dashboards": [{"id", "title", "file_name", "updated_at"}]}` |
| `GET /dashboards/{id}` | `{"dashboard": {"id", "title", "version", "latest_version", "can_undo", "can_redo", "spec", "dataset": {"id", "file_name", "sheet", "sheets", "row_count", "profile"}}}` |
| `GET /dashboards/{id}/data` | `{"version", "charts": {"<chart id>": {"rows": [...], "truncated": bool}}}` (section 5.3) |
| `POST /dashboards/{id}/ops` `{"ops", "base_version"}` | Click edits (section 6). 200 dashboard. `409 version_conflict` when `base_version` is not the current version. `422 invalid_edit` with the problems in the message |
| `POST /dashboards/{id}/chat` `{"message", "chart_id"?, "base_version", "model"?}` | Chat edit (section 7). `{"reply", "changed": bool, "dashboard"}` |
| `GET /dashboards/{id}/chat` | `{"messages": [{"role", "text", "created_at"}]}`, oldest first, last 100 |
| `POST /dashboards/{id}/undo`, `/redo` | Moves `current_version`. `409 nothing_to_undo` / `nothing_to_redo` |
| `POST /dashboards/{id}/export` | Builds the `.twbx` of the current version (section 8) and answers it as `application/vnd.tableau.packaged-workbook` with a `Content-Disposition` file name. `500 export_failed` when a check fails |
| `DELETE /dashboards/{id}` | 204. Deletes the dashboard, its versions, chat and exports, and the dataset when no other dashboard uses it |

**Limits and messages**

| Check | Error |
|---|---|
| File type is `.csv`, `.tsv`, `.txt`, `.xlsx`, `.xlsm`, `.xlsb`, `.xls`, `.ods`, `.json`, `.jsonl`, `.ndjson` or `.parquet` | `415 file_type` "Upload a data file: CSV or text (.csv, .tsv, .txt), Excel (.xlsx, .xlsm, .xlsb, .xls), OpenDocument (.ods), JSON (.json, .jsonl, .ndjson) or Parquet (.parquet)." |
| File at most 50 MB | `413 file_too_large` "The file is larger than 50 MB." |
| At most 1,000,000 rows and 200 columns | `422 too_many_rows` / `too_many_columns` |
| At least one row and one column | `422 file_empty` "The file has no rows we could read." |
| File can't be read | `422 file_unreadable` "We couldn't read this file. Save it as CSV or .xlsx and try again." |
| JSON or Parquet with nested values (lists or objects in a field) | `422 file_nested` "This file has nested values (lists or objects inside a field). Flatten it to one value per field, or save it as CSV, and try again." |
| Unknown sheet | `422 sheet_not_found` |
| Chat message 1 to 1,000 characters | `422 message_length` |
| 1 to 12 charts per dashboard | through `invalid_edit` |

## 5. Shapes

### 5.1 Dataset profile

Built by code only (`profile.py`), from the clean Parquet copy.

```json
{"row_count": 9994, "columns": [
  {"name": "Order Date", "type": "date", "role": "dimension", "nulls": 0, "distinct": 1237,
   "min": "2023-01-03", "max": "2026-12-30", "top_values": null, "geo": null}]}
```

- `type`: `text`, `integer`, `number`, `date`, `datetime`, `boolean`.
- `role`: numbers are `measure`, except integer columns that look like ids (every value different, at least 20 rows) or years (every value between 1900 and 2100): those are `dimension`. Everything else is `dimension`.
- `top_values`: for text and boolean columns, the 20 most common values with counts: `[{"value", "count"}]`.
- `geo`: `country` or `state` when at least 90% of distinct values match the built-in lists (names and ISO codes; US states and abbreviations). Otherwise null.
- Headers are trimmed; blank ones become `Column N`; repeated ones get ` (2)`, ` (3)`.
- How each file type is read: delimited text (`.csv`, `.tsv`, `.txt`) by DuckDB's sniffer, which finds the separator. Spreadsheets (`.xlsx`, `.xlsm`, `.xlsb`, `.xls`, `.ods`) by the calamine reader, cell values only (macros never run), with the sheet choice and title-row skipping. JSON is an array of records or one record per line (`.jsonl`, `.ndjson`); a single record is one row. JSON and Parquet column types map to the six above: whole numbers past the 64-bit range and decimals become `number`; timestamps with a time zone become UTC `datetime` (Tableau extracts have no time zones); time of day, UUIDs and other types become `text`.

### 5.2 Dashboard spec

Version 1, checked by `app/tableau_builder/spec.py` (pydantic, `extra` fields refused). Shape as `docs/design.md` section 4.2, with these exact rules:

| Chart type | x | y | color.field |
|---|---|---|---|
| `kpi` | none | any field, agg not `none` | none |
| `bar`, `bar_horizontal`, `line`, `area`, `pie` | a dimension (a date needs `date_part`) | agg not `none` | optional dimension |
| `bar_stacked` | dimension | agg not `none` | required dimension |
| `scatter` | number field | number field, agg `none` (one mark per row) | optional dimension |
| `table` | dimension (rows) | agg not `none` | optional second dimension (rows) |
| `heatmap` | dimension (columns) | agg not `none` (shown as color) | required dimension (rows) |
| `map` | a `geo` field | agg not `none` | none |

- `agg` on a text, date or boolean field: only `count` or `countd`.
- `color.field` must have at most 20 distinct values (heatmap and table rows: at most 200). `color.value` must be one of the palette's colors.
- Pie and line/area/stacked bars allow `color.field`; a pie's `color.field` is ignored (the slices are x).
- Positions: 12 columns, `w` 1 to 12, `h` 1 to 8, `col + w` at most 12, no overlap. Titles 1 to 80 characters. Chart ids `c<N>`, filter ids `f<N>`.
- Filters: `in` / `not_in` with 1 to 50 `values`; `between` with `min` and/or `max` (numbers or ISO dates); `last_n` with `n` 1 to 1000 and `unit` (`day`, `week`, `month`, `quarter`, `year`) on a date field, counted back from the latest date in the data (so a file from last year still shows data; Tableau gets the same range as a fixed date range).
- Weeks start on Monday in both DuckDB and Tableau.

### 5.3 Chart data

Each chart's rows come from one DuckDB query on the Parquet copy: columns `x`, `y`, and `color` where used (`kpi`: only `y`). Dates are ISO strings of the truncated date. Null groups are kept and shown as "Null". At most 5,000 rows per chart: when there are more, the 5,000 with the largest `y` and `truncated: true`.

## 6. Edit operations

The only way a spec changes. `ops.apply(spec, ops, profile)` applies a list all or nothing and answers `(new spec, problems)`. Operations and checks: `docs/design.md` section 5. A successful list saves a new version.

## 7. AI steps

Both through `run_ai_step`. The text sent is JSON: the profile (names, types, roles, ranges, top values; never rows) and, for edits, the current spec, the selected chart and the message.

- **`dashboard_create`**, tool `submit_dashboard`: `title` (1 to 80 characters) and 3 to 6 `charts` (each an `add_chart` operation's chart). Check: `ops.apply` on an empty spec; problems go back for repair. **Without AI** or after failed repairs: the rule-based dashboard (section 9) and `source: "rules"`.
- **`dashboard_edit`**, tool `submit_edit`: `reply` (one sentence, at most 300 characters) and `ops` (0 to 10). Zero operations with a question in `reply` is fine. Check: `ops.apply` on the current spec. **Without AI** or after failed repairs: the reply "I couldn't make that change. Try the chart menu." and no change. When the AI can't be asked at all: "Chat isn't available right now. You can still change charts with the chart menu."

## 8. Tableau file

`app/tableau_builder/tableau/`. The current spec and the Parquet copy become `<title>.twb` (XML) and `Data/Extracts/<dataset>.hyper`, zipped as `<title>.twbx`. The dashboard fills the Tableau window (automatic size), each chart keeping its place and share of the preview's grid. The `.twb` is written in the format Tableau writes its own workbooks in (version 18.1 with a list of format features), not the 26.1 format the published XSD describes: Tableau Desktop refuses our workbooks in that one. Every build is checked before it is answered: the format Tableau needs to open it, the official 2026.1 XSD (on a copy with the header mapped to that format), then every field, sheet and zone reference. A failed check is `500 export_failed` "We couldn't build the Tableau file. Try again, or remove the last change." and is logged.

## 9. Rule-based dashboard

Used when the AI is not available. In order, up to 6 charts:
1. A `kpi` per measure (at most 3), `sum`. With no measure: one `kpi` counting rows (`count` of the first column).
2. A `line` of the first measure (or row count) by the first date column, `date_part` `month` (or `year` when the data spans more than 10 years, `day` when less than 2 months).
3. A `bar_horizontal` of the first measure by the first text dimension with 2 to 50 distinct values, sorted by y descending.
4. A `bar` by the next such dimension when there is one.

## 10. Deletion events

- `organization.deleted`: delete every row of that organization in every table, and its `org/<org_id>/` folder.
- `user.deleted`: delete that person's datasets, dashboards, versions, chat messages and files (they are private to the person). `ai_usage` rows keep the call with `user_id` cleared.

## 11. Screen

One page: title (click to rename), Undo, Redo, "Download .twbx"; the dashboard grid; a chat panel. Empty state: a drop zone "Drop a data file" with the accepted types and the 50 MB limit. Clicking a chart selects it and opens its menu (Type, X, Y with aggregation, Color, Sort, Filter, Title, Remove). With a chart selected, the chat says "Ask about: <title>". The grid says "Preview: Tableau may differ slightly in fonts and spacing." Loading, error ("Try again"), light and dark, phone width (chat under the grid).

## 12. Open points

- Users' Tableau version: we target 2026.1 and later (assumption, not confirmed).
- Tableau Desktop check, 14 Dec 2026: a workbook with all 11 chart types and the rule-based dashboard open in Tableau Desktop 2026.3, and each sheet's mark count and total match DuckDB. Before this fix the workbooks did not open at all (error D2E8DA72), although they passed the XSD. Not yet opened in Tableau 2026.1 itself (the copy here wasn't activated). Repeat the check after any change to `tableau/twb.py`.
- Upload size the DataMondo proxy accepts (we assume 50 MB).
- Download from the sandboxed screen: the screen fetches the file through the API and saves it with a download link; this needs `allow-downloads` on DataMondo's frame, or a bridge message (none today).
- Tableau Cloud or Server for CI validation.
- How long uploads are kept (proposal: 30 days; nothing deletes expired ones yet, since the platform has no timers).
- City and postal code maps (v1: countries and US states only).
- `cwtwb` is AGPL-3.0: not used.
