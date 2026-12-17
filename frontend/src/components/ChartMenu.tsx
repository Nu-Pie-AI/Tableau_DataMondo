// The menu next to a selected chart: every choice is one edit, sent with no AI.

import { Select } from "./Select"
import type { ReactNode } from "react"
import { FieldMark, roleOf } from "./FieldMark"
import { Icon } from "./Icon"
import { AGG_LABEL, aggsFor, colorFields, describeFilter, moveToSource, needsColorField, TYPE_LABEL, typesFor, xFields, yFields, changeType } from "../logic"
import { DATE_PARTS, paletteOf, type Chart, type Column, type Op, type Page, type Profile, type Source, type Theme } from "../types"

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

export function ChartMenu({ chart, profile, sources = [], pages, clicked, busy, onOps, onClose, theme }: Props) {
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
        {!chart.color.field && chart.type !== "heatmap" && chart.type !== "pie" && chart.type !== "table" && chart.type !== "kpi" && (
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
