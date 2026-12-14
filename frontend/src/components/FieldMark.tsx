// Tableau's own field language: a column's type as Tableau marks it ("Abc", "#", a calendar,
// "T|F"), coloured by its role the way Tableau colours its data pane (dimensions blue,
// measures green). Used in the Data panel and the chart settings.

import type { Column } from "../types"

export const ROLE_LABEL = { dimension: "Dimension", measure: "Measure" } as const

/** A column's role as the charts use it: a number marked as a code groups, like a dimension. */
export function roleOf(c: Pick<Column, "role" | "code">): "dimension" | "measure" {
  return c.code ? "dimension" : c.role
}

export function FieldMark({ column }: { column: Pick<Column, "type" | "role" | "code"> }) {
  const role = roleOf(column)
  const t = column.type
  return (
    <span className={`field-mark role-${role}`} title={ROLE_LABEL[role]} aria-hidden="true">
      {t === "date" || t === "datetime" ? (
        <svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round">
          <path d="M2.5 4h11v9.5h-11zM2.5 7h11M5.5 2.5v2.5M10.5 2.5v2.5" />
        </svg>
      ) : t === "boolean" ? (
        "T|F"
      ) : t === "integer" || t === "number" ? (
        "#"
      ) : (
        "Abc"
      )}
    </span>
  )
}
