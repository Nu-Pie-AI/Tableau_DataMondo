// API shapes (docs/spec.md sections 4 and 5). Keep in step with the backend's answers and
// backend/app/tableau_builder/spec.py.

export type Me = {
  person: { user_id: string; display_name: string | null }
  access: { is_admin: boolean }
}

export type ColumnType = "text" | "integer" | "number" | "date" | "datetime" | "boolean"

export type Column = {
  name: string
  type: ColumnType
  role: "dimension" | "measure"
  /** Marked by the AI: a number that names something (an id, a key), used only as a category. */
  code?: boolean
  nulls: number
  distinct: number
  min: string | number | null
  max: string | number | null
  top_values: { value: string | number | boolean; count: number }[] | null
  geo: "country" | "state" | null
  /** Field settings (docs/spec.md section 5.5): the name shown, hidden, default aggregation, format. */
  label?: string
  hidden?: boolean
  default_agg?: Agg
  format?: FieldFormat
  /** A calculated field's formula, in Tableau's syntax. */
  formula?: string
}

export type FieldFormat = "integer" | "decimal" | "percent"
export type FieldSetting = { source: SourceKey; field: string; label?: string | null; role?: "dimension" | "measure" | null; hidden: boolean; agg?: Agg | null; format?: FieldFormat | null; kind?: "id" | "amount" | null }
export type CalcField = { source: SourceKey; name: string; formula: string }

export type Profile = { row_count: number; columns: Column[] }

export const CHART_TYPES = [
  "bar", "bar_horizontal", "bar_stacked", "line", "area", "scatter", "pie", "kpi", "table", "heatmap", "map",
  "donut", "treemap", "bubble", "histogram",
] as const
export type ChartType = (typeof CHART_TYPES)[number]
export const AGGS = ["sum", "avg", "count", "countd", "min", "max", "none"] as const
export type Agg = (typeof AGGS)[number]
export const DATE_PARTS = ["year", "quarter", "month", "week", "day"] as const
export type DatePart = (typeof DATE_PARTS)[number]

/** The data file a chart or dashboard filter uses: "s1" is the first file, "s2"... the ones added. */
export type SourceKey = string

export type Filter = {
  id: string
  source?: SourceKey
  field: string
  op: "in" | "not_in" | "between" | "last_n" | "top" | "bottom"
  values?: (string | number | boolean)[] | null
  min?: number | string | null
  max?: number | string | null
  n?: number | null
  unit?: "day" | "week" | "month" | "quarter" | "year" | null
  /** top / bottom: the n values of field with the largest (smallest) agg of by. */
  by?: string | null
  agg?: Agg | null
  /** How a dashboard filter shows on the Tableau dashboard (docs/spec.md section 5.8). */
  control?: FilterControl | null
}

export type FilterControl = "list" | "dropdown" | "multi" | "radio" | "slider"
export type RefKind = "average" | "median" | "min" | "max" | "constant" | "parameter" | "quartiles"
export type TableCalc = "pct_total" | "rank" | "running_total" | "pct_diff"
/** A reference line on a chart's value axis (docs/spec.md section 5.8). */
export type RefLine = { kind: RefKind; value?: number | null; parameter?: string | null; label?: string | null }
/** A value people set on the dashboard; formulas read it as [Parameters].[Name]. */
export type Parameter = {
  name: string
  type: "number" | "text"
  value: number | string
  min?: number | null
  max?: number | null
  step?: number | null
  values?: string[] | null
}
export type StoryPoint = { page: string; caption: string }
export type Story = { title: string; points: StoryPoint[] }
/** A line's values as the backend works them out: one, or three for quartiles. */
export type LineValues = { kind: RefKind; label: string | null; values: number[] }

export type Position = { col: number; row: number; w: number; h: number }

export type Chart = {
  id: string
  source?: SourceKey
  title: string
  type: ChartType
  x: { field: string; date_part: DatePart | null } | null
  y: { field: string; agg: Agg }
  color: { field: string | null; value: string | null }
  sort: { by: "x" | "y"; dir: "asc" | "desc" } | null
  filters: Filter[]
  position: Position | null
  /** The workbook page it sits on (docs/spec.md section 5.7); none means the first page. */
  page?: string | null
  /** docs/spec.md section 5.8 */
  lines?: RefLine[]
  calc?: TableCalc | null
  y2?: { field: string; agg: Agg } | null
  tooltip?: string[]
}

/** A workbook page: one dashboard tab in Tableau, with its own grid. */
export type Page = { id: string; name: string }

export type Spec = {
  spec_version: 1
  title: string
  dataset_id: string
  grid: { columns: 12; row_height: number }
  filters: Filter[]
  charts: Chart[]
  theme: Theme
  fields?: FieldSetting[]
  calcs?: CalcField[]
  /** Empty or missing: one page, "Overview". */
  pages?: Page[]
  parameters?: Parameter[]
  story?: Story | null
  /** How files belong together (docs/spec.md section 4.6). */
  relationships?: Relationship[]
}

export type Relationship = { id: string; main: SourceKey; other: SourceKey; on: [string, string][] }

/** How two files match on some fields, counted over the whole files. */
export type RelationshipCheck = {
  main_rows: number
  other_rows: number
  main_unmatched: number
  other_unmatched: number
  main_side: "1" | "many"
  other_side: "1" | "many"
  warnings: string[]
}

export type CleanActionName = "trim" | "dates" | "currency" | "fill" | "drop_empty" | "dedupe"
export type FillMethod = "median" | "mode" | "value"

/** A fix the file could use (docs/spec.md section 4.5), found from its values. */
export type CleanSuggestion = {
  action: CleanActionName
  field?: string
  count: number
  examples: (string | number | boolean | null)[]
  methods?: FillMethod[]
}

export type CleanAction = { action: CleanActionName; field?: string; method?: FillMethod; value?: string }

export type Dataset = {
  id: string
  file_name: string
  sheet: string | null
  sheets: string[]
  row_count: number
  profile: Profile
}

export type Source = Dataset & { key: SourceKey }

export type Dashboard = {
  id: string
  title: string
  version: number
  latest_version: number
  can_undo: boolean
  can_redo: boolean
  spec: Spec
  /** The first data file; the same as sources[0]. */
  dataset: Dataset
  /** Every data file, each its own data source in the workbook. */
  sources: Source[]
  updated_at: string | null
  /** From DataMondo: who made it. */
  owner: Person
  /** What this person may do: only the owner edits and shares; an admin may delete. */
  access: { edit: boolean; delete: boolean; share: boolean }
  /** Who it is shared with; only the owner gets it. */
  sharing: Sharing | null
}

export type Person = { user_id: string; name: string }
export type Sharing = { org: boolean; people: Person[] }
export type Member = Person & { email: string | null }

export type DashboardSummary = {
  id: string
  title: string
  file_name: string
  updated_at: string
  owner: Person
  mine: boolean
  shared: boolean
  /** Where each chart sits, for the card's sketch. */
  layout: LayoutBox[]
}

export type LayoutBox = { type: ChartType; col: number; row: number; w: number; h: number }

export type VersionSource = "rules" | "ai_create" | "click" | "chat" | "restore" | "copy"

export type Version = {
  version: number
  source: VersionSource
  by: Person | null
  created_at: string
  title: string
  charts: number
  current: boolean
}

/** y2: the second axis's value; base: the value before a table calculation; t0..: tooltips. */
export type Row = { x?: unknown; y: number | null; color?: unknown; y2?: number | null; base?: number | null; [tip: `t${number}`]: unknown }
export type ChartData = Record<string, { rows: Row[]; truncated: boolean; series?: Row[]; lines?: LineValues[] }>

/** One thing that stands out in a chart, read from its numbers (docs/spec.md section 5.4). */
export type Finding = { chart_id: string; text: string }
/** What one AI action used (several calls when the AI's answer had to be repaired). */
export type Usage = { calls: number; input_tokens: number; output_tokens: number; models: string[] }
export type UsageCall = { step: string; model: string; input_tokens: number; output_tokens: number; ok: boolean; created_at: string | null }
export type UsageReport = { total: Usage; recent: UsageCall[] }

export type Summary = { version: number; findings: Finding[]; summary: string | null; message: string | null; usage?: Usage }

export type ChatMessage = { role: "person" | "agent"; text: string; created_at?: string; usage?: Usage }

/** One edit operation (backend/app/tableau_builder/ops.py). */
export type Op = { op: string } & Record<string, unknown>

export type ThemeName = "tableau10" | "colorblind" | "ocean" | "sunset" | "greyscale"
export type Theme = {
  palette: ThemeName | "custom"
  colors?: string[]
  background?: "light" | "dark"
  font_size: "small" | "normal" | "large"
  /** The page and its cards (docs/spec.md 5.6); unset keeps the standard look. */
  page?: string | null
  card?: string | null
  radius?: number
  border?: string | null
}

/** The standard page and card colors per background (backend spec.py CARD_COLORS). */
export const CARD_COLORS = { light: ["#f4f5f7", "#ffffff"], dark: ["#16191d", "#1f2329"] } as const

/** The page and cards as the workbook draws them (backend spec.py page_and_card), as CSS
 * variables for the grid. */
export function cardLook(theme: Theme): Record<string, string> {
  const [page, card] = CARD_COLORS[theme.background ?? "light"]
  return {
    "--page": theme.page ?? page,
    "--card": theme.card ?? card,
    "--card-radius": `${theme.radius ?? 12}px`,
    "--card-border": theme.border ?? "transparent",
  }
}

// The themes (docs/spec.md section 5.6): the same colors, in the same order, as the workbook's
// (backend/app/tableau_builder/spec.py PALETTES, RAMPS); backend/tests/test_design.py checks.
// prettier-ignore
export const THEMES: Record<ThemeName, { label: string; colors: string[]; ramp: [string, string] }> = {
  tableau10: { label: "Tableau 10", colors: ["#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f", "#edc948", "#b07aa1", "#ff9da7", "#9c755f", "#bab0ac"], ramp: ["#bce4d8", "#2c5985"] },
  colorblind: { label: "Colour-blind safe", colors: ["#1170aa", "#fc7d0b", "#a3acb9", "#57606c", "#5fa2ce", "#c85200", "#7b848f", "#a3cce9", "#ffbc79", "#c8d0d9"], ramp: ["#c8d0d9", "#1170aa"] },
  ocean: { label: "Ocean", colors: ["#0b3c5d", "#1d6fa3", "#3a9fd8", "#2a9d8f", "#5e60ce", "#264653", "#48bfe3", "#8cc8ec", "#80c7b9", "#b5d0e6"], ramp: ["#d4ecf9", "#0b3c5d"] },
  sunset: { label: "Sunset", colors: ["#d94801", "#7f2704", "#fd8d3c", "#e9c46a", "#bc4749", "#9c6644", "#f4a261", "#e76f51", "#fdbe85", "#f2cc8f"], ramp: ["#feedde", "#7f2704"] },
  greyscale: { label: "Greyscale", colors: ["#252525", "#636363", "#969696", "#3b3b3b", "#7a7a7a", "#bdbdbd", "#4f4f4f", "#a6a6a6", "#d0d0d0", "#8a8a8a"], ramp: ["#eeeeee", "#252525"] },
}
// Background and text per theme background; title size in px (spec.py BACKGROUNDS, TITLE_SIZES).
// prettier-ignore
export const BACKGROUNDS = { light: ["#ffffff", "#333333"], dark: ["#1f2329", "#e6e6e6"] } as const
// prettier-ignore
export const TITLE_SIZES = { small: 10, normal: 11, large: 14 } as const

export const PALETTE = THEMES.tableau10.colors

/** The colors of a theme, in order (a custom theme: its brand colors). */
export const paletteOf = (theme?: Theme): string[] =>
  !theme || theme.palette !== "custom" ? THEMES[(theme?.palette as ThemeName) ?? "tableau10"].colors : (theme.colors ?? []).map((c) => c.toLowerCase())

/** A heat map's color ramp, low to high. */
export const rampOf = (theme?: Theme): [string, string] =>
  !theme || theme.palette !== "custom" ? THEMES[(theme?.palette as ThemeName) ?? "tableau10"].ramp : ["#eeeeee", (theme.colors ?? ["#4e79a7"])[0].toLowerCase()]

/** A layout (backend/app/tableau_builder/layouts.py) or a saved design's boxes. */
export type LayoutName = "kpi_grid" | "hero" | "kpi_side" | "report" | "executive"
export const LAYOUTS: Record<LayoutName, string> = { kpi_grid: "KPIs + charts", hero: "Hero chart", kpi_side: "KPIs on the side", report: "Report (stacked)", executive: "Executive grid" }
export type Box = { kind: "kpi" | "chart"; col: number; row: number; w: number; h: number }
export type DesignTemplate = {
  id: string; name: string; boxes: Box[]; theme: Theme; mine: boolean; can_delete: boolean
  /** A ready-made design (backend designs.py), with a line about it. */
  built_in?: boolean; description?: string
}
/** A design picked on the start page: a layout or a saved one's boxes, and a theme. */
export type Design = { layout?: LayoutName; boxes?: Box[]; theme?: Theme }

/** "Explain this chart" (docs/spec.md section 7): what it shows and the points that stand out. */
export type Explanation = {
  version: number
  chart_id: string
  summary: string | null
  unusual: { x: unknown; color: unknown; why: string }[]
  message: string | null
  usage: Usage | null
}

export type RowsPage = { key: SourceKey; offset: number; columns: string[]; rows: unknown[][]; total: number }
