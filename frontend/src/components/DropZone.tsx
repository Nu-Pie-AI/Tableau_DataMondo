// The empty state: drop or pick data files (the types ingest.py reads). The first makes the
// dashboard; each other one joins it as its own data source.

import { useRef, useState, type DragEvent } from "react"
import { Icon } from "./Icon"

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

export const MAX_FILES = 8

/** The files to upload, or the first problem: a wrong type, a file too large, too many. */
export function filesProblem(files: File[]): string | null {
  if (files.length > MAX_FILES) return `Drop at most ${MAX_FILES} files: a dashboard can use ${MAX_FILES} data files.`
  for (const f of files) {
    const found = fileProblem(f)
    if (found) return files.length > 1 ? `${f.name}: ${found}` : found
  }
  return null
}

export function DropZone({ busy, error, progress, onFiles }: { busy: boolean; error?: string; progress?: string; onFiles: (files: File[]) => void }) {
  const input = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)

  function take(list: FileList | null | undefined) {
    const files = Array.from(list ?? [])
    if (!files.length) return
    const found = filesProblem(files)
    setProblem(found)
    if (!found) onFiles(files)
  }

  function drop(event: DragEvent) {
    event.preventDefault()
    event.stopPropagation() // the upload screen also takes a file dropped anywhere on it
    setOver(false)
    take(event.dataTransfer.files)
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
          <span className="spinner" aria-hidden="true" />
          <div>
            <p>{progress ?? "Reading the file…"}</p>
            <p className="muted">Choosing charts…</p>
          </div>
        </div>
      ) : (
        <>
          <span className="drop-icon">
            <Icon name="upload" size={26} />
          </span>
          <div className="drop-text">
            <h2>Drop your data files</h2>
            <p className="muted">One file or several: each becomes a data source of the same dashboard. Drop them anywhere on this page.</p>
            <p className="muted small drop-types" aria-label="Accepted files">
              CSV, TSV / TXT, Excel, OpenDocument, JSON, Parquet · up to {MAX_MB}{"\u00a0"}MB
            </p>
          </div>
          <button type="button" className="btn btn-primary" onClick={() => input.current?.click()}>
            Choose files
          </button>
          <input ref={input} type="file" accept={ACCEPT} multiple hidden onChange={(e) => (take(e.target.files), (e.target.value = ""))} />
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
