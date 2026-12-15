// A drag handle on a panel's edge that sets its width, kept between visits. Arrow keys move it
// 16 px at a time; a double-click puts it back to its usual width.
import { useRef, useState, type KeyboardEvent, type PointerEvent as ReactPointerEvent } from "react"

export type Width = { width: number; set: (w: number) => void; reset: () => void; min: number; max: number }

/** A panel's width in pixels, between ``min`` and ``max``, saved under ``key``. */
export function useWidth(key: string, initial: number, min: number, max: number): Width {
  const clamp = (w: number) => Math.round(Math.min(max, Math.max(min, w)))
  const [width, setWidth] = useState(() => {
    try {
      const saved = Number(localStorage.getItem(key))
      return saved ? clamp(saved) : initial
    } catch {
      return initial
    }
  })
  const set = (w: number) => {
    const next = clamp(w)
    setWidth(next)
    try {
      localStorage.setItem(key, String(next))
    } catch {
      /* private mode: the width lasts until the page closes */
    }
  }
  return { width, set, reset: () => set(initial), min, max }
}

/** The handle. ``edge`` is the panel's side it sits on: dragging away from the panel widens it. */
export function Resizer({ size, edge, label }: { size: Width; edge: "left" | "right"; label: string }) {
  const start = useRef<{ x: number; width: number } | null>(null)
  const sign = edge === "right" ? 1 : -1
  function down(e: ReactPointerEvent<HTMLDivElement>) {
    start.current = { x: e.clientX, width: size.width }
    e.currentTarget.setPointerCapture(e.pointerId)
    document.body.classList.add("resizing")
  }
  function move(e: ReactPointerEvent<HTMLDivElement>) {
    const s = start.current
    if (s) size.set(s.width + sign * (e.clientX - s.x))
  }
  function up() {
    start.current = null
    document.body.classList.remove("resizing")
  }
  function key(e: KeyboardEvent<HTMLDivElement>) {
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      e.preventDefault()
      size.set(size.width + (e.key === "ArrowRight" ? 16 : -16) * sign)
    }
  }
  return (
    <div
      className={`resizer resizer-${edge}`}
      role="separator"
      aria-orientation="vertical"
      aria-label={label}
      aria-valuenow={size.width}
      aria-valuemin={size.min}
      aria-valuemax={size.max}
      tabIndex={0}
      title="Drag to resize. Double-click to reset."
      onPointerDown={down}
      onPointerMove={move}
      onPointerUp={up}
      onPointerCancel={up}
      onDoubleClick={size.reset}
      onKeyDown={key}
    />
  )
}
