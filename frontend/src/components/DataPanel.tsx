// The data behind a dashboard (docs/spec.md section 11): each column's type, how full it is,
// its range or most common values, and what stands in the way of charting it. Read from the
// upload's profile only: counts decide, never what a column is called.

import { useState } from "react"
import { FieldMark, ROLE_LABEL, roleOf } from "./FieldMark"
import { Icon } from "./Icon"
import { formatNumber } from "../preview/vegalite"
import type { Column, Profile, Spec } from "../types"

export type Health = "empty" | "constant" | "sparse" | "unique" | "ok"

export const HEALTH_LABEL: Record<Health, string> = {
  empty: "Empty",
  constant: "Same in every row",
  sparse: "Mostly empty",
  unique: "Different in every row",
  ok: "Ready",
}

const TYPE_LABEL: Record<Column["type"], string> = {
  text: "Text", integer: "Whole number", number: "Number", date: "Date", datetime: "Date and time", boolean: "Yes / no",
}

/** What stands in the way of charting a column, from its counts alone. "unique" (a different
 * value in every row, like an ID) only matters for columns that would group the data. */
export function health(c: Column, rows: number): Health {
  if (rows === 0 || c.nulls >= rows) return "empty"
  if (c.distinct <= 1) return "constant"
  if (c.nulls * 2 > rows) return "sparse"
  if (c.role === "dimension" && c.type !== "date" && c.type !== "datetime" && rows >= 20 && c.distinct >= rows - c.nulls) return "unique"
  return "ok"
}

export function percentFilled(c: Column, rows: number): number {
  return rows === 0 ? 0 : Math.round((100 * (rows - c.nulls)) / rows)
}

/** "75%", or "under 1%" when a few rows have a value: never "0%" for a column that has some. */
export function filledText(c: Column, rows: number): string {
  const p = percentFilled(c, rows)
  return p === 0 && c.nulls < rows ? "under 1%" : p === 100 && c.nulls > 0 ? "over 99%" : `${p}%`
}

/** "18 columns, 8,180 rows: 12 ready, 3 mostly empty and 1 empty". */
export function describeData(profile: Profile): string {
  const rows = profile.row_count
  const counts = new Map<Health, number>()
  for (const c of profile.columns) counts.set(health(c, rows), (counts.get(health(c, rows)) ?? 0) + 1)
  const order: Health[] = ["ok", "sparse", "constant", "empty", "unique"]
  const parts = order.filter((h) => counts.get(h)).map((h) => `${counts.get(h)} ${h === "ok" ? "ready" : HEALTH_LABEL[h].toLowerCase()}`)
  const list = parts.length <= 1 ? (parts[0] ?? "") : `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}`
  const n = profile.columns.length
  return `${n} column${n === 1 ? "" : "s"}, ${rows.toLocaleString("en-US")} rows: ${list}`
}

/** The column's range or its most common values, in a few words. */
export function describeValues(c: Column): string {
  if ((c.type === "integer" || c.type === "number") && typeof c.min === "number" && typeof c.max === "number")
    return c.min === c.max ? `always ${formatNumber(c.min)}` : `${formatNumber(c.min)} to ${formatNumber(c.max)}`
  if ((c.type === "date" || c.type === "datetime") && c.min != null && c.max != null)
    return `${String(c.min).slice(0, 10)} to ${String(c.max).slice(0, 10)}`
  const top = (c.top_values ?? []).slice(0, 3).map((t) => String(t.value))
  return top.length ? `most often ${top.join(", ")}` : ""
}

function usedBy(spec: Spec, name: string): number {
  return spec.charts.filter((ch) => ch.x?.field === name || ch.y.field === name || ch.color.field === name).length
}

type Props = { profile: Profile; spec: Spec; onClose: () => void }

export function DataPanel({ profile, spec, onClose }: Props) {
  const [problemsOnly, setProblemsOnly] = useState(false)
  const rows = profile.row_count
  const columns = profile.columns.filter((c) => !problemsOnly || health(c, rows) !== "ok")
  return (
    <aside className="panel side-panel" aria-label="Data">
      <div className="pane-head panel-head">
        <h2>Data</h2>
        <button type="button" className="btn btn-quiet btn-icon" aria-label="Close" onClick={onClose}>
          <Icon name="close" />
        </button>
      </div>
      <p className="muted small">{describeData(profile)}.</p>
      <label className="check small">
        <input type="checkbox" checked={problemsOnly} onChange={(e) => setProblemsOnly(e.target.checked)} /> Only columns with a problem
      </label>
      {columns.length === 0 && <p className="muted small">Every column is ready to chart.</p>}
      <ul className="columns" aria-label="Columns">
        {columns.map((c) => {
          const h = health(c, rows)
          const filled = percentFilled(c, rows)
          const used = usedBy(spec, c.name)
          return (
            <li key={c.name} className={`column health-${h}`}>
              <div className="column-head">
                <FieldMark column={c} />
                <strong className="column-name" title={`${c.name} (${ROLE_LABEL[roleOf(c)].toLowerCase()})`}>
                  {c.name}
                </strong>
                <span className={`tag tag-${h}`}>{HEALTH_LABEL[h]}</span>
              </div>
              <div className="meter" role="img" aria-label={`${filledText(c, rows)} filled in`}>
                <span style={{ width: `${Math.max(filled, c.nulls < rows ? 1 : 0)}%` }} />
              </div>
              <div className="muted small">
                {TYPE_LABEL[c.type]} · {filledText(c, rows)} filled · {c.distinct.toLocaleString("en-US")} different
                {describeValues(c) && ` · ${describeValues(c)}`}
                {used > 0 && ` · in ${used} chart${used === 1 ? "" : "s"}`}
              </div>
            </li>
          )
        })}
      </ul>
    </aside>
  )
}
