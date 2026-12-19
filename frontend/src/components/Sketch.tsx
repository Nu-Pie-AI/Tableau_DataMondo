// A small sketch of a dashboard's layout for the start page's cards: each chart in its grid
// box with a glyph for its type. Built from the list's `layout` (type and box only).

import type { ChartType, LayoutBox } from "../types"

const COL = 10 // width of one grid column in the sketch
const ROW = 7 // height of one grid row: dashboards are wider than tall
const GAP = 1.2

/** The glyph for a chart type, drawn in a 20 x 12 box. */
function Glyph({ type }: { type: ChartType }) {
  switch (type) {
    case "bar":
    case "bar_stacked":
      return <path d="M4 11V6M8 11V3M12 11V7M16 11V4" strokeWidth="2.4" />
    case "bar_horizontal":
      return <path d="M3 3h13M3 6h9M3 9h6" strokeWidth="2.2" />
    case "line":
    case "area":
      return <polyline points="2,10 6,6 10,8 14,3 18,5" strokeWidth="1.4" fill="none" />
    case "pie":
      return <path d="M10 6V2a4 4 0 1 1-4 4z" strokeWidth="0" fill="currentColor" />
    case "kpi":
      return <path d="M5 6h10" strokeWidth="3.4" />
    case "table":
      return <path d="M3 3h14M3 6h14M3 9h14" strokeWidth="1" />
    case "heatmap":
      return <path d="M4 3h5v3H4zM11 6h5v3h-5z" strokeWidth="0" fill="currentColor" />
    case "scatter":
      return <path d="M4 9h.1M8 5h.1M11 8h.1M15 3h.1M16 7h.1" strokeWidth="2.4" />
    case "map":
      return <path d="M4 4l4-1 4 2 4-1v6l-4 1-4-2-4 1z" strokeWidth="1" fill="none" />
    case "donut":
      return <circle cx="10" cy="6" r="3.6" strokeWidth="2" fill="none" />
    case "treemap":
      return <path d="M3 2h8v8H3zM12 2h5v4h-5zM12 7h5v3h-5z" strokeWidth="0" fill="currentColor" />
    case "bubble":
      return <path d="M7 7m-3 0a3 3 0 1 0 6 0a3 3 0 1 0-6 0M14 5m-2 0a2 2 0 1 0 4 0a2 2 0 1 0-4 0" strokeWidth="0" fill="currentColor" />
    case "histogram":
      return <path d="M3 11V7h3v4M6 11V3h3v8M9 11V5h3v6M12 11V8h3v3" strokeWidth="1" fill="none" />
  }
}

const NAMES: Partial<Record<ChartType, string>> = { kpi: "number", bar_horizontal: "bar", bar_stacked: "bar", heatmap: "heat map", bubble: "bubble chart" }

/** "3 charts: 2 numbers, a line and a pie" for people who can't see the sketch. */
export function describeLayout(layout: LayoutBox[]): string {
  if (layout.length === 0) return "No charts yet"
  const counts = new Map<string, number>()
  for (const b of layout) {
    const name = NAMES[b.type] ?? b.type
    counts.set(name, (counts.get(name) ?? 0) + 1)
  }
  const parts = [...counts].map(([name, n]) => (n === 1 ? `a ${name}` : `${n} ${name}s`))
  const list = parts.length === 1 ? parts[0] : `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}`
  return `${layout.length} chart${layout.length === 1 ? "" : "s"}: ${list}`
}

export function Sketch({ layout }: { layout: LayoutBox[] }) {
  const rows = Math.max(4, ...layout.map((b) => b.row + b.h))
  return (
    <svg className="sketch" viewBox={`0 0 ${12 * COL} ${rows * ROW}`} role="img" aria-label={describeLayout(layout)} preserveAspectRatio="xMidYMin meet">
      {layout.map((b, i) => {
        const x = b.col * COL + GAP / 2
        const y = b.row * ROW + GAP / 2
        const w = b.w * COL - GAP
        const h = b.h * ROW - GAP
        return (
          <g key={i} data-type={b.type}>
            <rect x={x} y={y} width={w} height={h} rx="1.5" className="sketch-box" />
            <svg x={x} y={y} width={w} height={h} viewBox="0 0 20 12" className="sketch-glyph" stroke="currentColor" strokeLinecap="round">
              <Glyph type={b.type} />
            </svg>
          </g>
        )
      })}
    </svg>
  )
}
