# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Members of a DataMondo organization who work with data and Tableau: they have a data file (CSV, Excel, JSON, Parquet) and want a Tableau dashboard from it without building it by hand. They open the agent from DataMondo's Agents menu; the screen sits inside DataMondo's page, below DataMondo's own "Back to Agents" bar. Admins (DataMondo owner or admin) also see every dashboard in their organization.

## Product Purpose

Drop one data file, get a dashboard on screen in one step, change it by chat or by clicking a chart, then download a Tableau `.twbx` that opens in Tableau Desktop 2026.1 or later with the same charts and the same numbers. Success: the person gets a correct workbook faster than building it in Tableau.

## Positioning

The AI only chooses charts and edits, as checked operations on a JSON dashboard spec. It never writes Tableau XML and never computes a number: DuckDB computes every number on screen, and the `.twbx` carries the same data for Tableau to aggregate the same way.

## Operating Context

Desktop browser first, inside DataMondo's sandboxed frame (light or dark, following DataMondo); phone width must still work (chat under the grid). People switch between this screen and Tableau Desktop.

## Capabilities and Constraints

- Source of truth: `docs/spec.md` (section 11 is the screen).
- Colours, type and elevation come from DataMondo's live theme (`--v2-*` tokens); the font is DataMondo's (Inter). The agent cannot change DataMondo's top bar.
- Works without AI: click edits are instant and free; chat says when AI is unavailable.
- Sharing: private by default; shared dashboards open read-only with "Make a copy".
- Limits: 50 MB files, 12 charts, 1,000-character chat messages.

## Brand Commitments

Plain language: short sentences, errors written for the person. Tableau's own vocabulary is fair to use (dimensions, measures, `.twbx`).

## Evidence on Hand

No testimonials, metrics or customer names. Don't invent any.

## Product Principles

1. The dashboard is the work; chrome stays out of its way.
2. Every number is checked, and the screen never claims more than the data shows.
3. Click first, AI second: anything a click can do needs no AI.
4. Say what happened in plain words.

## Accessibility & Inclusion

Keyboard access for every control (chart cards, the drag handle), labels on icon buttons, light and dark mode.
