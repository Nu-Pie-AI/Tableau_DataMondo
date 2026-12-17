// Chart spec -> Vega-Lite (docs/design.md section 8). One function per chart type, paired with
// its Tableau worksheet in backend/app/tableau_builder/tableau/twb.py. The rows are already
// aggregated by the backend (DuckDB), so Vega-Lite only draws: it never sums anything itself.

import type { TopLevelSpec } from "vega-lite"
import { paletteOf, rampOf, type Chart, type Column, type FieldFormat, type Row, type Theme } from "../types"

export type Look = {
  dark: boolean
  /** The dashboard's theme (docs/spec.md section 5.6): its colors, as the workbook's. */
  theme?: Theme
  width: number
  height: number
  /** Points to mark (from "Explain this chart"): their x values; the others fade. */
  highlight?: unknown[]
}

/** The name a field shows under: its label (docs/spec.md section 5.5), else the column name. */
export function shownName(columns: Pick<Column, "name" | "label">[] | undefined, field: string): string {
  return columns?.find((c) => c.name === field)?.label || field
}

const AGG_LABEL: Record<string, string> = {
  sum: "Sum of", avg: "Average", count: "Count of", countd: "Distinct count of", min: "Min", max: "Max", none: "",
}

/** The number format a chart's values show in: its measure's format (docs/spec.md section 5.5),
 * except for counts, which are always whole numbers. */
export function valueFormat(chart: Chart, columns?: Pick<Column, "name" | "format">[]): FieldFormat | null {
  if (chart.y.agg === "count" || chart.y.agg === "countd") return null
  return columns?.find((c) => c.name === chart.y.field)?.format ?? null
}

const D3_FORMAT: Record<FieldFormat, { axis: string; tip: string }> = {
  integer: { axis: ",.0f", tip: ",.0f" },
  decimal: { axis: ",.2f", tip: ",.2f" },
  percent: { axis: ".0%", tip: ".1%" },
}

/** A value in a field's format, as Tableau shows it: 1,234 / 1,234.56 / 12.3%. */
export function formatAs(value: number | null | undefined, format: FieldFormat | null): string {
  if (format === null) return formatNumber(value)
  if (value === null || value === undefined || Number.isNaN(value)) return "Null"
  if (format === "percent") return value.toLocaleString("en-US", { style: "percent", minimumFractionDigits: 1, maximumFractionDigits: 1 })
  const digits = format === "decimal" ? 2 : 0
  return value.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits })
}

export function yTitle(chart: Chart, columns?: Pick<Column, "name" | "label">[]): string {
  const label = AGG_LABEL[chart.y.agg] ?? ""
  const name = shownName(columns, chart.y.field)
  return label ? `${label} ${name}` : name
}

const TIME_UNIT: Record<string, string> = {
  year: "year", quarter: "yearquarter", month: "yearmonth", week: "yearmonthdate", day: "yearmonthdate",
}

/** Tableau-like look: its palette, light gridlines, quiet axes; follows light and dark. */
export function config(look: Look) {
  const text = look.dark ? "#a1a1aa" : "#52525b"
  const grid = look.dark ? "#2a2f36" : "#e9e9e4"
  return {
    background: "transparent",
    font: "Inter, ui-sans-serif, system-ui, sans-serif",
    range: { category: paletteOf(look.theme) },
    axis: { labelColor: text, titleColor: text, gridColor: grid, domainColor: grid, tickColor: grid, labelFontSize: 11, titleFontSize: 11, titleFontWeight: 500 },
    legend: { labelColor: text, titleColor: text, labelFontSize: 11, titleFontSize: 11 },
    view: { stroke: null },
    mark: { color: paletteOf(look.theme)[0] },
  }
}

/** The default theme's heat map ramp, low to high; a chart uses its theme's (rampOf), the same
 * two colors the Tableau sheet carries (backend/tests/test_design.py checks). */
export const HEAT_RAMP = rampOf()

const isDate = (col: Column | undefined) => col?.type === "date" || col?.type === "datetime"

/** The x encoding for a category or a truncated date. */
function xEncoding(chart: Chart, cols: Map<string, Column>, ordinal: boolean) {
  const col = cols.get(chart.x!.field)
  const field = col?.label || chart.x!.field
  const sort = chart.sort ? (chart.sort.by === "y" ? (chart.sort.dir === "asc" ? "y" : "-y") : chart.sort.dir === "asc" ? "ascending" : "descending") : null
  if (isDate(col) && chart.x!.date_part) {
    const unit = TIME_UNIT[chart.x!.date_part]
    return { field: "x", type: ordinal ? "ordinal" : "temporal", timeUnit: unit, title: `${chart.x!.date_part[0].toUpperCase()}${chart.x!.date_part.slice(1)} of ${field}`, ...(sort ? { sort } : {}) }
  }
  return { field: "x", type: "nominal", title: field, sort: sort ?? null, axis: { labelLimit: 140 } }
}

function colorEncoding(chart: Chart, cols: Map<string, Column>) {
  if (chart.color.field) return { color: { field: "color", type: "nominal", title: cols.get(chart.color.field)?.label || chart.color.field } }
  return {}
}

function fixedColor(chart: Chart) {
  return chart.color.value ? { color: chart.color.value } : {}
}

const tipFormat = (chart: Chart, cols: Map<string, Column>) => {
  const f = valueFormat(chart, [...cols.values()])
  return f ? D3_FORMAT[f].tip : ",.2~f"
}

/** How a truncated date reads in a tooltip: "Mar 2024", "Q1 2024", "2024", "4 Mar 2024". */
const DATE_TIP: Record<string, string> = { year: "%Y", quarter: "Q%q %Y", month: "%b %Y", week: "%d %b %Y", day: "%d %b %Y" }

/** The tooltip line for x: a date reads as a date, never as milliseconds. */
function xTip(chart: Chart, cols: Map<string, Column>) {
  const col = cols.get(chart.x!.field)
  const title = col?.label || chart.x!.field
  if (!isDate(col)) return { field: "x", title }
  const part = chart.x!.date_part
  return { field: "x", type: "temporal", title, ...(part ? { timeUnit: TIME_UNIT[part] } : {}), format: DATE_TIP[part ?? "day"] }
}

const tooltip = (chart: Chart, cols: Map<string, Column>, extra: object[] = []) => [
  ...(chart.x ? [xTip(chart, cols)] : []),
  ...(chart.color.field ? [{ field: "color", title: cols.get(chart.color.field)?.label || chart.color.field }] : []),
  { field: "y", title: yTitle(chart, [...cols.values()]), format: tipFormat(chart, cols) },
  ...extra,
]

/** The Vega-Lite spec for a chart, or null for chart types drawn in HTML (kpi, table). */
/** When every value is the same (all 0, say), the axis has no range and Vega draws "NaN" ticks:
 * give it one that still starts at 0. */
export function flatScale(rows: Row[]): { scale?: { domain: [number, number] } } {
  const ys = rows.map((r) => r.y).filter((v): v is number => typeof v === "number" && Number.isFinite(v))
  if (ys.some((v) => v !== ys[0])) return {}
  const v = ys[0] ?? 0
  return { scale: { domain: v === 0 ? [0, 1] : [Math.min(0, v), Math.max(0, v)] } }
}

export function toVegaLite(chart: Chart, rows: Row[], columns: Column[], look: Look): TopLevelSpec | null {
  const cols = new Map(columns.map((c) => [c.name, c]))
  const base = {
    $schema: "https://vega.github.io/schema/vega-lite/v6.json",
    data: { values: rows.map((r) => ({ ...r, x: r.x ?? "Null", color: r.color ?? "Null" })) },
    width: look.width,
    height: look.height,
    config: config(look),
    autosize: { type: "fit", contains: "padding" },
  } as const
  const nm = (field: string) => cols.get(field)?.label || field
  const fmt = valueFormat(chart, columns)
  const y = { field: "y", type: "quantitative", title: yTitle(chart, columns), axis: { format: fmt ? D3_FORMAT[fmt].axis : "~s" }, ...flatScale(rows) }
  // Points "Explain this chart" names stay bright; the rest fade.
  const marked = look.highlight?.length ? look.highlight.map((v) => (v == null ? "Null" : String(v))) : null
  const fade = marked
    ? { opacity: { condition: { test: `indexof(${JSON.stringify(marked)}, '' + datum.x) >= 0`, value: 1 }, value: 0.3 } }
    : {}

  switch (chart.type) {
    case "kpi":
    case "table":
      return null
    case "bar":
    case "bar_stacked": {
      // Many category names under narrow bars: slant them and cut long ones, so none is clipped.
      const x = xEncoding(chart, cols, true) as { type: string; axis?: object }
      const many = new Set(rows.map((r) => r.x)).size > 6
      if (x.type === "nominal" && many) x.axis = { labelAngle: -40, labelLimit: 90 }
      return { ...base, mark: { type: "bar", ...fixedColor(chart) }, encoding: { x, y, ...colorEncoding(chart, cols), ...fade, tooltip: tooltip(chart, cols) } } as TopLevelSpec
    }
    case "bar_horizontal": {
      // The category sits on y here, so "by value" means sorting by the x channel.
      const x = xEncoding(chart, cols, true) as { sort?: unknown }
      if (x.sort === "y" || x.sort === "-y") x.sort = x.sort === "y" ? "x" : "-x"
      return { ...base, mark: { type: "bar", ...fixedColor(chart) }, encoding: { y: x, x: y, ...colorEncoding(chart, cols), ...fade, tooltip: tooltip(chart, cols) } } as TopLevelSpec
    }
    case "line":
    case "area":
      return {
        ...base,
        mark: { type: chart.type, point: (chart.type === "line" && rows.length < 40) || !!marked, ...fixedColor(chart) },
        encoding: { x: xEncoding(chart, cols, false), y, ...colorEncoding(chart, cols), tooltip: tooltip(chart, cols) },
      } as TopLevelSpec
    case "scatter":
      return {
        ...base,
        mark: { type: "circle", opacity: 0.7, ...fixedColor(chart) },
        encoding: {
          x: { field: "x", type: "quantitative", title: nm(chart.x!.field), axis: { format: "~s" } },
          y: { field: "y", type: "quantitative", title: nm(chart.y.field), axis: { format: "~s" } },
          ...colorEncoding(chart, cols),
          tooltip: [{ field: "x", title: nm(chart.x!.field) }, { field: "y", title: nm(chart.y.field) }],
        },
      } as TopLevelSpec
    case "pie":
      return {
        ...base,
        mark: { type: "arc", innerRadius: 0 },
        encoding: { theta: { field: "y", type: "quantitative", stack: true }, color: { field: "x", type: "nominal", title: nm(chart.x!.field) }, ...fade, tooltip: tooltip(chart, cols) },
      } as TopLevelSpec
    case "heatmap":
      return {
        ...base,
        mark: { type: "rect" },
        encoding: {
          x: xEncoding(chart, cols, true),
          y: { field: "color", type: "nominal", title: nm(chart.color.field ?? "") },
          color: { field: "y", type: "quantitative", title: yTitle(chart, columns), scale: { range: rampOf(look.theme), interpolate: "rgb" } },
          tooltip: tooltip(chart, cols),
        },
      } as TopLevelSpec
    case "map":
      // No map outlines are bundled yet (no outside calls): a ranked bar stands in, and the
      // screen says the map shows in Tableau.
      return {
        ...base,
        mark: { type: "bar", ...fixedColor(chart) },
        encoding: { y: { field: "x", type: "nominal", title: nm(chart.x!.field), sort: "-x" }, x: y, ...fade, tooltip: tooltip(chart, cols) },
      } as TopLevelSpec
  }
}

/** A number as a KPI card shows it: 604,309 or 21.0K style for big values. */
export function formatNumber(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "Null"
  const abs = Math.abs(value)
  if (abs >= 1e9) return `${(value / 1e9).toFixed(1)}B`
  if (abs >= 1e6) return `${(value / 1e6).toFixed(1)}M`
  if (abs >= 1e4) return Math.round(value).toLocaleString("en-US")
  return value.toLocaleString("en-US", { maximumFractionDigits: 2 })
}

/** A cell value for tables and filters. */
export function formatValue(value: unknown): string {
  if (value === null || value === undefined) return "Null"
  if (typeof value === "number") return value.toLocaleString("en-US", { maximumFractionDigits: 2 })
  return String(value)
}
