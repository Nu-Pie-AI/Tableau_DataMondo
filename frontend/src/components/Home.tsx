// The start page (docs/spec.md section 11): one box to attach data files and, if wanted, say what
// the dashboard should show; a "Continue editing" link to the latest dashboard; and every
// dashboard the person can open, as cards with tabs and a search.

import { useMemo, useState, type DragEvent, type RefObject } from "react"
import { formatDate } from "../format"
import { Avatar } from "./Avatar"
import { ACCEPT, MAX_FILES, MAX_MB, filesProblem } from "./DropZone"
import { Icon } from "./Icon"
import { Sketch } from "./Sketch"
import type { DashboardSummary } from "../types"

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
  /** Builds the dashboard from the files; ``ask`` goes to the assistant once it opens. */
  onBuild: (files: File[], ask: string) => void
  attached: File[]
  onAttached: (files: File[]) => void
  onProblem: (problem: string | undefined) => void
  input: RefObject<HTMLInputElement | null>
  box: RefObject<HTMLTextAreaElement | null>
}

/** The box: attached files (or a strip to drop them on), the description, Attach and Build. */
export function Composer({ busy, progress, error, onBuild, attached, onAttached, onProblem, input, box }: Props) {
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
    <section className="starter-wrap" aria-label="New dashboard">
      <div
        className={`starter${over ? " over" : ""}`}
        onDragOver={(e) => (e.preventDefault(), setOver(true))}
        onDragLeave={() => setOver(false)}
        onDrop={drop}
      >
        <div className="starter-step">
          <p className="step-label">
            <span className="step-num">1</span> Your data
            <span className="muted step-note">
              Up to {MAX_FILES} files, {MAX_MB}
              {"\u00a0"}MB each
            </span>
          </p>
          {attached.length > 0 ? (
            <ul className="attached" aria-label="Attached files">
              {attached.map((f, i) => (
                <li key={`${f.name}-${i}`} className="attached-file">
                  <span className="attached-ext" aria-hidden="true">
                    {fileExt(f.name)}
                  </span>
                  <span className="attached-text">
                    <span className="attached-name">{f.name}</span>
                    <span className="muted small">
                      {fileSize(f.size)}
                      {i === 0 && attached.length > 1 ? " · main file" : ""}
                    </span>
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
              {attached.length < MAX_FILES && (
                <li>
                  <button type="button" className="add-file" disabled={busy} onClick={() => input.current?.click()}>
                    <Icon name="plus" size={14} /> Add a file
                  </button>
                </li>
              )}
            </ul>
          ) : (
            <button type="button" className="drop-area" disabled={busy} onClick={() => input.current?.click()}>
              <span className="drop-area-icon">
                <Icon name="upload" size={20} />
              </span>
              <span className="drop-area-text">
                <span>
                  <strong>Drop data files here</strong> or <span className="link">browse</span>
                </span>
                <span className="muted small">CSV, TSV / TXT, Excel, OpenDocument, JSON, Parquet. Each file becomes a data source.</span>
              </span>
            </button>
          )}
        </div>

        <div className="starter-step">
          <label className="step-label" htmlFor="describe">
            <span className="step-num">2</span> What should it show?
            <span className="muted step-note">Optional</span>
          </label>
          <textarea
            id="describe"
            className="starter-text"
            ref={box}
            rows={3}
            value={text}
            disabled={busy}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && ready) onBuild(attached, text.trim())
            }}
            aria-describedby="describe-help"
            placeholder="e.g. Monthly revenue by region, a filter for product category, and a top 10 customers table"
          />
          <div className="starter-try">
            <span className="muted small">Try:</span>
            {Object.entries(IDEAS).map(([label, ask]) => (
              <button key={label} type="button" className="try-pill" disabled={busy} onClick={() => (setText(ask), box.current?.focus())}>
                {label}
              </button>
            ))}
          </div>
        </div>

        <div className="starter-foot">
          <p className="muted small" id="describe-help">
            {busy ? (
              <span className="composer-progress" role="status">
                <span className="spinner" aria-hidden="true" /> {progress ?? "Reading the file…"}
              </span>
            ) : text.trim() ? (
              "We draft the dashboard from your data, then the assistant changes it to match your description."
            ) : (
              "We draft the dashboard from your data. You can change it by chatting or clicking."
            )}
          </p>
          <button type="button" className="btn btn-primary build-btn" disabled={!ready} onClick={() => onBuild(attached, text.trim())}>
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
