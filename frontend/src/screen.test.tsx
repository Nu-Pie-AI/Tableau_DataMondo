import { AgentApiError, type AgentApi } from "@datamondo/agent-kit"
import { describe, expect, test } from "bun:test"
import { renderToStaticMarkup } from "react-dom/server"
import { AgentError, capturingFetch, createApi, toAgentError } from "./api"
import { formatDate, lengthHint, NoteCard } from "./App"
import type { Note } from "./types"

const note = (over: Partial<Note> = {}): Note => ({
  id: 1,
  author: { user_id: "a", display_name: "Ana Test" },
  text: "Release 4.2 moved to Thursday.",
  title: "Release moved",
  tags: ["release"],
  ai_checked: true,
  created_at: new Date(2026, 11, 5).toISOString(),
  can_delete: true,
  ...over,
})

describe("api", () => {
  test("a failed call keeps the server's message", async () => {
    const body = { error: { code: "note_length", message: "Write between 10 and 2000 characters." } }
    const capture = capturingFetch(async () => new Response(JSON.stringify(body), { status: 422, headers: { "content-type": "application/json" } }))
    const kit: AgentApi = {
      async request({ path, method }) {
        await capture.fetch(`http://dm.test/api/v1/agents/tableau-builder${path}`, { method })
        throw new AgentApiError("http", 422, "note_length")
      },
      stream: async () => {
        throw new Error("unused")
      },
    }
    const error = (await createApi(kit, capture).addNote("hi").catch((e) => e)) as AgentError
    expect(error).toBeInstanceOf(AgentError)
    expect(error.message).toBe("Write between 10 and 2000 characters.")
    expect(error.code).toBe("note_length")
    expect(capture.take("POST", "/notes")).toBeUndefined() // read once
  })

  test("without a body the error is plain words", () => {
    expect(toAgentError(new AgentApiError("network")).message).toBe("Tableau Builder couldn't be reached. Check your connection and try again.")
    expect(toAgentError(new AgentApiError("provider", 502)).message).toBe("Tableau Builder isn't answering just now. Try again in a moment.")
    expect(toAgentError(new Error("boom")).message).toBe("Something went wrong. Try again.")
  })
})

describe("screen", () => {
  test("length hints", () => {
    expect(lengthHint(0)).toBe("Write at least 10 characters.")
    expect(lengthHint(7)).toBe("3 characters more to go.")
    expect(lengthHint(2001)).toBe("1 character too many.")
  })

  test("dates leave out this year", () => {
    const now = new Date(2026, 11, 5)
    expect(formatDate(new Date(2026, 10, 2).toISOString(), now)).toBe("2 Nov")
    expect(formatDate(new Date(2025, 10, 2).toISOString(), now)).toBe("2 Nov 2025")
  })

  test("a note shows its title, author, tags and delete only when allowed", () => {
    const html = renderToStaticMarkup(<NoteCard note={note()} onDelete={() => {}} />)
    expect(html).toContain("Release moved")
    expect(html).toContain("Ana Test")
    expect(html).toContain("release")
    expect(html).toContain("Delete")
    const other = renderToStaticMarkup(<NoteCard note={note({ can_delete: false, ai_checked: false, tags: [] })} onDelete={() => {}} />)
    expect(other).not.toContain("Delete")
    expect(other).toContain("No AI title")
  })
})
