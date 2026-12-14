// Screen rules without React: what the chart menu offers and the edit operations it sends
// (docs/spec.md sections 5.2 and 11). The backend checks every operation again.

import { CHART_TYPES, type Agg, type Chart, type ChartType, type Column, type Op, type Profile, type VersionSource } from "./types"

export const TYPE_LABEL: Record<ChartType, string> = {
  bar: "Bars", bar_horizontal: "Horizontal bars", bar_stacked: "Stacked bars", line: "Line", area: "Area",
  scatter: "Scatter", pie: "Pie", kpi: "Number", table: "Table", heatmap: "Heat map", map: "Map",
}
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
  if (type === "scatter") return profile.columns.filter(isNumber)
  if (type === "map") return profile.columns.filter((c) => c.geo)
  return profile.columns.filter((c) => c.role === "dimension" || isDate(c))
}

export function yFields(profile: Profile, type: ChartType): Column[] {
  return type === "scatter" ? profile.columns.filter(isNumber) : profile.columns
}

export function aggsFor(column: Column | undefined, type: ChartType): Agg[] {
  if (type === "scatter") return ["none"]
  if (column && isNumber(column)) return ["sum", "avg", "count", "countd", "min", "max"]
  return ["count", "countd"]
}

export function colorFields(profile: Profile, chart: Chart): Column[] {
  if (chart.type === "kpi" || chart.type === "map" || chart.type === "pie") return []
  const limit = chart.type === "heatmap" || chart.type === "table" ? 200 : 20
  return profile.columns.filter(
    (c) => c.role === "dimension" && !isDate(c) && c.distinct <= limit && c.name !== chart.x?.field,
  )
}

export const needsColorField = (type: ChartType) => type === "bar_stacked" || type === "heatmap"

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

export function describeFilter(f: { field: string; op: string; values?: unknown[] | null; min?: unknown; max?: unknown; n?: number | null; unit?: string | null }): string {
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
