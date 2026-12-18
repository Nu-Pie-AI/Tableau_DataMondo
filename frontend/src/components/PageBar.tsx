/* The bar over the canvas (docs/spec.md section 5.7): the workbook's pages as tabs (each one a
   dashboard tab in Tableau) and the dashboard filters as pills, with "+ Page" and
   "+ Add filter". Double-click a tab to rename it; its ✕ removes it and its charts go to the
   first page. */
import { useEffect, useRef, useState } from "react"
import { describeFilter, pageList } from "../logic"
import type { Filter, FilterControl, Op, Parameter, Source, Spec } from "../types"
import { Icon } from "./Icon"
import { Select } from "./Select"

type Props = {
  spec: Spec
  sources: Source[]
  editable: boolean
  busy: boolean
  active: string
  onActive: (pageId: string) => void
  /** Applies operations; resolves when the dashboard is back. */
  onOps: (ops: Op[]) => Promise<unknown> | void
}

/** The next page's id and a name no other page has. */
export function nextPage(spec: Pick<Spec, "pages">): { id: string; name: string } {
  const pages = pageList(spec)
  const n = Math.max(0, ...pages.map((p) => Number(p.id.slice(1)) || 0)) + 1
  const names = new Set(pages.map((p) => p.name.toLowerCase()))
  let k = pages.length + 1
  while (names.has(`page ${k}`)) k++
  return { id: `p${n}`, name: `Page ${k}` }
}

export function PageBar({ spec, sources, editable, busy, active, onActive, onOps }: Props) {
  const pages = pageList(spec)
  const [renaming, setRenaming] = useState<string | null>(null)
  const [adding, setAdding] = useState(false)

  async function addPage() {
    const next = nextPage(spec)
    await onOps([{ op: "add_page", name: next.name }])
    onActive(next.id)
    setRenaming(next.id)
  }

  return (
    <div className="pagebar">
      <div className="page-tabs" role="tablist" aria-label="Workbook pages">
        {pages.map((p) =>
          renaming === p.id && editable ? (
            <RenameTab
              key={p.id}
              name={p.name}
              onDone={(name) => {
                setRenaming(null)
                if (name && name !== p.name) onOps([{ op: "rename_page", page_id: p.id, name }])
              }}
            />
          ) : (
            <span key={p.id} className={`page-tab${p.id === active ? " on" : ""}`}>
              <button
                type="button"
                role="tab"
                aria-selected={p.id === active}
                title={editable ? "Double-click to rename" : undefined}
                onClick={() => onActive(p.id)}
                onDoubleClick={() => editable && setRenaming(p.id)}
              >
                {p.name}
              </button>
              {editable && pages.length > 1 && p.id === active && (
                <button
                  type="button"
                  className="page-close"
                  disabled={busy}
                  aria-label={`Remove page ${p.name}`}
                  title="Remove this page (its charts move to the first page)"
                  onClick={() => {
                    onActive(pages.find((q) => q.id !== p.id)!.id)
                    onOps([{ op: "remove_page", page_id: p.id }])
                  }}
                >
                  <Icon name="close" size={12} />
                </button>
              )}
            </span>
          ),
        )}
        {editable && (
          <button type="button" className="page-add" disabled={busy || pages.length >= 8} onClick={addPage} title="Add a page: a new dashboard tab in the workbook">
            <Icon name="plus" size={14} /> Page
          </button>
        )}
      </div>
      <div className="filter-pills" aria-label="Dashboard filters">
        {spec.filters.map((f) => (
          <span key={f.id} className="filter-pill" title={sources.length > 1 ? sources.find((s) => s.key === (f.source ?? "s1"))?.file_name : undefined}>
            {describeFilter(f)}
            {editable && <ControlPicker filter={f} busy={busy} onOps={onOps} />}
            {editable && (
              <button type="button" disabled={busy} aria-label={`Remove filter ${describeFilter(f)}`} onClick={() => onOps([{ op: "remove_filter", scope: "dashboard", filter_id: f.id }])}>
                <Icon name="close" size={12} />
              </button>
            )}
          </span>
        ))}
        {editable && (
          <span className="add-filter-wrap">
            <button type="button" className="btn add-filter" aria-expanded={adding} disabled={busy} onClick={() => setAdding(!adding)}>
              <Icon name="plus" size={14} /> Add filter
            </button>
            {adding && <AddFilter sources={sources} onAdd={(op) => (setAdding(false), onOps([op]))} onCancel={() => setAdding(false)} />}
          </span>
        )}
      </div>
      {((spec.parameters?.length ?? 0) > 0 || editable) && (
        <Parameters parameters={spec.parameters ?? []} editable={editable} busy={busy} onOps={onOps} />
      )}
    </div>
  )
}

/** How a dashboard filter's card shows in Tableau (docs/spec.md section 5.8). */
export const CONTROL_NAME: Record<FilterControl, string> = {
  list: "List", dropdown: "Dropdown", multi: "Multi-select dropdown", radio: "Radio buttons", slider: "Slider",
}

function ControlPicker({ filter, busy, onOps }: { filter: Filter; busy: boolean; onOps: Props["onOps"] }) {
  const [open, setOpen] = useState(false)
  const range = filter.op === "between"
  const choices = (Object.keys(CONTROL_NAME) as FilterControl[]).filter((c) => (c === "slider" ? range : !range || c === "list"))
  return (
    <span className="pill-menu-wrap">
      <button type="button" className="pill-menu" aria-expanded={open} disabled={busy} aria-label={`Card style for ${describeFilter(filter)}`} title="How this filter's card shows in Tableau" onClick={() => setOpen(!open)}>
        <Icon name="chevron" size={12} />
      </button>
      {open && (
        <div className="add-filter-pop pill-pop" role="dialog" aria-label="Filter card style" onKeyDown={(e) => e.key === "Escape" && setOpen(false)}>
          <label className="menu-row">
            <span>Card in Tableau</span>
            <Select value={filter.control ?? "list"} onChange={(e) => (setOpen(false), onOps([{ op: "set_filter_control", filter_id: filter.id, control: e.target.value }]))}>
              {choices.map((c) => (
                <option key={c} value={c}>{CONTROL_NAME[c]}</option>
              ))}
            </Select>
          </label>
        </div>
      )}
    </span>
  )
}

/** The dashboard's parameters (docs/spec.md 5.8): each a slider, number box or list; a change
 * is an edit (Undo puts it back). "+ Parameter" adds one. */
export function Parameters({ parameters, editable, busy, onOps }: { parameters: Parameter[]; editable: boolean; busy: boolean; onOps: Props["onOps"] }) {
  const [adding, setAdding] = useState(false)
  return (
    <div className="param-strip" aria-label="Parameters">
      {parameters.map((p) => (
        <ParameterControl key={p.name} parameter={p} editable={editable} busy={busy} onOps={onOps} />
      ))}
      {editable && (
        <span className="add-filter-wrap">
          <button type="button" className="btn btn-quiet small" aria-expanded={adding} disabled={busy || parameters.length >= 10} onClick={() => setAdding(!adding)} title="A value people set on the dashboard; formulas read it as [Parameters].[Name]">
            <Icon name="plus" size={14} /> Parameter
          </button>
          {adding && <AddParameter taken={parameters.map((p) => p.name.toLowerCase())} onAdd={(param) => (setAdding(false), onOps([{ op: "add_parameter", parameter: param }]))} onCancel={() => setAdding(false)} />}
        </span>
      )}
    </div>
  )
}

function ParameterControl({ parameter: p, editable, busy, onOps }: { parameter: Parameter; editable: boolean; busy: boolean; onOps: Props["onOps"] }) {
  const [draft, setDraft] = useState(String(p.value))
  useEffect(() => setDraft(String(p.value)), [p.value])
  const commit = (raw: string) => {
    const value = p.type === "number" ? Number(raw) : raw
    if (p.type === "number" && !Number.isFinite(value)) return setDraft(String(p.value))
    if (value !== p.value) onOps([{ op: "set_parameter", name: p.name, value }])
  }
  const ranged = p.type === "number" && p.min != null && p.max != null
  return (
    <span className="param-control">
      <span className="param-name">{p.name}</span>
      {p.type === "text" ? (
        <Select value={String(p.value)} aria-label={p.name} disabled={!editable || busy} onChange={(e) => commit(e.target.value)}>
          {(p.values ?? []).map((v) => (
            <option key={v} value={v}>{v}</option>
          ))}
        </Select>
      ) : ranged ? (
        <>
          <input type="range" aria-label={p.name} min={p.min!} max={p.max!} step={p.step ?? "any"} value={draft} disabled={!editable || busy}
            onChange={(e) => setDraft(e.target.value)} onPointerUp={(e) => commit((e.target as HTMLInputElement).value)} onKeyUp={(e) => commit((e.target as HTMLInputElement).value)} />
          <span className="param-value">{Number(draft).toLocaleString("en-US", { maximumFractionDigits: 4 })}</span>
        </>
      ) : (
        <input type="number" className="param-number" aria-label={p.name} value={draft} disabled={!editable || busy}
          onChange={(e) => setDraft(e.target.value)} onBlur={(e) => commit(e.target.value)} onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()} />
      )}
      {editable && (
        <button type="button" className="param-remove" disabled={busy} aria-label={`Remove parameter ${p.name}`} onClick={() => onOps([{ op: "remove_parameter", name: p.name }])}>
          <Icon name="close" size={12} />
        </button>
      )}
    </span>
  )
}

/** A new parameter: a number (with an optional range) or text with its choices. */
export function AddParameter({ taken, onAdd, onCancel }: { taken: string[]; onAdd: (p: Parameter) => void; onCancel: () => void }) {
  const [name, setName] = useState("")
  const [type, setType] = useState<"number" | "text">("number")
  const [value, setValue] = useState("0")
  const [min, setMin] = useState("")
  const [max, setMax] = useState("")
  const [choices, setChoices] = useState("")
  const num = (s: string) => (s.trim() === "" ? null : Number(s))
  const list = choices.split(",").map((c) => c.trim()).filter(Boolean)
  let problem = ""
  const clean = name.trim()
  if (!clean) problem = "Give it a name."
  else if (/[[\]]/.test(clean)) problem = "A name can't have square brackets."
  else if (taken.includes(clean.toLowerCase())) problem = "Another parameter has that name."
  else if (type === "number") {
    const v = Number(value), lo = num(min), hi = num(max)
    if (!Number.isFinite(v) || (lo !== null && !Number.isFinite(lo)) || (hi !== null && !Number.isFinite(hi))) problem = "Use numbers."
    else if ((lo !== null && v < lo) || (hi !== null && v > hi)) problem = "The value is outside min and max."
    else if (lo !== null && hi !== null && lo >= hi) problem = "Min must be below max."
  } else if (list.length < 2) problem = "List at least two choices, separated by commas."
  const submit = () => {
    if (problem) return
    if (type === "number") onAdd({ name: clean, type, value: Number(value), min: num(min), max: num(max), step: null, values: null })
    else onAdd({ name: clean, type, value: list[0], min: null, max: null, step: null, values: list })
  }
  return (
    <div className="add-filter-pop" role="dialog" aria-label="Add a parameter" onKeyDown={(e) => e.key === "Escape" && onCancel()}>
      <label className="menu-row">
        <span>Name</span>
        <input value={name} maxLength={60} onChange={(e) => setName(e.target.value)} autoFocus />
      </label>
      <label className="menu-row">
        <span>Kind</span>
        <Select value={type} onChange={(e) => setType(e.target.value as "number" | "text")}>
          <option value="number">Number</option>
          <option value="text">Text choices</option>
        </Select>
      </label>
      {type === "number" ? (
        <>
          <label className="menu-row"><span>Value</span><input type="number" value={value} onChange={(e) => setValue(e.target.value)} /></label>
          <label className="menu-row"><span>Min (optional)</span><input type="number" value={min} onChange={(e) => setMin(e.target.value)} /></label>
          <label className="menu-row"><span>Max (optional)</span><input type="number" value={max} onChange={(e) => setMax(e.target.value)} /></label>
        </>
      ) : (
        <label className="menu-row"><span>Choices</span><input value={choices} placeholder="All, Top 10, Bottom 10" onChange={(e) => setChoices(e.target.value)} /></label>
      )}
      {problem && name && <p className="muted small" role="status">{problem}</p>}
      <span className="form-actions">
        <button type="button" className="btn btn-primary small" disabled={!!problem} onClick={submit}>Add parameter</button>
        <button type="button" className="btn btn-quiet small" onClick={onCancel}>Cancel</button>
      </span>
    </div>
  )
}

function RenameTab({ name, onDone }: { name: string; onDone: (name: string | null) => void }) {
  const input = useRef<HTMLInputElement>(null)
  useEffect(() => input.current?.select(), [])
  return (
    <span className="page-tab on">
      <input
        ref={input}
        className="page-rename"
        aria-label="Page name"
        defaultValue={name}
        maxLength={40}
        size={Math.max(6, name.length)}
        onBlur={(e) => onDone(e.target.value.trim().replace(/\s+/g, " ") || null)}
        onKeyDown={(e) => {
          if (e.key === "Enter") (e.target as HTMLInputElement).blur()
          if (e.key === "Escape") onDone(null)
        }}
      />
    </span>
  )
}

/** A dashboard filter on one value of a grouping column, picked from its most common values. */
export function AddFilter({ sources, onAdd, onCancel }: { sources: Source[]; onAdd: (op: Op) => void; onCancel: () => void }) {
  const [source, setSource] = useState(sources[0]?.key ?? "s1")
  const cols = (sources.find((s) => s.key === source)?.profile.columns ?? []).filter((c) => !c.hidden && c.role === "dimension" && c.type !== "date" && c.type !== "datetime" && (c.top_values?.length ?? 0) > 0)
  const [field, setField] = useState(cols[0]?.name ?? "")
  const col = cols.find((c) => c.name === field) ?? cols[0]
  const values = (col?.top_values ?? []).map((t) => String(t.value))
  const [value, setValue] = useState("")
  const picked = values.includes(value) ? value : values[0] ?? ""
  return (
    <div className="add-filter-pop" role="dialog" aria-label="Add a dashboard filter" onKeyDown={(e) => e.key === "Escape" && onCancel()}>
      {sources.length > 1 && (
        <label className="menu-row">
          <span>Data file</span>
          <Select value={source} onChange={(e) => (setSource(e.target.value), setField(""))}>
            {sources.map((s) => (
              <option key={s.key} value={s.key}>{s.file_name}</option>
            ))}
          </Select>
        </label>
      )}
      {cols.length === 0 ? (
        <p className="muted small">No grouping column to filter on.</p>
      ) : (
        <>
          <label className="menu-row">
            <span>Field</span>
            <Select value={col?.name ?? ""} onChange={(e) => setField(e.target.value)}>
              {cols.map((c) => (
                <option key={c.name} value={c.name}>{c.label ?? c.name}</option>
              ))}
            </Select>
          </label>
          <label className="menu-row">
            <span>Show only</span>
            <Select value={picked} onChange={(e) => setValue(e.target.value)}>
              {values.map((v) => (
                <option key={v} value={v}>{v}</option>
              ))}
            </Select>
          </label>
        </>
      )}
      <span className="form-actions">
        <button type="button" className="btn btn-primary small" disabled={!col || !picked} onClick={() => col && onAdd({ op: "add_filter", scope: "dashboard", filter: { field: col.name, op: "in", values: [col.top_values!.find((t) => String(t.value) === picked)!.value], source } })}>
          Add filter
        </button>
        <button type="button" className="btn btn-quiet small" onClick={onCancel}>
          Cancel
        </button>
      </span>
    </div>
  )
}
