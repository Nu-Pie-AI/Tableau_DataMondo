// Where a treemap's rectangles and packed bubbles' circles go, so the preview draws what
// Tableau lays out itself: each category's area follows its value.

import { hierarchy, pack, treemap } from "d3-hierarchy"
import type { Row } from "../types"

type Leaf = { x: unknown; y: number }
type Tree = { children?: Leaf[] } & Partial<Leaf>

function rootOf(rows: Row[]) {
  // Sizes come from magnitudes (a negative profit still gets a mark, as in Tableau).
  const leaves = rows.map((r) => ({ x: r.x, y: Math.abs(Number(r.y) || 0) })).filter((l) => l.y > 0)
  // The largest first, as Tableau lays them out (top left).
  leaves.sort((a, b) => b.y - a.y)
  return hierarchy<Tree>({ children: leaves }, (d) => d.children as Tree[] | undefined).sum((d) => d.y ?? 0)
}

/** Rectangles filling width x height, the largest first (top left). */
export function treemapRects(rows: Row[], width: number, height: number) {
  const values = new Map(rows.map((r) => [r.x, r.y]))
  const root = treemap<Tree>().size([width, height]).paddingInner(2).round(true)(rootOf(rows))
  return root.leaves().map((n) => ({ x: n.data.x, y: values.get(n.data.x), x0: n.x0, y0: n.y0, x1: n.x1, y1: n.y1 }))
}

/** Circles packed into width x height, each circle's area following its value. */
export function packedCircles(rows: Row[], width: number, height: number) {
  const values = new Map(rows.map((r) => [r.x, r.y]))
  const root = pack<Tree>().size([width, height]).padding(3)(rootOf(rows))
  return root.leaves().map((n) => ({ x: n.data.x, y: values.get(n.data.x), cx: n.x, cy: n.y, r: n.r }))
}
