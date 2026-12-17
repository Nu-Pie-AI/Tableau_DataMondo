// The start page (docs/spec.md section 11): one box to attach data files and, if wanted, say what
// the dashboard should show; a "Continue editing" link to the latest dashboard; and every
// dashboard the person can open, as cards with tabs and a search.

import { useMemo, useState, type DragEvent, type RefObject } from "react"
import { formatDate } from "../format"
import { Avatar } from "./Avatar"
import { ACCEPT, MAX_FILES, MAX_MB, filesProblem } from "./DropZone"
import { Icon } from "./Icon"
import { Sketch } from "./Sketch"
import { LAYOUTS, THEMES, type DashboardSummary, type Design, type DesignTemplate, type LayoutName, type ThemeName } from "../types"

/** "CSV", "XLSX": the short type shown on an attached file. */
export function fileExt(name: string): string {
  const dot = name.lastIndexOf(".")
  return dot > 0 ? name.slice(dot + 1).toUpperCase().slice(0, 5) : "FILE"
}

/** "2.4 MB", "820 KB". */
export function fileSize(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
  return `${Math.max(1, Math.round(bytes / 1024))} KB`
}

/** Ways to start, each a description to edit: the box gets the text, the person sends it. */
export const IDEAS: Record<string, string> = {
  "Sales overview": "Sales overview: revenue and orders by month, sales by region, and the top 10 products, with a filter for category.",
  "Executive KPIs": "One-page summary: 4 key numbers at the top, then a trend line for each.",
  "Regional comparison": "Compare regions side by side: sales by region, profit by region, and a table I can sort.",
  "Finance P&L": "Monthly P&L: revenue, cost and margin over time, and a breakdown by department.",
}

type Props = {
  busy: boolean
  progress?: string
  error?: string
  /** Builds the dashboard from the files, following ``ask`` when there is one. */
  onBuild: (files: File[], ask: string) => void
  attached: File[]
  onAttached: (files: File[]) => void
  onProblem: (problem: string | undefined) => void
  input: RefObject<HTMLInputElement | null>
  box: RefObject<HTMLTextAreaElement | null>
  /** The layout and colors picked for the new dashboard (docs/spec.md section 5.6). */
  design?: Design
  onDesign?: (design: Design) => void
  /** The organization's saved designs, offered as layouts. */
  templates?: DesignTemplate[]
}

/** The layout picker's value for a design: "", a layout name, or "saved:<id>". */
export function layoutValue(design: Design | undefined, templates: DesignTemplate[] = []): string {
  if (design?.layout) return design.layout
  const saved = design?.boxes && templates.find((t) => t.boxes === design.boxes)
  return saved ? `saved:${saved.id}` : ""
}

/** The box: attached files (or a strip to drop them on), the description, Attach and Build. */
export function Composer({ busy, progress, error, onBuild, attached, onAttached, onProblem, input, box, design = {}, onDesign, templates = [] }: Props) {
  const [text, setText] = useState("")
  const [over, setOver] = useState(false)

  function add(list: FileList | File[] | null | undefined) {
    const next = [...attached, ...Array.from(list ?? [])]
    if (next.length === attached.length) return
    const problem = filesProblem(next)
    onProblem(problem ?? undefined)
    if (!problem) onAttached(next)
  }
  function drop(event: DragEvent) {
    event.preventDefault()
    event.stopPropagation()
    setOver(false)
    if (!busy) add(event.dataTransfer.files)
  }
  const ready = attached.length > 0 && !busy

  return (
    <section className="composer-wrap" aria-label="New dashboard">
      <div
        className={`composer${over ? " over" : ""}`}
        onDragOver={(e) => (e.preventDefault(), setOver(true))}
        onDragLeave={() => setOver(false)}
        onDrop={drop}
      >
        <div className="composer-files">
          {attached.length > 0 ? (
            <ul className="attached" aria-label="Attached files">
              {attached.map((f, i) => (
                <li key={`${f.name}-${i}`} className="attached-file">
                  <span className="attached-ext" aria-hidden="true">
                    {fileExt(f.name)}
                  </span>
                  <span className="attached-text">
                    <span className="attached-name">{f.name}</span>
                    <span className="muted small">{fileSize(f.size)}</span>
                  </span>
                  <button
                    type="button"
                    className="btn btn-quiet btn-icon"
                    aria-label={`Remove ${f.name}`}
                    disabled={busy}
                    onClick={() => onAttached(attached.filter((_, j) => j !== i))}
                  >
                    <Icon name="close" size={14} />
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <button type="button" className="drop-strip" disabled={busy} onClick={() => input.current?.click()}>
              <Icon name="upload" size={20} />
              <span>
                <strong>Drop data files</strong> or click to browse. CSV, TSV / TXT, Excel, OpenDocument, JSON, Parquet, up to {MAX_MB}
                {"\u00a0"}MB each.
              </span>
            </button>
          )}
        </div>
        <label htmlFor="describe" className="sr-only">
          Describe the dashboard you want (optional)
        </label>
        <textarea
          id="describe"
          ref={box}
          rows={3}
          value={text}
          disabled={busy}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && ready) onBuild(attached, text.trim())
          }}
          placeholder="Describe the dashboard you want (optional), e.g. monthly revenue by region with a filter for product category and a top 10 customers table"
        />
        <div className="composer-bar">
          <button type="button" className="btn" disabled={busy || attached.length >= MAX_FILES} onClick={() => input.current?.click()}>
            <Icon name="attach" size={16} /> Attach data
          </button>
          <span className="muted small composer-hint">
            {busy ? (
              <span className="composer-progress" role="status">
                <span className="spinner" aria-hidden="true" /> {progress ?? "Reading the file…"}
              </span>
            ) : (
              attached.length ? "Each file becomes a data source in the same dashboard." : "Attach a data file to build. Each file becomes a data source."
            )}
          </span>
          <button
            type="button"
            className="btn btn-primary build-btn"
            disabled={!ready}
            onClick={() => onBuild(attached, text.trim())}
          >
            Build dashboard <Icon name="arrow" size={16} />
          </button>
        </div>
        <input
          ref={input}
          type="file"
          accept={ACCEPT}
          multiple
          hidden
          onChange={(e) => {
            add(e.target.files)
            e.target.value = ""
          }}
        />
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div className="ideas">
        <span className="muted small">Start from:</span>
        {Object.entries(IDEAS).map(([label, ask]) => (
          <button key={label} type="button" className="btn idea" disabled={busy} onClick={() => (setText(ask), box.current?.focus())}>
            {label}
          </button>
        ))}
      </div>
      {onDesign && (
        <div className="ideas design-picks">
          <label className="muted small" htmlFor="start-layout">
            Layout
          </label>
          <select
            id="start-layout"
            disabled={busy}
            value={layoutValue(design, templates)}
            onChange={(e) => {
              const v = e.target.value
              const saved = v.startsWith("saved:") ? templates.find((t) => `saved:${t.id}` === v) : undefined
              if (saved) onDesign({ boxes: saved.boxes, theme: saved.theme })
              else onDesign({ theme: design.theme, layout: (v || undefined) as LayoutName | undefined })
            }}
          >
            <option value="">Auto</option>
            {(Object.keys(LAYOUTS) as LayoutName[]).map((k) => (
              <option key={k} value={k}>
                {LAYOUTS[k]}
              </option>
            ))}
            {templates.length > 0 && (
              <optgroup label="Your organization's designs">
                {templates.map((t) => (
                  <option key={t.id} value={`saved:${t.id}`}>
                    {t.name}
                  </option>
                ))}
              </optgroup>
            )}
          </select>
          <label className="muted small" htmlFor="start-colors">
            Colors
          </label>
          <select
            id="start-colors"
            disabled={busy}
            value={design.theme && design.theme.palette !== "custom" ? design.theme.palette : design.theme ? "custom" : ""}
            onChange={(e) => {
              const v = e.target.value as ThemeName | ""
              onDesign({ ...design, theme: v ? { palette: v, font_size: "normal" } : undefined })
            }}
          >
            <option value="">Auto</option>
            {(Object.keys(THEMES) as ThemeName[]).map((k) => (
              <option key={k} value={k}>
                {THEMES[k].label}
              </option>
            ))}
            {design.theme?.palette === "custom" && <option value="custom">Saved brand colors</option>}
          </select>
        </div>
      )}
    </section>
  )
}

/** The person's latest dashboard, to go back to. */
export function latest(items: DashboardSummary[]): DashboardSummary | null {
  const mine = items.filter((d) => d.mine)
  return mine.reduce<DashboardSummary | null>((a, d) => (!a || d.updated_at > a.updated_at ? d : a), null)
}

export type LibraryTab = "all" | "mine" | "others"

/** The cards a tab and a search show: the search looks in titles, file names and owners. */
export function libraryItems(items: DashboardSummary[], tab: LibraryTab, search: string): DashboardSummary[] {
  const q = search.trim().toLowerCase()
  return items
    .filter((d) => tab === "all" || (tab === "mine" ? d.mine : !d.mine))
    .filter((d) => !q || [d.title, d.file_name, d.owner.name].some((s) => s.toLowerCase().includes(q)))
}

const TINTS = ["teal", "blue", "amber"] as const

/** Every dashboard the person can open: All / Mine / the others, a search, and cards. */
export function Library({ items, othersLabel, onOpen }: { items: DashboardSummary[]; othersLabel: string; onOpen: (id: string) => void }) {
  const [tab, setTab] = useState<LibraryTab>("all")
  const [search, setSearch] = useState("")
  const shown = useMemo(() => libraryItems(items, tab, search), [items, tab, search])
  const count = (t: LibraryTab) => libraryItems(items, t, "").length
  const tabs: [LibraryTab, string][] = [
    ["all", "All"],
    ["mine", "Mine"],
    ["others", othersLabel],
  ]
  return (
    <section className="library" id="dashboards" aria-label="Dashboards">
      <div className="library-head">
        <h2>Dashboards</h2>
        <div className="library-tools">
          <div className="segmented" role="tablist" aria-label="Which dashboards">
            {tabs.map(([t, label]) => (
              <button key={t} type="button" role="tab" aria-selected={tab === t} onClick={() => setTab(t)}>
                {label} <span className="count">{count(t)}</span>
              </button>
            ))}
          </div>
          <label className="search library-search">
            <Icon name="search" size={16} />
            <input type="search" placeholder="Search dashboards" aria-label="Search dashboards" value={search} onChange={(e) => setSearch(e.target.value)} />
          </label>
        </div>
      </div>
      {shown.length === 0 ? (
        <p className="muted library-empty">{search ? "No dashboard matches." : items.length ? "None here yet." : "No dashboards yet. Attach a data file above to build your first."}</p>
      ) : (
        <ul className="library-grid">
          {shown.map((d) => {
            const tint = TINTS[items.indexOf(d) % TINTS.length]
            const badge = d.mine ? (d.shared ? "Shared" : "Private") : "Team"
            return (
              <li key={d.id}>
                <button type="button" className="lib-card" onClick={() => onOpen(d.id)}>
                  <span className={`lib-thumb tint-${tint}`}>
                    <Sketch layout={d.layout ?? []} />
                  </span>
                  <span className="lib-body">
                    <span className="lib-title">{d.title}</span>
                    <span className="lib-file muted small">
                      <Icon name="file" size={14} />
                      <span>{d.file_name}</span>
                    </span>
                    <span className="lib-foot">
                      <span className="lib-owner small">
                        <Avatar name={d.owner.name} />
                        {d.mine ? "You" : d.owner.name}
                      </span>
                      <span className={`badge badge-${badge.toLowerCase()}`}>{badge}</span>
                      <time className="muted small" dateTime={d.updated_at}>
                        {formatDate(d.updated_at)}
                      </time>
                    </span>
                  </span>
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}
