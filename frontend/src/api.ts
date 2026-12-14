// The agent's API, on top of the agent kit's client (docs/spec.md section 4).
//
// The kit's client keeps only an error's code. The backend's error messages are written for the
// person ("Write between 10 and 2000 characters."), so `capturingFetch` keeps the error body of
// each failed call for `call` to read.

import { AgentApiError, type AgentApi, type Method } from "@datamondo/agent-kit"
import type { Me, Note } from "./types"

export const SLUG = "tableau-builder"
const PREFIX = `/api/v1/agents/${SLUG}`

type ErrorBody = { error?: { code?: string; message?: string } }
type Fetch = (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>

/** A fetch that remembers the JSON body of every failed call, by method and path. */
export function capturingFetch(inner: Fetch = globalThis.fetch.bind(globalThis)) {
  const failures = new Map<string, ErrorBody>()
  const key = (method: string, url: string) => {
    const address = new URL(url, "http://local")
    const at = address.pathname.indexOf(PREFIX)
    return `${method.toUpperCase()} ${at >= 0 ? address.pathname.slice(at + PREFIX.length) : address.pathname}${address.search}`
  }

  const wrapped = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const response = await inner(input, init)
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
  }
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

export function toAgentError(error: unknown, body?: ErrorBody): AgentError {
  if (error instanceof AgentError) return error
  const kit = error instanceof AgentApiError ? error : undefined
  const message = body?.error?.message ?? (kit && PLAIN[kit.kind]) ?? "Something went wrong. Try again."
  return new AgentError(message, body?.error?.code ?? kit?.code, kit?.status)
}

export function createApi(api: AgentApi, failures: Pick<ReturnType<typeof capturingFetch>, "take">) {
  async function call<T>(method: Method, path: string, body?: unknown): Promise<T> {
    try {
      return await api.request<T>({ method, path, body, decode: (value) => value as T })
    } catch (error) {
      throw toAgentError(error, failures.take(method, path))
    }
  }

  return {
    me: () => call<Me>("GET", "/me"),
    models: () => call<{ models: { id: string }[] }>("GET", "/models").then((r) => r.models),
    notes: () => call<{ notes: Note[] }>("GET", "/notes").then((r) => r.notes),
    addNote: (text: string, model?: string | null) =>
      call<{ note: Note }>("POST", "/notes", { text, model: model || undefined }).then((r) => r.note),
    deleteNote: (id: number) => call<null>("DELETE", `/notes/${id}`),
  }
}

export type Api = ReturnType<typeof createApi>
