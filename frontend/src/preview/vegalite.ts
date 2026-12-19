// Chart spec -> Vega-Lite (docs/design.md section 8). One function per chart type, paired with
// its Tableau worksheet in backend/app/tableau_builder/tableau/twb.py. The rows are already
// aggregated by the backend (DuckDB), so Vega-Lite only draws: it never sums anything itself.

import type { TopLevelSpec } from "vega-lite"
import { packedCircles, treemapRects } from "./shapes"
import { paletteOf, rampOf, type Chart, type Column, type FieldFormat, type LineValues, type Row, type Theme } from "../types"

export type Look = {
  dark: boolean
  /** The dashboard's theme (docs/spec.md section 5.6): its colors, as the workbook's. */
  theme?: Theme
  width: number
  height: number
  /** Points to mark (from "Explain this chart"): their x values; the others fade. */
  highlight?: unknown[]
  /** The chart's reference lines, as the backend worked them out (docs/spec.md 5.8). */
  lines?: LineValues[]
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
  // A share of the total or a change reads as a percent; a rank is a whole number.
  if (chart.calc === "pct_total" || chart.calc === "pct_diff") return "percent"
  if (chart.calc === "rank") return "integer"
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

/** A table calculation as Tableau names it on the axis: "% of Total Sum of Sales". */
const CALC_LABEL: Record<string, string> = {
  pct_total: "% of Total", rank: "Rank of", running_total: "Running Total of", pct_diff: "% Difference in",
}

export function yTitle(chart: Chart, columns?: Pick<Column, "name" | "label">[]): string {
  const label = AGG_LABEL[chart.y.agg] ?? ""
  const name = shownName(columns, chart.y.field)
  const plain = label ? `${label} ${name}` : name
  return chart.calc ? `${CALC_LABEL[chart.calc]} ${plain}` : plain
}

/** The second axis's title, as yTitle. */
export function y2Title(chart: Chart, columns?: Pick<Column, "name" | "label">[]): string {
  if (!chart.y2) return ""
  const label = AGG_LABEL[chart.y2.agg] ?? ""
  const name = shownName(columns, chart.y2.field)
  return label ? `${label} ${name}` : name
}

/** How a reference line is labelled: its own label, else Tableau's ("Average", "Median"...). */
export function lineLabel(line: Pick<LineValues, "kind" | "label">, index = 0): string {
  if (line.label) return line.label
  if (line.kind === "quartiles") return ["Q1", "Median", "Q3"][index] ?? "Quartile"
  if (line.kind === "parameter" || line.kind === "constant") return ""
  return line.kind[0].toUpperCase() + line.kind.slice(1)
}

const TIME_UNIT: Record<string, string> = {
  year: "year", quarter: "yearquarter", month: "yearmonth", week: "yearmonthdate", day: "yearmonthdate",
}

/** The workbook's look (backend tableau/twb.py): Tableau's font, no grid, axis or tick lines,
 * grey axis labels (MUTED); follows light and dark. */
export function config(look: Look) {
  const text = look.dark ? "#9aa1ab" : "#6b7280"
  return {
    background: "transparent",
    font: '"Tableau Book", "Segoe UI", Arial, sans-serif',
    range: { category: paletteOf(look.theme) },
    axis: { labelColor: text, titleColor: text, grid: false, domain: false, ticks: false, labelPadding: 4, labelFontSize: 11, titleFontSize: 11, titleFontWeight: 500 },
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

/** The tooltip's added measures (t0, t1...) and, with a table calculation, the plain value. */
function extraTips(chart: Chart, cols: Map<string, Column>, rows: Row[]): object[] {
  const out: object[] = []
  if (chart.calc && rows.some((r) => r.base !== undefined)) {
    const plain = { ...chart, calc: null }
    const f = valueFormat(plain, [...cols.values()])
    out.push({ field: "base", title: yTitle(plain, [...cols.values()]), format: f ? D3_FORMAT[f].tip : ",.2~f" })
  }
  if (chart.y2) out.push({ field: "y2", title: y2Title(chart, [...cols.values()]), format: ",.2~f" })
  ;(chart.tooltip ?? []).forEach((field, i) => {
    const col = cols.get(field)
    const f = col?.format ? D3_FORMAT[col.format].tip : ",.2~f"
    out.push({ field: `t${i}`, title: col?.label || field, format: f })
  })
  return out
}

const baseTooltip = (chart: Chart, cols: Map<string, Column>, extra: object[] = []) => [
  ...(chart.x ? [xTip(chart, cols)] : []),
  ...(chart.color.field ? [{ field: "color", title: cols.get(chart.color.field)?.label || chart.color.field }] : []),
  { field: "y", title: yTitle(chart, [...cols.values()]), format: tipFormat(chart, cols) },
  ...extra,
]

/** Reference lines and a second axis (docs/spec.md 5.8) laid over a chart: the same spec as a
 * layer, with a rule per line value and, for y2, a line on its own right-hand axis. Charts
 * without them keep their single-layer spec. */
function withExtras(spec: TopLevelSpec, chart: Chart, columns: Column[], look: Look): TopLevelSpec {
  const lines = (look.lines ?? []).filter((l) => l.values.length)
  const y2 = chart.y2 && ["bar", "line", "area"].includes(chart.type)
  const labeled = labeledBars(chart) && !y2
  if (!lines.length && !y2 && !labeled) return spec
  const { mark, encoding, data, ...rest } = spec as unknown as { mark: object; encoding: Record<string, unknown>; data: { values: Row[] } }
  const horizontal = chart.type === "bar_horizontal" || chart.type === "map"
  const axis = horizontal ? "x" : "y"
  const valueEnc = encoding[axis] as Record<string, unknown>
  const text = look.dark ? "#d4d4d8" : "#3f3f46"
  const fmt = valueFormat(chart, columns)
  // The chart and its lines share one value scale (the lines draw no axis of their own); the
  // second measure gets its own scale and right-hand axis.
  const layers: object[] = [{ mark, encoding }]
  if (labeled && data.values.length <= MAX_LABELED_BARS) {
    // Each bar's value at its end, as the workbook shows it (mark labels on).
    layers.push({
      mark: horizontal
        ? { type: "text", align: "left", baseline: "middle", dx: 3, color: text, fontSize: 10 }
        : { type: "text", align: "center", baseline: "bottom", dy: -3, color: text, fontSize: 10 },
      encoding: { x: encoding.x, y: encoding.y, text: { field: "y", format: fmt ? D3_FORMAT[fmt].tip : ",.2~f" } },
    })
  }
  const second: object[] = []
  if (y2) {
    second.push({
      mark: { type: "line", point: true, color: paletteOf(look.theme)[1] },
      encoding: {
        x: encoding.x,
        y: { field: "y2", type: "quantitative", title: y2Title(chart, columns), axis: { orient: "right", format: "~s" } },
        tooltip: encoding.tooltip,
      },
    })
  }
  const ruleValues = lines.flatMap((l) => l.values.map((v, i) => ({ v, label: lineLabel(l, i) })))
  if (ruleValues.length) {
    const scale = { [axis]: { field: "v", type: "quantitative", title: valueEnc?.title, axis: valueEnc?.axis } }
    layers.push({
      data: { values: ruleValues },
      mark: { type: "rule", strokeDash: [4, 3], color: text, strokeWidth: 1 },
      encoding: { ...scale, tooltip: [{ field: "label", title: "Line" }, { field: "v", title: "Value", format: fmt ? D3_FORMAT[fmt].tip : ",.2~f" }] },
    })
    layers.push({
      data: { values: ruleValues },
      mark: { type: "text", align: horizontal ? "left" : "right", baseline: "bottom", dx: horizontal ? 3 : 0, dy: -2, color: text, fontSize: 10 },
      encoding: {
        ...scale,
        // At the plot's right edge (its own width after the axes), so it never hides behind one.
        ...(horizontal ? { y: { value: 0 } } : { x: { value: { expr: "width" } } }),
        text: { field: "label" },
      },
    })
  }
  if (!y2) return { ...rest, data, layer: layers } as unknown as TopLevelSpec
  return { ...rest, data, layer: [{ layer: layers }, ...second], resolve: { scale: { y: "independent" } } } as unknown as TopLevelSpec
}

/** Charts whose bars show their values (the workbook's LABELED_BARS): one series of bars. */
function labeledBars(chart: Chart): boolean {
  return (chart.type === "bar" || chart.type === "bar_horizontal") && !chart.color.field
}
/** More bars than this leave no room for a label each (Tableau hides the ones that overlap). */
const MAX_LABELED_BARS = 24
/** A legend's width at the right of its chart (the workbook's LEGEND_PX), and a donut's hole
 * as a share of its width (the workbook's DONUT_HOLE). */
const LEGEND_PX = 140
const DONUT_HOLE = 0.55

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
  const spec = drawn(chart, rows, columns, look)
  return spec && withExtras(spec, chart, columns, look)
}

function drawn(chart: Chart, rows: Row[], columns: Column[], look: Look): TopLevelSpec | null {
  const cols = new Map(columns.map((c) => [c.name, c]))
  const extra = extraTips(chart, cols, rows)
  const tooltip = (c: Chart, m: Map<string, Column>) => baseTooltip(c, m, extra)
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
          tooltip: [{ field: "x", title: nm(chart.x!.field) }, { field: "y", title: nm(chart.y.field) }, ...extra],
        },
      } as TopLevelSpec
    case "pie":
      return {
        ...base,
        mark: { type: "arc", innerRadius: 0 },
        encoding: { theta: { field: "y", type: "quantitative", stack: true }, color: { field: "x", type: "nominal", title: nm(chart.x!.field) }, ...fade, tooltip: tooltip(chart, cols) },
      } as TopLevelSpec
    case "donut": {
      // A pie with a hole showing the total, as the workbook's two pies draw it.
      const radius = (Math.min(look.width - LEGEND_PX, look.height) / 2) * 0.85
      const total = rows.reduce((sum, r) => sum + (Number(r.y) || 0), 0)
      return {
        ...base,
        layer: [
          {
            mark: { type: "arc", innerRadius: radius * DONUT_HOLE, outerRadius: radius },
            encoding: { theta: { field: "y", type: "quantitative", stack: true }, color: { field: "x", type: "nominal", title: nm(chart.x!.field) }, ...fade, tooltip: tooltip(chart, cols) },
          },
          {
            data: { values: [{ total }] },
            mark: { type: "text", fontSize: 14, fontWeight: "bold", color: look.dark ? "#e4e4e7" : "#27272a" },
            encoding: { text: { field: "total", format: fmt ? D3_FORMAT[fmt].tip : ",.0f" }, x: { value: { expr: "width / 2" } }, y: { value: { expr: "height / 2" } } },
          },
        ],
      } as unknown as TopLevelSpec
    }
    case "treemap":
    case "bubble": {
      // Laid out here (Vega-Lite has neither layout), in a plot as big as the chart's box
      // less its legend; each mark names its category and value where it fits.
      const w = Math.max(40, look.width - LEGEND_PX)
      const h = Math.max(40, look.height - 8)
      const label = (name: unknown, fits: boolean) => (fits ? String(name ?? "Null") : "")
      const values =
        chart.type === "treemap"
          ? treemapRects(rows, w, h).map((r) => ({ ...r, x: r.x ?? "Null", label: label(r.x, r.x1 - r.x0 > 54 && r.y1 - r.y0 > 30), tx: r.x0 + 5, ty: r.y0 + 5 }))
          : packedCircles(rows, w, h).map((c) => ({ ...c, x: c.x ?? "Null", label: label(c.x, c.r > 24), size: 4 * c.r * c.r /* Vega sizes a circle by its bounding square */, tx: c.cx, ty: c.cy }))
      // Data units are pixels: each scale maps 0..size onto 0..size exactly (no padding).
      const pos = (field: string, size: number) => ({ field, type: "quantitative", axis: null, scale: { domain: [0, size], range: [0, size], nice: false, zero: true, padding: 0 } })
      const color = { field: "x", type: "nominal", title: nm(chart.x!.field) }
      const shape =
        chart.type === "treemap"
          ? { mark: { type: "rect" }, encoding: { x: pos("x0", w), x2: { field: "x1" }, y: { ...pos("y0", h), scale: { domain: [0, h], range: [0, h], nice: false, padding: 0 } }, y2: { field: "y1" }, color, ...fade, tooltip: tooltip(chart, cols) } }
          : { mark: { type: "circle", opacity: 0.9 }, encoding: { x: pos("cx", w), y: { ...pos("cy", h), scale: { domain: [0, h], range: [0, h], nice: false, padding: 0 } }, size: { field: "size", type: "quantitative", scale: null, legend: null }, color, ...fade, tooltip: tooltip(chart, cols) } }
      const treemap = chart.type === "treemap"
      const at = { x: pos("tx", w), y: { ...pos("ty", h), scale: { domain: [0, h], range: [0, h], nice: false, padding: 0 } } }
      const text = (dy: number, field: string, format?: string) => ({
        mark: { type: "text", align: treemap ? "left" : "center", baseline: treemap ? "top" : "middle", dy, fontSize: 11, color: "#ffffff", fontWeight: field === "label" ? 600 : 400 },
        transform: [{ filter: "datum.label != ''" }],
        encoding: { ...at, text: format ? { field, format } : { field } },
      })
      // The plot is exactly w x h (the legend goes beside it), so marks sit where laid out.
      return {
        ...base,
        width: w,
        height: h,
        autosize: { type: "pad" },
        data: { values },
        layer: [shape, text(treemap ? 0 : -7, "label"), text(treemap ? 14 : 7, "y", fmt ? D3_FORMAT[fmt].tip : ",.0f")],
      } as unknown as TopLevelSpec
    }
    case "histogram":
      // One bar per bin, named by where it starts, as Tableau's bins are.
      return {
        ...base,
        mark: { type: "bar", ...fixedColor(chart) },
        encoding: {
          x: { field: "x", type: "ordinal", title: `${nm(chart.x!.field)} (bin)`, axis: { format: "~s", labelAngle: -40 } },
          y: { ...y, title: `Count of ${nm(chart.x!.field)}` },
          ...fade,
          tooltip: [{ field: "x", title: `${nm(chart.x!.field)} from` }, { field: "y", title: "Rows" }],
        },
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

/** A number card's number, shortened as the workbook shortens it (twb.py short_format):
 * 204.1K, 2.5M, 3.0B from 10,000 up; a percent or a smaller number keeps its format. */
export function shortNumber(value: number | null | undefined, format: FieldFormat | null): string {
  if (value === null || value === undefined || Number.isNaN(value) || format === "percent") return formatAs(value, format)
  const abs = Math.abs(value)
  for (const [limit, per, unit] of [[1e9, 1e9, "B"], [1e6, 1e6, "M"], [1e4, 1e3, "K"]] as const) {
    if (abs >= limit) return `${(value / per).toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}${unit}`
  }
  return formatAs(value, format)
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
