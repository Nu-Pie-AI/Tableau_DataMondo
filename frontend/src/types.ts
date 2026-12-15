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
export type FieldSetting = { source: SourceKey; field: string; label?: string | null; role?: "dimension" | "measure" | null; hidden: boolean; agg?: Agg | null; format?: FieldFormat | null }
export type CalcField = { source: SourceKey; name: string; formula: string }

export type Profile = { row_count: number; columns: Column[] }

export const CHART_TYPES = [
  "bar", "bar_horizontal", "bar_stacked", "line", "area", "scatter", "pie", "kpi", "table", "heatmap", "map",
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
  op: "in" | "not_in" | "between" | "last_n"
  values?: (string | number | boolean)[] | null
  min?: number | string | null
  max?: number | string | null
  n?: number | null
  unit?: "day" | "week" | "month" | "quarter" | "year" | null
}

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
}

export type Spec = {
  spec_version: 1
  title: string
  dataset_id: string
  grid: { columns: 12; row_height: number }
  filters: Filter[]
  charts: Chart[]
  theme: { palette: "tableau10"; font_size: "small" | "normal" | "large" }
  fields?: FieldSetting[]
  calcs?: CalcField[]
}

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

export type Row = { x?: unknown; y: number | null; color?: unknown }
export type ChartData = Record<string, { rows: Row[]; truncated: boolean }>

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

export const PALETTE = [
  "#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f", "#edc948", "#b07aa1", "#ff9da7", "#9c755f", "#bab0ac",
]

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
