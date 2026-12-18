// The agent's API, on top of the agent kit's client (docs/spec.md section 4).
//
// The kit's client keeps only an error's code and reads every answer as JSON. The backend's error messages are written for the
// person ("Write between 10 and 2000 characters."), so `capturingFetch` keeps the error body of
// each failed call for `call` to read. It also keeps the workbook a download answers (a zip, not
// JSON) and hands the kit an empty JSON answer in its place.

import { AgentApiError, type AgentApi, type Method } from "@datamondo/agent-kit"
import type { ChartData, ChatMessage, CleanAction, CleanSuggestion, Dashboard, DashboardSummary, Design, DesignTemplate, Explanation, Finding, Me, Member, Op, RelationshipCheck, RowsPage, Summary, Usage, UsageReport, Version } from "./types"

export const SLUG = "tableau-builder"
const PREFIX = `/api/v1/agents/${SLUG}`

type ErrorBody = { error?: { code?: string; message?: string } }
type Fetch = (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>

export const WORKBOOK_TYPE = "application/vnd.tableau.packaged-workbook"

/** A fetch that remembers the JSON body of every failed call, by method and path. */
export function capturingFetch(inner: Fetch = globalThis.fetch.bind(globalThis)) {
  const failures = new Map<string, ErrorBody>()
  let workbook: { blob: Blob; header: string | null } | undefined
  const key = (method: string, url: string) => {
    const address = new URL(url, "http://local")
    const at = address.pathname.indexOf(PREFIX)
    return `${method.toUpperCase()} ${at >= 0 ? address.pathname.slice(at + PREFIX.length) : address.pathname}${address.search}`
  }

  const wrapped = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const response = await inner(input, init)
    if (response.ok && response.headers.get("content-type")?.startsWith(WORKBOOK_TYPE)) {
      workbook = { blob: await response.blob(), header: response.headers.get("content-disposition") }
      return new Response("{}", { status: 200, headers: { "content-type": "application/json" } })
    }
    if (!response.ok && response.headers.get("content-type")?.includes("json")) {
      const body = await response.clone().json().catch(() => undefined)
      if (body && typeof body === "object") failures.set(key(init?.method ?? "GET", String(input)), body as ErrorBody)
    }
    return response
  }) as typeof fetch

  return {
    fetch: wrapped,
    /** The error body of the last failed call to this method and path, removed once read. */
    take(method: string, path: string): ErrorBody | undefined {
      const found = failures.get(key(method, `${PREFIX}${path}`))
      failures.delete(key(method, `${PREFIX}${path}`))
      return found
    },
    /** The workbook the last download answered, removed once read. */
    takeWorkbook() {
      const found = workbook
      workbook = undefined
      return found
    },
  }
}

/** The same file name rule as the server's `safe_stem`: works on Windows, macOS and in a zip. */
export function safeStem(text: string): string {
  // eslint-disable-next-line no-control-regex
  const stem = text.replace(/[<>:"/\\|?*\x00-\x1f]+/g, " ").split(/\s+/).join(" ").replace(/^[ .]+|[ .]+$/g, "").slice(0, 80)
  return stem || "Dashboard"
}

/** The file name in a Content-Disposition header (RFC 5987 `filename*` first). DataMondo's
 * gateway drops that header, so without it the name comes from the dashboard's title. */
export function fileName(header: string | null, title = "Dashboard"): string {
  const star = header?.match(/filename\*=utf-8''([^;]+)/i)
  if (star) return decodeURIComponent(star[1])
  const plain = header?.match(/filename="?([^";]+)"?/i)
  return plain?.[1] ?? `${safeStem(title)}.twbx`
}

/** An error to show: the server's own message when it sent one, otherwise a plain one. */
export class AgentError extends Error {
  constructor(
    message: string,
    readonly code: string | undefined,
    readonly status: number | undefined,
  ) {
    super(message)
    this.name = "AgentError"
  }
}

const PLAIN: Partial<Record<string, string>> = {
  "signed-out": "Your DataMondo session has ended. Reload the page to sign in again.",
  unauthenticated: "Your DataMondo session has ended. Reload the page to sign in again.",
  "pass-refused": "DataMondo didn't let Tableau Builder open here. Reload the page, or ask an admin to turn it on.",
  network: "Tableau Builder couldn't be reached. Check your connection and try again.",
  timeout: "Tableau Builder took too long to answer. Try again.",
  "rate-limit": "Too many requests at once. Wait a moment and try again.",
  provider: "Tableau Builder isn't answering just now. Try again in a moment.",
  "insufficient-credits": "Your organization has run out of AI credits. Ask an admin to add more.",
  forbidden: "You don't have access to this.",
}

/** DataMondo refused the request for its size before it reached the agent. */
export const TOO_LARGE_FOR_DATAMONDO =
  "DataMondo didn't pass this request on: it was too large. Try again; if it keeps happening, tell your admin."

const TEXT_FILE = /\.(csv|tsv|txt|json|jsonl|ndjson)$/i

/** Text files go compressed (gzip), often 5 to 10 times smaller, so larger files fit through
 * DataMondo. Other types are already compressed (Excel, Parquet) or sent as they are. */
export async function packFile(file: File): Promise<{ body: Blob; encoding: string | null }> {
  if (!TEXT_FILE.test(file.name) || typeof CompressionStream === "undefined" || file.size < 64 * 1024)
    return { body: file, encoding: null }
  try {
    const body = await new Response(file.stream().pipeThrough(new CompressionStream("gzip"))).blob()
    return body.size < file.size ? { body, encoding: "gzip" } : { body: file, encoding: null }
  } catch {
    return { body: file, encoding: null }
  }
}

/** When DataMondo refuses a whole file for its size, it goes again as numbered pieces of this
 * size, each well under any limit DataMondo sets. */
export const PIECE = 512 * 1024

/** The pieces of a body, in order. */
export function piecesOf(body: Blob, size = PIECE): Blob[] {
  const out: Blob[] = []
  for (let at = 0; at < body.size; at += size) out.push(body.slice(at, at + size))
  return out
}

export function toAgentError(error: unknown, body?: ErrorBody): AgentError {
  if (error instanceof AgentError) return error
  const kit = error instanceof AgentApiError ? error : undefined
  // Our own size message has its code; a 413 without it is DataMondo's limit.
  if (kit?.status === 413 && body?.error?.code !== "file_too_large")
    return new AgentError(TOO_LARGE_FOR_DATAMONDO, "too_large_for_datamondo", 413)
  const message = body?.error?.message ?? (kit && PLAIN[kit.kind]) ?? "Something went wrong. Try again."
  return new AgentError(message, body?.error?.code ?? kit?.code, kit?.status)
}

type Capture = Pick<ReturnType<typeof capturingFetch>, "take" | "takeWorkbook">

export function createApi(api: AgentApi, failures: Capture) {
  async function call<T>(method: Method, path: string, body?: unknown): Promise<T> {
    try {
      return await api.request<T>({ method, path, body, decode: (value) => value as T })
    } catch (error) {
      throw toAgentError(error, failures.take(method, path))
    }
  }

  const dash = (id: string) => `/dashboards/${encodeURIComponent(id)}`

  type One = { dashboard: Dashboard }

  /** Sends a file to ``path`` with ``fields``: whole when DataMondo lets it through (its size
   * limit for this agent is meant to be 52 MB), else as an upload in pieces it does let through,
   * named by the final request. onProgress gets the share of pieces sent, 0 to 1. */
  async function sendFile<T>(path: string, file: File, fields: Record<string, string | null | undefined>, onProgress?: (done: number) => void): Promise<T> {
    const { body, encoding } = await packFile(file)
    const form = (put: (f: FormData) => void) => {
      const f = new FormData()
      put(f)
      if (encoding) f.set("encoding", encoding)
      for (const [k, v] of Object.entries(fields)) if (v) f.set(k, v)
      return f
    }
    try {
      return await call<T>("POST", path, form((f) => f.set("file", body, file.name)))
    } catch (e) {
      if ((e as AgentError).code !== "too_large_for_datamondo" || body.size <= PIECE) throw e
    }
    const { upload_id } = await call<{ upload_id: string }>("POST", "/uploads")
    const parts = piecesOf(body)
    for (const [index, part] of parts.entries()) {
      const piece = new FormData()
      piece.set("index", String(index))
      piece.set("piece", part, "piece")
      await call<unknown>("POST", `/uploads/${upload_id}/pieces`, piece)
      onProgress?.((index + 1) / parts.length)
    }
    return call<T>("POST", path, form((f) => (f.set("upload_id", upload_id), f.set("file_name", file.name))))
  }

  return {
    me: () => call<Me>("GET", "/me"),
    /** The AI models the organization enabled in DataMondo. */
    models: () => call<{ models: { id: string }[] }>("GET", "/models").then((r) => r.models.map((m) => m.id)),
    /** A new dashboard from a file; ``ask``, the person's description, shapes it. */
    upload: (file: File, sheet?: string, model?: string | null, onProgress?: (done: number) => void, ask?: string, design?: Design) =>
      sendFile<{ dashboard: Dashboard }>("/datasets", file, { sheet, model, ask, design: design ? JSON.stringify(design) : undefined }, onProgress).then((r) => r.dashboard),
    /** Another data file for the dashboard, as its own data source; adds a few charts of it. */
    addFile: (id: string, file: File, base: number, onProgress?: (done: number) => void) =>
      sendFile<One>(`${dash(id)}/files`, file, { base_version: String(base) }, onProgress).then((r) => r.dashboard),
    /** The same, with the server's note when the AI couldn't check the file's id fields. */
    addFileNoting: (id: string, file: File, base: number) =>
      sendFile<One & { notice?: string }>(`${dash(id)}/files`, file, { base_version: String(base) }),
    removeFile: (id: string, key: string) =>
      call<One>("DELETE", `${dash(id)}/files/${encodeURIComponent(key)}`).then((r) => r.dashboard),
    dashboards: () => call<{ dashboards: DashboardSummary[] }>("GET", "/dashboards").then((r) => r.dashboards),
    dashboard: (id: string) => call<One>("GET", dash(id)).then((r) => r.dashboard),
    data: (id: string) => call<{ version: number; charts: ChartData }>("GET", `${dash(id)}/data`),
    findings: (id: string) =>
      call<{ version: number; findings: Finding[] }>("GET", `${dash(id)}/findings`),
    /** The AI tokens this dashboard used: totals and the latest calls (owner and admins). */
    usage: (id: string) => call<UsageReport>("GET", `${dash(id)}/usage`),
    summary: (id: string, model?: string | null) => call<Summary>("POST", `${dash(id)}/summary`, { model: model ?? null }),
    edit: (id: string, ops: Op[], base: number) =>
      call<One>("POST", `${dash(id)}/ops`, { ops, base_version: base }).then((r) => r.dashboard),
    chat: (id: string, message: string, chartId: string | null, base: number, model?: string | null) =>
      call<{ reply: string; changed: boolean; dashboard: Dashboard; usage?: Usage }>("POST", `${dash(id)}/chat`, {
        message,
        chart_id: chartId,
        base_version: base,
        ...(model ? { model } : {}),
      }),
    chatHistory: (id: string) => call<{ messages: ChatMessage[] }>("GET", `${dash(id)}/chat`).then((r) => r.messages),
    undo: (id: string) => call<One>("POST", `${dash(id)}/undo`).then((r) => r.dashboard),
    redo: (id: string) => call<One>("POST", `${dash(id)}/redo`).then((r) => r.dashboard),
    async exportWorkbook(id: string, title?: string) {
      await call<unknown>("POST", `${dash(id)}/export`)
      const file = failures.takeWorkbook()
      if (!file) throw new AgentError("The download didn't arrive. Try again.", "export_missing", undefined)
      return { blob: file.blob, name: fileName(file.header, title) }
    },
    remove: (id: string) => call<null>("DELETE", dash(id)),
    /** Layouts and themes saved for the organization (docs/spec.md section 5.6). */
    templates: () => call<{ templates: DesignTemplate[] }>("GET", "/templates").then((r) => r.templates),
    saveTemplate: (dashboardId: string, name: string) =>
      call<{ template: DesignTemplate }>("POST", "/templates", { name, dashboard_id: dashboardId }).then((r) => r.template),
    deleteTemplate: (id: string) => call<void>("DELETE", `/templates/${encodeURIComponent(id)}`),
    versions: (id: string) => call<{ versions: Version[] }>("GET", `${dash(id)}/versions`).then((r) => r.versions),
    restore: (id: string, version: number, base: number) =>
      call<One>("POST", `${dash(id)}/restore`, { version, base_version: base }).then((r) => r.dashboard),
    copy: (id: string) => call<One>("POST", `${dash(id)}/copy`).then((r) => r.dashboard),
    /** Colleagues from DataMondo's member directory, for the share picker. */
    explain: (id: string, chartId: string, model?: string | null) =>
      call<Explanation>("POST", `${dash(id)}/charts/${encodeURIComponent(chartId)}/explain`, { model: model ?? null }),
    rows: (id: string, key: string, search = "", offset = 0, limit = 50) =>
      call<RowsPage>(
        "GET",
        `${dash(id)}/files/${encodeURIComponent(key)}/rows?search=${encodeURIComponent(search)}&offset=${offset}&limit=${limit}`,
      ),
    calcFromWords: (id: string, source: string, message: string, base: number, model?: string | null) =>
      call<{ dashboard: Dashboard | null; name?: string; formula?: string; message: string | null; usage: Usage | null }>(
        "POST",
        `${dash(id)}/calcs/from-words`,
        { source, message, base_version: base, model: model ?? null },
      ),
    link: (id: string, main: string, other: string, on: [string, string][]) =>
      call<{ key: string; dashboard: Dashboard }>("POST", `${dash(id)}/files/link`, { main, other, on }),
    stack: (id: string, keys: string[]) =>
      call<{ key: string; dashboard: Dashboard }>("POST", `${dash(id)}/files/stack`, { keys }),
    cleanSuggestions: (id: string, key: string) =>
      call<{ key: string; suggestions: CleanSuggestion[] }>("GET", `${dash(id)}/files/${key}/clean`).then((r) => r.suggestions),
    clean: (id: string, key: string, actions: CleanAction[], base: number) =>
      call<{ key: string; changes: string[]; dashboard: Dashboard }>("POST", `${dash(id)}/files/${key}/clean`, { actions, base_version: base }),
    checkRelationship: (id: string, main: string, other: string, on: [string, string][]) =>
      call<RelationshipCheck>("POST", `${dash(id)}/relationships/check`, { main, other, on }),
    members: (search: string) =>
      call<{ members: Member[] }>("GET", `/members?search=${encodeURIComponent(search)}`).then((r) => r.members),
    share: (id: string, org: boolean, userIds: string[]) =>
      call<One>("PUT", `${dash(id)}/sharing`, { org, user_ids: userIds }).then((r) => r.dashboard),
  }
}

export type Api = ReturnType<typeof createApi>
