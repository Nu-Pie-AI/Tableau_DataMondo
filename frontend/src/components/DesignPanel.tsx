// Design (docs/spec.md section 5.6): the dashboard's layout and theme, and the organization's
// saved designs. Each choice is an edit (undoable); the workbook carries the same layout and
// colors (backend/tests/test_design.py checks they match).

import { useEffect, useState } from "react"
import type { Api } from "../api"
import { pageList } from "../logic"
import { LAYOUTS, THEMES, paletteOf, type Box, type Dashboard, type DesignTemplate, type LayoutName, type Op, type Story, type Theme, type ThemeName } from "../types"
import { Icon } from "./Icon"

type Props = {
  api: Pick<Api, "templates" | "saveTemplate" | "deleteTemplate">
  dashboard: Dashboard
  busy: boolean
  onOps: (ops: Op[]) => void
  onClose: () => void
}

/** Brand colors from what the person typed: hex colors, in order, at most 10. */
export function brandColors(text: string): string[] {
  return (text.match(/#?[0-9a-fA-F]{6}\b/g) ?? []).map((c) => `#${c.replace("#", "").toLowerCase()}`).slice(0, 10)
}

/** A small picture of a layout: its boxes on a 12-column grid. */
export function LayoutGlyph({ boxes }: { boxes: Box[] }) {
  const rows = Math.max(1, ...boxes.map((b) => b.row + b.h))
  return (
    <svg className="layout-glyph" viewBox={`0 0 12 ${rows}`} preserveAspectRatio="none" aria-hidden="true">
      {boxes.map((b, i) => (
        <rect key={i} x={b.col + 0.15} y={b.row + 0.15} width={b.w - 0.3} height={b.h - 0.3} rx={0.3} className={b.kind === "kpi" ? "kpi" : undefined} />
      ))}
    </svg>
  )
}

// What each built-in layout looks like with 3 numbers and a few charts (layouts.py arrange).
const kpi = (col: number, row: number, w: number): Box => ({ kind: "kpi", col, row, w, h: 2 })
const box = (col: number, row: number, w: number, h: number): Box => ({ kind: "chart", col, row, w, h })
const kpiRow = [kpi(0, 0, 4), kpi(4, 0, 4), kpi(8, 0, 4)]
export const LAYOUT_BOXES: Record<LayoutName, Box[]> = {
  kpi_grid: [...kpiRow, box(0, 2, 6, 4), box(6, 2, 6, 4), box(0, 6, 6, 4), box(6, 6, 6, 4)],
  hero: [...kpiRow, box(0, 2, 8, 6), box(8, 2, 4, 3), box(8, 5, 4, 3)],
  kpi_side: [kpi(0, 0, 3), kpi(0, 2, 3), kpi(0, 4, 3), box(3, 0, 9, 4), box(3, 4, 9, 4)],
  report: [...kpiRow, box(0, 2, 12, 4), box(0, 6, 12, 4)],
  executive: [kpi(0, 0, 3), kpi(3, 0, 3), kpi(6, 0, 3), kpi(9, 0, 3), box(0, 2, 4, 4), box(4, 2, 4, 4), box(8, 2, 4, 4), box(0, 6, 4, 4), box(4, 6, 4, 4), box(8, 6, 4, 4)],
}

export function DesignPanel({ api, dashboard, busy, onOps, onClose }: Props) {
  const theme = dashboard.spec.theme
  const editable = dashboard.access.edit
  const [templates, setTemplates] = useState<DesignTemplate[]>()
  const [brand, setBrand] = useState(theme.palette === "custom" ? (theme.colors ?? []).join(", ") : "")
  const [name, setName] = useState("")
  const [note, setNote] = useState<string>()

  useEffect(() => {
    api.templates().then(setTemplates, () => setTemplates([]))
  }, [api])

  const setTheme = (change: Partial<Theme>) => {
    const next: Theme = { ...theme, colors: theme.colors ?? [], background: theme.background ?? "light", ...change } // keeps the page and card look
    if (next.palette !== "custom") next.colors = []
    onOps([{ op: "set_theme", theme: next }])
  }
  const colors = brandColors(brand)

  async function save() {
    try {
      const saved = await api.saveTemplate(dashboard.id, name)
      setTemplates((t) => [saved, ...(t ?? [])])
      setName("")
      setNote(`Saved "${saved.name}" for everyone in your organization.`)
    } catch (e) {
      setNote((e as Error).message)
    }
  }

  async function remove(t: DesignTemplate) {
    try {
      await api.deleteTemplate(t.id)
      setTemplates((all) => (all ?? []).filter((x) => x.id !== t.id))
    } catch (e) {
      setNote((e as Error).message)
    }
  }

  return (
    <aside className="panel side-panel design-panel" aria-label="Design">
      <div className="pane-head panel-head">
        <h2>Design</h2>
        <button type="button" className="btn btn-quiet btn-icon" aria-label="Close" onClick={onClose}>
          <Icon name="close" />
        </button>
      </div>
      <p className="muted small">The Tableau workbook gets the same layout and colors.</p>

      <section aria-labelledby="design-layout">
        <h3 id="design-layout">Layout</h3>
        <div className="layout-picks">
          {(Object.keys(LAYOUTS) as LayoutName[]).map((key) => (
            <button key={key} type="button" className="layout-pick" disabled={busy || !editable} onClick={() => onOps([{ op: "set_layout", layout: key }])}>
              <LayoutGlyph boxes={LAYOUT_BOXES[key]} />
              <span>{LAYOUTS[key]}</span>
            </button>
          ))}
        </div>
      </section>

      <section aria-labelledby="design-theme">
        <h3 id="design-theme">Colors</h3>
        <div className="theme-picks">
          {(Object.keys(THEMES) as ThemeName[]).map((key) => (
            <button key={key} type="button" className="theme-pick" aria-pressed={theme.palette === key} disabled={busy || !editable} onClick={() => setTheme({ palette: key })}>
              <span className="swatches" aria-hidden="true">
                {THEMES[key].colors.slice(0, 5).map((c) => (
                  <span key={c} style={{ background: c }} />
                ))}
              </span>
              {THEMES[key].label}
            </button>
          ))}
        </div>
        {editable && (
          <div className="brand-colors">
            <label className="small" htmlFor="brand-colors">
              Brand colors (2 to 10 hex colors)
            </label>
            <div className="brand-row">
              <input id="brand-colors" value={brand} placeholder="#0b5394, #f1c232, #6aa84f" onChange={(e) => setBrand(e.target.value)} />
              <button type="button" className="btn" disabled={busy || colors.length < 2} onClick={() => setTheme({ palette: "custom", colors })}>
                Apply
              </button>
            </div>
            {colors.length > 0 && (
              <span className="swatches" aria-label={`${colors.length} colors`}>
                {colors.map((c, i) => (
                  <span key={`${c}-${i}`} style={{ background: c }} />
                ))}
              </span>
            )}
          </div>
        )}
        <div className="design-row">
          <span className="small">Surface</span>
          <div className="segmented" role="group" aria-label="Background">
            {(["light", "dark"] as const).map((b) => (
              <button key={b} type="button" aria-pressed={(theme.background ?? "light") === b} disabled={busy || !editable} onClick={() => setTheme({ background: b })}>
                {b === "light" ? "Light" : "Dark"}
              </button>
            ))}
          </div>
        </div>
        <div className="design-row">
          <span className="small">Title size</span>
          <div className="segmented" role="group" aria-label="Title size">
            {(["small", "normal", "large"] as const).map((s) => (
              <button key={s} type="button" title={s[0].toUpperCase() + s.slice(1)} aria-label={`${s[0].toUpperCase() + s.slice(1)} titles`} aria-pressed={theme.font_size === s} disabled={busy || !editable} onClick={() => setTheme({ font_size: s })}>
                {s === "small" ? "S" : s === "normal" ? "M" : "L"}
              </button>
            ))}
          </div>
        </div>
      </section>

      <section aria-labelledby="design-ready">
        <h3 id="design-ready">Ready-made designs</h3>
        <ul className="saved-designs">
          {templates?.filter((t) => t.built_in).map((t) => (
            <li key={t.id}>
              <LayoutGlyph boxes={t.boxes} />
              <span className="saved-name">
                {t.name}
                <span className="swatches" aria-hidden="true">
                  {paletteOf(t.theme).slice(0, 5).map((c, i) => (
                    <span key={`${c}-${i}`} style={{ background: c }} />
                  ))}
                </span>
                {t.description && <span className="muted small saved-about">{t.description}</span>}
              </span>
              {editable && (
                <button type="button" className="btn btn-quiet small" disabled={busy} onClick={() => onOps([{ op: "set_layout", boxes: t.boxes }, { op: "set_theme", theme: t.theme }])}>
                  Use
                </button>
              )}
            </li>
          ))}
        </ul>
      </section>

      <section aria-labelledby="design-saved">
        <h3 id="design-saved">Your organization's designs</h3>
        {!templates && <p className="muted small">Loading…</p>}
        {templates?.filter((t) => !t.built_in).length === 0 && <p className="muted small">None yet. Save this dashboard's design to reuse it.</p>}
        <ul className="saved-designs">
          {templates?.filter((t) => !t.built_in).map((t) => (
            <li key={t.id}>
              <LayoutGlyph boxes={t.boxes} />
              <span className="saved-name">
                {t.name}
                <span className="swatches" aria-hidden="true">
                  {paletteOf(t.theme).slice(0, 5).map((c, i) => (
                    <span key={`${c}-${i}`} style={{ background: c }} />
                  ))}
                </span>
              </span>
              {editable && (
                <button type="button" className="btn btn-quiet small" disabled={busy} onClick={() => onOps([{ op: "set_layout", boxes: t.boxes }, { op: "set_theme", theme: t.theme }])}>
                  Use
                </button>
              )}
              {t.can_delete && (
                <button type="button" className="btn btn-quiet btn-icon" aria-label={`Delete ${t.name}`} onClick={() => remove(t)}>
                  <Icon name="close" size={14} />
                </button>
              )}
            </li>
          ))}
        </ul>
        <div className="save-design">
          <input aria-label="Name for this design" value={name} maxLength={80} placeholder="Name, e.g. Board pack" onChange={(e) => setName(e.target.value)} />
          <button type="button" className="btn btn-primary" disabled={!name.trim()} onClick={save}>
            <Icon name="plus" size={14} /> Save this design as a template
          </button>
        </div>
        {note && (
          <p className="muted small" role="status">
            {note}
          </p>
        )}
      </section>

      <StoryEditor dashboard={dashboard} editable={editable} busy={busy} onOps={onOps} />
    </aside>
  )
}

/** The workbook's story (docs/spec.md section 5.8): a story tab in Tableau with one point per
 * page, each with its caption. Saved as one edit; "No story" takes it off. */
function StoryEditor({ dashboard, editable, busy, onOps }: { dashboard: Dashboard; editable: boolean; busy: boolean; onOps: (ops: Op[]) => void }) {
  const pages = pageList(dashboard.spec)
  const current = dashboard.spec.story ?? null
  const [title, setTitle] = useState(current?.title ?? `${dashboard.spec.title} story`)
  const [captions, setCaptions] = useState<Record<string, string>>(() => Object.fromEntries((current?.points ?? []).map((p) => [p.page, p.caption])))
  useEffect(() => {
    setTitle(current?.title ?? `${dashboard.spec.title} story`)
    setCaptions(Object.fromEntries((current?.points ?? []).map((p) => [p.page, p.caption])))
  }, [current, dashboard.spec.title])
  const points = pages.filter((p) => (captions[p.id] ?? "").trim()).map((p) => ({ page: p.id, caption: captions[p.id].trim() }))
  const story: Story = { title: title.trim(), points }
  const ready = story.title.length > 0 && points.length > 0
  return (
    <section aria-labelledby="design-story">
      <h3 id="design-story">Story</h3>
      <p className="muted small">A story tab in the Tableau workbook: one point per page, with what it shows. Pages with no caption are left out.</p>
      <label className="menu-row">
        <span>Story title</span>
        <input value={title} maxLength={80} disabled={!editable || busy} onChange={(e) => setTitle(e.target.value)} />
      </label>
      {pages.map((p) => (
        <label key={p.id} className="menu-row">
          <span>{p.name}</span>
          <input value={captions[p.id] ?? ""} maxLength={120} placeholder="What this page shows" disabled={!editable || busy} onChange={(e) => setCaptions({ ...captions, [p.id]: e.target.value })} />
        </label>
      ))}
      {editable && (
        <span className="form-actions">
          <button type="button" className="btn btn-primary small" disabled={busy || !ready} onClick={() => onOps([{ op: "set_story", story }])}>
            {current ? "Update story" : "Add story"}
          </button>
          {current && (
            <button type="button" className="btn btn-quiet small" disabled={busy} onClick={() => onOps([{ op: "set_story", story: null }])}>
              No story
            </button>
          )}
        </span>
      )}
    </section>
  )
}
