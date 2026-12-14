// Tableau Builder's one page (docs/spec.md section 11): drop a file, see the dashboard, change
// it by chat or by clicking a chart, download it for Tableau. Every change goes through the
// backend, which checks it; the screen only shows what the backend answers. People, their
// organization and the AI models come from DataMondo; a dashboard someone shared opens
// read-only, with "Make a copy".

import { Splitter, savedWidth } from "./components/Splitter"
import { formatTokens, UsagePanel } from "./components/UsagePanel"
import { useCallback, useEffect, useState } from "react"
import type { Api } from "./api"
import { AgentError } from "./api"
import { Avatar } from "./components/Avatar"
import { ChartCard } from "./components/ChartCard"
import { DataPanel } from "./components/DataPanel"
import { Findings } from "./components/Findings"
import { Sketch } from "./components/Sketch"
import { ChartMenu } from "./components/ChartMenu"
import { ChatPanel } from "./components/ChatPanel"
import { DropZone } from "./components/DropZone"
import { HistoryPanel } from "./components/HistoryPanel"
import { SharePanel } from "./components/SharePanel"
import { describeFilter, suggestions } from "./logic"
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
                  d.shared ? <span className="pill">Shared</span> : <span className="muted">Private</span>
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

const STEPS = [
  { title: "Drop a file", text: "CSV, Excel, JSON or Parquet, up to 50 MB." },
  { title: "Shape it", text: "Ask in the chat, or click a chart to change it." },
  { title: "Download", text: "A .twbx workbook, with its data, for Tableau." },
]

function Start({ api, model, onOpen }: { api: Api; model: string | null; onOpen: (d: Dashboard) => void }) {
  const list = useLoad(api.dashboards)
  const me = useLoad(api.me)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string>()

  async function upload(file: File) {
    setBusy(true)
    setError(undefined)
    try {
      onOpen(await api.upload(file, undefined, model))
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function open(id: string) {
    try {
      onOpen(await api.dashboard(id))
    } catch (e) {
      setError((e as Error).message)
    }
  }

  return (
    <main className="page start">
      <section className="hero">
        <div className="hero-copy">
          <span className="eyebrow">
            <span aria-hidden="true">✦</span> AI dashboards for Tableau
          </span>
          <h1>
            Turn a data file into a <span className="hl">Tableau dashboard</span>
          </h1>
          <p className="hero-lead">Drop a file and get a dashboard in seconds. Shape it in plain words or by clicking a chart, then download a workbook that opens in Tableau.</p>
          <ol className="steps" aria-label="How it works">
            {STEPS.map((step, i) => (
              <li key={step.title}>
                <span className="step-n" aria-hidden="true">
                  {i + 1}
                </span>
                <span>
                  <strong>{step.title}</strong>
                  <span className="muted">{step.text}</span>
                </span>
              </li>
            ))}
          </ol>
        </div>
        <DropZone busy={busy} error={error} onFile={upload} />
      </section>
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
    </main>
  )
}

type EditorProps = {
  api: Api
  initial: Dashboard
  onLeave: () => void
  onOpen: (d: Dashboard) => void
  models: string[]
  model: string | null
  onModel: (m: string) => void
}

function Editor({ api, initial, onLeave, onOpen, models, model, onModel }: EditorProps) {
  const [dashboard, setDashboard] = useState(initial)
  const [panel, setPanel] = useState<"history" | "share" | "data" | "usage" | null>(null)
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
  const [notice, setNotice] = useState<{ text: string; error?: boolean }>()
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const dark = useDark()
  const { spec, dataset } = dashboard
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
  // Chat on the left (its width set by the drag handle), the dashboard in the middle, and on
  // the right one thing at a time: an open panel, or the selected chart's settings.
  const inspector = panel !== null || chart !== null
  const columns = [editable ? `${chatWidth}px 12px` : "", "minmax(0, 1fr)", inspector ? "320px" : ""].join(" ").trim()
  const rows = Math.max(1, ...spec.charts.map((c) => (c.position ? c.position.row + c.position.h : 1)))

  return (
    <div className="editor">
      <header className="toolbar">
        <button type="button" className="btn btn-quiet back" onClick={onLeave} aria-label="Back to all dashboards" title="All dashboards">
          ←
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
            {dataset.file_name}
            {dataset.sheet ? ` · ${dataset.sheet}` : ""} · {dataset.row_count.toLocaleString("en-US")} rows
            {!editable && ` · by ${dashboard.owner.name}`}
          </span>
        </div>
        <div className="actions">
          {editable && (
            <span className="btn-group" role="group" aria-label="Undo and redo">
              <button type="button" className="btn" disabled={busy || !dashboard.can_undo} onClick={() => run(() => api.undo(dashboard.id))} title="Undo">
                ↶ Undo
              </button>
              <button type="button" className="btn" disabled={busy || !dashboard.can_redo} onClick={() => run(() => api.redo(dashboard.id))} title="Redo">
                Redo ↷
              </button>
            </span>
          )}
          <button type="button" className="btn" aria-pressed={panel === "data"} onClick={() => setPanel((p) => (p === "data" ? null : "data"))}>
            Data
          </button>
          <button type="button" className="btn" aria-pressed={panel === "history"} onClick={() => setPanel((p) => (p === "history" ? null : "history"))}>
            History
          </button>
          {seesUsage && tokens !== null && (
            <button type="button" className="btn usage-btn" aria-pressed={panel === "usage"} title="AI tokens used on this dashboard" onClick={() => setPanel((p) => (p === "usage" ? null : "usage"))}>
              <span aria-hidden="true">⚡</span> {formatTokens(tokens)} tokens
            </button>
          )}
          {dashboard.access.share && (
            <button type="button" className="btn" aria-pressed={panel === "share"} onClick={() => setPanel((p) => (p === "share" ? null : "share"))}>
              Share
              {dashboard.sharing && (dashboard.sharing.org || dashboard.sharing.people.length > 0) && (
                <span className="dot" aria-label="(shared)" title="Shared" />
              )}
            </button>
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
              <button type="button" className="btn btn-quiet btn-danger" onClick={() => setConfirmDelete(true)}>
                Delete
              </button>
            ))}
          <button type="button" className="btn btn-primary" disabled={busy} onClick={download}>
            Download .twbx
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
      <div className="workspace" style={{ gridTemplateColumns: columns }}>
        {editable && (
          <>
            <div className="chat-col">
              <ChatPanel
                messages={messages}
                selectedTitle={chart?.title ?? null}
                onClearSelection={() => setSelected(null)}
                busy={chatBusy}
                onSend={send}
                models={models}
                model={model}
                onModel={onModel}
                suggestions={suggestions(dataset.profile, spec, chart)}
              />
            </div>
            <Splitter width={chatWidth} onWidth={setChatWidth} />
          </>
        )}
        <main className="canvas">
          <p className="muted small">Preview: Tableau may differ slightly in fonts and spacing.</p>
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
                columns={dataset.profile.columns}
                dark={dark}
                selected={editable && c.id === selected}
                onSelect={() => {
                  if (!editable) return
                  if (c.id !== selected) setClicked(undefined)
                  setSelected(c.id)
                  setPanel(null) // the right column shows this chart's settings
                }}
                onMarkClick={onMarkClick}
              />
            ))}
          </div>
        </main>
        {inspector && (
        <div className="inspector">
          {panel === "usage" && <UsagePanel api={api} dashboardId={dashboard.id} tick={usageTick} onClose={() => setPanel(null)} />}
          {panel === "data" && <DataPanel profile={dataset.profile} spec={spec} onClose={() => setPanel(null)} />}
          {panel === "history" && (
            <HistoryPanel
              api={api}
              dashboard={dashboard}
              busy={busy}
              onRestore={(version) => run(() => api.restore(dashboard.id, version, dashboard.version), `Version ${version} is back.`)}
              onClose={() => setPanel(null)}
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
              onClose={() => setPanel(null)}
            />
          )}
          {!panel && chart && (
            <ChartMenu chart={chart} profile={dataset.profile} clicked={clicked} busy={busy} onOps={edit} onClose={() => setSelected(null)} />
          )}
        </div>
        )}
      </div>
    </div>
  )
}

export function App({ api }: { api: Api }) {
  const [open, setOpen] = useState<Dashboard | null>(null)
  const models = useLoad(api.models)
  const [model, setModel] = useState<string | null>(null)
  return (
    <div className="shell">
      {open ? (
        <Editor
          key={open.id}
          api={api}
          initial={open}
          onLeave={() => setOpen(null)}
          onOpen={setOpen}
          models={models.data ?? []}
          model={model}
          onModel={setModel}
        />
      ) : (
        <Start api={api} model={model} onOpen={setOpen} />
      )}
    </div>
  )
}
