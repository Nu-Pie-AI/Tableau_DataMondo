// Tableau Builder's one page (docs/spec.md section 11): drop a file, see the dashboard, change
// it by chat or by clicking a chart, download it for Tableau. Every change goes through the
// backend, which checks it; the screen only shows what the backend answers. People, their
// organization and the AI models come from DataMondo; a dashboard someone shared opens
// read-only, with "Make a copy".

import { Splitter, savedWidth } from "./components/Splitter"
import { formatTokens, UsagePanel } from "./components/UsagePanel"
import { useCallback, useEffect, useState, type DragEvent } from "react"
import type { Api } from "./api"
import { AgentError } from "./api"
import { Avatar } from "./components/Avatar"
import { Icon, type IconName } from "./components/Icon"
import { ChartCard } from "./components/ChartCard"
import { DataPanel } from "./components/DataPanel"
import { Findings } from "./components/Findings"
import { Sketch } from "./components/Sketch"
import { ChartMenu } from "./components/ChartMenu"
import { ChatPanel } from "./components/ChatPanel"
import { DropZone, filesProblem } from "./components/DropZone"
import { HistoryPanel } from "./components/HistoryPanel"
import { SharePanel } from "./components/SharePanel"
import { describeFilter, sourceOf, suggestions } from "./logic"
import type { ChartData, ChatMessage, Dashboard, DashboardSummary, Op } from "./types"

type Load<T> = { data?: T; error?: Error; loading: boolean; reload: () => void }

/** Loads once and on `reload`, keeping the last answer while a new one loads. */
export function useLoad<T>(load: () => Promise<T>): Load<T> {
  const [state, setState] = useState<{ data?: T; error?: Error; loading: boolean }>({ loading: true })
  const [turn, setTurn] = useState(0)
  useEffect(() => {
    let live = true
    setState((s) => ({ ...s, loading: true }))
    load().then(
      (data) => live && setState({ data, loading: false }),
      (error: Error) => live && setState((s) => ({ ...s, error, loading: false })),
    )
    return () => {
      live = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [turn])
  return { ...state, reload: useCallback(() => setTurn((t) => t + 1), []) }
}

export function formatDate(iso: string, now = new Date()): string {
  const date = new Date(iso)
  const sameYear = date.getFullYear() === now.getFullYear()
  return date.toLocaleDateString("en-GB", { day: "numeric", month: "short", ...(sameYear ? {} : { year: "numeric" }) })
}

const isDark = () => typeof document !== "undefined" && document.documentElement.dataset.colorScheme === "dark"

function useDark() {
  const [dark, setDark] = useState(isDark)
  useEffect(() => {
    if (typeof MutationObserver === "undefined") return
    const observer = new MutationObserver(() => setDark(isDark()))
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-color-scheme"] })
    return () => observer.disconnect()
  }, [])
  return dark
}

function saveFile(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement("a")
  link.href = url
  link.download = name
  document.body.append(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 30_000)
}

export function DashboardList({
  title,
  items,
  onOpen,
}: {
  title: string
  items: DashboardSummary[]
  onOpen: (id: string) => void
}) {
  if (items.length === 0) return null
  return (
    <section className="dash-section" aria-label={title}>
      <h2>
        {title} <span className="count">{items.length}</span>
      </h2>
      <ul className="dash-grid">
        {items.map((d) => (
          <li key={d.id}>
            <button type="button" className="dash-card" onClick={() => onOpen(d.id)}>
              <span className="dash-card-sketch">
                <Sketch layout={d.layout ?? []} />
              </span>
              <span className="dash-card-title">{d.title}</span>
              <span className="muted small dash-card-file">{d.file_name}</span>
              <span className="dash-card-foot small">
                {d.mine ? (
                  d.shared ? <span className="state-shared">Shared</span> : <span className="muted">Private</span>
                ) : (
                  <span className="owner">
                    <Avatar name={d.owner.name} />
                    {d.owner.name}
                  </span>
                )}
                <time className="muted" dateTime={d.updated_at}>
                  {formatDate(d.updated_at)}
                </time>
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}

/** The start page's two lists: the person's own, and the others they can see. */
export function splitDashboards(items: DashboardSummary[], isAdmin: boolean) {
  return {
    mine: items.filter((d) => d.mine),
    others: items.filter((d) => !d.mine),
    othersTitle: isAdmin ? "In your organization" : "Shared with you",
  }
}

/** "Added 2 of 3 files. big.csv wasn't added: <why>": the files before the one that failed are in. */
export function addedMessage(files: File[], failed: File, why: string): string {
  if (files.length < 2) return `${failed.name} wasn't added: ${why}`
  const added = files.indexOf(failed)
  return `Added ${added === 0 ? "none" : added} of ${files.length} files. ${failed.name} wasn't added: ${why}`
}

function Start({ api, model, onOpen }: { api: Api; model: string | null; onOpen: (d: Dashboard, problem?: string) => void }) {
  const list = useLoad(api.dashboards)
  const me = useLoad(api.me)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string>()
  const [over, setOver] = useState(false)

  const [progress, setProgress] = useState<string>()

  // The first file makes the dashboard; the others join it one by one as data sources.
  async function upload(files: File[]) {
    setBusy(true)
    setError(undefined)
    let made: Dashboard | null = null
    let current = files[0]
    try {
      for (const [i, file] of files.entries()) {
        current = file
        const label = files.length > 1 ? `${file.name} (${i + 1} of ${files.length})` : file.name
        setProgress(`Reading ${label}…`)
        const sent = (done: number) => setProgress(done < 1 ? `Sending ${label}: ${Math.round(done * 100)}%` : `Reading ${label}…`)
        made = made ? await api.addFile(made.id, file, made.version, sent) : await api.upload(file, undefined, model, sent)
      }
      onOpen(made!)
    } catch (e) {
      // A later file that fails still opens the dashboard made so far, saying which file is missing.
      const message = (e as Error).message
      if (made) onOpen(made, addedMessage(files, current, message))
      else setError(files.length > 1 ? `${current.name}: ${message}` : message)
    } finally {
      setBusy(false)
      setProgress(undefined)
    }
  }

  async function open(id: string) {
    try {
      onOpen(await api.dashboard(id))
    } catch (e) {
      setError((e as Error).message)
    }
  }

  // A file dropped anywhere on the screen counts, not only on the drop area.
  function dropAnywhere(event: DragEvent) {
    event.preventDefault()
    setOver(false)
    const files = Array.from(event.dataTransfer.files)
    if (!files.length || busy) return
    const problem = filesProblem(files)
    if (problem) setError(problem)
    else upload(files)
  }

  return (
    <div
      className={`upload-screen${over ? " drag-over" : ""}`}
      onDragOver={(e) => (e.preventDefault(), setOver(true))}
      onDragLeave={(e) => e.currentTarget === e.target && setOver(false)}
      onDrop={dropAnywhere}
    >
      <header className="appbar">
        <span className="brand">
          <span className="brand-mark">
            <Icon name="grid" size={15} />
          </span>
          Tableau Builder
        </span>
        {list.data && list.data.length > 0 && (
          <a className="btn btn-quiet" href="#dashboards">
            Your dashboards <span className="count">{list.data.length}</span>
          </a>
        )}
      </header>
      <main className="upload-main">
        <div className="upload-hero">
          <h1>Turn a data file into a Tableau dashboard</h1>
          <p className="muted">Drop a file and your dashboard opens. Change it by chatting or by clicking a chart, then download a workbook for Tableau.</p>
        </div>
        <DropZone busy={busy} error={error} progress={progress} onFiles={upload} />
      </main>
      <div className="recent" id="dashboards">
        {list.error && (
          <p className="error">
            {list.error.message}{" "}
            <button type="button" className="btn btn-quiet" onClick={list.reload}>
              Try again
            </button>
          </p>
        )}
        {list.data &&
          (() => {
            const { mine, others, othersTitle } = splitDashboards(list.data, me.data?.access.is_admin ?? false)
            return (
              <>
                <DashboardList title="Your dashboards" items={mine} onOpen={open} />
                <DashboardList title={othersTitle} items={others} onOpen={open} />
              </>
            )
          })()}
      </div>
    </div>
  )
}

type EditorProps = {
  api: Api
  initial: Dashboard
  /** A problem to show on opening (a later file of a multi-file upload that failed). */
  problem?: string
  onLeave: () => void
  onOpen: (d: Dashboard) => void
  models: string[]
  model: string | null
  onModel: (m: string) => void
}

type Side = "chat" | "data" | "history" | "usage" | "share"

function Editor({ api, initial, problem, onLeave, onOpen, models, model, onModel }: EditorProps) {
  const [dashboard, setDashboard] = useState(initial)
  // The side panel next to the icon rail: the chat (where it can be used) or one of the views.
  const [panel, setPanel] = useState<Side | null>(initial.access.edit ? "chat" : null)
  const [usageTick, setUsageTick] = useState(0)
  const [chatWidth, setChatWidth] = useState(savedWidth)
  const [tokens, setTokens] = useState<number | null>(null)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [data, setData] = useState<{ version: number; charts: ChartData }>()
  const [dataError, setDataError] = useState<string>()
  const [selected, setSelected] = useState<string | null>(null)
  const [clicked, setClicked] = useState<unknown>(undefined)
  const [busy, setBusy] = useState(false)
  const [chatBusy, setChatBusy] = useState(false)
  const [notice, setNotice] = useState<{ text: string; error?: boolean } | undefined>(problem ? { text: problem, error: true } : undefined)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const dark = useDark()
  const { spec, dataset } = dashboard
  const sources = dashboard.sources?.length ? dashboard.sources : [{ ...dataset, key: "s1" }]
  const editable = dashboard.access.edit
  const chart = editable ? (spec.charts.find((c) => c.id === selected) ?? null) : null

  useEffect(() => {
    let live = true
    setDataError(undefined)
    api.data(dashboard.id).then(
      (d) => live && setData(d),
      (e: Error) => live && setDataError(e.message),
    )
    return () => {
      live = false
    }
  }, [api, dashboard.id, dashboard.version])

  useEffect(() => {
    if (!editable) return
    api.chatHistory(dashboard.id).then(setMessages, () => setMessages([]))
  }, [api, dashboard.id, editable])

  // The running token total on the Usage button (owner and admins; others get a 404 and no button).
  const seesUsage = editable || dashboard.access.delete
  useEffect(() => {
    if (!seesUsage) return
    let live = true
    api.usage(dashboard.id).then(
      (r) => live && setTokens(r.total.input_tokens + r.total.output_tokens),
      () => live && setTokens(null),
    )
    return () => {
      live = false
    }
  }, [api, dashboard.id, seesUsage, usageTick])
  const spent = () => setUsageTick((t) => t + 1)

  const fail = useCallback(
    async (error: unknown) => {
      const e = error as AgentError
      setNotice({ text: e.message, error: true })
      if (e.code === "version_conflict") setDashboard(await api.dashboard(dashboard.id))
    },
    [api, dashboard.id],
  )

  async function run(change: () => Promise<Dashboard>, done?: string) {
    setBusy(true)
    setNotice(undefined)
    try {
      const next = await change()
      setDashboard(next)
      if (selected && !next.spec.charts.some((c) => c.id === selected)) setSelected(null)
      if (done) setNotice({ text: done })
    } catch (e) {
      await fail(e)
    } finally {
      setBusy(false)
    }
  }

  async function addFile(files: File[]) {
    let current = dashboard
    let file = files[0]
    setBusy(true)
    setNotice(undefined)
    try {
      for (file of files) {
        current = await api.addFile(current.id, file, current.version)
        setDashboard(current)
      }
      setNotice({ text: files.length > 1 ? `${files.length} files added, each with a few charts.` : `${files[0].name} is added, with a few charts of it.` })
    } catch (e) {
      const err = e as AgentError
      if (err.code === "version_conflict") await fail(e)
      else setNotice({ text: addedMessage(files, file, err.message), error: true })
    } finally {
      setBusy(false)
    }
  }

  const edit = (ops: Op[]) => {
    setClicked(undefined)
    return run(() => api.edit(dashboard.id, ops, dashboard.version))
  }

  async function send(text: string) {
    setChatBusy(true)
    setMessages((m) => [...m, { role: "person", text }])
    try {
      const answer = await api.chat(dashboard.id, text, selected, dashboard.version, model)
      setMessages((m) => [...m, { role: "agent", text: answer.reply, usage: answer.usage }])
      setDashboard(answer.dashboard)
      if (answer.usage?.calls) spent()
      return true
    } catch (e) {
      setMessages((m) => m.slice(0, -1))
      await fail(e)
      return false
    } finally {
      setChatBusy(false)
    }
  }

  async function download() {
    setBusy(true)
    setNotice({ text: "Building the Tableau file…" })
    try {
      const file = await api.exportWorkbook(dashboard.id, dashboard.title)
      saveFile(file.blob, file.name)
      setNotice({ text: `Downloaded ${file.name}.` })
    } catch (e) {
      await fail(e)
    } finally {
      setBusy(false)
    }
  }

  async function copy() {
    setBusy(true)
    setNotice(undefined)
    try {
      onOpen(await api.copy(dashboard.id))
    } catch (e) {
      await fail(e)
    } finally {
      setBusy(false)
    }
  }

  async function remove() {
    setBusy(true)
    try {
      await api.remove(dashboard.id)
      onLeave()
    } catch (e) {
      await fail(e)
      setBusy(false)
    }
  }

  const onMarkClick = useCallback((chartId: string, value: unknown) => {
    setSelected(chartId)
    setClicked(value)
  }, [])
  // The icon rail, then the side panel it opens (its width set by the drag handle), the
  // dashboard, and on the right the selected chart's settings.
  const views: { id: Side; label: string; icon: IconName; extra?: React.ReactNode }[] = [
    ...(editable ? [{ id: "chat" as const, label: "Chat", icon: "chat" as const }] : []),
    { id: "data", label: "Data", icon: "table" },
    { id: "history", label: "History", icon: "history" },
    ...(seesUsage && tokens !== null
      ? [{ id: "usage" as const, label: `${formatTokens(tokens)} tokens`, icon: "tokens" as const }]
      : []),
    ...(dashboard.access.share
      ? [
          {
            id: "share" as const,
            label: "Share",
            icon: "share" as const,
            extra: dashboard.sharing && (dashboard.sharing.org || dashboard.sharing.people.length > 0) && <span className="dot" aria-label="(shared)" title="Shared" />,
          },
        ]
      : []),
  ]
  const columns = ["56px", panel ? `${chatWidth}px 12px` : "", "minmax(0, 1fr)", chart ? "300px" : ""].join(" ").replace(/\s+/g, " ").trim()
  const rows = Math.max(1, ...spec.charts.map((c) => (c.position ? c.position.row + c.position.h : 1)))
  const close = () => setPanel(null)

  return (
    <div className="editor">
      <header className="toolbar">
        <button type="button" className="btn btn-quiet btn-icon back" onClick={onLeave} aria-label="Back to all dashboards" title="All dashboards">
          <Icon name="back" size={18} />
        </button>
        <div className="title-block">
          {editable ? (
            <input
              className="title-input"
              aria-label="Dashboard title"
              defaultValue={spec.title}
              key={spec.title}
              maxLength={80}
              onBlur={(e) => e.target.value.trim() && e.target.value.trim() !== spec.title && edit([{ op: "set_title", chart_id: null, title: e.target.value.trim() }])}
              onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
            />
          ) : (
            <h1 className="title-input">{spec.title}</h1>
          )}
          <span className="muted small meta">
            {sources.length > 1 ? (
              <>{dataset.file_name} and {sources.length - 1} more file{sources.length > 2 ? "s" : ""}</>
            ) : (
              <>
                {dataset.file_name}
                {dataset.sheet ? ` · ${dataset.sheet}` : ""} · {dataset.row_count.toLocaleString("en-US")} rows
              </>
            )}
            {!editable && ` · by ${dashboard.owner.name}`}
            {editable && <span className="saved">{busy ? " · Saving…" : " · Saved"}</span>}
          </span>
        </div>
        <div className="actions">
          {editable && (
            <span className="btn-group" role="group" aria-label="Undo and redo">
              <button type="button" className="btn btn-icon" disabled={busy || !dashboard.can_undo} onClick={() => run(() => api.undo(dashboard.id))} aria-label="Undo" title="Undo">
                <Icon name="undo" />
              </button>
              <button type="button" className="btn btn-icon" disabled={busy || !dashboard.can_redo} onClick={() => run(() => api.redo(dashboard.id))} aria-label="Redo" title="Redo">
                <Icon name="redo" />
              </button>
            </span>
          )}
          {dashboard.access.delete &&
            (confirmDelete ? (
              <span className="btn-group" role="group" aria-label="Confirm delete">
                <button type="button" className="btn btn-danger-solid" disabled={busy} onClick={remove}>
                  Delete for good
                </button>
                <button type="button" className="btn" onClick={() => setConfirmDelete(false)}>
                  Keep
                </button>
              </span>
            ) : (
              <button type="button" className="btn btn-quiet btn-icon btn-danger" onClick={() => setConfirmDelete(true)} aria-label="Delete dashboard" title="Delete dashboard">
                <Icon name="trash" />
              </button>
            ))}
          <button type="button" className="btn btn-primary" disabled={busy} onClick={download}>
            <Icon name="download" /> Download .twbx
          </button>
        </div>
      </header>
      {!editable && (
        <div className="banner" role="note">
          <Avatar name={dashboard.owner.name} />
          <p>
            <strong>{dashboard.owner.name}</strong> shared this with you. You can look and download; make a copy to change it.
          </p>
          <button type="button" className="btn btn-primary" disabled={busy} onClick={copy}>
            Make a copy
          </button>
        </div>
      )}
      <div className="workspace" style={{ gridTemplateColumns: columns }}>
        <nav className="rail" aria-label="Side panels">
          {views.map((v) => (
            <button
              key={v.id}
              type="button"
              className="rail-btn"
              aria-pressed={panel === v.id}
              title={v.id === "usage" ? "AI tokens used on this dashboard" : v.label}
              onClick={() => setPanel((p) => (p === v.id ? null : v.id))}
            >
              <span className="rail-icon">
                <Icon name={v.icon} size={18} />
                {v.extra}
              </span>
              <span className="rail-label">{v.label}</span>
            </button>
          ))}
        </nav>
        {panel && (
          <>
            <aside className="side" aria-label="Side panel">
              {panel === "chat" && editable && (
                <ChatPanel
                  messages={messages}
                  selectedTitle={chart?.title ?? null}
                  onClearSelection={() => setSelected(null)}
                  busy={chatBusy}
                  onSend={send}
                  models={models}
                  model={model}
                  onModel={onModel}
                  suggestions={suggestions(sourceOf(dashboard, chart).profile, spec, chart)}
                />
              )}
              {panel === "usage" && <UsagePanel api={api} dashboardId={dashboard.id} tick={usageTick} onClose={close} />}
              {panel === "data" && (
                <DataPanel
                  sources={sources}
                  spec={spec}
                  busy={busy}
                  onAdd={editable ? addFile : undefined}
                  onRemove={editable ? (key) => run(() => api.removeFile(dashboard.id, key), "The file is off the dashboard.") : undefined}
                  onClose={close}
                />
              )}
              {panel === "history" && (
                <HistoryPanel
                  api={api}
                  dashboard={dashboard}
                  busy={busy}
                  onRestore={(version) => run(() => api.restore(dashboard.id, version, dashboard.version), `Version ${version} is back.`)}
                  onClose={close}
                />
              )}
              {panel === "share" && (
                <SharePanel
                  api={api}
                  dashboard={dashboard}
                  onShared={(next) => {
                    setDashboard(next)
                    setPanel(null)
                    setNotice({ text: "Sharing saved." })
                  }}
                  onClose={close}
                />
              )}
            </aside>
            <Splitter width={chatWidth} onWidth={setChatWidth} />
          </>
        )}
        <main className="canvas">
          {notice && (
            <p className={notice.error ? "notice error" : "notice"} role={notice.error ? "alert" : "status"}>
              {notice.text}
            </p>
          )}
          {spec.filters.length > 0 && (
            <ul className="dash-filters" aria-label="Dashboard filters">
              {spec.filters.map((f) => (
                <li key={f.id}>
                  {describeFilter(f)}
                  <button type="button" className="btn btn-quiet small" disabled={busy} onClick={() => edit([{ op: "remove_filter", scope: "dashboard", filter_id: f.id }])}>
                    Remove
                  </button>
                </li>
              ))}
            </ul>
          )}
          <Findings
            api={api}
            dashboardId={dashboard.id}
            version={dashboard.version}
            model={model}
            onPick={editable ? (id) => (setClicked(undefined), setSelected(id)) : undefined}
            onSpent={spent}
          />
          {dataError && (
            <p className="error" role="alert">
              {dataError}
            </p>
          )}
          <div className="grid" style={{ gridTemplateRows: `repeat(${rows}, ${spec.grid.row_height}px)` }}>
            {spec.charts.map((c) => (
              <ChartCard
                key={c.id}
                chart={c}
                rows={data?.charts[c.id]?.rows}
                truncated={data?.charts[c.id]?.truncated ?? false}
                columns={sourceOf(dashboard, c).profile.columns}
                dark={dark}
                selected={editable && c.id === selected}
                onSelect={() => {
                  if (!editable) return
                  if (c.id !== selected) setClicked(undefined)
                  setSelected(c.id)
                }}
                onMarkClick={onMarkClick}
              />
            ))}
          </div>
          <p className="muted small preview-note">Preview: Tableau may differ slightly in fonts and spacing.</p>
        </main>
        {chart && (
          <div className="inspector">
            <ChartMenu chart={chart} profile={sourceOf(dashboard, chart).profile} sources={sources} clicked={clicked} busy={busy} onOps={edit} onClose={() => setSelected(null)} />
          </div>
        )}
      </div>
    </div>
  )
}

export function App({ api }: { api: Api }) {
  const [open, setOpen] = useState<Dashboard | null>(null)
  const [problem, setProblem] = useState<string>()
  const models = useLoad(api.models)
  const [model, setModel] = useState<string | null>(null)
  return (
    <div className="shell">
      {open ? (
        <Editor
          key={open.id}
          api={api}
          initial={open}
          problem={problem}
          onLeave={() => (setProblem(undefined), setOpen(null))}
          onOpen={(d) => (setProblem(undefined), setOpen(d))}
          models={models.data ?? []}
          model={model}
          onModel={setModel}
        />
      ) : (
        <Start api={api} model={model} onOpen={(d, p) => (setProblem(p), setOpen(d))} />
      )}
    </div>
  )
}
