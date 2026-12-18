// Tableau Builder's one page (docs/spec.md section 11): drop a file, see the dashboard, change
// it by chat or by clicking a chart, download it for Tableau. Every change goes through the
// backend, which checks it; the screen only shows what the backend answers. People, their
// organization and the AI models come from DataMondo; a dashboard someone shared opens
// read-only, with "Make a copy".

import { formatTokens, UsagePanel } from "./components/UsagePanel"
import { useCallback, useEffect, useRef, useState, type DragEvent } from "react"
import type { Api } from "./api"
import { AgentError } from "./api"
import { Avatar, initials } from "./components/Avatar"
import { Icon } from "./components/Icon"
import { ChartCard } from "./components/ChartCard"
import { DataPane, type PaneMode } from "./components/DataPane"
import { Resizer, useWidth } from "./components/Resizer"
import { Findings } from "./components/Findings"
import { Composer, Library, latest } from "./components/Home"
import { ChartMenu } from "./components/ChartMenu"
import { ChatPanel } from "./components/ChatPanel"
import { filesProblem } from "./components/DropZone"
import { DesignPanel } from "./components/DesignPanel"
import { HistoryPanel } from "./components/HistoryPanel"
import { SharePanel } from "./components/SharePanel"
import { GRID_GAP_PX, chartsOn, pageList, pageOf, pageStarts, preflight, sourceOf, suggestions } from "./logic"
import { Select } from "./components/Select"
import { PageBar } from "./components/PageBar"
import { SelectedBar } from "./components/SelectedBar"
import { TITLE_SIZES, type Design, type ChartData, type ChatMessage, type Dashboard, type DashboardSummary, type Explanation, type Op } from "./types"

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

import { formatDate } from "./format"
import { sampleFile } from "./sample"
export { formatDate }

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

function Start({ api, model, onOpen, onAgents }: { api: Api; model: string | null; onOpen: (d: Dashboard, problem?: string) => void; onAgents?: () => void }) {
  const list = useLoad(api.dashboards)
  const me = useLoad(api.me)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string>()
  const [over, setOver] = useState(false)
  const [attached, setAttached] = useState<File[]>([])
  const [design, setDesign] = useState<Design>({})
  const templates = useLoad(api.templates)
  const [progress, setProgress] = useState<string>()
  const input = useRef<HTMLInputElement>(null)
  const box = useRef<HTMLTextAreaElement>(null)

  // The first file makes the dashboard, built from the description when there is one (the
  // chat then opens with it); the others join it one by one as data sources.
  async function build(files: File[], ask: string) {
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
        made = made ? await api.addFile(made.id, file, made.version, sent) : await api.upload(file, undefined, model, sent, ask || undefined, design.layout || design.boxes || design.theme ? design : undefined)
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

  async function downloadCard(d: DashboardSummary) {
    setError(undefined)
    try {
      const file = await api.exportWorkbook(d.id, d.title)
      saveFile(file.blob, file.name)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  async function open(id: string) {
    try {
      onOpen(await api.dashboard(id))
    } catch (e) {
      setError((e as Error).message)
    }
  }

  // A file dropped anywhere on the screen is attached, not only on the box.
  function dropAnywhere(event: DragEvent) {
    event.preventDefault()
    setOver(false)
    const files = [...attached, ...Array.from(event.dataTransfer.files)]
    if (files.length === attached.length || busy) return
    const problem = filesProblem(files)
    setError(problem ?? undefined)
    if (!problem) setAttached(files)
  }

  const items = list.data ?? []
  const last = latest(items)
  const { othersTitle } = splitDashboards(items, me.data?.access.is_admin ?? false)
  return (
    <div
      className={`upload-screen${over ? " drag-over" : ""}`}
      onDragOver={(e) => (e.preventDefault(), setOver(true))}
      onDragLeave={(e) => e.currentTarget === e.target && setOver(false)}
      onDrop={dropAnywhere}
    >
      <header className="appbar home-bar">
        <span className="home-bar-left">
          {onAgents && (
            <button type="button" className="btn back-agents" onClick={onAgents}>
              <Icon name="back" size={14} /> Back to Agents
            </button>
          )}
          <span className="brand">
            <span className="brand-mark" aria-hidden="true">
              <span />
              <span />
              <span />
              <span />
            </span>
            Tableau Builder
          </span>
        </span>
        <span className="appbar-actions">
          {last && (
            <button type="button" className="resume" onClick={() => open(last.id)} title={`Resume ${last.title}`}>
              <span className="resume-text">
                Resume: {last.title} · {formatDate(last.updated_at)}
              </span>
              <Icon name="next" size={14} />
            </button>
          )}
          {me.data?.person.display_name && (
            <span className="avatar me" title={me.data.person.display_name} aria-label={`Signed in as ${me.data.person.display_name}`}>
              {initials(me.data.person.display_name)}
            </span>
          )}
        </span>
      </header>
      <main className="home">
        <section className="home-hero">
          <p className="home-kicker">TABLEAU BUILDER</p>
          <h1>
            Say what you want to see. <span>Get a workbook.</span>
          </h1>
          <p className="home-sub">Attach your data, describe the layout, and export a ready-to-use .twbx workbook.</p>
        </section>
        <Composer
          busy={busy}
          progress={progress}
          error={error}
          onBuild={build}
          attached={attached}
          onAttached={setAttached}
          onProblem={setError}
          input={input}
          box={box}
          design={design}
          onDesign={setDesign}
          templates={templates.data}
          onSample={() => (setError(undefined), setAttached([sampleFile()]))}
        />
        {list.error && (
          <p className="error">
            {list.error.message}{" "}
            <button type="button" className="btn btn-quiet" onClick={list.reload}>
              Try again
            </button>
          </p>
        )}
        {list.data && <Library items={items} othersLabel={othersTitle} onOpen={open} onDownload={downloadCard} />}
      </main>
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

/** What the right-hand column shows: the assistant, the selected chart's settings, or a view. */
type Right = "chat" | "chart" | "history" | "share" | "usage" | "design"

const PANE_KEY = "tableau-builder.data-pane-mode"
type PaneState = PaneMode | "hidden"
function readPane(): PaneState {
  try {
    const saved = localStorage.getItem(PANE_KEY)
    return saved === "hidden" ? "hidden" : "docked"
  } catch {
    return "docked"
  }
}

function Editor({ api, initial, problem, onLeave, onOpen, models, model, onModel }: EditorProps) {
  const [dashboard, setDashboard] = useState(initial)
  const editable = dashboard.access.edit
  // The layout: the Data pane on the left (docked, hidden, or open as a full page in place of
  // the dashboard), the dashboard, and the assistant on the right (or hidden); the selected
  // chart's settings and the views share that column. Both side panels resize.
  const [pane, setPaneState] = useState<PaneState>(readPane)
  const dataWidth = useWidth("tableau-builder.data-pane-width", 290, 240, 560)
  const rightWidth = useWidth("tableau-builder.right-width", 340, 300, 640)
  const [right, setRight] = useState<Right | null>(editable ? "chat" : null)
  const [usageTick, setUsageTick] = useState(0)
  const [tokens, setTokens] = useState<number | null>(null)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [data, setData] = useState<{ version: number; charts: ChartData }>()
  const [dataError, setDataError] = useState<string>()
  const [selected, setSelected] = useState<string | null>(null)
  const [pageId, setPageId] = useState<string>("p1")
  const [device, setDevice] = useState<"desktop" | "tablet" | "phone">("desktop")
  const [checksOpen, setChecksOpen] = useState(false)
  const [clicked, setClicked] = useState<unknown>(undefined)
  const [busy, setBusy] = useState(false)
  const [chatBusy, setChatBusy] = useState(false)
  const [notice, setNotice] = useState<{ text: string; error?: boolean } | undefined>(problem ? { text: problem, error: true } : undefined)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [explained, setExplained] = useState<Record<string, Explanation | "loading">>({})
  const dark = useDark()
  const { spec, dataset } = dashboard
  const sources = dashboard.sources?.length ? dashboard.sources : [{ ...dataset, key: "s1" }]
  const picked = spec.charts.find((c) => c.id === selected) ?? null
  const chart = editable ? picked : null

  const setPane = (next: PaneState) => {
    setPaneState(next)
    if (next === "full") return // the full page is for now: the next visit opens the dashboard
    try {
      localStorage.setItem(PANE_KEY, next)
    } catch {
      /* private mode: the choice lasts until the page closes */
    }
  }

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

  // An explanation is of the chart as it was: a new version forgets them.
  useEffect(() => setExplained({}), [dashboard.version])

  useEffect(() => {
    if (!editable) return
    api.chatHistory(dashboard.id).then(setMessages, () => setMessages([]))
  }, [api, dashboard.id, editable])

  // The running token total (owner and admins; others get a 404 and no button).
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
  const spent = useCallback(() => setUsageTick((t) => t + 1), [])

  const fail = useCallback(
    async (error: unknown) => {
      const e = error as AgentError
      setNotice({ text: e.message, error: true })
      if (e.code === "version_conflict") setDashboard(await api.dashboard(dashboard.id))
    },
    [api, dashboard.id],
  )

  function show(next: Dashboard, done?: string) {
    setDashboard(next)
    if (selected && !next.spec.charts.some((c) => c.id === selected)) setSelected(null)
    setNotice(done ? { text: done } : undefined)
  }

  async function run(change: () => Promise<Dashboard>, done?: string) {
    setBusy(true)
    setNotice(undefined)
    try {
      show(await change(), done)
    } catch (e) {
      await fail(e)
    } finally {
      setBusy(false)
    }
  }

  /** Edits from the Data pane: the problem comes back in words, to show next to the field. */
  async function tryEdit(ops: Op[]): Promise<string | null> {
    setBusy(true)
    try {
      show(await api.edit(dashboard.id, ops, dashboard.version))
      return null
    } catch (e) {
      const err = e as AgentError
      if (err.code === "version_conflict") setDashboard(await api.dashboard(dashboard.id))
      return err.message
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
      const notes: string[] = []
      for (file of files) {
        const added = await api.addFileNoting(current.id, file, current.version)
        current = added.dashboard
        if (added.notice) notes.push(added.notice)
        setDashboard(current)
      }
      const done = files.length > 1 ? `${files.length} files added, each with a few charts.` : `${files[0].name} is added, with a few charts of it.`
      setNotice({ text: [done, ...notes].join(" ") })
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

  async function explain(chartId: string) {
    setExplained((x) => ({ ...x, [chartId]: "loading" }))
    try {
      const answer = await api.explain(dashboard.id, chartId, model)
      setExplained((x) => ({ ...x, [chartId]: answer }))
      if (answer.usage?.calls) spent()
    } catch (e) {
      setExplained((x) => {
        const { [chartId]: _gone, ...rest } = x
        return rest
      })
      await fail(e)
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

  const toggle = (view: Right) => setRight((r) => (r === view ? (editable && view !== "chat" ? "chat" : null) : view))
  const backToChat = () => setRight(editable ? "chat" : null)
  const shownRight: Right | null = right === "chart" && !chart ? (editable ? "chat" : null) : right
  const docked = pane === "docked"
  const columns = [docked ? `${dataWidth.width}px` : "40px", "minmax(0, 1fr)", shownRight ? `${rightWidth.width}px` : editable ? "40px" : ""]
    .join(" ")
    .trim()
  const dataPane = (mode: PaneMode) => (
    <DataPane
      api={api}
      dashboard={dashboard}
      sources={sources}
      editable={editable}
      busy={busy}
      mode={mode}
      onMode={setPane}
      onCollapse={() => setPane("hidden")}
      edit={tryEdit}
      onDashboard={show}
      onAdd={addFile}
      onRemove={(key) => run(() => api.removeFile(dashboard.id, key), "The file is off the dashboard.")}
      chart={chart}
      model={model}
      onSpent={spent}
      width={dataWidth.width}
      resizer={<Resizer size={dataWidth} edge="right" label="Data pane width" />}
    />
  )
  const pages = pageList(spec)
  const page = pages.find((p) => p.id === pageId) ?? pages[0]
  const onPage = chartsOn(spec, page.id)
  const rows = Math.max(1, ...onPage.map((c) => (c.position ? c.position.row + c.position.h : 1)))
  const tabName = spec.pages?.length ? page.name : spec.title
  const checks = preflight({ spec, sources }, data ?? undefined)
  const shared = dashboard.sharing && (dashboard.sharing.org || dashboard.sharing.people.length > 0)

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
              <>{sources.length} linked files</>
            ) : (
              <>
                {dataset.file_name}
                {dataset.sheet ? ` · ${dataset.sheet}` : ""} · {dataset.row_count.toLocaleString("en-US")} rows
              </>
            )}
            {!editable && ` · by ${dashboard.owner.name}`}
            {editable && (
              <span className={`saved${busy ? " saving" : ""}`}>
                {" · "}
                {busy ? "Saving…" : (<><Icon name="check" size={12} /> Saved</>)}
              </span>
            )}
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
          <button type="button" className="btn btn-quiet" aria-pressed={shownRight === "design"} onClick={() => toggle("design")} title="Layout and colors">
            <Icon name="grid" /> Design
          </button>
          <button type="button" className="btn btn-quiet" aria-pressed={shownRight === "history"} onClick={() => toggle("history")}>
            <Icon name="history" /> History
          </button>
          {seesUsage && tokens !== null && (
            <button type="button" className="btn btn-quiet" aria-pressed={shownRight === "usage"} onClick={() => toggle("usage")} title="AI tokens used on this dashboard">
              <Icon name="tokens" /> {formatTokens(tokens)}
            </button>
          )}
          {dashboard.access.share && (
            <button type="button" className="btn btn-quiet" aria-pressed={shownRight === "share"} onClick={() => toggle("share")}>
              <Icon name="share" /> Share{shared && <span className="dot" aria-label="(shared)" title="Shared" />}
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
              <button type="button" className="btn btn-quiet btn-icon btn-danger" onClick={() => setConfirmDelete(true)} aria-label="Delete dashboard" title="Delete dashboard">
                <Icon name="trash" />
              </button>
            ))}
          <span className="checks-wrap">
            <button type="button" className={`btn btn-quiet checks-btn${checks.length ? "" : " ok"}`} aria-expanded={checksOpen} onClick={() => setChecksOpen(!checksOpen)} title="What may look different in Tableau">
              <Icon name={checks.length ? "eye" : "check"} size={15} /> {checks.length ? `${checks.length} check${checks.length === 1 ? "" : "s"}` : "Ready"}
            </button>
            {checksOpen && (
              <div className="checks-pop" role="dialog" aria-label="Before you download">
                <strong>Before you download</strong>
                {checks.length === 0 ? (
                  <p className="small">The workbook will open in Tableau looking like this preview.</p>
                ) : (
                  <ul>
                    {checks.map((c, i) => (
                      <li key={i} className={`check-${c.level}`}>{c.text}</li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </span>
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
      {pane !== "full" && (
        <PageBar spec={spec} sources={sources} editable={editable} busy={busy} active={page.id} onActive={(id) => (setPageId(id), setSelected(null))} onOps={edit} />
      )}
      {pane === "full" ? (
        dataPane("full")
      ) : (
      <div className="workspace" style={{ gridTemplateColumns: columns }}>
        {docked ? (
          dataPane("docked")
        ) : (
          <nav className="pane-strip" aria-label="Data pane">
            <button type="button" className="strip-btn" title="Show the Data pane" onClick={() => setPane("docked")}>
              <Icon name="expand" size={16} />
              <span>Data</span>
            </button>
          </nav>
        )}
        <main className="canvas">
          {notice && (
            <p className={notice.error ? "notice error" : "notice"} role={notice.error ? "alert" : "status"}>
              {notice.text}
              <button type="button" className="btn btn-quiet btn-icon" aria-label="Dismiss" onClick={() => setNotice(undefined)}>
                <Icon name="close" size={14} />
              </button>
            </p>
          )}
          <Findings api={api} dashboardId={dashboard.id} version={dashboard.version} model={model} onPick={(id) => {
              setClicked(undefined)
              setSelected(id)
              const c = spec.charts.find((x) => x.id === id)
              if (c) setPageId(pageOf(spec, c))
            }} onSpent={spent} />
          {dataError && (
            <p className="error" role="alert">
              {dataError}
            </p>
          )}
          <div className="device-bar">
            <label className="pick device-pick">
              <span className="muted">Device:</span>
              <Select value={device} aria-label="Preview device" onChange={(e) => setDevice(e.target.value as typeof device)}>
                <option value="desktop">Desktop</option>
                <option value="tablet">Tablet</option>
                <option value="phone">Phone</option>
              </Select>
            </label>
            {device === "phone" && <span className="muted small">Tableau stacks the charts like this on a phone.</span>}
          </div>
          <div
            className={`grid device-${device}${spec.theme.background === "dark" ? " theme-dark" : ""}`}
            style={{ gridTemplateRows: `repeat(${rows}, ${spec.grid.row_height}px)`, ["--chart-title" as string]: `${TITLE_SIZES[spec.theme.font_size] + 2}px` }}
          >
            {onPage.length === 0 && (
              <p className="empty-page muted">
                This page is empty. Ask the assistant to add charts here, or move a chart here from its settings.
              </p>
            )}
            {pageStarts({ charts: onPage, grid: spec.grid }).map((row, i) => (
              <div
                key={`page-${row}`}
                className="page-break"
                style={{ top: row * (spec.grid.row_height + GRID_GAP_PX) - GRID_GAP_PX / 2 }}
                title="This page is taller than one screen: the Tableau workbook puts the charts below on their own dashboard tab, so none is squeezed."
              >
                <span>Tableau tab: {tabName} ({i + 2})</span>
              </div>
            ))}
            {onPage.map((c) => (
              <ChartCard
                key={c.id}
                chart={c}
                rows={data?.charts[c.id]?.rows}
                series={data?.charts[c.id]?.series}
                lines={data?.charts[c.id]?.lines}
                truncated={data?.charts[c.id]?.truncated ?? false}
                columns={sourceOf(dashboard, c).profile.columns}
                dark={dark || spec.theme.background === "dark"}
                theme={spec.theme}
                selected={c.id === selected}
                onSelect={() => {
                  if (c.id !== selected) setClicked(undefined)
                  setSelected(c.id)
                }}
                onMarkClick={onMarkClick}
                onExplain={() => explain(c.id)}
                onSettings={editable ? () => setRight("chart") : undefined}
                onRemove={editable ? () => edit([{ op: "remove_chart", chart_id: c.id }]) : undefined}
                explanation={explained[c.id]}
                onCloseExplanation={() =>
                  setExplained((x) => {
                    const { [c.id]: _gone, ...rest } = x
                    return rest
                  })
                }
              />
            ))}
          </div>
          <p className="muted small preview-note">Preview: Tableau may differ slightly in fonts and spacing.</p>
        </main>
        {shownRight && (
          <aside className="right" aria-label="Assistant and settings">
            <Resizer size={rightWidth} edge="left" label="Assistant panel width" />
            {editable && (shownRight === "chat" || shownRight === "chart") && (
              <div className="tabs right-tabs" role="tablist" aria-label="Right panel">
                <button type="button" role="tab" className="tab" aria-selected={shownRight === "chat"} onClick={() => setRight("chat")}>
                  <Icon name="chat" size={14} /> Assistant
                </button>
                <button type="button" role="tab" className="tab" aria-selected={shownRight === "chart"} disabled={!chart} title={chart ? undefined : "Select a chart first"} onClick={() => setRight("chart")}>
                  <Icon name="settings" size={14} /> Chart
                </button>
                <button type="button" className="btn btn-quiet btn-icon hide-right" aria-label="Hide the assistant" title="Hide" onClick={() => setRight(null)}>
                  <Icon name="expand" />
                </button>
              </div>
            )}
            {shownRight === "chat" && editable && (
              <>
              {chart && (
                <SelectedBar
                  chart={chart}
                  profile={sourceOf(dashboard, chart).profile}
                  source={chart.source ?? "s1"}
                  editable={editable}
                  busy={busy}
                  onOps={edit}
                  onExplain={() => explain(chart.id)}
                  onClose={() => setSelected(null)}
                />
              )}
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
              </>
            )}
            {shownRight === "chart" && chart && (
              <ChartMenu chart={chart} theme={spec.theme} pages={pages} parameters={spec.parameters ?? []} profile={sourceOf(dashboard, chart).profile} sources={sources} clicked={clicked} busy={busy} onOps={edit} onClose={() => (setSelected(null), backToChat())} />
            )}
            {shownRight === "usage" && <UsagePanel api={api} dashboardId={dashboard.id} tick={usageTick} onClose={backToChat} />}
            {shownRight === "design" && <DesignPanel api={api} dashboard={dashboard} busy={busy} onOps={edit} onClose={backToChat} />}
            {shownRight === "history" && (
              <HistoryPanel
                api={api}
                dashboard={dashboard}
                busy={busy}
                onRestore={(version) => run(() => api.restore(dashboard.id, version, dashboard.version), `Version ${version} is back.`)}
                onClose={backToChat}
              />
            )}
            {shownRight === "share" && (
              <SharePanel
                api={api}
                dashboard={dashboard}
                onShared={(next) => {
                  setDashboard(next)
                  backToChat()
                  setNotice({ text: "Sharing saved." })
                }}
                onClose={backToChat}
              />
            )}
          </aside>
        )}
        {!shownRight && editable && (
          <nav className="pane-strip pane-strip-right" aria-label="Assistant">
            <button type="button" className="strip-btn" title="Show the assistant" onClick={() => setRight("chat")}>
              <Icon name="collapse" size={16} />
              <span>Assistant</span>
            </button>
          </nav>
        )}
      </div>
      )}
    </div>
  )
}

export function App({ api, onAgents }: { api: Api; /** Back to DataMondo's agents list. */ onAgents?: () => void }) {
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
        <Start api={api} model={model} onAgents={onAgents} onOpen={(d, p) => (setProblem(p), setOpen(d))} />
      )}
    </div>
  )
}
