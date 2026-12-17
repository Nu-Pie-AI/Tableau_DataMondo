/* A dropdown that looks the same on every system, in place of the browser's own list.
   It takes <option> and <optgroup> children like a native <select>, and calls onChange with
   { target: { value } }, so a native select can be swapped for it without other changes.
   The list opens in a layer over the page (so panels never clip it), flips up when there is no
   room below, and works from the keyboard: arrows, Home/End, Enter, Escape, typing a letter. */
import { Children, isValidElement, useEffect, useId, useLayoutEffect, useRef, useState, type ReactElement, type ReactNode } from "react"
import { createPortal } from "react-dom"
import { Icon } from "./Icon"

export type SelectChange = { target: { value: string } }

type Opt = { value: string; label: ReactNode; text: string; group?: string; disabled: boolean }

function textOf(node: ReactNode): string {
  if (node == null || typeof node === "boolean") return ""
  if (typeof node === "string" || typeof node === "number") return String(node)
  if (Array.isArray(node)) return node.map(textOf).join("")
  if (isValidElement(node)) return textOf((node.props as { children?: ReactNode }).children)
  return ""
}

/** The options a native select would show, from <option> and <optgroup> children. */
export function optionsOf(children: ReactNode, group?: string): Opt[] {
  const out: Opt[] = []
  Children.forEach(children, (child) => {
    if (!isValidElement(child)) return
    const el = child as ReactElement<{ value?: string | number; children?: ReactNode; label?: string; disabled?: boolean }>
    if (el.type === "option") {
      const text = textOf(el.props.children)
      out.push({ value: el.props.value != null ? String(el.props.value) : text, label: el.props.children, text, group, disabled: !!el.props.disabled })
    } else if (el.type === "optgroup") {
      out.push(...optionsOf(el.props.children, el.props.label))
    } else if (el.props.children) {
      out.push(...optionsOf(el.props.children, group))
    }
  })
  return out
}

type Props = {
  value: string | number
  onChange?: (e: SelectChange) => void
  children: ReactNode
  disabled?: boolean
  className?: string
  id?: string
  title?: string
  "aria-label"?: string
}

export function Select({ value, onChange, children, disabled, className, id, title, "aria-label": label }: Props) {
  const options = optionsOf(children)
  const current = options.find((o) => o.value === String(value))
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  const [place, setPlace] = useState<{ left: number; top: number; width: number; up: boolean; max: number }>()
  const button = useRef<HTMLButtonElement>(null)
  const list = useRef<HTMLUListElement>(null)
  const listId = useId()

  const close = (focus = true) => {
    setOpen(false)
    if (focus) button.current?.focus()
  }
  const choose = (o: Opt) => {
    if (o.disabled) return
    close()
    if (o.value !== String(value)) onChange?.({ target: { value: o.value } })
  }
  const openList = () => {
    if (disabled || options.length === 0) return
    const i = options.findIndex((o) => o.value === String(value))
    setActive(i >= 0 ? i : options.findIndex((o) => !o.disabled))
    setOpen(true)
  }
  const step = (from: number, by: number) => {
    for (let i = from + by, n = 0; n < options.length; i += by, n++) {
      const j = (i + options.length) % options.length
      if (!options[j].disabled) return j
    }
    return from
  }

  // Where the list goes: under the button, or above it when the space below is short.
  useLayoutEffect(() => {
    if (!open) return
    const measure = () => {
      const r = button.current?.getBoundingClientRect()
      if (!r) return
      const below = window.innerHeight - r.bottom - 8
      const above = r.top - 8
      const want = Math.min(320, options.length * 34 + 12)
      const up = below < want && above > below
      setPlace({ left: Math.min(r.left, window.innerWidth - Math.max(r.width, 160) - 8), top: up ? r.top - 4 : r.bottom + 4, width: r.width, up, max: Math.max(120, Math.min(320, up ? above : below)) })
    }
    measure()
    window.addEventListener("resize", measure)
    window.addEventListener("scroll", measure, true)
    return () => {
      window.removeEventListener("resize", measure)
      window.removeEventListener("scroll", measure, true)
    }
  }, [open, options.length])

  // Clicking anywhere else closes it.
  useEffect(() => {
    if (!open) return
    const away = (e: MouseEvent) => {
      const t = e.target as Node
      if (!button.current?.contains(t) && !list.current?.contains(t)) close(false)
    }
    document.addEventListener("mousedown", away)
    return () => document.removeEventListener("mousedown", away)
  }, [open])

  useEffect(() => {
    if (open) list.current?.querySelector<HTMLElement>(`[data-i="${active}"]`)?.scrollIntoView({ block: "nearest" })
  }, [open, active])

  const onKey = (e: React.KeyboardEvent) => {
    if (!open) {
      if (["ArrowDown", "ArrowUp", "Enter", " "].includes(e.key)) {
        e.preventDefault()
        openList()
      }
      return
    }
    if (e.key === "Escape") {
      e.preventDefault()
      e.stopPropagation()
      close()
    } else if (e.key === "Tab") close(false)
    else if (e.key === "ArrowDown") (e.preventDefault(), setActive((a) => step(a, 1)))
    else if (e.key === "ArrowUp") (e.preventDefault(), setActive((a) => step(a, -1)))
    else if (e.key === "Home") (e.preventDefault(), setActive(step(-1, 1)))
    else if (e.key === "End") (e.preventDefault(), setActive(step(options.length, -1)))
    else if (e.key === "Enter" || e.key === " ") {
      e.preventDefault()
      if (options[active]) choose(options[active])
    } else if (e.key.length === 1) {
      const k = e.key.toLowerCase()
      const n = options.length
      for (let i = 1; i <= n; i++) {
        const j = (active + i) % n
        if (!options[j].disabled && options[j].text.toLowerCase().startsWith(k)) {
          setActive(j)
          break
        }
      }
    }
  }

  let lastGroup: string | undefined
  return (
    <span className={`dd${className ? ` ${className}` : ""}${open ? " open" : ""}`}>
      <button
        ref={button}
        id={id}
        type="button"
        className="dd-btn"
        title={title}
        disabled={disabled}
        aria-label={label}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listId : undefined}
        aria-activedescendant={open ? `${listId}-${active}` : undefined}
        onClick={() => (open ? close() : openList())}
        onKeyDown={onKey}
      >
        <span className="dd-value">{current ? current.label : ""}</span>
        <Icon name="chevron" size={14} />
      </button>
      {open &&
        place &&
        createPortal(
          <ul
            ref={list}
            id={listId}
            role="listbox"
            aria-label={label}
            className={`dd-menu${place.up ? " up" : ""}`}
            style={{ left: place.left, minWidth: Math.max(place.width, 160), maxHeight: place.max, ...(place.up ? { bottom: window.innerHeight - place.top } : { top: place.top }) }}
          >
            {options.map((o, i) => {
              const head = o.group && o.group !== lastGroup ? o.group : undefined
              lastGroup = o.group
              const selected = o.value === String(value)
              return (
                <li key={`${o.group ?? ""}:${o.value}`} role="presentation">
                  {head && <div className="dd-group">{head}</div>}
                  <div
                    id={`${listId}-${i}`}
                    data-i={i}
                    role="option"
                    aria-selected={selected}
                    aria-disabled={o.disabled || undefined}
                    className={`dd-item${i === active ? " active" : ""}${selected ? " selected" : ""}`}
                    onMouseEnter={() => setActive(i)}
                    onMouseDown={(e) => e.preventDefault()}
                    onClick={() => choose(o)}
                  >
                    <span className="dd-item-label">{o.label}</span>
                    {selected && <Icon name="check" size={14} />}
                  </div>
                </li>
              )
            })}
          </ul>,
          document.body,
        )}
    </span>
  )
}
