/* The selected chart's quick controls at the top of the Assistant (docs/spec.md 5.7): its
   measure, what it is grouped by, the measure's number format and Explain, so the common edits
   take one click without leaving the chat. Every change is an edit, so Undo takes it back. */
import { xFields, yFields } from "../logic"
import type { Chart, FieldFormat, Op, Profile, SourceKey } from "../types"
import { FORMAT_NAME } from "./DataPane"
import { Icon } from "./Icon"
import { Select } from "./Select"

type Props = {
  chart: Chart
  profile: Profile
  source: SourceKey
  editable: boolean
  busy: boolean
  onOps: (ops: Op[]) => void
  onExplain?: () => void
  onClose: () => void
}

const label = (c: { name: string; label?: string | null }) => c.label || c.name

export function SelectedBar({ chart, profile, source, editable, busy, onOps, onExplain, onClose }: Props) {
  const id = chart.id
  const ys = yFields(profile, chart.type)
  const xs = chart.x ? xFields(profile, chart.type) : []
  const dates = profile.columns.filter((c) => !c.hidden && (c.type === "date" || c.type === "datetime"))
  const measure = profile.columns.find((c) => c.name === chart.y.field)
  const numeric = measure && (measure.type === "integer" || measure.type === "number") && chart.y.agg !== "count" && chart.y.agg !== "countd"
  return (
    <section className="selected-bar" aria-label={`Selected chart: ${chart.title}`}>
      <div className="selected-head">
        <span className="selected-kicker">Selected chart</span>
        <strong className="selected-title">{chart.title}</strong>
        <button type="button" className="btn btn-quiet btn-icon" aria-label="Deselect the chart" onClick={onClose}>
          <Icon name="close" size={14} />
        </button>
      </div>
      <div className="selected-controls">
        {editable && ys.length > 0 && (
          <label className="quick">
            <span>Metric</span>
            <Select value={chart.y.field} disabled={busy} onChange={(e) => onOps([{ op: "set_field", chart_id: id, axis: "y", field: e.target.value }])}>
              {ys.map((c) => (
                <option key={c.name} value={c.name}>{label(c)}</option>
              ))}
            </Select>
          </label>
        )}
        {editable && chart.type === "kpi" && dates.length > 0 && (
          <label className="quick">
            <span>Trend over</span>
            <Select
              value={chart.x?.field ?? ""}
              disabled={busy}
              onChange={(e) =>
                onOps([{ op: "set_field", chart_id: id, axis: "x", field: e.target.value || null, ...(e.target.value ? { date_part: chart.x?.date_part ?? "month" } : {}) }])
              }
            >
              <option value="">No trend</option>
              {dates.map((c) => (
                <option key={c.name} value={c.name}>{label(c)}</option>
              ))}
            </Select>
          </label>
        )}
        {editable && chart.type !== "kpi" && chart.x && xs.length > 0 && (
          <label className="quick">
            <span>Group by</span>
            <Select value={chart.x.field} disabled={busy} onChange={(e) => onOps([{ op: "set_field", chart_id: id, axis: "x", field: e.target.value }])}>
              {xs.map((c) => (
                <option key={c.name} value={c.name}>{label(c)}</option>
              ))}
            </Select>
          </label>
        )}
        {editable && numeric && (
          <label className="quick">
            <span>Format</span>
            <Select value={measure.format ?? "auto"} disabled={busy} onChange={(e) => onOps([{ op: "set_field_options", source, field: measure.name, format: e.target.value }])}>
              <option value="auto">Automatic</option>
              {(Object.keys(FORMAT_NAME) as FieldFormat[]).map((f) => (
                <option key={f} value={f}>{FORMAT_NAME[f]}</option>
              ))}
            </Select>
          </label>
        )}
        {onExplain && chart.type !== "table" && (
          <button type="button" className="btn quick-explain" disabled={busy} onClick={onExplain}>
            <Icon name="sparkle" size={14} /> Explain
          </button>
        )}
      </div>
    </section>
  )
}
