// Key findings: what stands out in each chart, read from its numbers on the server, and an
// AI summary on request that may only repeat those numbers (docs/spec.md sections 5.4, 7.3).

import { Icon } from "./Icon"
import { describeUsage } from "./UsagePanel"
import { useEffect, useState } from "react"
import type { Api } from "../api"
import type { Finding } from "../types"

type Props = {
  api: Api
  dashboardId: string
  version: number
  model?: string | null
  /** Clicking a finding points at its chart. */
  onPick?: (chartId: string) => void
  /** Called after the AI summary used tokens. */
  onSpent?: () => void
}

export function Findings({ api, dashboardId, version, model, onPick, onSpent }: Props) {
  const [items, setItems] = useState<Finding[]>()
  const [open, setOpen] = useState(true)
  const [summary, setSummary] = useState<string | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const [spent, setSpent] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let live = true
    setSummary(null)
    setNote(null)
    api.findings(dashboardId).then(
      (r) => live && setItems(r.findings),
      () => live && setItems([]),
    )
    return () => {
      live = false
    }
  }, [api, dashboardId, version])

  async function summarize() {
    setBusy(true)
    try {
      const r = await api.summary(dashboardId, model)
      setItems(r.findings)
      setSummary(r.summary)
      setNote(r.message)
      setSpent(describeUsage(r.usage))
      if (r.usage?.calls) onSpent?.()
    } catch (e) {
      setNote((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  if (!items || items.length === 0) return null
  return (
    <section className="findings" aria-label="Key findings">
      <div className="findings-head">
        <h2 className="findings-title">
          <Icon name="sparkle" size={16} /> Key findings <span className="count">{items.length}</span>
        </h2>
        <span className="findings-actions">
          {open && (
            <button type="button" className="btn btn-quiet" disabled={busy} onClick={summarize}>
              {busy ? "Summarizing…" : summary ? "Summarize again" : "AI summary"}
            </button>
          )}
          <button type="button" className="btn btn-quiet findings-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
            {open ? "Collapse" : "Show"} <Icon name="chevron" size={14} />
          </button>
        </span>
      </div>
      {open && summary && (
        <p className="summary">
          {summary}
          {spent && <span className="summary-meta">{spent}</span>}
        </p>
      )}
      {open && note && <p className="muted small">{note}</p>}
      {open && (
        <ul className="finding-list">
          {items.map((f, i) => (
            <li key={i}>
              {onPick ? (
                <button type="button" className="finding" onClick={() => onPick(f.chart_id)}>
                  {f.text}
                </button>
              ) : (
                <span className="finding">{f.text}</span>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
