// The menu next to a selected chart: every choice is one edit, sent with no AI.

import { Select } from "./Select"
import type { ReactNode } from "react"
import { FieldMark, roleOf } from "./FieldMark"
import { Icon } from "./Icon"
import { AGG_LABEL, aggsFor, colorFields, describeFilter, moveToSource, needsColorField, PARTS_TYPES, TYPE_LABEL, typesFor, xFields, yFields, changeType } from "../logic"
import { DATE_PARTS, paletteOf, type Chart, type Column, type Op, type Page, type Parameter, type Profile, type RefKind, type RefLine, type Source, type TableCalc, type Theme } from "../types"

/** docs/spec.md section 5.8, in Tableau's words. */
export const CALC_NAME: Record<TableCalc, string> = {
  pct_total: "Percent of total", rank: "Rank", running_total: "Running total", pct_diff: "Percent difference",
}
export const LINE_NAME: Record<RefKind, string> = {
  average: "Average", median: "Median", min: "Minimum", max: "Maximum", quartiles: "Quartiles", constant: "A fixed value", parameter: "A parameter",
}
const CALC_TYPES = ["bar", "bar_horizontal", "bar_stacked", "line", "area", "table", "heatmap", "map", "pie"]
const LINE_TYPES = ["bar", "bar_horizontal", "bar_stacked", "line", "area", "scatter"]
const Y2_TYPES = ["bar", "line", "area"]
const MAX_LINES = 3
const MAX_TIPS = 5

type Props = {
  /** The dashboard's theme: the colors a chart can take. */
  theme?: Theme
  chart: Chart
  profile: Profile
  /** The dashboard's data files; with more than one, the chart can move to another. */
  sources?: Source[]
  /** The workbook's pages; with more than one, the chart can move to another. */
  pages?: Page[]
  clicked: unknown
  busy: boolean
  onOps: (ops: Op[]) => void
  onClose: () => void
  /** The dashboard's parameters: a reference line can sit at a number one. */
  parameters?: Parameter[]
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="menu-field">
      <span>{label}</span>
      {children}
    </label>
  )
}

/** A field picker drawn as a Tableau pill: the column's type mark, tinted by its role. */
function Pill({ column, children }: { column: Column | undefined; children: ReactNode }) {
  return (
    <span className={`field-pill${column ? ` role-${roleOf(column)}` : ""}`}>
      {column && <FieldMark column={column} />}
      {children}
    </span>
  )
}

/** Table calculation, second axis, reference lines and tooltip fields (docs/spec.md 5.8). */
function Analytics({ chart, profile, parameters, onOps }: { chart: Chart; profile: Profile; parameters: Parameter[]; onOps: (ops: Op[]) => void }) {
  const id = chart.id
  const lines = chart.lines ?? []
  const tips = chart.tooltip ?? []
  const measures = profile.columns.filter((c) => (c.type === "integer" || c.type === "number") && c.role === "measure" && !c.code)
  const numberParams = parameters.filter((p) => p.type === "number")
  const setLines = (next: RefLine[]) => onOps([{ op: "set_chart_options", chart_id: id, lines: next }])
  const kinds = (Object.keys(LINE_NAME) as RefKind[]).filter((k) => k !== "parameter" || numberParams.length)
  return (
    <div className="menu-section" aria-label="Analytics">
      <h3 className="menu-section-head">Analytics</h3>
      {CALC_TYPES.includes(chart.type) && chart.x && (
        <Field label="Calculation">
          <Select value={chart.calc ?? ""} onChange={(e) => onOps([{ op: "set_chart_options", chart_id: id, calc: e.target.value || "none" }])}>
            <option value="">None</option>
            {(Object.keys(CALC_NAME) as TableCalc[]).map((c) => (
              <option key={c} value={c}>{CALC_NAME[c]}</option>
            ))}
          </Select>
        </Field>
      )}
      {Y2_TYPES.includes(chart.type) && (
        <Field label="Second value">
          <span className="menu-pair">
            <Select value={chart.y2?.field ?? ""} aria-label="Second value field" onChange={(e) => onOps([{ op: "set_chart_options", chart_id: id, y2: e.target.value ? { field: e.target.value, agg: chart.y2?.agg ?? "sum" } : null }])}>
              <option value="">None</option>
              {measures.filter((c) => c.name !== chart.y.field).map((c) => (
                <option key={c.name} value={c.name}>{c.label || c.name}</option>
              ))}
            </Select>
            {chart.y2 && (
              <Select value={chart.y2.agg} aria-label="Second value aggregation" onChange={(e) => onOps([{ op: "set_chart_options", chart_id: id, y2: { field: chart.y2!.field, agg: e.target.value } }])}>
                {(["sum", "avg", "min", "max"] as const).map((a) => (
                  <option key={a} value={a}>{AGG_LABEL[a]}</option>
                ))}
              </Select>
            )}
          </span>
        </Field>
      )}
      {LINE_TYPES.includes(chart.type) && (
        <div className="menu-field">
          <span>Reference lines</span>
          <ul className="line-list">
            {lines.map((line, i) => (
              <li key={i} className="line-row">
                <Select value={line.kind} aria-label={`Line ${i + 1}`} onChange={(e) => {
                  const kind = e.target.value as RefKind
                  const next = { kind, label: line.label ?? null, value: kind === "constant" ? line.value ?? 0 : null, parameter: kind === "parameter" ? numberParams[0]?.name ?? null : null }
                  setLines(lines.map((l, j) => (j === i ? next : l)))
                }}>
                  {kinds.map((k) => (
                    <option key={k} value={k}>{LINE_NAME[k]}</option>
                  ))}
                </Select>
                {line.kind === "constant" && (
                  <input type="number" aria-label={`Line ${i + 1} value`} defaultValue={line.value ?? 0} key={`${i}-${line.value}`} className="line-value"
                    onBlur={(e) => { const v = Number(e.target.value); if (Number.isFinite(v) && v !== line.value) setLines(lines.map((l, j) => (j === i ? { ...l, value: v } : l))) }} />
                )}
                {line.kind === "parameter" && (
                  <Select value={line.parameter ?? ""} aria-label={`Line ${i + 1} parameter`} onChange={(e) => setLines(lines.map((l, j) => (j === i ? { ...l, parameter: e.target.value } : l)))}>
                    {numberParams.map((p) => (
                      <option key={p.name} value={p.name}>{p.name}</option>
                    ))}
                  </Select>
                )}
                <button type="button" className="btn btn-quiet btn-icon" aria-label={`Remove line ${i + 1}`} onClick={() => setLines(lines.filter((_, j) => j !== i))}>
                  <Icon name="close" size={14} />
                </button>
              </li>
            ))}
          </ul>
          {lines.length < MAX_LINES && (
            <button type="button" className="btn btn-quiet small" onClick={() => setLines([...lines, { kind: "average" }])}>
              <Icon name="plus" size={14} /> Add a line
            </button>
          )}
        </div>
      )}
      {chart.type !== "kpi" && measures.length > 0 && (
        <div className="menu-field">
          <span>Tooltip also shows</span>
          <div className="tip-list">
            {measures.map((c) => {
              const on = tips.includes(c.name)
              return (
                <label key={c.name} className="tip-option">
                  <input type="checkbox" checked={on} disabled={!on && tips.length >= MAX_TIPS}
                    onChange={() => onOps([{ op: "set_chart_options", chart_id: id, tooltip: on ? tips.filter((t) => t !== c.name) : [...tips, c.name] }])} />
                  {c.label || c.name}
                </label>
              )
            })}
          </div>
        </div>
      )}
    </div>
  )
}

export function ChartMenu({ chart, profile, sources = [], pages, clicked, busy, onOps, onClose, theme, parameters = [] }: Props) {
  const cols = new Map(profile.columns.map((c) => [c.name, c]))
  const x = chart.x ? cols.get(chart.x.field) : undefined
  const y = cols.get(chart.y.field)
  const id = chart.id
  const isDateX = x?.type === "date" || x?.type === "datetime"
  const colors = colorFields(profile, chart)

  return (
    <aside className="chart-menu" aria-label={`Change ${chart.title}`}>
      <header className="pane-head menu-head">
        <div>
          <span className="muted small">Chart settings</span>
          <h2>{chart.title}</h2>
        </div>
        <button type="button" className="btn btn-quiet btn-icon" onClick={onClose} aria-label="Close menu">
          <Icon name="close" />
        </button>
      </header>
      <fieldset disabled={busy} className="menu-body">
        <Field label="Title">
          <input
            defaultValue={chart.title}
            key={chart.title}
            maxLength={80}
            onBlur={(e) => e.target.value.trim() && e.target.value.trim() !== chart.title && onOps([{ op: "set_title", chart_id: id, title: e.target.value.trim() }])}
            onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
          />
        </Field>
        {sources.length > 1 && (
          <Field label="Data file">
            <Select
              value={chart.source ?? "s1"}
              onChange={(e) => {
                const to = sources.find((s) => s.key === e.target.value)
                if (to) onOps(moveToSource(chart, to.key, to.profile))
              }}
            >
              {sources.map((s) => (
                <option key={s.key} value={s.key}>{s.file_name}</option>
              ))}
            </Select>
          </Field>
        )}
        {pages && pages.length > 1 && (
          <Field label="Page">
            <Select value={chart.page || pages[0].id} onChange={(e) => onOps([{ op: "set_page", chart_id: id, page_id: e.target.value }])}>
              {pages.map((p) => (
                <option key={p.id} value={p.id}>{p.name}</option>
              ))}
            </Select>
          </Field>
        )}
        <Field label="Type">
          <Select value={chart.type} onChange={(e) => onOps(changeType(chart, e.target.value as Chart["type"], profile))}>
            {typesFor(profile).map((t) => (
              <option key={t} value={t}>{TYPE_LABEL[t]}</option>
            ))}
          </Select>
        </Field>
        {chart.type !== "kpi" && (
          <Field label={chart.type === "heatmap" ? "Columns" : chart.type === "table" ? "Rows" : "X"}>
            <Pill column={x}>
              <Select value={chart.x?.field ?? ""} onChange={(e) => onOps([{ op: "set_field", chart_id: id, axis: "x", field: e.target.value }])}>
                {xFields(profile, chart.type).map((c) => (
                  <option key={c.name} value={c.name}>{c.name}</option>
                ))}
              </Select>
            </Pill>
          </Field>
        )}
        {isDateX && chart.type !== "scatter" && (
          <Field label="By">
            <Select value={chart.x?.date_part ?? "month"} onChange={(e) => onOps([{ op: "set_field", chart_id: id, axis: "x", field: chart.x!.field, date_part: e.target.value }])}>
              {DATE_PARTS.map((p) => (
                <option key={p} value={p}>{p[0].toUpperCase() + p.slice(1)}</option>
              ))}
            </Select>
          </Field>
        )}
        <Field label="Value">
          <span className="menu-pair">
            <Pill column={y}>
              <Select value={chart.y.field} onChange={(e) => onOps([{ op: "set_field", chart_id: id, axis: "y", field: e.target.value }])}>
                {yFields(profile, chart.type).map((c) => (
                  <option key={c.name} value={c.name}>{c.name}</option>
                ))}
              </Select>
            </Pill>
            <Select value={chart.y.agg} aria-label="Aggregation" onChange={(e) => onOps([{ op: "set_field", chart_id: id, axis: "y", field: chart.y.field, agg: e.target.value }])}>
              {aggsFor(y, chart.type).map((a) => (
                <option key={a} value={a}>{AGG_LABEL[a]}</option>
              ))}
            </Select>
          </span>
        </Field>
        {colors.length > 0 && (
          <Field label={chart.type === "heatmap" ? "Rows" : chart.type === "table" ? "Then by" : "Color by"}>
            <Pill column={chart.color.field ? cols.get(chart.color.field) : undefined}>
              <Select value={chart.color.field ?? ""} onChange={(e) => onOps([{ op: "set_color", chart_id: id, field: e.target.value || null, value: null }])}>
                {!needsColorField(chart.type) && <option value="">None</option>}
                {colors.map((c) => (
                  <option key={c.name} value={c.name}>{c.name}</option>
                ))}
              </Select>
            </Pill>
          </Field>
        )}
        {!chart.color.field && chart.type !== "heatmap" && !PARTS_TYPES.includes(chart.type) && chart.type !== "histogram" && chart.type !== "table" && chart.type !== "kpi" && (
          <div className="menu-field">
            <span>Color</span>
            <span className="swatches">
              {paletteOf(theme).map((hex, i) => (
                <button key={`${hex}-${i}`} type="button" className={`swatch${chart.color.value === hex ? " on" : ""}`} style={{ background: hex }} aria-label={`Color ${hex}`} onClick={() => onOps([{ op: "set_color", chart_id: id, field: null, value: hex }])} />
              ))}
            </span>
          </div>
        )}
        {chart.type !== "kpi" && chart.type !== "scatter" && (
          <Field label="Sort">
            <Select
              value={chart.sort ? `${chart.sort.by}-${chart.sort.dir}` : ""}
              onChange={(e) => {
                const [by, dir] = e.target.value.split("-")
                onOps([{ op: "set_sort", chart_id: id, sort: e.target.value ? { by, dir } : null }])
              }}
            >
              <option value="">Natural order</option>
              <option value="y-desc">Largest first</option>
              <option value="y-asc">Smallest first</option>
              <option value="x-asc">A to Z</option>
              <option value="x-desc">Z to A</option>
            </Select>
          </Field>
        )}
        <Analytics chart={chart} profile={profile} parameters={parameters} onOps={onOps} />
        {chart.filters.length > 0 && (
          <div className="menu-field">
            <span>Filters</span>
            <ul className="filter-list">
              {chart.filters.map((f) => (
                <li key={f.id}>
                  {describeFilter(f)}
                  <button type="button" className="btn btn-quiet small" onClick={() => onOps([{ op: "remove_filter", scope: id, filter_id: f.id }])}>
                    Remove
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
        {clicked !== undefined && chart.x && !chart.x.date_part && chart.type !== "scatter" && (
          <button type="button" className="btn" onClick={() => onOps([{ op: "add_filter", scope: id, filter: { field: chart.x!.field, op: "in", values: [clicked] } }])}>
            Filter to {String(clicked)}
          </button>
        )}
        <button type="button" className="btn btn-quiet btn-danger remove-chart" onClick={() => onOps([{ op: "remove_chart", chart_id: id }])}>
          <Icon name="trash" /> Remove chart
        </button>
      </fieldset>
    </aside>
  )
}
