# Tableau Builder: what it does

> **Write this file first, before any code.** Keep the section numbers: the code and tests point to them. Today it describes the template's example feature (team notes). Replace each section with this agent's behaviour, as concretely as the example: exact routes, fields, limits, error messages and who may do what. A coding agent builds from this file alone.

## 1. In one paragraph

Team members post short notes for their organization. Each note gets a title and up to three topic tags from the AI; code checks that each tag quotes words from the note. Everyone in the organization sees its notes, newest first. The author or an organization admin can delete a note.

## 2. Who uses it

- **Members** of a DataMondo organization: read and add notes, delete their own.
- **Admins** (DataMondo organization role `owner` or `admin`): also delete anyone's note.
- Personal accounts (no organization) get `403 organization_required`.

## 3. Data (schema `agent_tableau_builder`)

Every table has `org_id`. `ai_usage` is shared by every agent built from the template (`app/core/models.py`).

| Table | Columns | Notes |
|---|---|---|
| `notes` | `id`, `org_id`, `author_user_id`, `author_name`, `text`, `title`, `tags` (JSON list of strings), `ai_checked`, `created_at` | `author_name` is copied from the pass when the note is written |
| `ai_usage` | `id`, `org_id`, `user_id`, `step`, `model`, `input_tokens`, `output_tokens`, `ok`, `error_code`, `created_at` | One row per AI call, written by `app/core/ai_step.py` |

## 4. Routes and rules

All routes need DataMondo's signed pass. Errors are `{"error": {"code", "message", "request_id"}}`, with messages written for the person.

| Route | Who | What |
|---|---|---|
| `GET /me` | everyone | `{"person": {"user_id", "display_name"}, "access": {"is_admin"}}` |
| `GET /models` | everyone | The AI models the organization enabled: `{"models": [{"id"}]}` |
| `GET /notes?limit=100` | everyone | The organization's notes, newest first (1 to 500): `{"notes": [note]}` |
| `POST /notes` `{"text", "model"?}` | everyone | 201 `{"note": note}`. Text is trimmed and must be 10 to 2,000 characters, otherwise `422 note_length` "Write between 10 and 2000 characters." (no AI call). The AI step (section 5) gives the title and tags |
| `DELETE /notes/{id}` | author or admin | 204. Another organization's note: `404 note_not_found`. Someone else's note, not admin: `403 not_your_note` |

A note: `{"id", "author": {"user_id", "display_name"}, "text", "title", "tags", "ai_checked", "created_at", "can_delete"}`.

## 5. AI steps

**Note summary** (`app/tableau_builder/ai.py`, step `note_summary`, tool `submit_note_summary`).
- Asks for: `title` (at most 80 characters, in the note's language) and up to 3 `tags`, each `{tag, evidence}` with evidence copied from the note.
- Code checks: title present and at most 80 characters; tags a list; each tag one or two words (at most 30 characters). Problems go back to the model (up to 2 repairs).
- A tag whose evidence is not in the note (ignoring case and spacing) is dropped, not repaired.
- Model: the one asked for if the organization enabled it, otherwise the first enabled model.
- **Without AI** (no credits, no model, gateway error, repairs exhausted): the note is saved with its first 8 words as title, no tags, and `ai_checked: false`.

## 6. Deletion events

- `organization.deleted`: delete every row of that organization, in every table.
- `user.deleted`: keep the person's notes for their team, set `author_name` to "Deleted user".

## 7. Screen

One page:
- A form: "New note", a text box with a live hint ("3 characters more to go.", "1950 characters left."), and "Add note" (disabled until the length fits). The server's error message shows under the box.
- "Team notes": each note's title, author, date, text and tags; "No AI title" when `ai_checked` is false; "Delete" only when `can_delete`.
- Loading, error (with "Try again") and empty ("No notes yet…") states.
- Follows DataMondo's light and dark mode; works at phone width.

## 8. Later (not v1)

- Editing notes; search.
