// Screen rules without React: what the chart menu offers and the edit operations it sends
// (docs/spec.md sections 5.2 and 11). The backend checks every operation again.

import { CHART_TYPES, type Agg, type Chart, type ChartType, type Column, type Dashboard, type Op, type Page, type Profile, type Source, type Spec, type VersionSource } from "./types"

export const TYPE_LABEL: Record<ChartType, string> = {
  bar: "Bars", bar_horizontal: "Horizontal bars", bar_stacked: "Stacked bars", line: "Line", area: "Area",
  scatter: "Scatter", pie: "Pie", kpi: "Number", table: "Table", heatmap: "Heat map", map: "Map",
  donut: "Donut", treemap: "Treemap", bubble: "Packed bubbles", histogram: "Histogram",
}
/** Charts that show each category's share or size by marks alone (spec.py PARTS_TYPES). */
export const PARTS_TYPES: ChartType[] = ["pie", "donut", "treemap", "bubble"]
export const AGG_LABEL: Record<Agg, string> = {
  sum: "Sum", avg: "Average", count: "Count", countd: "Count distinct", min: "Minimum", max: "Maximum", none: "Each row",
}

const isDate = (c: Column) => c.type === "date" || c.type === "datetime"
const isNumber = (c: Column) => c.type === "integer" || c.type === "number"

/** Chart types that fit this profile at all (a map needs a place column). */
export function typesFor(profile: Profile): ChartType[] {
  return CHART_TYPES.filter((t) => t !== "map" || profile.columns.some((c) => c.geo))
}

/** Fields the menu offers for a chart's x, given its type. */
export function xFields(profile: Profile, type: ChartType): Column[] {
  if (type === "kpi") return []
  if (type === "scatter" || type === "histogram") return profile.columns.filter(isNumber)
  if (type === "map") return profile.columns.filter((c) => c.geo)
  return profile.columns.filter((c) => c.role === "dimension" || isDate(c))
}

export function yFields(profile: Profile, type: ChartType): Column[] {
  return type === "scatter" ? profile.columns.filter(isNumber) : profile.columns
}

export function aggsFor(column: Column | undefined, type: ChartType): Agg[] {
  if (type === "scatter") return ["none"]
  if (type === "histogram") return ["count"]
  if (column && isNumber(column)) return ["sum", "avg", "count", "countd", "min", "max"]
  return ["count", "countd"]
}

export function colorFields(profile: Profile, chart: Chart): Column[] {
  if (chart.type === "kpi" || chart.type === "map" || chart.type === "histogram" || PARTS_TYPES.includes(chart.type)) return []
  const limit = chart.type === "heatmap" || chart.type === "table" ? 200 : 20
  return profile.columns.filter(
    (c) => c.role === "dimension" && !isDate(c) && c.distinct <= limit && c.name !== chart.x?.field,
  )
}

export const needsColorField = (type: ChartType) => type === "bar_stacked" || type === "heatmap"

/** The data file a chart uses (old dashboards: the first). */
export function sourceOf(dashboard: Dashboard, chart: Chart | null): Source {
  const sources = dashboard.sources?.length ? dashboard.sources : [{ ...dashboard.dataset, key: "s1" }]
  return sources.find((s) => s.key === (chart?.source ?? "s1")) ?? sources[0]
}

/** Operations to point a chart at another data file: its fields become ones of that file
 * (the same names where the file has them) and its own filters go, since they name old fields. */
export function moveToSource(chart: Chart, key: string, profile: Profile): Op[] {
  const ops: Op[] = chart.filters.map((f) => ({ op: "remove_filter", scope: chart.id, filter_id: f.id }))
  ops.push({ op: "set_source", chart_id: chart.id, source: key })
  const has = (name: string | null | undefined) => !!name && profile.columns.some((c) => c.name === name)
  if (chart.color.field && !has(chart.color.field)) ops.push({ op: "set_color", chart_id: chart.id, field: null, value: null })
  if (chart.type !== "kpi" && !has(chart.x?.field)) {
    const x = xFields(profile, chart.type)[0]
    if (x) ops.push({ op: "set_field", chart_id: chart.id, axis: "x", field: x.name })
  }
  if (!has(chart.y.field)) {
    const ys = yFields(profile, chart.type)
    const y = ys.find((c) => c.role === "measure" && isNumber(c)) ?? ys[0]
    if (y) ops.push({ op: "set_field", chart_id: chart.id, axis: "y", field: y.name, agg: chart.type === "scatter" ? "none" : isNumber(y) ? "sum" : "count" })
  }
  return ops
}

/** Charts on other files that could use this one as they are: every field they use is in it. */
export function chartsThatFit(spec: Spec, key: string, profile: Profile): Chart[] {
  const has = (name: string | null | undefined) => !name || profile.columns.some((c) => c.name === name)
  return spec.charts.filter((c) => (c.source ?? "s1") !== key && has(c.x?.field) && has(c.y.field) && has(c.color.field))
}

/** Operations to change a chart's type; picks fields the new type needs when the old ones don't fit. */
export function changeType(chart: Chart, type: ChartType, profile: Profile): Op[] {
  const ops: Op[] = [{ op: "set_chart_type", chart_id: chart.id, type }]
  const xs = xFields(profile, type)
  if (type !== "kpi" && !xs.some((c) => c.name === chart.x?.field) && xs[0]) {
    ops.push({ op: "set_field", chart_id: chart.id, axis: "x", field: xs[0].name })
  }
  if (type === "scatter") {
    const ys = yFields(profile, type)
    if (!ys.some((c) => c.name === chart.y.field) && ys[0]) {
      ops.push({ op: "set_field", chart_id: chart.id, axis: "y", field: ys[0].name, agg: "none" })
    }
  }
  if (type === "histogram") {
    // A histogram counts the rows in each bin of its number field.
    const x = xs.find((c) => c.name === chart.x?.field) ?? xs[0]
    if (x) ops.push({ op: "set_field", chart_id: chart.id, axis: "y", field: x.name, agg: "count" })
  }
  if ((type === "histogram" || PARTS_TYPES.includes(type)) && chart.color.field) {
    ops.push({ op: "set_color", chart_id: chart.id, field: null, value: null })
  }
  if (needsColorField(type) && !chart.color.field) {
    const x = xs.find((c) => c.name === chart.x?.field) ?? xs[0]
    const second = colorFields(profile, { ...chart, type, x: x ? { field: x.name, date_part: null } : null })[0]
    if (second) ops.push({ op: "set_color", chart_id: chart.id, field: second.name, value: null })
  }
  return ops
}

/** "Filter to West": a chart filter on the clicked category. */
export function filterTo(chart: Chart, value: unknown): Op | null {
  if (!chart.x || value === undefined || value === null || chart.x.date_part) return null
  if (chart.type === "scatter") return null
  return { op: "add_filter", scope: chart.id, filter: { field: chart.x.field, op: "in", values: [value as string] } }
}

export function describeFilter(f: { field: string; op: string; values?: unknown[] | null; min?: unknown; max?: unknown; n?: number | null; unit?: string | null; by?: string | null }): string {
  if (f.op === "top" || f.op === "bottom") return `${f.field}: ${f.op} ${f.n} by ${f.by}`
  if (f.op === "in") return `${f.field}: ${(f.values ?? []).join(", ")}`
  if (f.op === "not_in") return `${f.field}: not ${(f.values ?? []).join(", ")}`
  if (f.op === "last_n") return `${f.field}: last ${f.n} ${f.unit}${f.n === 1 ? "" : "s"}`
  const low = f.min ?? "…"
  const high = f.max ?? "…"
  return `${f.field}: ${low} to ${high}`
}

const SOURCES: Record<VersionSource, string> = {
  rules: "Upload",
  ai_create: "Upload (AI)",
  click: "Click edit",
  chat: "Chat",
  restore: "Restored",
  copy: "Copied",
}

/** How a version was made, for the history panel. */
export function describeSource(source: VersionSource): string {
  return SOURCES[source] ?? source
}

export const MAX_SUGGESTIONS = 4

/** Worth charting: at least 3 different values and filled in at least half the rows (as the
 * rule-based dashboard decides, docs/spec.md section 9). */
const chartable = (c: Column, rows: number) => c.distinct >= 3 && c.nulls * 2 <= rows
/** A column to split or filter by: a few groups, each with a name. */
const groupable = (c: Column) => c.role === "dimension" && !isDate(c) && c.distinct >= 2 && c.distinct <= 12

/**
 * Chat prompts to click instead of typing (docs/spec.md section 11). Built only from the
 * dashboard's structure (column types, counts and the charts already there), never from what
 * the names mean, so each one is a change the chat can make on this data.
 */
export function suggestions(profile: Profile, spec: Spec, selected: Chart | null): string[] {
  const rows = profile.row_count
  // A code (an id or key the AI marked) is never added up or averaged.
  const measures = profile.columns.filter((c) => c.role === "measure" && !c.code && isNumber(c) && chartable(c, rows))
  const dates = profile.columns.filter((c) => isDate(c) && c.distinct > 1)
  const groups = profile.columns.filter(groupable).sort((a, b) => a.distinct - b.distinct)
  const out: string[] = []

  if (selected) {
    const x = profile.columns.find((c) => c.name === selected.x?.field)
    if (dates[0] && x && !isDate(x) && selected.type !== "kpi") out.push(`Show this by month of ${dates[0].name}`)
    if (x && isDate(x) && selected.type !== "area") out.push("Make this an area chart")
    if (selected.sort === null && x && !isDate(x) && ["bar", "bar_horizontal"].includes(selected.type))
      out.push("Sort this from highest to lowest")
    const split = groups.find((g) => g.name !== selected.x?.field && g.name !== selected.color.field && g.distinct <= 8)
    if (split && ["bar", "line", "area"].includes(selected.type)) out.push(`Split this by ${split.name}`)
    const other = measures.find((m) => m.name !== selected.y.field)
    if (other) out.push(`Show ${other.name} here instead of ${selected.y.field}`)
    return out.slice(0, MAX_SUGGESTIONS)
  }

  const charted = new Set(spec.charts.map((c) => c.y.field))
  const fresh = measures.find((m) => !charted.has(m.name))
  if (fresh && groups[0]) out.push(`Add a chart of ${fresh.name} by ${groups[0].name}`)
  const hasTrend = spec.charts.some((c) => c.type === "line" || c.type === "area")
  if (dates[0] && measures[0] && !hasTrend) out.push(`Show ${measures[0].name} by month of ${dates[0].name}`)
  const filtered = new Set(spec.filters.map((f) => f.field))
  const pick = groups.find((g) => !filtered.has(g.name) && g.top_values?.length)
  const value = pick?.top_values?.[0]?.value
  if (pick && value !== undefined && value !== null && value !== "") out.push(`Add a filter for ${pick.name} = ${value}`)
  const avg = measures.find((m) => !spec.charts.some((c) => c.type === "kpi" && c.y.field === m.name && c.y.agg === "avg"))
  if (avg) out.push(`Add a number for the average ${avg.name}`)
  return out.slice(0, MAX_SUGGESTIONS)
}

/** The preview's gap between cards (styles.css .grid) and the height of one Tableau page:
 * the same numbers the workbook uses (backend tableau/twb.py GRID_GAP_PX, PAGE_PX). */
export const GRID_GAP_PX = 12
export const PAGE_PX = 760

/** Where the Tableau workbook starts a new dashboard page: the grid rows, cut between rows of
 * charts so a page is at most PAGE_PX high (backend tableau/twb.py pages). */
export function pageStarts(spec: Pick<Spec, "charts" | "grid">): number[] {
  const boxes = spec.charts.flatMap((c) => (c.position ? [c.position] : []))
  const rows = Math.max(1, ...boxes.map((p) => p.row + p.h))
  const limit = Math.max(1, Math.floor(PAGE_PX / (spec.grid.row_height + GRID_GAP_PX)))
  const lines = new Set(boxes.flatMap((p) => [p.row, p.row + p.h]))
  const crossed = new Set(boxes.flatMap((p) => Array.from({ length: Math.max(0, p.h - 1) }, (_, i) => p.row + 1 + i)))
  const cuts = [...[...lines].filter((l) => l > 0 && l < rows && !crossed.has(l)).sort((a, b) => a - b), rows]
  const starts: number[] = []
  let start = 0
  while (start < rows) {
    const fitting = cuts.filter((c) => c > start && c <= start + limit)
    const end = fitting.length ? fitting[fitting.length - 1] : cuts.find((c) => c > start)!
    if (end < rows) starts.push(end)
    start = end
  }
  return starts
}

// ---- Workbook pages (docs/spec.md section 5.7) -----------------------------------------------

export const FIRST_PAGE: Page = { id: "p1", name: "Overview" }

/** The dashboard's pages: its own, or one "Overview". */
export function pageList(spec: Pick<Spec, "pages">): Page[] {
  return spec.pages && spec.pages.length ? spec.pages : [FIRST_PAGE]
}

/** The page a chart sits on: its own, or the first. */
export function pageOf(spec: Pick<Spec, "pages">, chart: Pick<Chart, "page">): string {
  return chart.page || pageList(spec)[0].id
}

export function chartsOn<C extends Pick<Chart, "page">>(spec: Pick<Spec, "pages"> & { charts: C[] }, pageId: string): C[] {
  return spec.charts.filter((c) => pageOf(spec, c) === pageId)
}

// ---- Before download: what may differ in Tableau (docs/spec.md 5.7) ---------------------------

export type Check = { level: "info" | "warn"; text: string }

/** What the person should know before opening the workbook in Tableau: where it can look or
 * behave differently from the preview. Read from the dashboard and its loaded data. */
export function preflight(dashboard: Pick<Dashboard, "spec" | "sources">, data?: { charts: Record<string, { truncated: boolean }> }): Check[] {
  const spec = dashboard.spec
  const out: Check[] = []
  for (const page of pageList(spec)) {
    const on = chartsOn(spec, page.id)
    if (on.length === 0) {
      out.push({ level: "info", text: `Page "${page.name}" is empty, so the workbook leaves it out.` })
      continue
    }
    const tabs = pageStarts({ charts: on, grid: spec.grid }).length + 1
    if (tabs > 1) out.push({ level: "info", text: `Page "${page.name}" is taller than a screen: it becomes ${tabs} dashboard tabs, so no chart is squeezed.` })
  }
  for (const c of spec.charts) {
    if (data?.charts[c.id]?.truncated) out.push({ level: "info", text: `"${c.title}" shows its top 5,000 rows here; Tableau has all of them.` })
    if (c.type === "map") out.push({ level: "info", text: `"${c.title}" is a bar chart here and a filled map in Tableau.` })
  }
  for (const s of dashboard.sources) {
    if (s.row_count > 1_000_000) out.push({ level: "warn", text: `${s.file_name} has ${s.row_count.toLocaleString("en-US")} rows: the workbook is large and may open slowly.` })
  }
  return out
}
