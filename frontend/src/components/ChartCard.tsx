// One chart on the dashboard grid: Vega-Lite for drawn charts, HTML for numbers and tables.

import { useEffect, useRef, useState } from "react"
import { formatNumber, formatValue, toVegaLite, yTitle } from "../preview/vegalite"
import type { Chart, Column, Row } from "../types"

type Props = {
  chart: Chart
  rows: Row[] | undefined
  truncated: boolean
  columns: Column[]
  dark: boolean
  selected: boolean
  onSelect: () => void
  /** A mark was clicked: selects the chart and remembers the value (for "Filter to ..."). */
  onMarkClick: (chartId: string, value: unknown) => void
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

export function KpiValue({ chart, rows }: { chart: Chart; rows: Row[] }) {
  return (
    <div className="kpi">
      <strong className="kpi-value">{formatNumber(rows[0]?.y ?? null)}</strong>
      <span className="muted small">{yTitle(chart)}</span>
    </div>
  )
}

export function TableView({ chart, rows }: { chart: Chart; rows: Row[] }) {
  return (
    <div className="table-wrap">
      <table className="data-table">
        <thead>
          <tr>
            <th scope="col">{chart.x?.field}</th>
            {chart.color.field && <th scope="col">{chart.color.field}</th>}
            <th scope="col" className="num">{yTitle(chart)}</th>
          </tr>
        </thead>
        <tbody>
          {rows.slice(0, 500).map((row, i) => (
            <tr key={i}>
              <td>{formatValue(row.x)}</td>
              {chart.color.field && <td>{formatValue(row.color)}</td>}
              <td className="num">{formatValue(row.y)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function VegaView({ chart, rows, columns, dark, onMarkClick }: Pick<Props, "chart" | "columns" | "dark" | "onMarkClick"> & { rows: Row[] }) {
  const [box, size] = useSize<HTMLDivElement>()
  const target = useRef<HTMLDivElement>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    if (!target.current || size.width < 40 || size.height < 40) return
    const spec = toVegaLite(chart, rows, columns, { dark, width: size.width, height: size.height })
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
  }, [chart, rows, columns, dark, size.width, size.height, onMarkClick])

  return (
    <div className="vega-box" ref={box}>
      {failed ? <p className="muted small">This chart couldn't be drawn.</p> : <div ref={target} />}
    </div>
  )
}

export function ChartCard(props: Props) {
  const { chart, rows, truncated, selected, onSelect } = props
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
      </header>
      {!rows ? (
        <div className="chart-loading" aria-busy="true" />
      ) : rows.length === 0 ? (
        <p className="muted small chart-empty">No data for these filters.</p>
      ) : chart.type === "kpi" ? (
        <KpiValue chart={chart} rows={rows} />
      ) : chart.type === "table" ? (
        <TableView chart={chart} rows={rows} />
      ) : (
        <VegaView chart={chart} rows={rows} columns={props.columns} dark={props.dark} onMarkClick={props.onMarkClick} />
      )}
    </section>
  )
}
