// The empty state: drop or pick one data file (the types ingest.py reads).

import { useRef, useState, type DragEvent } from "react"

export const ACCEPT = ".csv,.tsv,.txt,.xlsx,.xlsm,.xlsb,.xls,.ods,.json,.jsonl,.ndjson,.parquet"
export const TYPES_MESSAGE =
  "Upload a data file: CSV or text (.csv, .tsv, .txt), Excel (.xlsx, .xlsm, .xlsb, .xls), OpenDocument (.ods), JSON (.json, .jsonl, .ndjson) or Parquet (.parquet)."
export const MAX_MB = 50

export function fileProblem(file: File): string | null {
  const name = file.name.toLowerCase()
  if (!ACCEPT.split(",").some((ext) => name.endsWith(ext))) return TYPES_MESSAGE
  if (file.size > MAX_MB * 1024 * 1024) return `The file is larger than ${MAX_MB} MB.`
  return null
}

export function DropZone({ busy, error, onFile }: { busy: boolean; error?: string; onFile: (file: File) => void }) {
  const input = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)

  function take(file: File | undefined) {
    if (!file) return
    const found = fileProblem(file)
    setProblem(found)
    if (!found) onFile(file)
  }

  function drop(event: DragEvent) {
    event.preventDefault()
    setOver(false)
    take(event.dataTransfer.files[0])
  }

  return (
    <div
      className={`dropzone${over ? " over" : ""}`}
      onDragOver={(e) => (e.preventDefault(), setOver(true))}
      onDragLeave={() => setOver(false)}
      onDrop={drop}
    >
      {busy ? (
        <div className="building" aria-live="polite">
          <p>Reading the file…</p>
          <p className="muted">Choosing charts…</p>
        </div>
      ) : (
        <>
          <h2>Drop a data file</h2>
          <p className="muted">
            CSV or text, Excel, OpenDocument, JSON or Parquet, up to {MAX_MB} MB. You get a dashboard right away.
          </p>
          <button type="button" className="btn btn-primary" onClick={() => input.current?.click()}>
            Choose a file
          </button>
          <input ref={input} type="file" accept={ACCEPT} hidden onChange={(e) => take(e.target.files?.[0])} />
        </>
      )}
      {(problem || error) && (
        <p className="error" role="alert">
          {problem ?? error}
        </p>
      )}
    </div>
  )
}
