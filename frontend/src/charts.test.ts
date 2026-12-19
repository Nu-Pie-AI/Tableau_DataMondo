// The chart types added for chat requests: donut, treemap, packed bubbles, histogram, and the
// top / bottom filter's label (docs/spec.md 5.3, 5.4).
import { describe, expect, test } from "bun:test"
import { changeType, colorFields, describeFilter, xFields } from "./logic"
import { packedCircles, treemapRects } from "./preview/shapes"
import { toVegaLite } from "./preview/vegalite"
import type { Chart, Profile } from "./types"

const profile = {
  row_count: 3,
  columns: [
    { name: "Region", type: "string", role: "dimension", distinct: 4 },
    { name: "Sales", type: "number", role: "measure", distinct: 900 },
  ],
} as unknown as Profile
const chart = (type: string, extra: object = {}) =>
  ({ id: "c1", type, title: "t", x: { field: "Region", date_part: null }, y: { field: "Sales", agg: "sum" }, color: { field: null, value: null }, filters: [], lines: [], tooltip: [], sort: null, ...extra }) as unknown as Chart
const rows = [{ x: "East", y: 30 }, { x: "West", y: 10 }, { x: "North", y: 60 }]
const look = { dark: false, theme: undefined, width: 500, height: 300, highlight: null, lines: [] } as never

describe("new chart types", () => {
  test("a histogram bins a number field and counts rows", () => {
    expect(xFields(profile, "histogram").map((c) => c.name)).toEqual(["Sales"])
    const ops = changeType(chart("bar"), "histogram", profile)
    expect(ops).toContainEqual({ op: "set_field", chart_id: "c1", axis: "x", field: "Sales" })
    expect(ops).toContainEqual({ op: "set_field", chart_id: "c1", axis: "y", field: "Sales", agg: "count" })
  })

  test("parts charts lose a color field and offer none", () => {
    const colored = chart("bar", { color: { field: "Region", value: null } })
    expect(changeType(colored, "treemap", profile)).toContainEqual({ op: "set_color", chart_id: "c1", field: null, value: null })
    for (const t of ["donut", "treemap", "bubble", "histogram"]) expect(colorFields(profile, chart(t))).toEqual([])
  })

  test("treemap rectangles and bubble areas follow the values, largest first", () => {
    const rects = treemapRects(rows, 300, 200)
    expect(rects[0].x).toBe("North")
    const area = (r: (typeof rects)[number]) => (r.x1 - r.x0) * (r.y1 - r.y0)
    expect(area(rects[0]) / area(rects[2])).toBeGreaterThan(4)
    const circles = packedCircles(rows, 300, 200)
    expect(circles[0].x).toBe("North")
    expect((circles[0].r / circles[2].r) ** 2).toBeCloseTo(6, 0)
  })

  test("each draws in the preview", () => {
    for (const t of ["donut", "treemap", "bubble"]) expect(toVegaLite(chart(t), rows, [], look)).not.toBeNull()
    const hist = chart("histogram", { x: { field: "Sales", date_part: null }, y: { field: "Sales", agg: "count" } })
    expect(JSON.stringify(toVegaLite(hist, [{ x: 0, y: 4 }, { x: 200, y: 7 }], [], look))).toContain("Sales (bin)")
  })

  test("a top filter reads as one", () => {
    expect(describeFilter({ field: "Product", op: "top", n: 10, by: "Sales" })).toBe("Product: top 10 by Sales")
  })
})
