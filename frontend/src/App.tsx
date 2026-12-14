// Tableau Builder's one page (docs/spec.md section 11): drop a file, see the dashboard, change
// it by chat or by clicking a chart, download it for Tableau. Every change goes through the
// backend, which checks it; the screen only shows what the backend answers. People, their
// organization and the AI models come from DataMondo; a dashboard someone shared opens
// read-only, with "Make a copy".

import { useCallback, useEffect, useState } from "react"
import type { Api } from "./api"
import { AgentError } from "./api"
import { ChartCard } from "./components/ChartCard"
import { ChartMenu } from "./components/ChartMenu"
import { ChatPanel } from "./components/ChatPanel"
import { DropZone } from "./components/DropZone"
import { HistoryPanel } from "./components/HistoryPanel"
import { SharePanel } from "./components/SharePanel"
import { describeFilter } from "./logic"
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
    <section className="panel" aria-label={title}>
      <h2>{title}</h2>
      <ul className="dash-list">
        {items.map((d) => (
          <li key={d.id}>
            <button type="button" className="link" onClick={() => onOpen(d.id)}>
              {d.title}
            </button>
            <span className="muted small">
              {!d.mine && `${d.owner.name} · `}
              {d.file_name} · <time dateTime={d.updated_at}>{formatDate(d.updated_at)}</time>
              {d.mine && d.shared && " · Shared"}
            </span>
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
      <DropZone busy={busy} error={error} onFile={upload} />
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
  const [panel, setPanel] = useState<"history" | "share" | null>(null)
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
      setMessages((m) => [...m, { role: "agent", text: answer.reply }])
      setDashboard(answer.dashboard)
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
      const file = await api.exportWorkbook(dashboard.id)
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
  const rows = Math.max(1, ...spec.charts.map((c) => (c.position ? c.position.row + c.position.h : 1)))

  return (
    <div className="editor">
      <header className="toolbar">
        <button type="button" className="btn btn-quiet" onClick={onLeave}>
          ← New file
        </button>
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
        <span className="muted small">
          {dataset.file_name}
          {dataset.sheet ? ` · ${dataset.sheet}` : ""} · {dataset.row_count.toLocaleString("en-US")} rows
        </span>
        <span className="spacer" />
        {editable && (
          <>
            <button type="button" className="btn" disabled={busy || !dashboard.can_undo} onClick={() => run(() => api.undo(dashboard.id))}>
              Undo
            </button>
            <button type="button" className="btn" disabled={busy || !dashboard.can_redo} onClick={() => run(() => api.redo(dashboard.id))}>
              Redo
            </button>
          </>
        )}
        <button type="button" className="btn" aria-pressed={panel === "history"} onClick={() => setPanel((p) => (p === "history" ? null : "history"))}>
          History
        </button>
        {dashboard.access.share && (
          <button type="button" className="btn" aria-pressed={panel === "share"} onClick={() => setPanel((p) => (p === "share" ? null : "share"))}>
            Share{dashboard.sharing && (dashboard.sharing.org || dashboard.sharing.people.length > 0) ? " · on" : ""}
          </button>
        )}
        {dashboard.access.delete &&
          (confirmDelete ? (
            <>
              <button type="button" className="btn btn-danger" disabled={busy} onClick={remove}>
                Delete for good
              </button>
              <button type="button" className="btn btn-quiet" onClick={() => setConfirmDelete(false)}>
                Keep
              </button>
            </>
          ) : (
            <button type="button" className="btn btn-quiet" onClick={() => setConfirmDelete(true)}>
              Delete
            </button>
          ))}
        <button type="button" className="btn btn-primary" disabled={busy} onClick={download}>
          Download .twbx
        </button>
      </header>
      {!editable && (
        <p className="notice shared-by" role="note">
          Shared by {dashboard.owner.name}. Make a copy to change it.{" "}
          <button type="button" className="btn btn-primary" disabled={busy} onClick={copy}>
            Make a copy
          </button>
        </p>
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
      <div className={editable || panel ? "workspace" : "workspace wide"}>
        <main className="canvas">
          <p className="muted small">Preview: Tableau may differ slightly in fonts and spacing.</p>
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
                }}
                onMarkClick={onMarkClick}
              />
            ))}
          </div>
        </main>
        <div className="side">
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
          {chart && (
            <ChartMenu chart={chart} profile={dataset.profile} clicked={clicked} busy={busy} onOps={edit} onClose={() => setSelected(null)} />
          )}
          {editable && (
            <ChatPanel messages={messages} selectedTitle={chart?.title ?? null} busy={chatBusy} onSend={send} models={models} model={model} onModel={onModel} />
          )}
        </div>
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
