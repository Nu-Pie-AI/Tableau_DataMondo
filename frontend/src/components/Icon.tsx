// The screen's few icons, drawn in one stroke weight so they sit with DataMondo's type.
// Always decorative: the button or text next to them carries the name.

const PATHS = {
  back: "M15 18l-6-6 6-6",
  undo: "M9 14L4 9l5-5M4 9h10.5a5.5 5.5 0 0 1 0 11H11",
  redo: "M15 14l5-5-5-5M20 9H9.5a5.5 5.5 0 0 0 0 11H13",
  close: "M6 6l12 12M18 6L6 18",
  upload: "M12 15V4M7.5 8.5L12 4l4.5 4.5M5 15v3.5A1.5 1.5 0 0 0 6.5 20h11a1.5 1.5 0 0 0 1.5-1.5V15",
  download: "M12 4v11M7.5 10.5L12 15l4.5-4.5M5 19.5h14",
  send: "M12 19V5M5.5 11.5L12 5l6.5 6.5",
  chevron: "M6 9l6 6 6-6",
  check: "M5 12.5l4.5 4.5L19 7.5",
  table: "M4 5h16v14H4zM4 10h16M10 10v9",
  history: "M4 12a8 8 0 1 0 2.4-5.7M4 4v4.5h4.5M12 8v4.5l3 2",
  share: "M16 8a3 3 0 1 0-2.8-4M8 14a3 3 0 1 0 0-6 3 3 0 0 0 0 6zm8 6a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM10.7 12.4l2.6 1.4M10.7 9.6l2.4-1.3",
  tokens: "M4 17V11M9 17V7M14 17v-4M19 17V5",
  target: "M12 4v3M12 17v3M4 12h3M17 12h3M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
  trash: "M5 7h14M10 7V5h4v2M7 7l1 12h8l1-12",
  chat: "M5 5h14v10H10l-5 4z",
  grid: "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z",
  plus: "M12 5v14M5 12h14",
} as const

export type IconName = keyof typeof PATHS

export function Icon({ name, size = 16 }: { name: IconName; size?: number }) {
  return (
    <svg
      className="icon"
      viewBox="0 0 24 24"
      width={size}
      height={size}
      aria-hidden="true"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d={PATHS[name]} />
    </svg>
  )
}
