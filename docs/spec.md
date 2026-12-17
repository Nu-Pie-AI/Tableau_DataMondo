# Tableau Builder: what it does

The source of truth for this agent. `docs/design.md` says how the parts fit; where the two differ, this file wins. Plan doc (why, phases, risks): https://claude.ai/artifact/HXqDjh7WCtVamTyyctJgdn

## 1. In one paragraph

A person drops one or more data files (CSV or other delimited text, Excel, OpenDocument, JSON or Parquet) and gets a dashboard on screen in one step. Each file is its own data source, as in Tableau: a chart uses one file, and more files can be added later. They change it by chat or by clicking a chart, then download a Tableau `.twbx` that opens in Tableau Desktop 2026.1 or later and shows the same charts with the same numbers. The AI only chooses charts and edits (as checked edit operations on a JSON dashboard spec). It never writes Tableau XML and never computes a number: DuckDB computes every number on screen, and the `.twbx` carries the same data for Tableau to aggregate with the same functions.

## 2. Who uses it

Who someone is, their organization and their role all come from DataMondo's signed pass. Names come from DataMondo too: the pass's name, saved in `people` whenever the person changes something, and the member directory's names for the people a dashboard is shared with.

- **Members** of a DataMondo organization: upload files, build dashboards, download them. A dashboard is private to the person who made it (its owner) until they share it.
- **Sharing:** the owner shares a dashboard with the whole organization, or with colleagues they pick from DataMondo's member directory (capability `org_shared_resources`). The people it is shared with see it, its numbers and its history, download its `.twbx`, and make their own copy to change. Only the owner changes, shares or renames it.
- **Admins** (DataMondo role `owner` or `admin`) see every dashboard in their organization and can delete any. They don't edit other people's dashboards.
- Personal accounts (no organization) get `403 organization_required`.

## 3. Data (schema `agent_tableau_builder`)

Every table has `org_id`. Files live under `STORAGE_DIR` (a Cloud Storage bucket mounted into Cloud Run when deployed, a local folder in development), at `org/<org_id>/...`.

| Table | Columns | Notes |
|---|---|---|
| `datasets` | `id` (uuid), `org_id`, `owner_user_id`, `file_name`, `sheet`, `size_bytes`, `row_count`, `profile` (JSON, section 5.1), `storage_path`, `created_at`, `expires_at` | `storage_path` is the folder holding `source.<ext>` and `data.parquet`. `expires_at` = created + 30 days (proposal) |
| `dashboards` | `id` (uuid), `org_id`, `owner_user_id`, `dataset_id`, `title`, `current_version`, `latest_version`, `shared_with_org` (bool), `created_at`, `updated_at` | `current_version` moves with undo and redo; a new edit after an undo drops the versions above it |
| `dashboard_versions` | `id`, `org_id`, `dashboard_id`, `version`, `spec` (JSON, section 5.2), `source` (`rules`, `ai_create`, `click`, `chat`, `restore`, `copy`), `user_id`, `created_at` | Unique (`dashboard_id`, `version`) |
| `dashboard_files` | `id`, `org_id`, `dashboard_id`, `dataset_id`, `source_key` (`s2` to `s8`), `created_at` | The data files added to a dashboard after the first. The first file is `dashboards.dataset_id` and is source `s1`. Unique (`dashboard_id`, `source_key`) |
| `chat_messages` | `id`, `org_id`, `dashboard_id`, `user_id`, `role` (`person`, `agent`), `text`, `version_after`, `created_at` | |
| `dashboard_shares` | `id`, `org_id`, `dashboard_id`, `user_id`, `created_at` | The colleagues a dashboard is shared with. Unique (`dashboard_id`, `user_id`) |
| `people` | `org_id`, `user_id`, `name`, `updated_at` | Names from DataMondo, to show owners and who made each version. Key (`org_id`, `user_id`). No email addresses |
| `ai_usage` | template, plus `item_id` (the dashboard the call was for) | |

## 4. Routes and rules

All routes need DataMondo's signed pass. Errors are `{"error": {"code", "message", "request_id"}}`. Every query filters by `viewer.org_id`. A dashboard the person can't see (not theirs, not shared with them, and they aren't an admin) is `404 dashboard_not_found`, like one in another organization. One they can see but not change is `403 read_only` "Only <owner> can change this dashboard. Make a copy to change it."

| Route | What |
|---|---|
| `GET /me` | `{"person", "access"}` (template) |
| `GET /models` | Enabled AI models (template) |
| `POST /datasets` multipart `file` (or `upload_id` and `file_name` for a file sent in pieces), `sheet`?, `encoding`?, `ask`?, `design`? | Reads the file, profiles it, builds the first dashboard. 201 `{"dataset", "dashboard"}`. A multi-sheet Excel file without `sheet` uses the first sheet with data; the answer lists `dataset.sheets` so the screen can offer the others. `design` (JSON `{"layout" or "boxes", "theme"}`, section 5.6) is applied to the first dashboard; one that doesn't fit is left out and the dashboard still opens |
| `GET /templates` | The organization's saved designs, newest first: `{"templates": [{"id", "name", "boxes", "theme", "mine", "can_delete"}]}` (section 5.6) |
| `POST /templates` `{"name", "dashboard_id"}` | Saves the dashboard's layout (as boxes) and theme for the organization. 201 `{"template"}`. Names 1 to 80 characters |
| `DELETE /templates/{id}` | Whoever saved it, or an admin. 204. Another organization's: 404 |
| `GET /dashboards` | The dashboards the person can see, newest first: `{"dashboards": [{"id", "title", "file_name", "updated_at", "owner": {"user_id", "name"}, "mine", "shared", "layout": [{"type", "col", "row", "w", "h"}]}]}`. `layout` is only each chart's type and grid box, for the card's sketch: no titles, fields or data. An owner whose name this agent never got is looked up in DataMondo's member directory (by id) and kept; if the directory can't answer, "Former member". |
| `GET /dashboards/{id}` | `{"dashboard": {"id", "title", "version", "latest_version", "can_undo", "can_redo", "spec", "owner", "access": {"edit", "delete", "share"}, "sharing", "dataset": {"id", "file_name", "sheet", "sheets", "row_count", "profile"}, "sources": [{"key", "id", "file_name", "sheet", "sheets", "row_count", "profile"}]}}`. `dataset` is the first file; `sources` lists every file with its key (`s1` first). `sharing` is `{"org", "people": [{"user_id", "name"}]}` for the owner, `null` for others |
| `POST /dashboards/{id}/files` multipart `file` (or `upload_id` and `file_name`), `base_version`, `sheet`?, `encoding`? | Owner only. Adds a data file as its own data source (the next free key, at most 8 files): `422 too_many_files` "A dashboard can use at most 8 data files.". Saves a new version (`source` `click`) with up to 3 of the rule-based charts (section 9) of that file where the dashboard has room (12 charts at most), so undo takes them away. Same file checks as an upload. 200 dashboard |
| `DELETE /dashboards/{id}/files/{key}` | Owner only. Takes an added file off the dashboard and deletes it when nothing else uses it. The first file stays: `422 first_file`. A file the current spec or any saved version uses stays: `409 file_in_use` (History could bring that version back). 200 dashboard |
| `POST /uploads` | Starts an upload sent in pieces: 201 `{"upload_id"}`. For a file DataMondo refused whole for its size (its limit for this agent should be 52 MB; the screen tries the whole file first). Pieces are kept under `org/<org>/uploads/<user>/` for at most a day |
| `POST /uploads/{id}/pieces` multipart `index` (0 to 399), `piece` (at most 1 MB) | Stores one piece; sending an index again replaces it. All pieces together at most 50 MB (`413 file_too_large`). Only the person who started it: another's is `404 upload_not_found`. `{"bytes"}` held so far |
| `GET /dashboards/{id}/files/{key}/rows?search=&offset=&limit=` | Anyone who can see it. A page of a data file's rows (section 4.4): `{"key", "offset", "columns", "rows": [[...]], "total"}`, `limit` 1 to 200 (default 50). Calculated fields are columns too. `search` keeps the rows with that text in any field (any case) |
| `POST /dashboards/{id}/files/link` `{"main", "other", "on": [[main field, other field], ...]}` | Owner only. A new data source: `main` with the matching row's fields of `other` (section 4.3). 201 `{"key", "dashboard"}` |
| `POST /dashboards/{id}/files/stack` `{"keys": [...]}` | Owner only. A new data source: the rows of 2 to 8 files one after the other (section 4.3). 201 `{"key", "dashboard"}` |
| `POST /dashboards/{id}/calcs/from-words` `{"source"?, "message", "base_version", "model"?}` | Owner only. The AI writes a calculated field for what the message describes (section 7). `{"dashboard", "name", "formula", "message", "usage"}`; without AI `dashboard` is null and `message` says so |
| `POST /dashboards/{id}/charts/{chart_id}/explain` `{"model"?}` | Anyone who can see it. `{"version", "chart_id", "summary", "unusual": [{"x", "color", "why"}], "message", "usage"}` (section 7). `404 chart_not_found` |
| `GET /members?search=` | Colleagues for the share picker from DataMondo's directory (2+ characters, at most 20, the person left out): `{"members": [{"user_id", "name", "email"}]}`. Emails are shown, never stored. A directory closed to members is `403 member_directory_restricted` "Your organization hasn't opened its member list to members. Ask an admin to allow it in DataMondo, or share with the whole organization." |
| `PUT /dashboards/{id}/sharing` `{"org", "user_ids"}` | Owner only. Replaces who the dashboard is shared with (at most 50 people). People not already shared with must be active members (`422 not_a_member`). 200 dashboard |
| `POST /dashboards/{id}/copy` | Anyone who can see it. A new dashboard owned by the person, on a copy of every data file, with the current version as its version 1 (`source` `copy`), title "<title> (copy)". 201 dashboard |
| `GET /dashboards/{id}/versions` | Anyone who can see it: `{"versions": [{"version", "source", "by": {"user_id", "name"}, "created_at", "title", "charts", "current"}]}`, newest first. A name no longer known is "Former member" |
| `POST /dashboards/{id}/restore` `{"version", "base_version"}` | Owner only. Saves that version's spec as a new version (`source` `restore`), so nothing is lost. 200 dashboard |
| `GET /dashboards/{id}/data` | `{"version", "charts": {"<chart id>": {"rows": [...], "truncated": bool}}}` (section 5.3) |
| `GET /dashboards/{id}/findings` | `{"version", "findings": [{"chart_id", "text"}]}`, at most 6 (section 5.4). Whoever can see the dashboard. |
| `POST /dashboards/{id}/summary` `{"model"?}` | `{"version", "findings", "summary": str or null, "message": str or null, "usage"}` (section 7). Whoever can see the dashboard. |
| `GET /dashboards/{id}/usage` | `{"total": usage, "recent": [{"step", "model", "input_tokens", "output_tokens", "ok", "created_at"}]}`, last 20 calls. The owner and admins; others 404. Upload, chat and summary answers carry `"usage": {"calls", "input_tokens", "output_tokens", "models"}` for that action (calls above 1 are repairs). |
| `POST /dashboards/{id}/ops` `{"ops", "base_version"}` | Click edits (section 6). 200 dashboard. `409 version_conflict` when `base_version` is not the current version. `422 invalid_edit` with the problems in the message |
| `POST /dashboards/{id}/chat` `{"message", "chart_id"?, "base_version", "model"?}` | Chat edit (section 7). `{"reply", "changed": bool, "dashboard"}` |
| `GET /dashboards/{id}/chat` | Owner only. `{"messages": [{"role", "text", "created_at"}]}`, oldest first, last 100 |
| `POST /dashboards/{id}/undo`, `/redo` | Moves `current_version`. `409 nothing_to_undo` / `nothing_to_redo` |
| `POST /dashboards/{id}/export` | Builds the `.twbx` of the current version (section 8) and answers it as `application/vnd.tableau.packaged-workbook` with a `Content-Disposition` file name. `500 export_failed` when a check fails |
| `DELETE /dashboards/{id}` | The owner or an admin. 204. Deletes the dashboard, its versions, shares, chat and exports, and each data file no other dashboard uses |

Every change (upload, edit, undo, redo, restore, copy) tells DataMondo the dashboard's title (`register_items`, kind `dashboard`), so Platform Admin lists AI usage per dashboard. If DataMondo can't be reached the change still saves.

Edits, undo, redo, chat, restore and sharing are the owner's only (`403 read_only` for others who can see it). The AI model for chat and the first dashboard is one of the models the organization enabled in DataMondo (`GET /models`); the screen lets the person pick one, and without a pick the first enabled model is used.

**Limits and messages**

| Check | Error |
|---|---|
| File type is `.csv`, `.tsv`, `.txt`, `.xlsx`, `.xlsm`, `.xlsb`, `.xls`, `.ods`, `.json`, `.jsonl`, `.ndjson` or `.parquet` | `415 file_type` "Upload a data file: CSV or text (.csv, .tsv, .txt), Excel (.xlsx, .xlsm, .xlsb, .xls), OpenDocument (.ods), JSON (.json, .jsonl, .ndjson) or Parquet (.parquet)." |
| File at most 50 MB | `413 file_too_large` "The file is larger than 50 MB." |
| Text files (CSV, TSV, TXT, JSON) the screen sends gzip-compressed with form field `encoding=gzip` (so larger files fit through DataMondo's request size limit), unpacked to at most 50 MB | `413 file_too_large`; a broken one `422 file_unreadable`; another `encoding` `422 encoding`. A request DataMondo refuses for its size shows "This file is too large for DataMondo to pass on, even compressed. Try a smaller file, or save it as CSV." |
| At most 1,000,000 rows and 200 columns | `422 too_many_rows` / `too_many_columns` |
| At least one row and one column | `422 file_empty` "The file has no rows we could read." |
| File can't be read | `422 file_unreadable` "We couldn't read this file. Save it as CSV or .xlsx and try again." |
| JSON or Parquet with nested values (lists or objects in a field) | `422 file_nested` "This file has nested values (lists or objects inside a field). Flatten it to one value per field, or save it as CSV, and try again." |
| Unknown sheet | `422 sheet_not_found` |
| Chat message 1 to 1,000 characters | `422 message_length` |
| 1 to 12 charts per dashboard | through `invalid_edit` |

### 4.3 Linking and stacking files

Both make a new data source from files already on the dashboard; those files stay as they were, and charts keep using them until moved (chart settings, "Data file"). The new file gets its own extract in the workbook, so preview and Tableau count the same rows. It is named "<a> + <b>" and counts toward the 8 files.

- **Link** (a left join): every row of `main`, with the fields of `other`'s matching row, on 1 to 3 field pairs. Fields of the same kind match as they are; others match as text. `other` must have one row per key, or rows would count twice: `422 link_not_unique` "<file> has more than one row for N of its <fields> values, so linking would count rows twice. Link on fields that name each row of it once." A field of `other` whose name is taken gets " (<file>)". The key fields of `other` are left out (`main`'s stay).
- **Stack** (a union by field name): the rows of each file one after the other, with a field "File" (or "Source file" when "File" is taken) saying where each row came from. A field missing from a file is empty in its rows. The same field name holding different kinds of value (text in one, numbers in another) is `422 stack_types`.

### 4.4 Rows preview

The Data pane's Rows tab reads a file a page at a time with the route above; nothing is kept. Search compares each field as text.

## 5. Shapes

### 5.1 Dataset profile

Built by code only (`profile.py`), from the clean Parquet copy.

```json
{"row_count": 9994, "columns": [
  {"name": "Order Date", "type": "date", "role": "dimension", "nulls": 0, "distinct": 1237,
   "min": "2023-01-03", "max": "2026-12-30", "top_values": null, "geo": null}]}
```

- `type`: `text`, `integer`, `number`, `date`, `datetime`, `boolean`.
- `role`: numbers are `measure`, except integer columns that look like ids (every value different, at least 20 rows) or years (every value between 1900 and 2100): those are `dimension`. Everything else is `dimension`. The first AI dashboard can also mark number columns as codes (below): those become `dimension` with `"code": true`, and take only `count` or `countd`.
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
- `color.field` must have at most 20 distinct values (heatmap and table rows: at most 200). `color.value` must be one of the theme's colors (section 5.6).
- Pie and line/area/stacked bars allow `color.field`; a pie's `color.field` is ignored (the slices are x).
- Positions: 12 columns, `w` 1 to 12, `h` 1 to 8, `col + w` at most 12, no overlap. Titles 1 to 80 characters. Chart ids `c<N>`, filter ids `f<N>`.
- Filters: `in` / `not_in` with 1 to 50 `values`; `between` with `min` and/or `max` (numbers or ISO dates); `last_n` with `n` 1 to 1000 and `unit` (`day`, `week`, `month`, `quarter`, `year`) on a date field, counted back from the latest date in the data (so a file from last year still shows data; Tableau gets the same range as a fixed date range).
- Weeks start on Monday in both DuckDB and Tableau.
- Data sources: each chart and each dashboard filter has `source` (`s1` to `s8`, default `s1`, so older specs read as using the first file). Its fields must be columns of that file. A dashboard filter only filters the charts of its source, like Tableau's "All using this data source". A chart's own filters use the chart's source. Operation `set_source {chart_id, source}` points a chart at another file (its filters follow; its fields must be in that file after the whole list).

### 5.3 Chart data

Each chart's rows come from one DuckDB query on the Parquet copy of its source's file: columns `x`, `y`, and `color` where used (`kpi`: only `y`). Dates are ISO strings of the truncated date. Null groups are kept and shown as "Null". At most 5,000 rows per chart: when there are more, the 5,000 with the largest `y` and `truncated: true`.

### 5.4 Key findings

What stands out in each chart, read only from its rows (never from names), at most two per chart and six in all, in the dashboard's order. Bar, horizontal bar and pie: the highest value and its share of the total (when no value is negative), and the lowest when there are 3 or more. Line and area: the peak, and the change from the first to the last period in percent. Heatmap, stacked bar, or any chart with a color field: the biggest cell. KPI, table, scatter and map: none. A chart whose values are all the same has none. Numbers are short like the charts ("5.41k", "1.25M"); dates at the chart's level ("Jul 2024", "Q3 2024").

### 5.5 Fields and calculated fields

The spec carries `fields` (how columns show) and `calcs` (calculated fields), per source; `fields.effective` applies them to each file's profile, and everything else (checks, chart data, the workbook, the Data pane) reads that.

- `fields`: `[{"source", "field", "label"?, "role"?, "hidden", "agg"?, "format"?}]`. `label` is the name shown on screen and as the field's caption in Tableau (the spec keeps the column name). `role` switches a number field between `dimension` and `measure`. `hidden` hides it in the Data pane (and in Tableau). `agg` is the aggregation a chart starts with when the field is put on it. `format` (number fields): `integer` (1,234), `decimal` (1,234.56) or `percent` (12.3%), the field's default format in Tableau too.
- `calcs`: `[{"source", "name", "formula", "column"}]`, at most 30. `formula` is in Tableau's syntax (below), stored as written back by the parser. `column` is its profile entry, worked out by the server over the whole file when it is added (the file never changes, so it stays right).
- Formulas (`formula.py`), row by row only: numbers, 'text', TRUE, FALSE, NULL, `#2025-01-31#`, `[Field]` (a column of that file, not another calculated field); `+ - * /` (`/` always gives a decimal and NULL when dividing by zero, as in Tableau; `+` on two texts joins them); `= <> < <= > >=`, AND, OR, NOT; `IF ... THEN ... ELSEIF ... ELSE ... END` (no ELSE: NULL); ABS, ROUND(x[, digits]), ZN, IFNULL, UPPER, LOWER, YEAR, MONTH, DAY, DATEDIFF('day' | 'month' | 'year', start, end). SUM and other aggregations are refused: "SUM adds rows up; a calculated field works row by row. Pick the aggregation on the chart instead." Each formula is written as DuckDB SQL for the preview and as a Tableau calculation for the workbook from the same parse, so both give the same values.

### 5.6 Layouts and themes

The spec's `theme` is `{"palette", "colors", "background", "font_size"}`. `palette` is one of five built-in themes (`tableau10`, the default; `colorblind`; `ocean`; `sunset`; `greyscale`, each 10 colors and a two-color ramp, in `spec.py` `PALETTES` and `RAMPS`) or `custom` with 2 to 10 brand `colors` (hex). `background` is `light` or `dark`; `font_size` (`small`, `normal`, `large`) is the chart title size (10, 11 or 14 pt in Tableau).

- Operation `set_theme {theme}` changes it; a chart's fixed `color.value` moves to the color in the same place in the new theme. Operation `set_layout {layout}` places the charts in a built-in layout (`layouts.py`: `kpi_grid`, number cards in a row and charts two by two; `hero`, one large chart with two beside it; `kpi_side`, number cards down the left; `report`, one chart per row), or `set_layout {boxes}` in a saved design's boxes (`[{"kind": "kpi" | "chart", "col", "row", "w", "h"}]`, filled in order, number cards first; charts left over go below, two per row). No chart is added or removed.
- The workbook carries the same: a category on color gets the theme's colors in order as a custom palette, a measure on color (heat map, map) the theme's ramp, a single color the chart's own or the theme's first; a dark background goes on every sheet and dashboard with light text; titles get the theme's size. Chart zones keep the grid's columns and rows. `backend/tests/test_design.py` checks the workbook against the spec and the screen's own theme list (`frontend/src/types.ts` `THEMES`), so the two can't drift apart.
- Saved designs (`design_templates`: `org_id`, `created_by`, `name`, `boxes`, `theme`) belong to the organization: everyone in it sees and uses them; whoever saved one, or an admin, deletes it. At most 50 per organization. A design holds no titles, fields or data.

### 5.7 Pages, filters bar and canvas cards

- The spec's `pages` lists the workbook's pages (`{"id": "p1", "name": "Overview"}`, at most 8); empty means one page called "Overview". A chart's `page` names its page; none means the first. Each page has its own grid, and each becomes a dashboard tab in the workbook named after the page (one unnamed page keeps the dashboard's title). A page taller than one screen is still split into "Name (2)" tabs, so no chart is squeezed. An empty page is left out of the workbook.
- Operations: `add_page {name}` (a new empty page last), `rename_page {page_id, name}`, `remove_page {page_id}` (its charts move to the first remaining page, each to the first free spot; the last page can't go), `set_page {chart_id, page_id}` (to the first free spot there, keeping its size). Page names are 1 to 40 characters and differ. `add_chart` with `page` puts a chart on that page; `set_layout` lays out each page on its own. The chat's AI has the same operations.
- Screen: under the header, a bar with the pages as tabs (click to show one, double-click to rename, ✕ on the shown tab to remove it, "+ Page") and the dashboard filters as pills (✕ removes one) with "+ Add filter": a field (a grouping column with common values) and one of its values, on any data file. Chart settings have "Page" when there are several. The canvas shows the shown page's charts; a dashed line marks where Tableau starts another tab for a tall page.
- Canvas cards are Tableau-exact: square corners, flat fill, a 1px border, no shadow, in "Tableau Book", Segoe UI or Arial, so the workbook opens looking like the preview. The app around the canvas keeps its rounded look. Every dropdown in the screen is the app's own (the same on every system), not the browser's.
- With a chart selected, the Assistant shows a "Selected chart" bar over the chat: Metric (its measure), Group by (its first field), Format (the measure's number format, a field setting) and Explain. Each change is an edit. The Design panel shows the layouts as pictures, two to a row: "KPIs + charts", "Hero chart", "KPIs on the side", "Report (stacked)" and "Executive grid" (`executive`: number cards, then charts three to a row).

## 6. Edit operations

The only way a spec changes. `ops.apply(spec, ops, profiles)` (the profiles by source key, or one profile for a one-file dashboard) applies a list all or nothing and answers `(new spec, problems)`. Operations and checks: `docs/design.md` section 5. A successful list saves a new version. Besides the chart operations: `set_field_options {source, field, label?, role?, hidden?, agg?, format?}` (a value left out stays; `""` or `"auto"` clears it; role and format only on number fields), `add_calc {source, name, formula}` (adds a calculated field, or changes the formula of the one with that name; a name taken by a column is refused; the server works out `column`, replacing anything sent), `remove_calc {source, name}` (charts still using it make the list fail).

## 7. AI steps

Both through `run_ai_step`. The text sent is JSON: the profile (with several files, `sources`: each file's key, name and profile) (names, types, roles, ranges, top values; never rows) and, for edits, the current spec, the selected chart and the message.

- **`dashboard_create`**, tool `submit_dashboard`: `title` (1 to 80 characters) and 3 to 6 `charts` (each an `add_chart` operation's chart). Required `codes` and `amounts`: every whole-number column goes in exactly one, codes when its values name something rather than count it (ids, keys, codes), amounts otherwise; the model decides which, from the profile. Check: each code is a number column of the data, and every integer column the profile doesn't already treat as an id is judged; at most 4 kpi cards, no two with the same measure or title. With no positions given, the charts get the `kpi_grid` layout (section 5.6): the cards in one short row, the charts two by two below; `ops.apply` on an empty spec with those columns marked as codes (adding up or averaging a code is a problem); problems go back for repair. The saved profile keeps the marks, so later edits, rules and suggested prompts treat codes as categories. Without AI nothing is marked. Optional `filters` (at most 4 dashboard filters). When the person wrote a description on the start page, the model reads it as `request` and builds that first: the charts and filters it names, the fields it names or the closest columns, the rest from what matters, the title after the request. Optional `percents` (at most 8): number columns holding a share, rate or progress as a fraction (0.63 meaning 63%); the model decides which. Check: each is a number column whose profiled values all lie between 0 and 1. Each becomes a field setting with `format: "percent"`, so the preview and the workbook show 63%. **Without AI** or after failed repairs: the rule-based dashboard (section 9) and `source: "rules"`.
- **`dashboard_summary`**, tool `submit_summary`: `summary` (at most 500 characters) from the dashboard title and its findings. Check: every number in the summary is a number in the findings (thousands commas ignored); an invented one goes back for repair. **Without AI** or after failed repairs: no summary and "The AI isn't available right now." or "The AI couldn't write a summary this time.", each followed by "The findings come straight from the numbers."; the findings still show. Only when the person asks (the "AI summary" button), so opening a dashboard costs no credits.
- **`calc_field`**, tool `submit_formula`: `name` and `formula` for what the person described, from the file's columns (names, types, ranges, common values). Check: the formula reads and fits those columns (section 5.5), and the name isn't a column; problems go back for repair. Then it is added like `add_calc` and saved (`source` `chat`). **Without AI**: "The AI isn't available right now. Write the formula yourself, like [Sales] - [Cost]."; after failed repairs "The AI couldn't write that formula. Try saying it another way, or write it yourself."
- **`chart_explain`**, tool `submit_explanation`: `summary` (at most 600 characters) and up to 5 `unusual` points (`point`, `why`) from the chart's title, measure and facts: its findings and each point's value ("East: 1.2k"), at most 80 points. The AI decides what stands out; code checks each point is one of the listed labels and that every number in the summary and reasons is one of the facts'. The answer gives each point's `x` and `color` as in the chart's rows, so the screen marks it. A table or a chart with no rows: "This chart has no values to explain yet." **Without AI**: "The AI isn't available right now, so it can't explain this chart."; after failed repairs "The AI couldn't explain this chart this time. Try again."
- **`dashboard_edit`**, tool `submit_edit`: `reply` and `ops` (0 to 20, so a whole new layout from one description fits). The model also reads `earlier_messages`, the last 6 messages of the chat (each cut to 400 characters), so "retry" or "do that too" act on what they refer to. With operations, `reply` is one sentence of at most 300 characters saying what changed. With none, `reply` asks back (an unclear request) or answers a question about the data, at most 700 characters. The model reads `chart_values`: each chart's title, findings and up to 30 values, the way the charts write them. An answer may use only numbers from what it read (a fraction also as its percentage); others go back for repair, and when no chart shows the answer it says so and offers a chart. An answer written as plain text instead of a tool call is checked the same way and kept. Check: `ops.apply` on the current spec. **Without AI** or after failed repairs: the reply "I couldn't make that change. Try the chart menu." and no change. When the AI can't be asked at all: "Chat isn't available right now. You can still change charts with the chart menu."

## 8. Tableau file

`app/tableau_builder/tableau/`. The current spec and the Parquet copy become `<title>.twb` (XML) and one `Data/Extracts/<file>.hyper` per data file a chart or filter uses (a second file of the same name becomes `<file> (2).hyper`), zipped as `<title>.twbx`. Each file is its own `<datasource>` with its own extract; calculated fields are `<calculation>` columns of their source (not in the extract), and field settings become the column's `caption`, `role`, `hidden`, `aggregation` and `default-format` (`n#,##0;-#,##0`, `n#,##0.00;-#,##0.00`, `p0.0%`); each sheet uses its chart's source, and a dashboard filter goes on the sheets of its source. Each grid row is the preview's row height plus its 12 px gap. A dashboard taller than one screen (760 px) is cut into pages between rows of charts, one dashboard tab each ("Title", "Title (2)", ...), and the preview marks each cut with a "Tableau page N" line; each page fills the Tableau window (automatic size), each chart keeping its place and share of the grid. Chart titles are bold 11 pt, and the workbook's locale is en_US so numbers group as in the preview. The `.twb` is written in the format Tableau writes its own workbooks in (version 18.1 with a list of format features), not the 26.1 format the published XSD describes: Tableau Desktop refuses our workbooks in that one. Every build is checked before it is answered: the format Tableau needs to open it, the official 2026.1 XSD (on a copy with the header mapped to that format), then every field, sheet and zone reference. A failed check is `500 export_failed` "We couldn't build the Tableau file. Try again, or remove the last change." and is logged.

## 9. Rule-based dashboard

Used when the AI is not available. Only measures worth charting count: at least 3 different values and filled in at least half the rows (judged from the values, never the names). In order, up to 6 charts:
1. A `kpi` per measure (at most 3), `sum`. With no measure: one `kpi` counting rows (`count` of the first column).
2. A `line` of the first measure (or row count) by the first date column, `date_part` `month` (or `year` when the data spans more than 10 years, `day` when less than 2 months).
3. A `bar_horizontal` of the first measure by the first text dimension with 2 to 50 distinct values, sorted by y descending.
4. A `bar` by the next such dimension when there is one.

## 10. Deletion events

- `organization.deleted`: delete every row of that organization in every table, and its `org/<org_id>/` folder.
- `user.deleted`: delete that person's datasets, dashboards (with their versions, shares, added files and chat) and files, the links of their datasets to other dashboards, the shares naming them, and their `people` row. `ai_usage` rows keep the call with `user_id` cleared. Copies colleagues made of their dashboards stay: each copy has its own data file.

## 11. Screen

Dashboard screen: a header (back, title (click to rename), file and "Saved", Undo, Redo, History, the AI token count, Share, delete, "Download .twbx"; the download stays the Tableau workbook only), then three columns. **Left, the Data pane** (Tableau's): the files (row counts; Add file, Link, Stack, Remove, and "Use for N charts" when charts on other files use only fields this file has: it points them at it, after linking or stacking say), a field search, Dimensions and Measures with each field's type mark and a hint (its problem, "calculated", its aggregation or how many values), hidden fields on request, and "New calculated field" (a formula, or "Describe it" for the AI). Clicking a field opens its details (type, how full, values, formula) and, for the owner, "Use as X / Y" on the selected chart, Rename, Dimension or Measure and "Adds up as" and Number format (number fields), Hide, and Edit formula / Delete (calculated) or "Calculate from this". Tabs Fields, Rows (the file a page at a time, searchable) and Quality (fields with a problem). The pane docks on the left (drag its edge to resize, 240 to 560 px), opens as a full page in place of the dashboard ("Back to the dashboard"; the files on the left, Dimensions and Measures side by side, the rows across the page), or hides to a slim "Data" strip; docked or hidden and the width are kept in the browser. **Middle, the dashboard.** **Right, the assistant** with a second tab for the selected chart's settings; History, Share and AI usage open in this column from the header. The column resizes from its edge (300 to 640 px, kept in the browser) and hides to a slim "Assistant" strip; selecting a chart's settings brings it back. Clicking a chart selects it and shows its toolbar: Explain (anyone: a few sentences and the points that stand out, the other points fading), settings and remove (owner). Charts and the Data pane show fields by their labels, and a measure's values in its number format (KPIs, tables, axes, tooltips; counts stay whole numbers). The chat's composer shows "Editing <chart>" with ✕ when a chart is selected, grows with the text, and has the model as a small pill and a round send button, under a "Key findings" strip (click one to select its chart; "AI summary" adds two or three sentences above them); up to 4 suggested prompts sit above the chat box and send when clicked; they come only from the data's shape (column types and counts, charts and filters already there), never from what names mean: with nothing selected "Add a chart of <unused measure> by <smallest group column>", "Show <measure> by month of <date>" (when no line or area), "Add a filter for <group column> = <its most common value>", "Add a number for the average <measure>"; with a chart selected "Show this by month of <date>", "Make this an area chart" (date on x), "Sort this from highest to lowest", "Split this by <group column>", "Show <other measure> here instead of <measure>". Measures count only when worth charting (section 9). The chat box has the model picker (the organization's enabled DataMondo models) and a round send button. Main buttons are plain dark-on-light (light-on-dark in dark mode). "Data" opens a panel listing every column of the file with its type, how full it is (a bar and "75% filled"; "under 1%" rather than "0%" when a few rows have a value), how many different values, its range or most common values, and how many charts use it; a tag says what stands in the way of charting it, from counts only: Empty, Same in every row, Mostly empty (missing in more than half the rows), Different in every row (a text or grouping column with a new value in each row, like an ID), else Ready. A line on top sums it up ("30 columns, 8,180 rows: 12 ready, 2 mostly empty, ..."), and "Only columns with a problem" hides the ready ones. A card's sketch puts every chart in its grid box with a glyph for its type, described for screen readers as "4 charts: 2 numbers, a line and a pie". A dashboard someone else owns opens read-only: no chart menu, chat, undo or redo; it says "Shared by <owner>. Make a copy to change it." with "Make a copy". History lists every version with who made it, when and how (Upload, AI, Click edit, Chat, Restored, Copied), and the owner can restore one. Share: "Everyone in your organization" or picked people from the member directory, with each person removable. Start page: a bar with the name (DataMondo's own bar above it has "Back to Agents"), "Resume: <latest dashboard> · <date>" when the person has one, and their initials. A centred title ("Say what you want to see. Get a workbook."). Then one box, at most 810 px wide: the description ("Describe the dashboard you want", optional), "Start from:" chips (Sales overview, Executive KPIs, Regional comparison, Finance P&L) that put a description in the box to edit, the attached files (type, name, size, remove), a dashed strip "Drop data files here or Browse" with the accepted types and the 50 MB limit and, before any file, "Try sample data" (attaches a small store-sales file made in the screen, the same every time), and a footer with "Layout:" and "Palette:" (section 5.6, Auto by default) and "Build workbook", which needs a file. A file dropped anywhere on the page is attached. Build: the first file makes the dashboard, the others are added one by one ("Reading <file> (2 of 3)…"); if a later one fails, the dashboard opens with what got in and the problem. The description, if any, goes with the first file (`ask` on `POST /datasets`) and shapes the first dashboard itself (section 7, `dashboard_create`); the chat then opens with it and "I built the dashboard from your description. Ask here for any changes." (or, when the AI couldn't follow it, that this is the automatic dashboard). Without a description the dashboard is built automatically. Under the box, "Dashboards" with their count: tabs All, Mine and "Shared with you" (admins: "In your organization") with counts, "Sort:" (Recent, Name, Oldest), a search over titles, file names and owners, and cards (four to a row on a wide screen) with the layout sketch on a tint and "N sheets", the title, the file, the owner ("You" for one's own), Shared / Private / Team, and the date; on hover, "Open" and ".twbx" (downloads the workbook). The Data panel lists the dashboard's files (pick one to see its columns), "Add a data file" (owner) and "Remove this file" for an added file nothing uses. With several files, chart settings have "Data file": picking another keeps the fields that file also has, picks others, and drops the chart's own filters. Clicking a chart selects it and opens its menu (Type, X, Y with aggregation, Color, Sort, Filter, Title, Remove). With a chart selected, the chat says "Ask about: <title>". The grid says "Preview: Tableau may differ slightly in fonts and spacing." The header has a "⚡ 1.2k tokens" button (owner and admins) that opens AI usage: totals (sent, answered, calls) and the latest calls with step, model and time; each agent chat reply and the AI summary say what they used ("1.2k tokens · claude-haiku-5-5"). Loading, error ("Try again"), light and dark, phone width (chat under the grid).

## 12. Open points

- Users' Tableau version: we target 2026.1 and later (assumption, not confirmed).
- Tableau Desktop check, 14 Dec 2026: a workbook with all 11 chart types and the rule-based dashboard open in Tableau Desktop 2026.3, and each sheet's mark count and total match DuckDB. Before this fix the workbooks did not open at all (error D2E8DA72), although they passed the XSD. Not yet opened in Tableau 2026.1 itself (the copy here wasn't activated). Repeat the check after any change to `tableau/twb.py`.
- Upload size the DataMondo proxy accepts (we assume 50 MB).
- Download from the sandboxed screen: the screen fetches the file through the API and saves it with a download link; this needs `allow-downloads` on DataMondo's frame, or a bridge message (none today).
- Tableau Cloud or Server for CI validation.
- How long uploads are kept (proposal: 30 days; nothing deletes expired ones yet, since the platform has no timers).
- City and postal code maps (v1: countries and US states only).
- `cwtwb` is AGPL-3.0: not used.
