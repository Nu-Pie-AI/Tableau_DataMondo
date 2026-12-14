// The AI tokens a dashboard used (docs/spec.md section 11): a total and the latest calls.

import { Icon } from "./Icon"
import { useEffect, useState } from "react"
import type { Api } from "../api"
import type { Usage, UsageReport } from "../types"
import { modelName } from "./ChatPanel"

/** 850, 1.2k, 12k, 1.3M: short enough for a button. */
export function formatTokens(n: number): string {
  if (n < 1000) return String(n)
  if (n < 10_000) return `${(n / 1000).toFixed(1).replace(/\.0$/, "")}k`
  if (n < 1_000_000) return `${Math.round(n / 1000)}k`
  return `${(n / 1_000_000).toFixed(1).replace(/\.0$/, "")}M`
}

/** One line for what an AI action used: "1.2k tokens · claude-haiku-5-5". */
export function describeUsage(usage: Usage | undefined): string | null {
  if (!usage || usage.calls === 0) return null
  const total = usage.input_tokens + usage.output_tokens
  const models = usage.models.map(modelName).join(", ")
  const tries = usage.calls > 1 ? ` · ${usage.calls} tries` : ""
  return `${formatTokens(total)} tokens${models ? ` · ${models}` : ""}${tries}`
}

const when = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : ""

export function UsagePanel({ api, dashboardId, tick, onClose }: { api: Pick<Api, "usage">; dashboardId: string; tick: number; onClose: () => void }) {
  const [report, setReport] = useState<UsageReport>()
  const [error, setError] = useState<string>()

  useEffect(() => {
    let live = true
    api.usage(dashboardId).then(
      (r) => live && setReport(r),
      (e: Error) => live && setError(e.message),
    )
    return () => {
      live = false
    }
  }, [api, dashboardId, tick])

  const total = report?.total
  return (
    <aside className="panel side-panel" aria-label="AI usage">
      <div className="pane-head panel-head">
        <h2>AI usage</h2>
        <button type="button" className="btn btn-quiet btn-icon" aria-label="Close" onClick={onClose}>
          <Icon name="close" />
        </button>
      </div>
      <p className="muted small">Tokens the AI used on this dashboard. DataMondo bills them to your organization.</p>
      {error && <p className="error small">{error}</p>}
      {total && (
        <dl className="usage-totals">
          <div>
            <dt>Total</dt>
            <dd>{formatTokens(total.input_tokens + total.output_tokens)}</dd>
          </div>
          <div>
            <dt>Sent</dt>
            <dd>{formatTokens(total.input_tokens)}</dd>
          </div>
          <div>
            <dt>Answered</dt>
            <dd>{formatTokens(total.output_tokens)}</dd>
          </div>
          <div>
            <dt>AI calls</dt>
            <dd>{total.calls}</dd>
          </div>
        </dl>
      )}
      {report && report.recent.length === 0 && <p className="muted small">No AI used yet. The chat, the first dashboard and the AI summary use it.</p>}
      {report && report.recent.length > 0 && (
        <ul className="usage-list" aria-label="Latest AI calls">
          {report.recent.map((r, i) => (
            <li key={i}>
              <span className="usage-step">
                {r.step}
                {!r.ok && <span className="muted"> · retried</span>}
              </span>
              <span className="usage-tokens">{formatTokens(r.input_tokens + r.output_tokens)}</span>
              <span className="muted small usage-meta">
                {modelName(r.model)} · {when(r.created_at)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </aside>
  )
}
