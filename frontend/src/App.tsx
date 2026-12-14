// The example screen: a team's notes, newest first, and a form to add one (docs/spec.md
// section 7). Replace it with your own screens; keep the patterns: load with loading, error and
// empty states, show the server's messages, never hide access checks only in the screen.

import { useCallback, useEffect, useState, type FormEvent } from "react"
import type { Api } from "./api"
import type { Me, Note } from "./types"

export const MIN_TEXT = 10
export const MAX_TEXT = 2000

type Load<T> = { data?: T; error?: Error; loading: boolean; reload: () => void }

/** Loads once and on `reload`, keeping the last answer while a new one loads. */
export function useLoad<T>(load: () => Promise<T>): Load<T> {
  const [state, setState] = useState<{ data?: T; error?: Error; loading: boolean }>({ loading: true })
  const [turn, setTurn] = useState(0)
  useEffect(() => {
    let live = true
    setState((s) => ({ ...s, loading: true }))
    load().then(
      (data) => live && setState({ data, loading: false }),
      (error: Error) => live && setState((s) => ({ ...s, error, loading: false })),
    )
    return () => {
      live = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [turn])
  return { ...state, reload: useCallback(() => setTurn((t) => t + 1), []) }
}

/** What the form says under the text box. */
const characters = (n: number) => `${n} character${n === 1 ? "" : "s"}`

export function lengthHint(length: number): string {
  if (length === 0) return `Write at least ${characters(MIN_TEXT)}.`
  if (length < MIN_TEXT) return `${characters(MIN_TEXT - length)} more to go.`
  if (length > MAX_TEXT) return `${characters(length - MAX_TEXT)} too many.`
  return `${characters(MAX_TEXT - length)} left.`
}

export function formatDate(iso: string, now = new Date()): string {
  const date = new Date(iso)
  const sameYear = date.getFullYear() === now.getFullYear()
  return date.toLocaleDateString("en-GB", { day: "numeric", month: "short", ...(sameYear ? {} : { year: "numeric" }) })
}

export function NoteCard({ note, onDelete }: { note: Note; onDelete?: (note: Note) => void }) {
  return (
    <article className="note">
      <header className="note-head">
        <h3>{note.title}</h3>
        <p className="muted small">
          {note.author.display_name} · <time dateTime={note.created_at}>{formatDate(note.created_at)}</time>
        </p>
      </header>
      <p className="note-text">{note.text}</p>
      <footer className="note-foot">
        <ul className="tags" aria-label="Tags">
          {note.tags.map((tag) => (
            <li key={tag}>{tag}</li>
          ))}
          {!note.ai_checked && <li className="tag-quiet">No AI title</li>}
        </ul>
        {note.can_delete && onDelete && (
          <button type="button" className="btn btn-quiet" onClick={() => onDelete(note)}>
            Delete
          </button>
        )}
      </footer>
    </article>
  )
}

function NoteForm({ api, onAdded }: { api: Api; onAdded: (note: Note) => void }) {
  const [text, setText] = useState("")
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string>()
  const length = text.trim().length
  const ready = length >= MIN_TEXT && length <= MAX_TEXT && !busy

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!ready) return
    setBusy(true)
    setError(undefined)
    try {
      onAdded(await api.addNote(text))
      setText("")
    } catch (failure) {
      setError((failure as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="panel" onSubmit={submit}>
      <label htmlFor="note-text" className="label">
        New note
      </label>
      <textarea
        id="note-text"
        rows={4}
        value={text}
        onChange={(event) => setText(event.target.value)}
        placeholder="What should your team know?"
        aria-describedby="note-hint"
      />
      <div className="form-foot">
        <p id="note-hint" className="muted small" aria-live="polite">
          {error ? <span className="error">{error}</span> : lengthHint(length)}
        </p>
        <button type="submit" className="btn btn-primary" disabled={!ready}>
          {busy ? "Adding…" : "Add note"}
        </button>
      </div>
    </form>
  )
}

export function App({ api }: { api: Api }) {
  const me = useLoad<Me>(() => api.me())
  const notes = useLoad<Note[]>(() => api.notes())
  const [added, setAdded] = useState<Note[]>([])
  const [removed, setRemoved] = useState<number[]>([])
  const [actionError, setActionError] = useState<string>()

  async function remove(note: Note) {
    setActionError(undefined)
    try {
      await api.deleteNote(note.id)
      setRemoved((ids) => [...ids, note.id])
    } catch (failure) {
      setActionError((failure as Error).message)
    }
  }

  const shown = [...added, ...(notes.data ?? []).filter((n) => !added.some((a) => a.id === n.id))].filter(
    (n) => !removed.includes(n.id),
  )

  return (
    <div className="shell">
      <header className="topbar">
        <h1 className="brand">Tableau Builder</h1>
        {me.data && <p className="muted small">{me.data.person.display_name ?? "Signed in"}{me.data.access.is_admin ? " · admin" : ""}</p>}
      </header>
      <main className="page">
        <NoteForm api={api} onAdded={(note) => setAdded((list) => [note, ...list])} />
        {actionError && (
          <p className="error" role="alert">
            {actionError}
          </p>
        )}
        <section aria-labelledby="notes-title" className="notes">
          <h2 id="notes-title">Team notes</h2>
          {notes.error && !notes.data ? (
            <div className="panel" role="alert">
              <p>{notes.error.message}</p>
              <button type="button" className="btn" onClick={notes.reload}>
                Try again
              </button>
            </div>
          ) : notes.loading && !notes.data ? (
            <p className="muted">Loading notes…</p>
          ) : shown.length === 0 ? (
            <p className="muted">No notes yet. The first one you add shows here for your whole team.</p>
          ) : (
            shown.map((note) => <NoteCard key={note.id} note={note} onDelete={remove} />)
          )}
        </section>
      </main>
    </div>
  )
}
