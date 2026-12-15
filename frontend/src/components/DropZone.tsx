// Which data files can be uploaded (the types ingest.py reads), checked before sending. The
// start page's box (Home.tsx) and the Data pane use these.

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
