// The data behind a dashboard (docs/spec.md section 11): its data files (each its own data
// source), and for the one picked each column's type, how full it is,
// its range or most common values, and what stands in the way of charting it. Read from the
// upload's profile only: counts decide, never what a column is called.

import { useRef, useState } from "react"
import { ACCEPT, filesProblem } from "./DropZone"
import { FieldMark, ROLE_LABEL, roleOf } from "./FieldMark"
import { Icon } from "./Icon"
import { formatNumber } from "../preview/vegalite"
import type { Column, Profile, Source, Spec } from "../types"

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

function usedBy(spec: Spec, name: string, key = "s1"): number {
  return spec.charts.filter((ch) => (ch.source ?? "s1") === key && (ch.x?.field === name || ch.y.field === name || ch.color.field === name)).length
}

/** How many charts and dashboard filters use a data file. */
export function fileUses(spec: Spec, key: string): number {
  return spec.charts.filter((c) => (c.source ?? "s1") === key).length + spec.filters.filter((f) => (f.source ?? "s1") === key).length
}

type Props = {
  sources: Source[]
  spec: Spec
  busy?: boolean
  /** Adds data files (owner only). */
  onAdd?: (files: File[]) => void
  /** Takes an unused added file off the dashboard (owner only). */
  onRemove?: (key: string) => void
  onClose: () => void
}

export function DataPanel({ sources, spec, busy = false, onAdd, onRemove, onClose }: Props) {
  const [problemsOnly, setProblemsOnly] = useState(false)
  const [picked, setPicked] = useState(sources[0]?.key ?? "s1")
  const [problem, setProblem] = useState<string | null>(null)
  const input = useRef<HTMLInputElement>(null)
  const source = sources.find((s) => s.key === picked) ?? sources[0]
  const profile: Profile = source.profile
  const rows = profile.row_count
  const key = source.key
  const uses = fileUses(spec, key)

  function take(list: FileList | null) {
    const files = Array.from(list ?? [])
    if (!files.length || !onAdd) return
    const found = filesProblem(files) ?? (sources.length + files.length > 8 ? "A dashboard can use at most 8 data files." : null)
    setProblem(found)
    if (!found) onAdd(files)
  }
  const columns = profile.columns.filter((c) => !problemsOnly || health(c, rows) !== "ok")
  return (
    <aside className="panel side-panel" aria-label="Data">
      <div className="pane-head panel-head">
        <h2>Data</h2>
        <button type="button" className="btn btn-quiet btn-icon" aria-label="Close" onClick={onClose}>
          <Icon name="close" />
        </button>
      </div>
      <ul className="files" aria-label="Data files">
        {sources.map((s) => (
          <li key={s.key}>
            <button type="button" className={`file${s.key === key ? " picked" : ""}`} aria-pressed={s.key === key} onClick={() => setPicked(s.key)}>
              <Icon name="table" size={14} />
              <span className="file-name" title={s.file_name}>{s.file_name}</span>
              <span className="muted small">{s.row_count.toLocaleString("en-US")} rows</span>
            </button>
          </li>
        ))}
      </ul>
      {onAdd && (
        <div className="files-actions">
          <button type="button" className="btn" disabled={busy || sources.length >= 8} onClick={() => input.current?.click()}>
            <Icon name="plus" size={14} /> Add a data file
          </button>
          <input ref={input} type="file" accept={ACCEPT} multiple hidden onChange={(e) => (take(e.target.files), (e.target.value = ""))} />
          {onRemove && key !== "s1" && (
            <button
              type="button"
              className="btn btn-quiet"
              disabled={busy || uses > 0}
              title={uses > 0 ? "Charts or filters use this file" : undefined}
              onClick={() => (onRemove(key), setPicked("s1"))}
            >
              Remove this file
            </button>
          )}
        </div>
      )}
      {problem && <p className="error small" role="alert">{problem}</p>}
      {sources.length > 1 && (
        <p className="muted small">
          Each file is its own data source in Tableau. {uses === 0 ? "Nothing uses this one yet." : `${uses} chart${uses === 1 ? "" : "s"} or filter${uses === 1 ? "" : "s"} use${uses === 1 ? "s" : ""} it.`}
        </p>
      )}
      <p className="muted small">{describeData(profile)}.</p>
      <label className="check small">
        <input type="checkbox" checked={problemsOnly} onChange={(e) => setProblemsOnly(e.target.checked)} /> Only columns with a problem
      </label>
      {columns.length === 0 && <p className="muted small">Every column is ready to chart.</p>}
      <ul className="columns" aria-label="Columns">
        {columns.map((c) => {
          const h = health(c, rows)
          const filled = percentFilled(c, rows)
          const used = usedBy(spec, c.name, key)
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
