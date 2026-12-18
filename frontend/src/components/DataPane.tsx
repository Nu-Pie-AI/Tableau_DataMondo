// The Data pane (docs/spec.md section 11), Tableau's way: every data file with its fields split
// into Dimensions and Measures, each field's settings and details a click away, calculated
// fields, and the file's rows and quality. It docks on the left of the dashboard (resizable),
// or opens as a full page in its place. Every change is an edit the backend checks.

import { Select } from "./Select"
import { useEffect, useRef, useState, type ReactNode } from "react"
import type { Api } from "../api"
import { ACCEPT, filesProblem } from "./DropZone"
import { describeData, describeValues, fileUses, filledText, health, HEALTH_LABEL, percentFilled } from "./DataPanel"
import { FieldMark, roleOf } from "./FieldMark"
import { Icon } from "./Icon"
import { AGGS, type Agg, type Chart, type CleanAction, type CleanSuggestion, type Column, type Dashboard, type FieldFormat, type FillMethod, type Op, type RelationshipCheck, type RowsPage, type Source } from "../types"
import { formatValue } from "../preview/vegalite"
import { chartsThatFit, moveToSource } from "../logic"

export type PaneMode = "docked" | "full"
type Tab = "fields" | "schema" | "rows" | "quality"

const TYPE_LABEL: Record<Column["type"], string> = {
  text: "Text", integer: "Whole number", number: "Number", date: "Date", datetime: "Date and time", boolean: "Yes / no",
}
const AGG_NAME: Record<Agg, string> = { sum: "Sum", avg: "Average", count: "Count", countd: "Count distinct", min: "Minimum", max: "Maximum", none: "None" }
export const FORMAT_NAME: Record<FieldFormat, string> = { integer: "1,234", decimal: "1,234.56", percent: "12.3%" }

const isNumber = (c: Pick<Column, "type">) => c.type === "integer" || c.type === "number"
const shown = (c: Column) => c.label || c.name

/** A field's hint in the list: its problem, else what's worth knowing at a glance. */
export function fieldHint(c: Column, rows: number): string {
  const h = health(c, rows)
  if (h !== "ok") return h === "sparse" ? `${100 - percentFilled(c, rows)}% empty` : HEALTH_LABEL[h]
  if (c.formula) return "calculated"
  if (roleOf(c) === "measure") return AGG_NAME[c.default_agg ?? "sum"].toLowerCase()
  return `${c.distinct.toLocaleString("en-US")} values`
}

/** Fields matching the search (name or label), the hidden ones only when asked. */
export function visibleFields(columns: Column[], search: string, showHidden: boolean): Column[] {
  const q = search.trim().toLowerCase()
  return columns.filter((c) => (showHidden || !c.hidden) && (!q || c.name.toLowerCase().includes(q) || (c.label ?? "").toLowerCase().includes(q)))
}

type Edit = (ops: Op[]) => Promise<string | null>

type Props = {
  api: Api
  dashboard: Dashboard
  sources: Source[]
  editable: boolean
  busy: boolean
  mode: PaneMode
  onMode: (mode: PaneMode) => void
  onCollapse: () => void
  /** Sends edits; answers the problem in words, or null when saved. */
  edit: Edit
  /** A new dashboard from a route other than edits (link, stack, words to formula). */
  onDashboard: (d: Dashboard, done?: string) => void
  onAdd: (files: File[]) => void
  onRemove: (key: string) => void
  /** The selected chart, so a field can go straight onto it. */
  chart: Chart | null
  model: string | null
  onSpent: () => void
  /** The docked pane's width, set by its resize handle. */
  width?: number
  resizer?: ReactNode
}

export function DataPane(props: Props) {
  const { sources, dashboard, editable, busy, mode } = props
  const [tab, setTab] = useState<Tab>("fields")
  const [picked, setPicked] = useState(sources[0]?.key ?? "s1")
  const source = sources.find((s) => s.key === picked) ?? sources[0]
  const issues = source.profile.columns.filter((c) => health(c, source.profile.row_count) !== "ok").length
  useEffect(() => {
    if (!sources.some((s) => s.key === picked)) setPicked(sources[0]?.key ?? "s1")
  }, [sources, picked])

  return (
    <section className={`data-pane ${mode}`} aria-label="Data" style={mode === "docked" && props.width ? { width: props.width } : undefined}>
      <header className="data-head">
        <h2>{mode === "full" ? `Data · ${sources.length} file${sources.length === 1 ? "" : "s"}` : "Data"}</h2>
        <span className="data-head-actions">
          {mode === "docked" ? (
            <>
              <button type="button" className="btn btn-quiet btn-icon" aria-label="Open the Data pane full page" title="Open full page" onClick={() => props.onMode("full")}>
                <Icon name="undock" />
              </button>
              <button type="button" className="btn btn-quiet btn-icon" aria-label="Hide the Data pane" title="Hide" onClick={props.onCollapse}>
                <Icon name="collapse" />
              </button>
            </>
          ) : (
            <button type="button" className="btn" onClick={() => props.onMode("docked")}>
              <Icon name="back" size={14} /> Back to the dashboard
            </button>
          )}
        </span>
      </header>
      <div className="tabs" role="tablist" aria-label="Data views">
        {(["fields", "schema", "rows", "quality"] as const).map((t) => (
          <button key={t} type="button" role="tab" aria-selected={tab === t} className="tab" onClick={() => setTab(t)}>
            {t === "fields" ? "Fields" : t === "schema" ? "Schema" : t === "rows" ? "Rows" : "Quality"}
            {t === "quality" && issues > 0 && <span className="count warn-count">{issues}</span>}
          </button>
        ))}
      </div>
      <Files {...props} picked={source.key} onPick={setPicked} />
      <div className="data-body">
        {tab === "fields" && <Fields {...props} source={source} />}
        {tab === "rows" && <Rows api={props.api} dashboardId={dashboard.id} source={source} version={dashboard.version} />}
        {tab === "quality" && (
          <>
            <CleanFixes api={props.api} dashboard={dashboard} source={source} editable={editable} busy={busy} onDashboard={props.onDashboard} onPick={setPicked} />
            <Quality source={source} edit={editable ? props.edit : undefined} busy={busy} />
          </>
        )}
        {tab === "schema" && (
          <Schema
            sources={sources}
            onPick={(key) => (setPicked(key), setTab("fields"))}
            api={props.api}
            dashboard={dashboard}
            editable={editable}
            busy={busy}
            edit={props.edit}
            onLinked={(key, d) => (setPicked(key), props.onDashboard(d, "The linked file is added. Click “Use for … charts” to point charts at it."))}
          />
        )}
      </div>
      {!editable && <p className="muted small data-foot">Shared with you: look only.</p>}
      {busy && <span className="sr-only" role="status">Saving…</span>}
      {mode === "docked" && props.resizer}
    </section>
  )
}

// ---- Files: pick one; add, link, stack, remove ----------------------------------------------

/** Operations moving charts onto a file, at most 20 (one request): whole charts only. */
export function moveChartsOps(charts: Chart[], key: string, profile: Source["profile"]): { ops: Op[]; moved: number } {
  const ops: Op[] = []
  let moved = 0
  for (const chart of charts) {
    const next = moveToSource(chart, key, profile)
    if (ops.length + next.length > 20) break
    ops.push(...next)
    moved += 1
  }
  return { ops, moved }
}

function Files({ sources, dashboard, editable, busy, picked, onPick, onAdd, onRemove, api, onDashboard, edit }: Props & { picked: string; onPick: (k: string) => void }) {
  const input = useRef<HTMLInputElement>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [open, setOpen] = useState<"link" | "stack" | null>(null)
  const uses = fileUses(dashboard.spec, picked)
  const pickedSource = sources.find((s) => s.key === picked)
  const fit = editable && pickedSource && sources.length > 1 ? chartsThatFit(dashboard.spec, picked, pickedSource.profile) : []
  const [moveNote, setMoveNote] = useState<string | null>(null)

  async function moveHere() {
    if (!pickedSource) return
    const { ops, moved } = moveChartsOps(fit, picked, pickedSource.profile)
    const problem = await edit(ops)
    setMoveNote(problem ?? `${moved} chart${moved === 1 ? " now uses" : "s now use"} ${pickedSource.file_name}.`)
  }

  function take(list: FileList | null) {
    const files = Array.from(list ?? [])
    if (!files.length) return
    const found = filesProblem(files) ?? (sources.length + files.length > 8 ? "A dashboard can use at most 8 data files." : null)
    setProblem(found)
    if (!found) onAdd(files)
  }

  return (
    <div className="data-files">
      <ul className="files" aria-label="Data files">
        {sources.map((s) => (
          <li key={s.key}>
            <button type="button" className={`file${s.key === picked ? " picked" : ""}`} aria-pressed={s.key === picked} onClick={() => onPick(s.key)}>
              <Icon name="table" size={14} />
              <span className="file-name" title={s.file_name}>
                {s.file_name}
              </span>
              <span className="muted small">{s.row_count.toLocaleString("en-US")}</span>
            </button>
          </li>
        ))}
      </ul>
      {editable && (
        <div className="files-actions">
          <button type="button" className="btn btn-quiet small" disabled={busy || sources.length >= 8} onClick={() => input.current?.click()}>
            <Icon name="plus" size={14} /> Add file
          </button>
          {sources.length > 1 && (
            <>
              <button type="button" className="btn btn-quiet small" aria-pressed={open === "link"} disabled={busy || sources.length >= 8} onClick={() => setOpen(open === "link" ? null : "link")}>
                <Icon name="link" size={14} /> Link
              </button>
              <button type="button" className="btn btn-quiet small" aria-pressed={open === "stack"} disabled={busy || sources.length >= 8} onClick={() => setOpen(open === "stack" ? null : "stack")}>
                <Icon name="stack" size={14} /> Stack
              </button>
            </>
          )}
          {picked !== "s1" && (
            <button
              type="button"
              className="btn btn-quiet small"
              disabled={busy || uses > 0}
              title={uses > 0 ? "Charts or filters use this file" : "Take this file off the dashboard"}
              onClick={() => (onRemove(picked), onPick("s1"))}
            >
              <Icon name="trash" size={14} /> Remove
            </button>
          )}
          {fit.length > 0 && (
            <button
              type="button"
              className="btn btn-quiet small"
              disabled={busy}
              title={`Point ${fit.map((c) => `“${c.title}”`).join(", ")} at this file. Their fields are all in it.`}
              onClick={moveHere}
            >
              <Icon name="target" size={14} /> Use for {fit.length} chart{fit.length === 1 ? "" : "s"}
            </button>
          )}
          <input ref={input} type="file" accept={ACCEPT} multiple hidden onChange={(e) => (take(e.target.files), (e.target.value = ""))} />
        </div>
      )}
      {problem && (
        <p className="error small" role="alert">
          {problem}
        </p>
      )}
      {moveNote && <p className="muted small" role="status">{moveNote}</p>}
      {open === "link" && (
        <LinkForm
          sources={sources}
          main={picked}
          busy={busy}
          onCancel={() => setOpen(null)}
          onCheck={(other, on) => api.checkRelationship(dashboard.id, picked, other, on)}
          onLink={async (other, on) => {
            const made = await api.link(dashboard.id, picked, other, on)
            setOpen(null)
            onPick(made.key)
            onDashboard(made.dashboard, "The linked file is added. Click “Use for … charts” in the Data pane to point charts at it.")
          }}
        />
      )}
      {open === "stack" && (
        <StackForm
          sources={sources}
          busy={busy}
          onCancel={() => setOpen(null)}
          onStack={async (keys) => {
            const made = await api.stack(dashboard.id, keys)
            setOpen(null)
            onPick(made.key)
            onDashboard(made.dashboard, "The stacked file is added, with a File field saying where each row came from. Click “Use for … charts” to point charts at it.")
          }}
        />
      )}
    </div>
  )
}

function useAction() {
  const [error, setError] = useState<string | null>(null)
  const [working, setWorking] = useState(false)
  async function act(run: () => Promise<unknown>) {
    setWorking(true)
    setError(null)
    try {
      await run()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setWorking(false)
    }
  }
  return { error, working, act }
}

type LinkFormProps = {
  sources: Source[]
  main: string
  busy: boolean
  onLink: (other: string, on: [string, string][], main: string) => Promise<void>
  onCancel: () => void
  /** Counts the matches before linking or saving (docs/spec.md section 4.6). */
  onCheck?: (other: string, on: [string, string][], main: string) => Promise<RelationshipCheck>
  /** Pick the main file too (relating any two files), and the button's words. */
  pickMain?: boolean
  label?: string
}

export function LinkForm(props: LinkFormProps) {
  const { sources, busy, onLink, onCancel, onCheck } = props
  const [mainKey, setMainKey] = useState(props.main)
  const main = mainKey
  const others = sources.filter((s) => s.key !== main)
  const [other, setOther] = useState(others[0]?.key ?? "")
  const [check, setCheck] = useState<RelationshipCheck | null>(null)
  useEffect(() => setCheck(null), [main, other])
  const mainCols = sources.find((s) => s.key === main)?.profile.columns ?? []
  const otherCols = sources.find((s) => s.key === other)?.profile.columns ?? []
  // Start with a field both files have, when there is one.
  const common = mainCols.find((c) => !c.formula && otherCols.some((o) => o.name === c.name))?.name
  const start = (): [string, string][] => [[common ?? mainCols[0]?.name ?? "", common ?? otherCols[0]?.name ?? ""]]
  const [pairs, setPairs] = useState<[string, string][]>(start)
  const first = useRef(true)
  useEffect(() => {
    // Another pair of files starts again from a field both have.
    if (first.current) first.current = false
    else setPairs(start())
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [main, other])
  const { error, working, act } = useAction()
  const mainName = sources.find((s) => s.key === main)?.file_name
  return (
    <form className="mini-form" onSubmit={(e) => (e.preventDefault(), act(() => onLink(other, pairs, main)))}>
      {props.pickMain ? (
        <>
          <p className="small">Relate the rows of</p>
          <Select aria-label="First file" value={mainKey} onChange={(e) => (setMainKey(e.target.value), setOther(sources.find((s) => s.key !== e.target.value)?.key ?? ""))}>
            {sources.map((s) => (
              <option key={s.key} value={s.key}>
                {s.file_name}
              </option>
            ))}
          </Select>
          <p className="small">to the matching rows of:</p>
        </>
      ) : (
        <p className="small">
          Every row of <strong>{mainName}</strong> gets the matching row's fields from:
        </p>
      )}
      <Select aria-label="File to link" value={other} onChange={(e) => setOther(e.target.value)}>
        {others.map((s) => (
          <option key={s.key} value={s.key}>
            {s.file_name}
          </option>
        ))}
      </Select>
      {pairs.map(([a, b], i) => (
        <div className="pair" key={i}>
          <Select aria-label={`Field of ${mainName}`} value={a} onChange={(e) => setPairs(pairs.map((p, j) => (j === i ? [e.target.value, p[1]] : p)))}>
            {mainCols.filter((c) => !c.formula).map((c) => (
              <option key={c.name} value={c.name}>{c.name}</option>
            ))}
          </Select>
          <span className="muted small">=</span>
          <Select aria-label="Field of the other file" value={b} onChange={(e) => setPairs(pairs.map((p, j) => (j === i ? [p[0], e.target.value] : p)))}>
            {otherCols.filter((c) => !c.formula).map((c) => (
              <option key={c.name} value={c.name}>{c.name}</option>
            ))}
          </Select>
        </div>
      ))}
      {pairs.length < 3 && (
        <button type="button" className="btn btn-quiet small" onClick={() => setPairs([...pairs, [mainCols[0]?.name ?? "", otherCols[0]?.name ?? ""]])}>
          <Icon name="plus" size={14} /> Match on another field
        </button>
      )}
      {check && <MatchReport check={check} main={mainName ?? ""} other={sources.find((s) => s.key === other)?.file_name ?? ""} />}
      {error && <p className="error small" role="alert">{error}</p>}
      <span className="form-actions">
        {onCheck && (
          <button type="button" className="btn small" disabled={busy || working || !other} onClick={() => act(async () => setCheck(await onCheck(other, pairs, main)))}>
            Check
          </button>
        )}
        <button type="submit" className="btn btn-primary small" disabled={busy || working || !other}>
          {working ? "Working…" : (props.label ?? "Link files")}
        </button>
        <button type="button" className="btn btn-quiet small" onClick={onCancel}>
          Cancel
        </button>
      </span>
    </form>
  )
}

export function StackForm({ sources, busy, onStack, onCancel }: { sources: Source[]; busy: boolean; onStack: (keys: string[]) => Promise<void>; onCancel: () => void }) {
  const [keys, setKeys] = useState<string[]>(sources.slice(0, 2).map((s) => s.key))
  const { error, working, act } = useAction()
  return (
    <form className="mini-form" onSubmit={(e) => (e.preventDefault(), act(() => onStack(keys)))}>
      <p className="small">Put the rows of these files one after the other (fields match by name):</p>
      {sources.map((s) => (
        <label key={s.key} className="check small">
          <input type="checkbox" checked={keys.includes(s.key)} onChange={(e) => setKeys(e.target.checked ? [...keys, s.key] : keys.filter((k) => k !== s.key))} />
          {s.file_name}
        </label>
      ))}
      {error && <p className="error small" role="alert">{error}</p>}
      <span className="form-actions">
        <button type="submit" className="btn btn-primary small" disabled={busy || working || keys.length < 2}>
          {working ? "Stacking…" : "Stack files"}
        </button>
        <button type="button" className="btn btn-quiet small" onClick={onCancel}>
          Cancel
        </button>
      </span>
    </form>
  )
}

// ---- Fields ----------------------------------------------------------------------------------

function Fields(props: Props & { source: Source }) {
  const { source, editable } = props
  const [search, setSearch] = useState("")
  const [showHidden, setShowHidden] = useState(false)
  const [open, setOpen] = useState<string | null>(null)
  const [calc, setCalc] = useState<{ name: string; formula: string } | null>(null)
  const rows = source.profile.row_count
  const columns = visibleFields(source.profile.columns, search, showHidden)
  const hiddenCount = source.profile.columns.filter((c) => c.hidden).length
  // Identifiers and keys: whole numbers the AI judged to name things, not count them
  // (docs/spec.md 5.5); they are counted, never added up.
  const groups: [string, Column[], string?][] = [
    ["Dimensions", columns.filter((c) => !c.code && roleOf(c) === "dimension")],
    ["Identifiers & keys", columns.filter((c) => c.code), "Counted, never added up"],
    ["Measures & calculations", columns.filter((c) => !c.code && roleOf(c) === "measure")],
  ]
  return (
    <div className="fields">
      <label className="search">
        <Icon name="search" size={14} />
        <input type="search" placeholder="Search fields" aria-label="Search fields" value={search} onChange={(e) => setSearch(e.target.value)} />
      </label>
      {groups.map(([title, list, note]) => (title === "Identifiers & keys" && list.length === 0 ? null : (
        <section key={title} className="field-group" aria-label={title}>
          <h3>
            {title} <span className="count">{list.length}</span>
            {note && <span className="group-note">{note}</span>}
          </h3>
          <ul>
            {list.map((c) => (
              <li key={c.name} className={c.hidden ? "is-hidden" : undefined}>
                <button type="button" className={`field-row role-${roleOf(c)}`} aria-expanded={open === c.name} onClick={() => setOpen(open === c.name ? null : c.name)}>
                  <FieldMark column={c} />
                  <span className="field-name" title={c.label ? `${c.label} (${c.name})` : c.name}>
                    {shown(c)}
                    {c.formula && <span className="calc-mark" aria-label="calculated"> =</span>}
                  </span>
                  <span className={`field-hint${health(c, rows) !== "ok" ? " warn" : ""}`}>{fieldHint(c, rows)}</span>
                  <Icon name="more" size={14} />
                </button>
                {open === c.name && <FieldMenu {...props} column={c} onEditCalc={(f) => (setCalc(f), setOpen(null))} />}
              </li>
            ))}
            {list.length === 0 && <li className="muted small empty">{search ? "No field matches." : "None."}</li>}
          </ul>
        </section>
      )))}
      {hiddenCount > 0 && (
        <label className="check small">
          <input type="checkbox" checked={showHidden} onChange={(e) => setShowHidden(e.target.checked)} /> Show {hiddenCount} hidden field{hiddenCount === 1 ? "" : "s"}
        </label>
      )}
      {editable &&
        (calc ? (
          <CalcForm {...props} initial={calc} onDone={() => setCalc(null)} />
        ) : (
          <button type="button" className="btn new-calc" onClick={() => setCalc({ name: "", formula: "" })}>
            <Icon name="formula" size={14} /> New calculated field
          </button>
        ))}
    </div>
  )
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="menu-row">
      <span className="muted small">{label}</span>
      {children}
    </div>
  )
}

function FieldMenu(props: Props & { source: Source; column: Column; onEditCalc: (f: { name: string; formula: string }) => void }) {
  const { column: c, source, editable, busy, chart, edit } = props
  const rows = source.profile.row_count
  const [label, setLabel] = useState(c.label ?? "")
  const [problem, setProblem] = useState<string | null>(null)
  const set = async (options: Record<string, unknown>) => setProblem(await edit([{ op: "set_field_options", source: source.key, field: c.name, ...options }]))
  const onChart = chart && (chart.source ?? "s1") === source.key ? chart : null
  return (
    <div className="field-menu">
      <dl className="field-facts small">
        <dt>Type</dt>
        <dd>{TYPE_LABEL[c.type]}{c.label ? ` · column "${c.name}"` : ""}</dd>
        <dt>Filled</dt>
        <dd>
          {filledText(c, rows)} · {c.distinct.toLocaleString("en-US")} different
        </dd>
        {describeValues(c) && (
          <>
            <dt>Values</dt>
            <dd>{describeValues(c)}</dd>
          </>
        )}
        {c.formula && (
          <>
            <dt>Formula</dt>
            <dd>
              <code>{c.formula}</code>
            </dd>
          </>
        )}
      </dl>
      {editable && (
        <fieldset disabled={busy} className="field-settings">
          {onChart && (
            <Row label={`On “${onChart.title}”`}>
              <span className="btn-row">
                {onChart.type !== "kpi" && (
                  <button type="button" className="btn small" onClick={async () => setProblem(await edit([{ op: "set_field", chart_id: onChart.id, axis: "x", field: c.name }]))}>
                    Use as X
                  </button>
                )}
                <button type="button" className="btn small" onClick={async () => setProblem(await edit([{ op: "set_field", chart_id: onChart.id, axis: "y", field: c.name, agg: roleOf(c) === "measure" ? (c.default_agg ?? "sum") : "count" }]))}>
                  Use as Y
                </button>
              </span>
            </Row>
          )}
          <Row label="Name">
            <form className="btn-row" onSubmit={(e) => (e.preventDefault(), set({ label: label.trim() }))}>
              <input aria-label={`Name of ${c.name}`} value={label} placeholder={c.name} maxLength={80} onChange={(e) => setLabel(e.target.value)} />
              <button type="submit" className="btn small" disabled={label.trim() === (c.label ?? "")}>
                Rename
              </button>
            </form>
          </Row>
          {isNumber(c) && !c.formula && (
            <Row label="Its values">
              <span className="segmented" role="group" aria-label="What its values are">
                <button type="button" aria-pressed={!!c.code} title="Ids, keys or codes: counted, never added up" onClick={() => !c.code && set({ kind: "id" })}>
                  Treat as an ID
                </button>
                <button type="button" aria-pressed={!c.code} title="Amounts or quantities: adding them up means something" onClick={() => c.code && set({ kind: "amount" })}>
                  Treat as a number
                </button>
              </span>
            </Row>
          )}
          {isNumber(c) && !c.code && (
            <>
              <Row label="Role">
                <span className="segmented" role="group" aria-label="Role">
                  {(["dimension", "measure"] as const).map((r) => (
                    <button key={r} type="button" aria-pressed={roleOf(c) === r} onClick={() => roleOf(c) !== r && set({ role: r })}>
                      {r === "dimension" ? "Dimension" : "Measure"}
                    </button>
                  ))}
                </span>
              </Row>
              <Row label="Adds up as">
                <Select aria-label="Default aggregation" value={c.default_agg ?? "auto"} onChange={(e) => set({ agg: e.target.value })}>
                  <option value="auto">Sum (usual)</option>
                  {AGGS.filter((a) => a !== "none" && a !== "sum").map((a) => (
                    <option key={a} value={a}>
                      {AGG_NAME[a]}
                    </option>
                  ))}
                </Select>
              </Row>
              <Row label="Number format">
                <Select aria-label="Number format" value={c.format ?? "auto"} onChange={(e) => set({ format: e.target.value })}>
                  <option value="auto">Automatic</option>
                  {(Object.keys(FORMAT_NAME) as FieldFormat[]).map((f) => (
                    <option key={f} value={f}>
                      {FORMAT_NAME[f]}
                    </option>
                  ))}
                </Select>
              </Row>
            </>
          )}
          <span className="btn-row">
            <button type="button" className="btn btn-quiet small" onClick={() => set({ hidden: !c.hidden })}>
              <Icon name="eye" size={14} /> {c.hidden ? "Show" : "Hide"}
            </button>
            {c.formula ? (
              <>
                <button type="button" className="btn btn-quiet small" onClick={() => props.onEditCalc({ name: c.name, formula: c.formula! })}>
                  <Icon name="formula" size={14} /> Edit formula
                </button>
                <button type="button" className="btn btn-quiet small btn-danger" onClick={async () => setProblem(await edit([{ op: "remove_calc", source: source.key, name: c.name }]))}>
                  <Icon name="trash" size={14} /> Delete
                </button>
              </>
            ) : (
              <button type="button" className="btn btn-quiet small" onClick={() => props.onEditCalc({ name: "", formula: `[${c.name}]` })}>
                <Icon name="formula" size={14} /> Calculate from this
              </button>
            )}
          </span>
          {problem && (
            <p className="error small" role="alert">
              {problem}
            </p>
          )}
        </fieldset>
      )}
    </div>
  )
}

/** A calculated field, written as a formula or described in words for the AI to write. */
function CalcForm(props: Props & { source: Source; initial: { name: string; formula: string }; onDone: () => void }) {
  const { source, initial, edit, api, dashboard, onDone } = props
  const [words, setWords] = useState(initial.formula === "")
  const [name, setName] = useState(initial.name)
  const [formula, setFormula] = useState(initial.formula)
  const [ask, setAsk] = useState("")
  const [problem, setProblem] = useState<string | null>(null)
  const [working, setWorking] = useState(false)

  async function save() {
    setWorking(true)
    const found = await edit([{ op: "add_calc", source: source.key, name: name.trim(), formula }])
    setWorking(false)
    if (found) setProblem(found)
    else onDone()
  }
  async function fromWords() {
    setWorking(true)
    setProblem(null)
    try {
      const answer = await api.calcFromWords(dashboard.id, source.key, ask.trim(), dashboard.version, props.model)
      if (answer.usage?.calls) props.onSpent()
      if (answer.dashboard) {
        props.onDashboard(answer.dashboard, `Added “${answer.name}” = ${answer.formula}`)
        onDone()
      } else setProblem(answer.message)
    } catch (e) {
      setProblem((e as Error).message)
    } finally {
      setWorking(false)
    }
  }

  return (
    <div className="mini-form calc-form" aria-label="Calculated field">
      <span className="segmented" role="group" aria-label="How to write it">
        <button type="button" aria-pressed={words} onClick={() => setWords(true)}>
          <Icon name="sparkle" size={14} /> Describe it
        </button>
        <button type="button" aria-pressed={!words} onClick={() => setWords(false)}>
          <Icon name="formula" size={14} /> Formula
        </button>
      </span>
      {words ? (
        <form onSubmit={(e) => (e.preventDefault(), ask.trim() && fromWords())}>
          <textarea rows={2} aria-label="Describe the field" placeholder="profit as a share of sales" value={ask} maxLength={1000} onChange={(e) => setAsk(e.target.value)} />
          <span className="form-actions">
            <button type="submit" className="btn btn-primary small" disabled={working || !ask.trim()}>
              {working ? "Writing…" : "Write it for me"}
            </button>
            <button type="button" className="btn btn-quiet small" onClick={onDone}>
              Cancel
            </button>
          </span>
        </form>
      ) : (
        <form onSubmit={(e) => (e.preventDefault(), name.trim() && formula.trim() && save())}>
          <input aria-label="Field name" placeholder="Name, like Profit ratio" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} />
          <textarea rows={3} className="code" aria-label="Formula" placeholder="[Profit] / [Sales]" value={formula} maxLength={1000} onChange={(e) => setFormula(e.target.value)} spellCheck={false} />
          <p className="muted small">
            Fields in [brackets]. + − × ÷, IF … THEN … ELSE … END, ROUND, ZN, IFNULL, UPPER, LOWER, YEAR, MONTH, DAY, DATEDIFF.
          </p>
          <span className="form-actions">
            <button type="submit" className="btn btn-primary small" disabled={working || !name.trim() || !formula.trim()}>
              {initial.name ? "Save" : "Add field"}
            </button>
            <button type="button" className="btn btn-quiet small" onClick={onDone}>
              Cancel
            </button>
          </span>
        </form>
      )}
      {problem && (
        <p className="error small" role="alert">
          {problem}
        </p>
      )}
    </div>
  )
}

// ---- Rows ------------------------------------------------------------------------------------

const PAGE = 50

function Rows({ api, dashboardId, source, version }: { api: Api; dashboardId: string; source: Source; version: number }) {
  const [search, setSearch] = useState("")
  const [query, setQuery] = useState("")
  const [offset, setOffset] = useState(0)
  const [page, setPage] = useState<RowsPage>()
  const [error, setError] = useState<string>()
  useEffect(() => {
    let live = true
    setError(undefined)
    api.rows(dashboardId, source.key, query, offset, PAGE).then(
      (p) => live && setPage(p),
      (e: Error) => live && setError(e.message),
    )
    return () => {
      live = false
    }
  }, [api, dashboardId, source.key, query, offset, version])
  const labels = new Map(source.profile.columns.map((c) => [c.name, shown(c)]))
  return (
    <div className="rows-view">
      <form className="search" onSubmit={(e) => (e.preventDefault(), setOffset(0), setQuery(search))}>
        <Icon name="search" size={14} />
        <input type="search" placeholder="Search rows, then Enter" aria-label="Search rows" value={search} onChange={(e) => setSearch(e.target.value)} />
      </form>
      {error && (
        <p className="error small" role="alert">
          {error}
        </p>
      )}
      {page && (
        <>
          <p className="muted small">
            {page.total === 0
              ? "No rows match."
              : `Rows ${(page.offset + 1).toLocaleString("en-US")}–${Math.min(page.offset + page.rows.length, page.total).toLocaleString("en-US")} of ${page.total.toLocaleString("en-US")}`}
          </p>
          <div className="table-wrap rows-table">
            <table className="data-table">
              <thead>
                <tr>
                  {page.columns.map((c) => (
                    <th key={c} scope="col">
                      {labels.get(c) ?? c}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {page.rows.map((r, i) => (
                  <tr key={i}>
                    {r.map((v, j) => (
                      <td key={j} className={typeof v === "number" ? "num" : undefined}>
                        {v === null ? <span className="muted">Null</span> : formatValue(v)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <span className="btn-row">
            <button type="button" className="btn small" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>
              Previous
            </button>
            <button type="button" className="btn small" disabled={offset + PAGE >= page.total} onClick={() => setOffset(offset + PAGE)}>
              Next
            </button>
          </span>
        </>
      )}
    </div>
  )
}

// ---- Quality ---------------------------------------------------------------------------------

// What one click does about each problem: hide the field from the field lists and the AI's
// choices (a field setting, undoable); a chart that uses it keeps it.
const FIX: Record<string, string> = {
  empty: "Nothing to chart: hide it",
  constant: "One value only: hide it",
  sparse: "Mostly empty: hide it",
  unique: "Like an ID: hide it",
}

function Quality({ source, edit, busy }: { source: Source; edit?: Edit; busy: boolean }) {
  const profile = source.profile
  const rows = profile.row_count
  const problems = profile.columns.filter((c) => !c.hidden && health(c, rows) !== "ok")
  const [note, setNote] = useState<string | null>(null)
  const hide = async (cols: Column[]) =>
    edit && setNote(await edit(cols.map((c) => ({ op: "set_field_options", source: source.key, field: c.name, hidden: true }))))
  return (
    <div className="quality">
      <p className="muted small">{describeData(profile)}.</p>
      {problems.length === 0 && <p className="small">Every field is ready to chart.</p>}
      {edit && problems.length > 1 && (
        <button type="button" className="btn fix-all" disabled={busy} onClick={() => hide(problems)}>
          <Icon name="sparkle" size={14} /> Hide all {problems.length} fields with a problem
        </button>
      )}
      {note && <p className="notice error small" role="status">{note}</p>}
      <ul className="columns" aria-label="Fields with a problem">
        {problems.map((c) => {
          const h = health(c, rows)
          return (
            <li key={c.name} className={`column health-${h}`}>
              <div className="column-head">
                <FieldMark column={c} />
                <strong className="column-name">{shown(c)}</strong>
                <span className={`tag tag-${h}`}>{HEALTH_LABEL[h]}</span>
              </div>
              <div className="meter" role="img" aria-label={`${filledText(c, rows)} filled in`}>
                <span style={{ width: `${Math.max(percentFilled(c, rows), c.nulls < rows ? 1 : 0)}%` }} />
              </div>
              <div className="muted small">
                {TYPE_LABEL[c.type]} · {filledText(c, rows)} filled · {c.distinct.toLocaleString("en-US")} different
              </div>
              {edit && (
                <button type="button" className="btn btn-quiet small fix" disabled={busy} onClick={() => hide([c])}>
                  <Icon name="eye" size={13} /> {FIX[h] ?? "Hide it"}
                </button>
              )}
            </li>
          )
        })}
      </ul>
    </div>
  )
}

// ---- Cleaning (docs/spec.md section 4.5) ----------------------------------------------------

const FIX_LABEL: Record<CleanSuggestion["action"], string> = {
  trim: "Trim spaces",
  dates: "Read as dates",
  currency: "Read as numbers",
  fill: "Fill empty values",
  drop_empty: "Drop rows where it is empty",
  dedupe: "Remove repeated rows",
}

const METHOD_LABEL: Record<FillMethod, string> = { median: "the median", mode: "the most common value", value: "a value" }

const fixKey = (s: CleanSuggestion) => `${s.action}:${s.field ?? ""}`

/** What one fix changes, in words: "12 values", "3 rows". */
export function fixCount(s: CleanSuggestion): string {
  const rows = s.action === "dedupe" || s.action === "drop_empty"
  const word = rows ? "row" : s.action === "fill" ? "empty value" : "value"
  return `${s.count.toLocaleString("en-US")} ${word}${s.count === 1 ? "" : "s"}`
}

/** The picked fixes as the request sends them, in the order the list shows them. */
export function cleanActions(found: CleanSuggestion[], picked: Set<string>, methods: Record<string, FillMethod>, values: Record<string, string>): CleanAction[] {
  return found
    .filter((s) => picked.has(fixKey(s)))
    .map((s) => {
      const a: CleanAction = { action: s.action }
      if (s.field !== undefined) a.field = s.field
      if (s.action === "fill") {
        a.method = methods[fixKey(s)] ?? s.methods?.[0] ?? "mode"
        if (a.method === "value") a.value = values[fixKey(s)] ?? ""
      }
      return a
    })
}

type CleanProps = {
  api: Api
  dashboard: Dashboard
  source: Source
  editable: boolean
  busy: boolean
  onDashboard: (d: Dashboard, done?: string) => void
  onPick: (key: string) => void
}

function CleanFixes({ api, dashboard, source, editable, busy, onDashboard, onPick }: CleanProps) {
  const [found, setFound] = useState<CleanSuggestion[] | null>(null)
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const [methods, setMethods] = useState<Record<string, FillMethod>>({})
  const [values, setValues] = useState<Record<string, string>>({})
  const [loadError, setLoadError] = useState<string | null>(null)
  const { error, working, act } = useAction()
  useEffect(() => {
    let live = true
    setFound(null)
    setPicked(new Set())
    setLoadError(null)
    api
      .cleanSuggestions(dashboard.id, source.key)
      .then((s) => live && setFound(s))
      .catch((e) => live && setLoadError((e as Error).message))
    return () => {
      live = false
    }
  }, [api, dashboard.id, dashboard.version, source.key])
  if (loadError) return <p className="error small" role="alert">{loadError}</p>
  if (found === null) return <p className="muted small" role="status">Looking for fixes…</p>
  if (found.length === 0) return <p className="small clean-none">No fixes needed: no stray spaces, unread dates or amounts, empty values or repeated rows.</p>
  const toggle = (k: string) => setPicked((p) => (p.has(k) ? new Set([...p].filter((x) => x !== k)) : new Set([...p, k])))
  const apply = () =>
    act(async () => {
      const made = await api.clean(dashboard.id, source.key, cleanActions(found, picked, methods, values), dashboard.version)
      onPick(made.key)
      onDashboard(made.dashboard, `${made.changes.join(" ")} The dashboard now uses the cleaned copy; Undo goes back.`)
    })
  return (
    <section className="clean" aria-label="Fixes for this file">
      <h3 className="clean-head">
        Fixes <span className="count">{found.length}</span>
      </h3>
      <ul className="clean-list">
        {found.map((s) => {
          const k = fixKey(s)
          return (
            <li key={k} className="clean-item">
              <label className="check small">
                {editable && <input type="checkbox" checked={picked.has(k)} disabled={busy || working} onChange={() => toggle(k)} />}
                <span>
                  <strong>{FIX_LABEL[s.action]}</strong>
                  {s.field !== undefined && <> in {s.field}</>}
                  <span className="muted"> · {fixCount(s)}</span>
                </span>
              </label>
              {s.examples.length > 0 && <span className="muted small clean-examples">e.g. {s.examples.map((v) => `“${String(v)}”`).join(", ")}</span>}
              {editable && s.action === "fill" && picked.has(k) && (
                <span className="clean-method">
                  <Select aria-label={`Fill ${s.field} with`} value={methods[k] ?? s.methods?.[0] ?? "mode"} onChange={(e) => setMethods({ ...methods, [k]: e.target.value as FillMethod })}>
                    {(s.methods ?? ["mode", "value"]).map((m) => (
                      <option key={m} value={m}>
                        with {METHOD_LABEL[m]}
                      </option>
                    ))}
                  </Select>
                  {(methods[k] ?? s.methods?.[0]) === "value" && (
                    <input className="input small" aria-label={`Value for ${s.field}`} placeholder="Value" value={values[k] ?? ""} onChange={(e) => setValues({ ...values, [k]: e.target.value })} />
                  )}
                </span>
              )}
            </li>
          )
        })}
      </ul>
      {error && <p className="error small" role="alert">{error}</p>}
      {editable && (
        <button type="button" className="btn btn-primary small" disabled={busy || working || picked.size === 0} onClick={apply}>
          <Icon name="sparkle" size={14} /> {working ? "Cleaning…" : picked.size ? `Clean the file (${picked.size} fix${picked.size === 1 ? "" : "es"})` : "Pick fixes to apply"}
        </button>
      )}
      <p className="muted small">The file itself stays as it is: the dashboard moves to a cleaned copy, and Undo takes it back.</p>
    </section>
  )
}

// ---- Schema ----------------------------------------------------------------------------------

/** How two files could join: a column both have (by name), and which side has one row per
 * value ("one") or several ("many"). Read from the profiles: names and counts, no meaning. */
export type Join = { a: Source; b: Source; field: string; sides: [string, string] }

const side = (s: Source, field: string) => {
  const c = s.profile.columns.find((x) => x.name === field)
  return c && c.distinct === s.profile.row_count && c.nulls === 0 ? "1" : "many"
}

export function joinsOf(sources: Source[]): Join[] {
  const out: Join[] = []
  sources.forEach((a, i) =>
    sources.slice(i + 1).forEach((b) => {
      const names = new Set(b.profile.columns.filter((c) => !c.formula).map((c) => c.name))
      for (const c of a.profile.columns) if (!c.formula && names.has(c.name)) out.push({ a, b, field: c.name, sides: [side(a, c.name), side(b, c.name)] })
    }),
  )
  return out
}

type SchemaProps = {
  sources: Source[]
  onPick: (key: string) => void
  api: Api
  dashboard: Dashboard
  editable: boolean
  busy: boolean
  edit: Edit
  onLinked: (key: string, d: Dashboard) => void
}

/** "312 rows of orders.csv have no match in goals.csv" and the rest, from a check. */
export function MatchReport({ check, main, other }: { check: RelationshipCheck; main: string; other: string }) {
  return (
    <div className={`match-report${check.warnings.length ? " warn" : ""}`} role="status">
      <span className="schema-link">
        <span className="schema-card">{check.main_side}</span>
        <span className="small">
          {main} · {other}
        </span>
        <span className="schema-card">{check.other_side}</span>
      </span>
      <span className="small">
        Unmatched: {check.main_unmatched.toLocaleString("en-US")} of {check.main_rows.toLocaleString("en-US")} rows in {main},{" "}
        {check.other_unmatched.toLocaleString("en-US")} of {check.other_rows.toLocaleString("en-US")} in {other}.
      </span>
      {check.warnings.map((w) => (
        <span key={w} className="schema-warn small">
          {w}
        </span>
      ))}
      {check.warnings.length === 0 && <span className="small">Every row has a match, one row per key on the linked side.</span>}
    </div>
  )
}

function Schema({ sources, onPick, api, dashboard, editable, busy, edit, onLinked }: SchemaProps) {
  const joins = joinsOf(sources)
  const saved = dashboard.spec.relationships ?? []
  const [checks, setChecks] = useState<Record<string, RelationshipCheck | string>>({})
  const [adding, setAdding] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  const { error, working, act } = useAction()
  const name = (key: string) => sources.find((s) => s.key === key)?.file_name ?? key
  useEffect(() => {
    let live = true
    for (const r of dashboard.spec.relationships ?? [])
      api
        .checkRelationship(dashboard.id, r.main, r.other, r.on)
        .then((c) => live && setChecks((all) => ({ ...all, [r.id]: c })))
        .catch((e) => live && setChecks((all) => ({ ...all, [r.id]: (e as Error).message })))
    return () => {
      live = false
    }
  }, [api, dashboard.id, dashboard.version, dashboard.spec.relationships])
  return (
    <div className="schema">
      <ul className="schema-files" aria-label="Data files">
        {sources.map((s) => (
          <li key={s.key}>
            <button type="button" className="schema-file" onClick={() => onPick(s.key)} title="Show its fields">
              <Icon name="table" size={14} />
              <strong>{s.file_name}</strong>
              <span className="muted small">
                {s.row_count.toLocaleString("en-US")} rows · {s.profile.columns.length} fields
              </span>
            </button>
          </li>
        ))}
      </ul>
      {sources.length >= 2 && (
        <>
          <h3 className="schema-head">Relationships</h3>
          {saved.length === 0 && <p className="muted small">None saved yet. Relate two files to see how their rows match before you link them.</p>}
          <ul className="schema-rels" aria-label="Saved relationships">
            {saved.map((r) => {
              const c = checks[r.id]
              return (
                <li key={r.id} className="schema-rel">
                  <strong className="small">
                    {name(r.main)} ⟷ {name(r.other)}
                  </strong>
                  <span className="muted small">on {r.on.map(([a, b]) => (a === b ? a : `${a} = ${b}`)).join(", ")}</span>
                  {c === undefined ? (
                    <span className="muted small">Counting matches…</span>
                  ) : typeof c === "string" ? (
                    <span className="error small">{c}</span>
                  ) : (
                    <MatchReport check={c} main={name(r.main)} other={name(r.other)} />
                  )}
                  {editable && (
                    <span className="form-actions">
                      <button
                        type="button"
                        className="btn small"
                        disabled={busy || working}
                        title="A new data source: every row of the first file with the matching row's fields of the second"
                        onClick={() =>
                          act(async () => {
                            const made = await api.link(dashboard.id, r.main, r.other, r.on)
                            onLinked(made.key, made.dashboard)
                          })
                        }
                      >
                        Link files
                      </button>
                      <button type="button" className="btn btn-quiet small" disabled={busy || working} onClick={async () => setNote(await edit([{ op: "remove_relationship", id: r.id }]))}>
                        Remove
                      </button>
                    </span>
                  )}
                </li>
              )
            })}
          </ul>
          {(error || note) && <p className="error small" role="alert">{error ?? note}</p>}
          {editable &&
            (adding ? (
              <LinkForm
                sources={sources}
                main={sources[0].key}
                busy={busy}
                pickMain
                label="Save relationship"
                onCancel={() => setAdding(false)}
                onCheck={(other, on, main) => api.checkRelationship(dashboard.id, main, other, on)}
                onLink={async (other, on, main) => {
                  const problem = await edit([{ op: "add_relationship", relationship: { main, other, on } }])
                  if (problem) throw new Error(problem)
                  setAdding(false)
                }}
              />
            ) : (
              <button type="button" className="btn btn-quiet small" disabled={busy} onClick={() => setAdding(true)}>
                <Icon name="plus" size={14} /> Relate two files
              </button>
            ))}
        </>
      )}
      {sources.length < 2 ? (
        <p className="muted small">Add another data file to see how the files connect.</p>
      ) : joins.length === 0 ? (
        <p className="muted small">These files have no column in common, so Tableau keeps them as separate data sources. Each chart uses one file.</p>
      ) : (
        <>
          <h3 className="schema-head">Columns the files share</h3>
          <ul className="schema-joins" aria-label="Columns the files share">
            {joins.map((j) => (
              <li key={`${j.a.key}-${j.b.key}-${j.field}`}>
                <span className="schema-end">{j.a.file_name}</span>
                <span className="schema-link">
                  <span className="schema-card">{j.sides[0]}</span>
                  <span className="schema-key">{j.field}</span>
                  <span className="schema-card">{j.sides[1]}</span>
                </span>
                <span className="schema-end">{j.b.file_name}</span>
                {j.sides[0] === "many" && j.sides[1] === "many" && <span className="schema-warn small">Several rows on both sides: linking on it would count rows twice.</span>}
              </li>
            ))}
          </ul>
          <p className="muted small">"1" means one row per value in that file. Relate two files above to count the rows with no match.</p>
        </>
      )}
    </div>
  )
}
