// "Try sample data" on the start page: a small store-sales file made here, so the person can see
// a dashboard before bringing their own data. Same rows every time (a fixed seed).

const REGIONS = ["North", "South", "East", "West"]
const CATEGORIES: Record<string, string[]> = {
  Furniture: ["Desk", "Chair", "Bookcase", "Table"],
  Technology: ["Laptop", "Phone", "Monitor", "Printer"],
  "Office Supplies": ["Paper", "Binders", "Pens", "Storage"],
}
const PRICES: Record<string, number> = {
  Desk: 320, Chair: 140, Bookcase: 210, Table: 260, Laptop: 980, Phone: 640, Monitor: 280, Printer: 190,
  Paper: 18, Binders: 12, Pens: 6, Storage: 45,
}

/** A small seeded random number generator (mulberry32), so the sample is the same each time. */
function seeded(seed: number) {
  let a = seed
  return () => {
    a = (a + 0x6d2b79f5) | 0
    let t = Math.imul(a ^ (a >>> 15), 1 | a)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

export const SAMPLE_NAME = "sample_store_sales.csv"

/** 480 orders over 2025: date, region, category, product, quantity, sales and profit. */
export function sampleCsv(rows = 480): string {
  const random = seeded(2025)
  const pick = <T,>(list: T[]) => list[Math.floor(random() * list.length)]
  const lines = ["Order Date,Region,Category,Product,Quantity,Sales,Profit"]
  for (let i = 0; i < rows; i++) {
    const day = new Date(Date.UTC(2025, 0, 1 + Math.floor(random() * 365)))
    const category = pick(Object.keys(CATEGORIES))
    const product = pick(CATEGORIES[category])
    const quantity = 1 + Math.floor(random() * 6)
    const sales = Math.round(PRICES[product] * quantity * (0.85 + random() * 0.3) * 100) / 100
    const profit = Math.round(sales * (random() * 0.35 - 0.05) * 100) / 100
    lines.push([day.toISOString().slice(0, 10), pick(REGIONS), category, product, quantity, sales.toFixed(2), profit.toFixed(2)].join(","))
  }
  return lines.join("\n") + "\n"
}

export function sampleFile(): File {
  return new File([sampleCsv()], SAMPLE_NAME, { type: "text/csv" })
}
