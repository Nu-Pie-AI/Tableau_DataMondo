/* The bar over the canvas (docs/spec.md section 5.7): the workbook's pages as tabs (each one a
   dashboard tab in Tableau) and the dashboard filters as pills, with "+ Page" and
   "+ Add filter". Double-click a tab to rename it; its ✕ removes it and its charts go to the
   first page. */
import { useEffect, useRef, useState } from "react"
import { describeFilter, pageList } from "../logic"
import type { Op, Source, Spec } from "../types"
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
