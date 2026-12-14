// The chat: messages and a box. With a chart selected, the message is about that chart.
// The model is one the organization enabled in DataMondo; without a pick, the first one.

import { Icon } from "./Icon"
import { describeUsage } from "./UsagePanel"
import { useEffect, useRef, useState, type FormEvent } from "react"
import type { ChatMessage } from "../types"

export const MAX_MESSAGE = 1000

type Props = {
  messages: ChatMessage[]
  selectedTitle: string | null
  /** Stops pointing the chat at the selected chart. */
  onClearSelection?: () => void
  busy: boolean
  onSend: (text: string) => Promise<boolean>
  /** The organization's enabled DataMondo models: the picker shows which one the chat uses. */
  models?: string[]
  model?: string | null
  onModel?: (model: string) => void
  /** Prompts to click instead of typing (logic.ts ``suggestions``). */
  suggestions?: string[]
}

export function ChatPanel({ messages, selectedTitle, onClearSelection, busy, onSend, models = [], model, onModel, suggestions = [] }: Props) {
  const [text, setText] = useState("")
  const log = useRef<HTMLOListElement>(null)
  const box = useRef<HTMLTextAreaElement>(null)
  // The box grows with what is typed, up to a few lines, then scrolls.
  useEffect(() => {
    const el = box.current
    if (!el) return
    el.style.height = "auto"
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`
  }, [text])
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
      <header className="pane-head">
        <h2>Chat</h2>
        <p className="muted small">Ask for changes in plain words, or click a chart to edit it.</p>
      </header>
      <ol className="chat-log" ref={log}>
        {messages.length === 0 && suggestions.length === 0 && (
          <li className="muted small">Try "make the sales chart a line by month" or "add a filter for the West region".</li>
        )}
        {messages.map((m, i) => (
          <li key={i} className={`bubble ${m.role}`}>
            {m.text}
            {m.role === "agent" && describeUsage(m.usage) && <span className="bubble-meta">{describeUsage(m.usage)}</span>}
          </li>
        ))}
        {busy && <li className="bubble agent muted">Working on it…</li>}
      </ol>
      {suggestions.length > 0 && !busy && (
        <ul className="suggestions" aria-label="Suggestions">
          {suggestions.map((t) => (
            <li key={t}>
              <button type="button" className="suggestion" onClick={() => void onSend(t)}>
                <span>{t}</span>
                <Icon name="send" size={13} />
              </button>
            </li>
          ))}
        </ul>
      )}
      <form onSubmit={submit} className="composer">
        {selectedTitle && (
          <div className="composer-context">
            <span className="context-chip" title="Messages are about this chart">
              <Icon name="target" size={14} /> Editing <strong>{selectedTitle}</strong>
              {onClearSelection && (
                <button type="button" className="context-x" aria-label="Stop editing this chart" onClick={onClearSelection}>
                  <Icon name="close" size={12} />
                </button>
              )}
            </span>
          </div>
        )}
        <textarea
          ref={box}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && !e.shiftKey && (e.preventDefault(), void submit(e))}
          placeholder={selectedTitle ? "What should change in this chart?" : "Ask for a change to the dashboard…"}
          aria-label="Message"
          maxLength={MAX_MESSAGE}
          rows={1}
        />
        <div className="composer-foot">
          {models.length > 0 && onModel ? <ModelPicker models={models} model={model} onModel={onModel} /> : <span />}
          <button type="submit" className="send" aria-label="Send" title="Send" disabled={busy || !text.trim()}>
            <Icon name="send" />
          </button>
        </div>
      </form>
    </aside>
  )
}

export function ModelPicker({ models, model, onModel }: { models: string[]; model?: string | null; onModel: (m: string) => void }) {
  return (
    <label className="model-pill" title="AI model, from the ones your organization enabled in DataMondo">
      <select aria-label="AI model" value={model ?? models[0]} disabled={models.length < 2} onChange={(e) => onModel(e.target.value)}>
        {models.map((m) => (
          <option key={m} value={m}>
            {modelName(m)}
          </option>
        ))}
      </select>
      <span className="model-caret">
        <Icon name="chevron" size={12} />
      </span>
    </label>
  )
}

/** A model's name without its provider: "gemini/gemini-3.8-flash" -> "gemini-3.8-flash". */
export function modelName(id: string): string {
  return id.includes("/") ? id.slice(id.lastIndexOf("/") + 1) : id
}
