// The start page (docs/spec.md section 11): one box to attach data files and, if wanted, say what
// the dashboard should show; a "Continue editing" link to the latest dashboard; and every
// dashboard the person can open, as cards with tabs and a search.

import { Select } from "./Select"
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
  /** "Try sample data": attaches a small sample file. */
  onSample?: () => void
}

/** The layout picker's value for a design: "", a layout name, or "saved:<id>". */
export function layoutValue(design: Design | undefined, templates: DesignTemplate[] = []): string {
  if (design?.layout) return design.layout
  const saved = design?.boxes && templates.find((t) => t.boxes === design.boxes)
  return saved ? `saved:${saved.id}` : ""
}

/** The box (as the start page design): the description, ways to start, the files (a strip to
 * drop them on, or a sample), the layout and palette, and Build. */
export function Composer({ busy, progress, error, onBuild, attached, onAttached, onProblem, input, box, design = {}, onDesign, templates = [], onSample }: Props) {
  const [text, setText] = useState("")
  const [over, setOver] = useState(false)
  // The design whose colors these are, to name them in the palette list.
  const designName = templates.find((t) => t.theme.colors === design.theme?.colors)?.name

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
  const full = attached.length >= MAX_FILES

  return (
    <section className="composer-wrap" aria-label="New dashboard">
      <div
        className={`start-box${over ? " over" : ""}`}
        onDragOver={(e) => (e.preventDefault(), setOver(true))}
        onDragLeave={() => setOver(false)}
        onDrop={drop}
      >
        <div className="start-main">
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
            placeholder="Describe the dashboard you want (e.g., monthly revenue by region with a category filter and top 10 customers table)…"
          />
          <div className="ideas">
            <span className="muted small">Start from:</span>
            {Object.entries(IDEAS).map(([label, ask]) => (
              <button key={label} type="button" className="idea" disabled={busy} onClick={() => (setText(ask), box.current?.focus())}>
                {label}
              </button>
            ))}
          </div>
          {attached.length > 0 && (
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
          )}
          {!full && (
            <div className="drop-strip">
              <span className="drop-icon" aria-hidden="true">
                <Icon name="upload" size={18} />
              </span>
              <span className="drop-text">
                <span className="drop-title">
                  {attached.length ? "Add more data files here or " : "Drop data files here or "}
                  <button type="button" className="link-btn" disabled={busy} onClick={() => input.current?.click()}>
                    Browse
                  </button>
                </span>
                <span className="muted small">CSV, Excel, JSON, Parquet · up to {MAX_MB}{"\u00a0"}MB</span>
              </span>
              {onSample && attached.length === 0 && (
                <button type="button" className="link-btn sample-btn" disabled={busy} onClick={onSample}>
                  Try sample data
                </button>
              )}
            </div>
          )}
        </div>
        <div className="start-foot">
          {onDesign && (
            <>
              <label className="pick">
                <span>Layout:</span>
                <Select
                  aria-label="Layout"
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
                  {templates.some((t) => t.built_in) && (
                    <optgroup label="Ready-made designs">
                      {templates.filter((t) => t.built_in).map((t) => (
                        <option key={t.id} value={`saved:${t.id}`}>
                          {t.name}
                        </option>
                      ))}
                    </optgroup>
                  )}
                  {templates.some((t) => !t.built_in) && (
                    <optgroup label="Your organization's designs">
                      {templates.filter((t) => !t.built_in).map((t) => (
                        <option key={t.id} value={`saved:${t.id}`}>
                          {t.name}
                        </option>
                      ))}
                    </optgroup>
                  )}
                </Select>
              </label>
              <label className="pick">
                <span>Palette:</span>
                <Select
                  aria-label="Palette"
                  disabled={busy}
                  value={design.theme && design.theme.palette !== "custom" ? design.theme.palette : design.theme ? "custom" : ""}
                  onChange={(e) => {
                    const v = e.target.value as ThemeName | "custom" | ""
                    // A new palette keeps a design's page and cards; only the colors change.
                    const { page, card, radius, border } = design.theme ?? {}
                    const look = Object.fromEntries(Object.entries({ page, card, radius, border }).filter(([, x]) => x != null))
                    onDesign({ ...design, theme: v === "custom" ? design.theme : v ? { ...look, palette: v, font_size: "normal" } : undefined })
                  }}
                >
                  <option value="">Auto</option>
                  {(Object.keys(THEMES) as ThemeName[]).map((k) => (
                    <option key={k} value={k}>
                      <span className="dd-swatches" aria-hidden="true">
                        {THEMES[k].colors.slice(0, 5).map((c, i) => (
                          <span key={i} style={{ background: c }} />
                        ))}
                      </span>
                      {THEMES[k].label}
                    </option>
                  ))}
                  {design.theme?.palette === "custom" && (
                    <option value="custom">
                      <span className="dd-swatches" aria-hidden="true">
                        {(design.theme.colors ?? []).slice(0, 5).map((c, i) => (
                          <span key={i} style={{ background: c }} />
                        ))}
                      </span>
                      {designName ? `${designName} colors` : "Saved colors"}
                    </option>
                  )}
                </Select>
              </label>
            </>
          )}
          <span className="start-status muted small" role="status">
            {busy ? (
              <>
                <span className="spinner" aria-hidden="true" /> {progress ?? "Reading the file…"}
              </>
            ) : attached.length > 1 ? (
              "Each file becomes a data source."
            ) : null}
          </span>
          <button type="button" className="btn btn-primary build-btn" disabled={!ready} onClick={() => onBuild(attached, text.trim())}>
            Build workbook <Icon name="arrow" size={16} />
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
    </section>
  )
}

/** The person's latest dashboard, to go back to. */
export function latest(items: DashboardSummary[]): DashboardSummary | null {
  const mine = items.filter((d) => d.mine)
  return mine.reduce<DashboardSummary | null>((a, d) => (!a || d.updated_at > a.updated_at ? d : a), null)
}

export type LibraryTab = "all" | "mine" | "others"
export type LibrarySort = "recent" | "name" | "oldest"

/** The cards a tab and a search show, in order: the search looks in titles, file names and
 * owners. */
export function libraryItems(items: DashboardSummary[], tab: LibraryTab, search: string, sort: LibrarySort = "recent"): DashboardSummary[] {
  const q = search.trim().toLowerCase()
  const shown = items
    .filter((d) => tab === "all" || (tab === "mine" ? d.mine : !d.mine))
    .filter((d) => !q || [d.title, d.file_name, d.owner.name].some((s) => s.toLowerCase().includes(q)))
  if (sort === "name") return [...shown].sort((a, b) => a.title.localeCompare(b.title))
  const newest = [...shown].sort((a, b) => (a.updated_at < b.updated_at ? 1 : a.updated_at > b.updated_at ? -1 : 0))
  return sort === "oldest" ? newest.reverse() : newest
}

const TINTS = ["teal", "blue", "amber"] as const

/** "4 sheets": each chart is one Tableau sheet. */
export const sheets = (n: number) => `${n} sheet${n === 1 ? "" : "s"}`

type LibraryProps = {
  items: DashboardSummary[]
  othersLabel: string
  onOpen: (id: string) => void
  /** Downloads the dashboard's Tableau workbook from its card. */
  onDownload?: (d: DashboardSummary) => void
}

/** Every dashboard the person can open: All / Mine / the others, a sort, a search, and cards. */
export function Library({ items, othersLabel, onOpen, onDownload }: LibraryProps) {
  const [tab, setTab] = useState<LibraryTab>("all")
  const [search, setSearch] = useState("")
  const [sort, setSort] = useState<LibrarySort>("recent")
  const shown = useMemo(() => libraryItems(items, tab, search, sort), [items, tab, search, sort])
  const count = (t: LibraryTab) => libraryItems(items, t, "").length
  const tabs: [LibraryTab, string][] = [
    ["all", "All"],
    ["mine", "Mine"],
    ["others", othersLabel],
  ]
  return (
    <section className="library" id="dashboards" aria-label="Dashboards">
      <div className="library-head">
        <h2>
          Dashboards <span className="head-count">{items.length}</span>
        </h2>
        <div className="library-tools">
          <div className="lib-tabs" role="tablist" aria-label="Which dashboards">
            {tabs.map(([t, label]) => (
              <button key={t} type="button" role="tab" aria-selected={tab === t} onClick={() => setTab(t)}>
                {label} <span className="count">{count(t)}</span>
              </button>
            ))}
          </div>
          <label className="pick lib-sort">
            <span>Sort:</span>
            <Select aria-label="Sort dashboards" value={sort} onChange={(e) => setSort(e.target.value as LibrarySort)}>
              <option value="recent">Recent</option>
              <option value="name">Name</option>
              <option value="oldest">Oldest</option>
            </Select>
          </label>
          <label className="lib-search">
            <Icon name="search" size={16} />
            <input type="search" placeholder="Search dashboards…" aria-label="Search dashboards" value={search} onChange={(e) => setSearch(e.target.value)} />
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
            const charts = d.layout?.length ?? 0
            return (
              <li key={d.id} className="lib-card">
                <div className={`lib-thumb tint-${tint}`}>
                  <span className="lib-paper" aria-hidden="true">
                    <span className="lib-paper-title">{d.title}</span>
                    <Sketch layout={d.layout ?? []} />
                  </span>
                  {charts > 0 && <span className="lib-sheets">{sheets(charts)}</span>}
                  <span className="lib-actions">
                    <button type="button" className="btn btn-primary lib-open" onClick={() => onOpen(d.id)} tabIndex={-1}>
                      Open
                    </button>
                    {onDownload && (
                      <button type="button" className="btn lib-twbx" onClick={() => onDownload(d)} aria-label={`Download ${d.title} as .twbx`}>
                        <Icon name="download" size={14} /> .twbx
                      </button>
                    )}
                  </span>
                </div>
                <div className="lib-body">
                  <button type="button" className="lib-title" onClick={() => onOpen(d.id)}>
                    {d.title}
                  </button>
                  <span className="lib-file muted small">
                    <Icon name="file" size={14} />
                    <span>{d.file_name}</span>
                  </span>
                  <span className="lib-foot">
                    <span className="lib-owner small">
                      <Avatar name={d.mine ? "You" : d.owner.name} />
                      <span className="lib-owner-name">{d.mine ? "You" : d.owner.name}</span>
                    </span>
                    <span className={`badge badge-${badge.toLowerCase()}`}>{badge}</span>
                    <time className="muted small" dateTime={d.updated_at}>
                      {formatDate(d.updated_at)}
                    </time>
                  </span>
                </div>
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}
