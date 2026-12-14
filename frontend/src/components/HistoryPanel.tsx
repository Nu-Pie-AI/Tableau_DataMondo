// A dashboard's history (docs/spec.md section 11): every version, who made it (names from
// DataMondo), when and how. The owner can bring an older version back as the newest.

import { Icon } from "./Icon"
import { useEffect, useState } from "react"
import type { Api } from "../api"
import { describeSource } from "../logic"
import type { Dashboard, Version } from "../types"

type Props = {
  api: Pick<Api, "versions">
  dashboard: Dashboard
  busy: boolean
  onRestore: (version: number) => void
  onClose: () => void
}

export function when(iso: string, now = new Date()): string {
  const date = new Date(iso)
  const sameDay = date.toDateString() === now.toDateString()
  const time = date.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })
  if (sameDay) return `Today ${time}`
  return `${date.toLocaleDateString("en-GB", { day: "numeric", month: "short" })} ${time}`
}

export function HistoryPanel({ api, dashboard, busy, onRestore, onClose }: Props) {
  const [versions, setVersions] = useState<Version[]>()
  const [error, setError] = useState<string>()

  // Reloads after every change, so a restore or an edit shows up at once.
  useEffect(() => {
    let live = true
    api.versions(dashboard.id).then(
      (v) => live && (setVersions(v), setError(undefined)),
      (e: Error) => live && setError(e.message),
    )
    return () => {
      live = false
    }
  }, [api, dashboard.id, dashboard.version, dashboard.latest_version])

  return (
    <aside className="panel side-panel" aria-label="History">
      <div className="pane-head panel-head">
        <h2>History</h2>
        <button type="button" className="btn btn-quiet btn-icon" aria-label="Close" onClick={onClose}>
          <Icon name="close" />
        </button>
      </div>
      {error && (
        <p className="error small" role="alert">
          {error}
        </p>
      )}
      {!versions && !error && <p className="muted small">Loading…</p>}
      {versions && (
        <ol className="history" aria-label="Versions">
          {versions.map((v) => (
            <li key={v.version} className={v.current ? "current" : undefined}>
              <div>
                <strong>{describeSource(v.source)}</strong>
                <span className="muted small">
                  {" "}
                  · {v.by?.name ?? "DataMondo"} · <time dateTime={v.created_at}>{when(v.created_at)}</time>
                </span>
              </div>
              <div className="muted small">
                {v.title} · {v.charts} {v.charts === 1 ? "chart" : "charts"}
                {v.current && " · showing now"}
              </div>
              {dashboard.access.edit && !v.current && (
                <button type="button" className="btn btn-quiet small" disabled={busy} onClick={() => onRestore(v.version)}>
                  Restore this version
                </button>
              )}
            </li>
          ))}
        </ol>
      )}
    </aside>
  )
}
