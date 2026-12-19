// One chart on the dashboard grid: Vega-Lite for drawn charts, HTML for numbers and tables.

import { useEffect, useMemo, useRef, useState } from "react"
import { formatAs, formatValue, shortNumber, shownName, toVegaLite, valueFormat, yTitle } from "../preview/vegalite"
import { Icon } from "./Icon"
import { paletteOf, type Chart, type Column, type Explanation, type LineValues, type Row, type Theme } from "../types"

type Props = {
  chart: Chart
  rows: Row[] | undefined
  /** A number card's trend: its number per period, oldest first (docs/spec.md 5.7). */
  series?: Row[]
  /** Its reference lines' values (docs/spec.md 5.8). */
  lines?: LineValues[]
  truncated: boolean
  columns: Column[]
  dark: boolean
  /** The dashboard's theme: chart colors, as the workbook's. */
  theme?: Theme
  selected: boolean
  onSelect: () => void
  /** A mark was clicked: selects the chart and remembers the value (for "Filter to ..."). */
  onMarkClick: (chartId: string, value: unknown) => void
  /** The selected chart's toolbar: explain it (anyone), settings and remove (owner). */
  onExplain?: () => void
  onSettings?: () => void
  onRemove?: () => void
  /** "Explain this chart": loading, or its answer. */
  explanation?: Explanation | "loading"
  onCloseExplanation?: () => void
}

function useSize<T extends HTMLElement>() {
  const ref = useRef<T>(null)
  const [size, setSize] = useState({ width: 0, height: 0 })
  useEffect(() => {
    const el = ref.current
    if (!el || typeof ResizeObserver === "undefined") return
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect
      setSize((s) => (Math.abs(s.width - width) > 2 || Math.abs(s.height - height) > 2 ? { width, height } : s))
    })
    observer.observe(el)
    return () => observer.disconnect()
  }, [])
  return [ref, size] as const
}

const PERIOD: Record<string, string> = { year: "last year", quarter: "last quarter", month: "last month", week: "last week", day: "the day before" }

/** The change from the period before to the last one, as a percent; none without two periods
 * or when the one before is 0. */
export function kpiChange(series: Row[] | undefined): number | null {
  const ys = (series ?? []).map((r) => r.y).filter((v): v is number => typeof v === "number" && Number.isFinite(v))
  if (ys.length < 2) return null
  const [before, last] = ys.slice(-2)
  return before === 0 ? null : ((last - before) / Math.abs(before)) * 100
}

/** The trend as an SVG line in a 100 x 30 box. */
export function sparkPath(series: Row[]): string {
  const ys = series.map((r) => (typeof r.y === "number" ? r.y : 0))
  const lo = Math.min(...ys)
  const hi = Math.max(...ys)
  const span = hi - lo || 1
  return ys.map((y, i) => `${i ? "L" : "M"}${((i / Math.max(1, ys.length - 1)) * 100).toFixed(1)},${(28 - ((y - lo) / span) * 26).toFixed(1)}`).join(" ")
}

export function KpiValue({ chart, rows, columns, series, theme }: { chart: Chart; rows: Row[]; columns?: Column[]; series?: Row[]; theme?: Theme }) {
  const change = kpiChange(series)
  const color = chart.color.value || paletteOf(theme)[0] || "#4e79a7"
  return (
    <div className={`kpi${series && series.length > 1 ? " with-trend" : ""}`}>
      <div className="kpi-main">
        <strong className="kpi-value">{shortNumber(rows[0]?.y ?? null, valueFormat(chart, columns))}</strong>
        {change !== null ? (
          <span className={`kpi-change ${change >= 0 ? "up" : "down"}`}>
            {change >= 0 ? "▲" : "▼"} {Math.abs(change) < 10 ? Math.abs(change).toFixed(1) : Math.round(Math.abs(change))}%{" "}
            <span className="muted">vs {PERIOD[chart.x?.date_part ?? "month"] ?? "the period before"}</span>
          </span>
        ) : (
          <span className="muted small">{yTitle(chart, columns)}</span>
        )}
      </div>
      {series && series.length > 1 && (
        <svg className="kpi-spark" viewBox="0 0 100 30" preserveAspectRatio="none" role="img" aria-label={`Trend over ${series.length} periods`}>
          <path d={sparkPath(series)} fill="none" stroke={color} strokeWidth="2" vectorEffect="non-scaling-stroke" strokeLinejoin="round" />
        </svg>
      )}
    </div>
  )
}

export function TableView({ chart, rows, columns }: { chart: Chart; rows: Row[]; columns?: Column[] }) {
  return (
    <div className="table-wrap">
      <table className="data-table">
        <thead>
          <tr>
            <th scope="col">{chart.x ? shownName(columns, chart.x.field) : ""}</th>
            {chart.color.field && <th scope="col">{shownName(columns, chart.color.field)}</th>}
            <th scope="col" className="num">{yTitle(chart, columns)}</th>
          </tr>
        </thead>
        <tbody>
          {rows.slice(0, 500).map((row, i) => (
            <tr key={i}>
              <td>{formatValue(row.x)}</td>
              {chart.color.field && <td>{formatValue(row.color)}</td>}
              <td className="num">{valueFormat(chart, columns) ? formatAs(row.y, valueFormat(chart, columns)) : formatValue(row.y)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function VegaView({ chart, rows, columns, dark, theme, onMarkClick, highlight, lines }: Pick<Props, "chart" | "columns" | "dark" | "theme" | "onMarkClick" | "lines"> & { rows: Row[]; highlight?: unknown[] }) {
  const [box, size] = useSize<HTMLDivElement>()
  const target = useRef<HTMLDivElement>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    if (!target.current || size.width < 40 || size.height < 40) return
    const spec = toVegaLite(chart, rows, columns, { dark, theme, width: size.width, height: size.height, highlight, lines })
    if (!spec) return
    let finalize: (() => void) | undefined
    let live = true
    import("vega-embed")
      .then(({ default: embed }) => embed(target.current!, spec, { actions: false, renderer: "svg" }))
      .then((result) => {
        if (!live) return result.finalize()
        finalize = () => result.finalize()
        result.view.addEventListener("click", (event, item) => {
          const datum = (item as { datum?: { x?: unknown } } | null | undefined)?.datum
          if (datum && "x" in datum) {
            event.stopPropagation() // the card's own click would forget the value
            onMarkClick(chart.id, datum.x)
          }
        })
        setFailed(false)
      })
      .catch(() => live && setFailed(true))
    return () => {
      live = false
      finalize?.()
    }
  }, [chart, rows, columns, dark, theme, size.width, size.height, onMarkClick, highlight, lines])

  return (
    <div className="vega-box" ref={box}>
      {failed ? <p className="muted small">This chart couldn't be drawn.</p> : <div ref={target} />}
    </div>
  )
}

/** What "Explain this chart" found: a few sentences and the points that stand out. */
function ExplainBox({ explanation, onClose }: { explanation: Explanation | "loading"; onClose?: () => void }) {
  return (
    <div className="explain" role="status" onClick={(e) => e.stopPropagation()}>
      <span className="explain-head">
        <Icon name="sparkle" size={14} />
        <strong className="small">{explanation === "loading" ? "Reading the chart…" : "What this shows"}</strong>
        {onClose && explanation !== "loading" && (
          <button type="button" className="btn btn-quiet btn-icon" aria-label="Close the explanation" onClick={onClose}>
            <Icon name="close" size={14} />
          </button>
        )}
      </span>
      {explanation !== "loading" && (
        <>
          {explanation.summary ? <p className="small">{explanation.summary}</p> : <p className="small muted">{explanation.message}</p>}
          {explanation.unusual.length > 0 && (
            <ul className="unusual small">
              {explanation.unusual.map((u, i) => (
                <li key={i}>
                  <strong>{formatValue(u.x)}{u.color != null ? ` · ${formatValue(u.color)}` : ""}</strong> {u.why}
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  )
}

export function ChartCard(props: Props) {
  const { chart, rows, truncated, selected, onSelect, explanation } = props
  const highlight = useMemo(() => (explanation && explanation !== "loading" && explanation.unusual.length ? explanation.unusual.map((u) => u.x) : undefined), [explanation])
  const stop = (run?: () => void) => (e: { stopPropagation: () => void }) => (e.stopPropagation(), run?.())
  return (
    <section
      className={`chart-card type-${chart.type}${selected ? " selected" : ""}`}
      aria-label={chart.title}
      onClick={onSelect}
      onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && e.target === e.currentTarget && onSelect()}
      tabIndex={0}
      style={chart.position ? { gridColumn: `${chart.position.col + 1} / span ${chart.position.w}`, gridRow: `${chart.position.row + 1} / span ${chart.position.h}` } : undefined}
    >
      <header className="chart-head">
        <h3>{chart.title}</h3>
        {truncated && <span className="muted small">Top 5,000 shown</span>}
        {chart.type === "map" && <span className="muted small">Shows as a map in Tableau</span>}
        {selected && (
          <span className="chart-tools" role="toolbar" aria-label={`${chart.title} tools`}>
            {props.onExplain && chart.type !== "table" && (
              <button type="button" className="btn btn-quiet small" onClick={stop(props.onExplain)} disabled={explanation === "loading"}>
                <Icon name="sparkle" size={14} /> Explain
              </button>
            )}
            {props.onSettings && (
              <button type="button" className="btn btn-quiet btn-icon" aria-label="Chart settings" title="Chart settings" onClick={stop(props.onSettings)}>
                <Icon name="settings" size={15} />
              </button>
            )}
            {props.onRemove && (
              <button type="button" className="btn btn-quiet btn-icon btn-danger" aria-label="Remove chart" title="Remove chart" onClick={stop(props.onRemove)}>
                <Icon name="trash" size={15} />
              </button>
            )}
          </span>
        )}
      </header>
      {explanation && <ExplainBox explanation={explanation} onClose={props.onCloseExplanation} />}
      {!rows ? (
        <div className="chart-loading" aria-busy="true" />
      ) : rows.length === 0 ? (
        <p className="muted small chart-empty">No data for these filters.</p>
      ) : chart.type === "kpi" ? (
        <KpiValue chart={chart} rows={rows} columns={props.columns} series={props.series} theme={props.theme} />
      ) : chart.type === "table" ? (
        <TableView chart={chart} rows={rows} columns={props.columns} />
      ) : (
        <VegaView chart={chart} rows={rows} columns={props.columns} dark={props.dark} theme={props.theme} onMarkClick={props.onMarkClick} highlight={highlight} lines={props.lines} />
      )}
    </section>
  )
}
