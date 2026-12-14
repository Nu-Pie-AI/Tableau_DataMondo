// The handle between the chat and the dashboard: drag it (or use the arrow keys) to give the
// chat more or less room. The width is kept in this browser for next time.

import { useRef, type KeyboardEvent, type PointerEvent } from "react"

export const CHAT_MIN = 280
export const CHAT_MAX = 600
export const CHAT_DEFAULT = 360
const KEY = "tableau-builder.chat-width"
const STEP = 24

export const clampWidth = (w: number) => Math.round(Math.min(CHAT_MAX, Math.max(CHAT_MIN, w)))

export function savedWidth(): number {
  try {
    const n = Number(globalThis.localStorage?.getItem(KEY))
    return Number.isFinite(n) && n > 0 ? clampWidth(n) : CHAT_DEFAULT
  } catch {
    return CHAT_DEFAULT // storage can be off in DataMondo's sandboxed frame
  }
}

export function saveWidth(w: number) {
  try {
    globalThis.localStorage?.setItem(KEY, String(w))
  } catch {
    /* not kept; the width still works for this visit */
  }
}

export function Splitter({ width, onWidth }: { width: number; onWidth: (w: number) => void }) {
  const start = useRef<{ x: number; w: number } | null>(null)

  function down(e: PointerEvent<HTMLDivElement>) {
    e.preventDefault()
    e.currentTarget.setPointerCapture(e.pointerId)
    start.current = { x: e.clientX, w: width }
    document.body.classList.add("resizing")
  }
  function move(e: PointerEvent<HTMLDivElement>) {
    if (!start.current) return
    onWidth(clampWidth(start.current.w + e.clientX - start.current.x))
  }
  function up(e: PointerEvent<HTMLDivElement>) {
    if (!start.current) return
    start.current = null
    e.currentTarget.releasePointerCapture(e.pointerId)
    document.body.classList.remove("resizing")
    saveWidth(width)
  }
  function key(e: KeyboardEvent<HTMLDivElement>) {
    const by = e.key === "ArrowLeft" ? -STEP : e.key === "ArrowRight" ? STEP : 0
    const to = e.key === "Home" ? CHAT_MIN : e.key === "End" ? CHAT_MAX : clampWidth(width + by)
    if (to === width && !by) return
    e.preventDefault()
    onWidth(to)
    saveWidth(to)
  }

  return (
    <div
      className="splitter"
      role="separator"
      aria-orientation="vertical"
      aria-label="Resize the chat"
      aria-valuemin={CHAT_MIN}
      aria-valuemax={CHAT_MAX}
      aria-valuenow={width}
      tabIndex={0}
      title="Drag to resize · double-click to reset"
      onPointerDown={down}
      onPointerMove={move}
      onPointerUp={up}
      onPointerCancel={up}
      onKeyDown={key}
      onDoubleClick={() => (onWidth(CHAT_DEFAULT), saveWidth(CHAT_DEFAULT))}
    >
      <span className="splitter-grip" aria-hidden="true" />
    </div>
  )
}
