// The agent's API, on top of the agent kit's client (docs/spec.md section 4).
//
// The kit's client keeps only an error's code and reads every answer as JSON. The backend's error messages are written for the
// person ("Write between 10 and 2000 characters."), so `capturingFetch` keeps the error body of
// each failed call for `call` to read. It also keeps the workbook a download answers (a zip, not
// JSON) and hands the kit an empty JSON answer in its place.

import { AgentApiError, type AgentApi, type Method } from "@datamondo/agent-kit"
import type { ChartData, ChatMessage, Dashboard, DashboardSummary, Finding, Me, Member, Op, Summary, Usage, UsageReport, Version } from "./types"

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
  "This file is too large for DataMondo to pass on, even compressed. Try a smaller file, or save it as CSV."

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

async function fileForm(file: File, fields: Record<string, string | null | undefined>): Promise<FormData> {
  const { body, encoding } = await packFile(file)
  const form = new FormData()
  form.set("file", body, file.name)
  if (encoding) form.set("encoding", encoding)
  for (const [k, v] of Object.entries(fields)) if (v) form.set(k, v)
  return form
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

  return {
    me: () => call<Me>("GET", "/me"),
    /** The AI models the organization enabled in DataMondo. */
    models: () => call<{ models: { id: string }[] }>("GET", "/models").then((r) => r.models.map((m) => m.id)),
    async upload(file: File, sheet?: string, model?: string | null) {
      const form = await fileForm(file, { sheet, model })
      return call<{ dashboard: Dashboard }>("POST", "/datasets", form).then((r) => r.dashboard)
    },
    /** Another data file for the dashboard, as its own data source; adds a few charts of it. */
    async addFile(id: string, file: File, base: number) {
      const form = await fileForm(file, { base_version: String(base) })
      return call<One>("POST", `${dash(id)}/files`, form).then((r) => r.dashboard)
    },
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
    versions: (id: string) => call<{ versions: Version[] }>("GET", `${dash(id)}/versions`).then((r) => r.versions),
    restore: (id: string, version: number, base: number) =>
      call<One>("POST", `${dash(id)}/restore`, { version, base_version: base }).then((r) => r.dashboard),
    copy: (id: string) => call<One>("POST", `${dash(id)}/copy`).then((r) => r.dashboard),
    /** Colleagues from DataMondo's member directory, for the share picker. */
    members: (search: string) =>
      call<{ members: Member[] }>("GET", `/members?search=${encodeURIComponent(search)}`).then((r) => r.members),
    share: (id: string, org: boolean, userIds: string[]) =>
      call<One>("PUT", `${dash(id)}/sharing`, { org, user_ids: userIds }).then((r) => r.dashboard),
  }
}

export type Api = ReturnType<typeof createApi>
