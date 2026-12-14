// The chat: messages and a box. With a chart selected, the message is about that chart.
// The model is one the organization enabled in DataMondo; without a pick, the first one.

import { useEffect, useRef, useState, type FormEvent } from "react"
import type { ChatMessage } from "../types"

export const MAX_MESSAGE = 1000

type Props = {
  messages: ChatMessage[]
  selectedTitle: string | null
  busy: boolean
  onSend: (text: string) => Promise<boolean>
  /** The organization's enabled DataMondo models: the picker shows which one the chat uses. */
  models?: string[]
  model?: string | null
  onModel?: (model: string) => void
}

export function ChatPanel({ messages, selectedTitle, busy, onSend, models = [], model, onModel }: Props) {
  const [text, setText] = useState("")
  const log = useRef<HTMLOListElement>(null)
  // Keep the newest message in view by scrolling the log itself, never the page.
  useEffect(() => {
    const el = log.current
    if (el) el.scrollTop = el.scrollHeight
  }, [messages.length, busy])

  async function submit(event: FormEvent) {
    event.preventDefault()
    const message = text.trim()
    if (!message || busy) return
    if (await onSend(message)) setText("")
  }

  return (
    <aside className="chat" aria-label="Chat">
      <div className="panel-head">
        <h2>Chat</h2>
        {models.length > 0 && onModel && <ModelPicker models={models} model={model} onModel={onModel} />}
      </div>
      <ol className="chat-log" ref={log}>
        {messages.length === 0 && (
          <li className="muted small">Ask for a change: "make the sales chart a line by month", "add a filter for the West region".</li>
        )}
        {messages.map((m, i) => (
          <li key={i} className={`bubble ${m.role}`}>
            {m.text}
          </li>
        ))}
        {busy && <li className="bubble agent muted">Working on it…</li>}
      </ol>
      <form onSubmit={submit} className="chat-form">
        <textarea
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && !e.shiftKey && (e.preventDefault(), void submit(e))}
          placeholder={selectedTitle ? `Ask about: ${selectedTitle}` : "Ask for a change"}
          aria-label="Message"
          maxLength={MAX_MESSAGE}
          rows={3}
        />
        <button type="submit" className="btn btn-primary" disabled={busy || !text.trim()}>
          Send
        </button>
      </form>
    </aside>
  )
}

export function ModelPicker({ models, model, onModel }: { models: string[]; model?: string | null; onModel: (m: string) => void }) {
  return (
    <select
      className="model-picker small"
      aria-label="AI model"
      title="AI model, from the ones your organization enabled in DataMondo"
      value={model ?? models[0]}
      disabled={models.length < 2}
      onChange={(e) => onModel(e.target.value)}
    >
      {models.map((m) => (
        <option key={m} value={m}>
          {m}
        </option>
      ))}
    </select>
  )
}
