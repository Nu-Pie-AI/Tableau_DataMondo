import { readFileSync } from "node:fs"
import { AgentApiError, type AgentApi } from "@datamondo/agent-kit"
import { describe, expect, test } from "bun:test"
import { renderToStaticMarkup } from "react-dom/server"
import { AgentError, capturingFetch, createApi, fileName, packFile, PIECE, piecesOf, toAgentError, TOO_LARGE_FOR_DATAMONDO, WORKBOOK_TYPE } from "./api"
import { addedMessage, formatDate, splitDashboards } from "./App"
import { Composer, Library, fileExt, fileSize, latest, layoutValue, libraryItems, sheets } from "./components/Home"
import { DesignPanel, brandColors } from "./components/DesignPanel"
import { initials } from "./components/Avatar"
import { ChartCard } from "./components/ChartCard"
import { ChartMenu } from "./components/ChartMenu"
import { ModelPicker, modelName } from "./components/ChatPanel"
import { when } from "./components/HistoryPanel"
import { PersonRow, SharePanel, togglePerson } from "./components/SharePanel"
import { Sketch, describeLayout } from "./components/Sketch"
import { DataPanel, fileUses, describeData, describeValues, filledText, health, percentFilled } from "./components/DataPanel"
import { TYPES_MESSAGE, fileProblem, filesProblem } from "./components/DropZone"
import { changeType, describeFilter, describeSource, filterTo, moveToSource, sourceOf, suggestions, typesFor, xFields } from "./logic"
import { flatScale, formatAs, formatNumber, shortNumber, shownName, toVegaLite, valueFormat, yTitle } from "./preview/vegalite"

/** A chart's own layer: bars with value labels are layered (bars, then their labels). */
const main = (spec: unknown) => {
  const s = spec as { layer?: object[] }
  return (s.layer ? { ...s, ...s.layer[0] } : s) as never
}
import { LinkForm, StackForm, fieldHint, moveChartsOps, visibleFields } from "./components/DataPane"
import { chartsThatFit } from "./logic"
import { LAYOUTS, THEMES, cardLook, paletteOf, type Chart, type Column, type Dashboard, type DashboardSummary, type LayoutBox, type Profile, type RelationshipCheck, type Source, type Spec } from "./types"

const col = (name: string, over: Partial<Column> = {}): Column => ({
  name, type: "text", role: "dimension", nulls: 0, distinct: 4, min: null, max: null, top_values: null, geo: null, ...over,
})
const profile: Profile = {
  row_count: 600,
  columns: [
    col("Order Date", { type: "date", distinct: 400, min: "2023-01-03", max: "2025-12-29" }),
    col("Region"),
    col("State", { distinct: 9, geo: "state" }),
    col("Category", { distinct: 3 }),
    col("Sales", { type: "number", role: "measure", distinct: 600 }),
    col("Profit", { type: "number", role: "measure", distinct: 590 }),
  ],
}
const chart = (over: Partial<Chart> = {}): Chart => ({
  id: "c1", title: "Sales by Region", type: "bar", x: { field: "Region", date_part: null }, y: { field: "Sales", agg: "sum" },
  color: { field: null, value: null }, sort: null, filters: [], position: { col: 0, row: 0, w: 6, h: 4 }, ...over,
})
const look = { dark: false, width: 300, height: 200 }
const summary = (over: Partial<DashboardSummary> = {}): DashboardSummary => ({
  id: "d", title: "Sales overview", file_name: "s.csv", updated_at: new Date().toISOString(),
  owner: { user_id: "u1", name: "Ana Test" }, mine: true, shared: false, layout: [], ...over,
})

function fakeKit(capture: ReturnType<typeof capturingFetch>, status: number, body: unknown, type = "application/json"): AgentApi {
  return {
    async request({ path, method }) {
      const response = await capture.fetch(`http://dm.test/api/v1/agents/tableau-builder${path}`, { method })
      if (!response.ok) throw new AgentApiError("http", status, (body as { error?: { code?: string } }).error?.code)
      return response.json()
    },
    stream: async () => {
      throw new Error("unused")
    },
  }
  void type
}

describe("api", () => {
  test("a failed call keeps the server's message", async () => {
    const body = { error: { code: "file_type", message: "Upload a CSV or Excel file (.csv, .xlsx, .xls)." } }
    const capture = capturingFetch(async () => new Response(JSON.stringify(body), { status: 415, headers: { "content-type": "application/json" } }))
    const api = createApi(fakeKit(capture, 415, body), capture)
    const error = (await api.upload(new File(["x"], "a.txt")).catch((e: unknown) => e)) as AgentError
    expect(error).toBeInstanceOf(AgentError)
    expect(error.message).toBe("Upload a CSV or Excel file (.csv, .xlsx, .xls).")
    expect(error.code).toBe("file_type")
  })

  test("a download keeps the workbook and its name", async () => {
    const zip = new Uint8Array([80, 75, 3, 4])
    const capture = capturingFetch(async () => new Response(zip, {
      status: 200,
      headers: { "content-type": WORKBOOK_TYPE, "content-disposition": "attachment; filename*=utf-8''Sales%20overview.twbx" },
    }))
    const api = createApi(fakeKit(capture, 200, {}), capture)
    const file = await api.exportWorkbook("d1")
    expect(file.name).toBe("Sales overview.twbx")
    expect(new Uint8Array(await file.blob.arrayBuffer())).toEqual(zip)
  })

  test("findings and the AI summary go to their own routes", async () => {
    const seen: string[] = []
    const kit: AgentApi = {
      async request({ method, path, body }) {
        seen.push(`${method} ${path} ${JSON.stringify(body ?? null)}`)
        return { version: 2, findings: [{ chart_id: "c1", text: "West leads Sales with 50% of the total (500)." }], summary: null, message: "no AI" } as never
      },
      stream: async () => {
        throw new Error("unused")
      },
    }
    const api = createApi(kit, capturingFetch(fetch))
    expect((await api.findings("d1")).findings[0].chart_id).toBe("c1")
    expect((await api.summary("d1", "dm/a")).message).toBe("no AI")
    expect(seen).toEqual(["GET /dashboards/d1/findings null", 'POST /dashboards/d1/summary {"model":"dm/a"}'])
  })

  test("file names and plain errors", () => {
    expect(fileName('attachment; filename="a.twbx"')).toBe("a.twbx")
    expect(fileName(null)).toBe("Dashboard.twbx")
    // DataMondo's gateway drops Content-Disposition: the title names the file, made safe.
    expect(fileName(null, 'Sales: "Q3" / West.')).toBe("Sales Q3 West.twbx")
    expect(fileName(null, " ?? ")).toBe("Dashboard.twbx")
    expect(toAgentError(new AgentApiError("network")).message).toBe("Tableau Builder couldn't be reached. Check your connection and try again.")
  })
})

describe("data panel", () => {
  test("columns are judged by their counts, never their names", () => {
    expect(health(col("A", { nulls: 600 }), 600)).toBe("empty")
    expect(health(col("B", { distinct: 1 }), 600)).toBe("constant")
    expect(health(col("C", { nulls: 400, distinct: 50 }), 600)).toBe("sparse")
    expect(health(col("D", { distinct: 600 }), 600)).toBe("unique")
    expect(health(col("Sales", { type: "number", role: "measure", distinct: 600 }), 600)).toBe("ok")
    expect(health(col("Order Date", { type: "date", distinct: 600 }), 600)).toBe("ok")
    expect(percentFilled(col("C", { nulls: 150 }), 600)).toBe(75)
    expect(filledText(col("C", { nulls: 598 }), 600)).toBe("under 1%")
    expect(filledText(col("C", { nulls: 1 }), 600)).toBe("over 99%")
    expect(filledText(col("C", { nulls: 600 }), 600)).toBe("0%")
    const messy = { row_count: 600, columns: [...profile.columns, col("Notes", { nulls: 590 }), col("Client", { distinct: 1 })] }
    expect(describeData(messy)).toBe("8 columns, 600 rows: 6 ready, 1 mostly empty and 1 same in every row")
    expect(describeValues(col("Sales", { type: "number", min: 2, max: 1500 }))).toBe("2 to 1,500")
    expect(describeValues(col("Region", { top_values: [{ value: "West", count: 9 }, { value: "East", count: 4 }] }))).toBe("most often West, East")
  })

  test("the panel lists each column with its tag and use", () => {
    const spec = { spec_version: 1, title: "T", dataset_id: "d", grid: { columns: 12, row_height: 80 }, filters: [],
      charts: [chart()], theme: { palette: "tableau10", font_size: "normal" } } as Spec
    const one = [{ id: "d", key: "s1", file_name: "orders.csv", sheet: null, sheets: [], row_count: 600, profile }]
    const html = renderToStaticMarkup(<DataPanel sources={one} spec={spec} onClose={() => {}} />)
    expect(html).toContain("orders.csv")
    expect(html).not.toContain("Add a data file") // only the owner adds files
    expect(html).not.toContain("its own data source") // one file: nothing to explain
    expect(html).toContain("6 columns, 600 rows: 6 ready")
    expect(html).toContain("Region")
    expect(html).toContain("in 1 chart")
    expect(html).toContain('aria-label="100% filled in"')
  })
})

describe("layout sketch", () => {
  test("each chart gets its box and glyph, and a plain description", () => {
    const layout = [
      { type: "kpi", col: 0, row: 0, w: 6, h: 2 }, { type: "kpi", col: 6, row: 0, w: 6, h: 2 },
      { type: "line", col: 0, row: 2, w: 8, h: 4 }, { type: "pie", col: 8, row: 2, w: 4, h: 4 },
    ] as LayoutBox[]
    const html = renderToStaticMarkup(<Sketch layout={layout} />)
    expect(html.match(/<rect /g)?.length).toBe(4)
    expect(html).toContain('data-type="pie"')
    expect(html).toContain('viewBox="0 0 120 42"')
    expect(describeLayout(layout)).toBe("4 charts: 2 numbers, a line and a pie")
    expect(describeLayout([])).toBe("No charts yet")
    expect(describeLayout(layout.slice(3))).toBe("1 chart: a pie")
  })
})

describe("chart menu rules", () => {
  test("suggestions come from the data's shape and fit the selection", () => {
    const top = profile.columns.map((c) => (c.name === "Category" ? { ...c, top_values: [{ value: "Furniture", count: 300 }] } : c))
    const data = { ...profile, columns: top }
    const spec = { spec_version: 1, title: "T", dataset_id: "d", grid: { columns: 12, row_height: 80 }, filters: [],
      charts: [chart()], theme: { palette: "tableau10", font_size: "normal" } } as Spec
    expect(suggestions(data, spec, null)).toEqual([
      "Add a chart of Profit by Category",
      "Show Sales by month of Order Date",
      "Add a filter for Category = Furniture",
      "Add a number for the average Sales",
    ])
    expect(suggestions(data, spec, chart())).toEqual([
      "Show this by month of Order Date",
      "Sort this from highest to lowest",
      "Split this by Category",
      "Show Profit here instead of Sales",
    ])
    const sparse = { ...data, columns: data.columns.map((c) => (c.role === "measure" ? { ...c, nulls: 500 } : c)) }
    expect(suggestions(sparse, spec, null).some((t) => t.includes("Sales") || t.includes("Profit"))).toBe(false)
    // A number the AI marked as a code (an id) is never offered as an amount.
    const coded = { ...data, columns: data.columns.map((c) => (c.name === "Profit" ? { ...c, code: true } : c)) }
    expect(suggestions(coded, spec, null).some((t) => t.includes("Profit"))).toBe(false)
    expect(suggestions(coded, spec, chart()).some((t) => t.includes("Profit"))).toBe(false)
  })

  test("map only when a place column exists", () => {
    expect(typesFor(profile)).toContain("map")
    expect(typesFor({ ...profile, columns: profile.columns.filter((c) => !c.geo) })).not.toContain("map")
    expect(xFields(profile, "map").map((c) => c.name)).toEqual(["State"])
  })

  test("changing the type picks fields the new type needs", () => {
    expect(changeType(chart(), "scatter", profile)).toEqual([
      { op: "set_chart_type", chart_id: "c1", type: "scatter" },
      { op: "set_field", chart_id: "c1", axis: "x", field: "Sales" },
    ])
    const stacked = changeType(chart(), "bar_stacked", profile)
    expect(stacked.at(-1)).toEqual({ op: "set_color", chart_id: "c1", field: "State", value: null })
  })

  test("clicking a bar offers a filter; dates and scatter don't", () => {
    expect(filterTo(chart(), "West")).toEqual({ op: "add_filter", scope: "c1", filter: { field: "Region", op: "in", values: ["West"] } })
    expect(filterTo(chart({ x: { field: "Order Date", date_part: "month" } }), "2024-01-01")).toBeNull()
    expect(describeFilter({ field: "Order Date", op: "last_n", n: 3, unit: "month" })).toBe("Order Date: last 3 months")
  })

  test("the menu shows the chart's choices and the clicked filter", () => {
    const html = renderToStaticMarkup(<ChartMenu chart={chart()} profile={profile} clicked="West" busy={false} onOps={() => {}} onClose={() => {}} />)
    expect(html).toContain('<span class="dd-value">Bars</span>') // the chosen type
    expect(html).toContain("Filter to West")
    expect(html).toContain("Remove chart")
  })
})

describe("preview", () => {
  test("bars use the rows as they are, sorted as the spec says", () => {
    const spec = main(toVegaLite(chart({ sort: { by: "y", dir: "desc" } }), [{ x: "West", y: 10 }, { x: null, y: 2 }], profile.columns, look)) as never as {
      mark: { type: string }; encoding: { x: { sort: string } }; data: { values: { x: unknown }[] }
    }
    expect(spec.mark.type).toBe("bar")
    expect(spec.encoding.x.sort).toBe("-y")
    expect(spec.data.values[1].x).toBe("Null")
  })

  test("horizontal bars sort by value too; many bar names are slanted", () => {
    const flat = main(toVegaLite(chart({ type: "bar_horizontal", sort: { by: "y", dir: "desc" } }), [], profile.columns, look)) as never as {
      encoding: { y: { sort: string } }
    }
    expect(flat.encoding.y.sort).toBe("-x")
    const rows = "abcdefgh".split("").map((x, i) => ({ x, y: i }))
    const tall = main(toVegaLite(chart(), rows, profile.columns, look)) as never as { encoding: { x: { axis: { labelAngle: number } } } }
    expect(tall.encoding.x.axis.labelAngle).toBe(-40)
  })

  test("a monthly line is temporal; heat maps color by the value", () => {
    const line = toVegaLite(chart({ type: "line", x: { field: "Order Date", date_part: "month" } }), [], profile.columns, look) as never as {
      encoding: { x: { type: string; timeUnit: string } }
    }
    expect(line.encoding.x).toMatchObject({ type: "temporal", timeUnit: "yearmonth" })
    // The tooltip reads the date as a date ("Mar 2024"), never as milliseconds.
    const tip = (line as never as { encoding: { tooltip: object[] } }).encoding.tooltip[0]
    expect(tip).toMatchObject({ field: "x", type: "temporal", timeUnit: "yearmonth", format: "%b %Y" })
    const heat = toVegaLite(chart({ type: "heatmap", color: { field: "Category", value: null } }), [], profile.columns, look) as never as {
      encoding: { color: { field: string; scale: { range: string[] } } }
    }
    expect(heat.encoding.color.field).toBe("y")
    // The same ramp the Tableau sheet carries (twb.py HEAT_RAMP).
    expect(heat.encoding.color.scale.range).toEqual(["#bce4d8", "#2c5985"])
    expect(toVegaLite(chart({ type: "kpi", x: null }), [], profile.columns, look)).toBeNull()
  })

  test("numbers and KPI cards", () => {
    expect(formatNumber(604309.21)).toBe("604,309")
    expect(formatNumber(21.5)).toBe("21.5")
    expect(formatNumber(2_500_000)).toBe("2.5M")
    expect(formatNumber(null)).toBe("Null")
    const html = renderToStaticMarkup(
      <ChartCard chart={chart({ type: "kpi", x: null, title: "Total Sales" })} rows={[{ y: 604309.21 }]} truncated={false} columns={profile.columns} dark={false} selected onSelect={() => {}} onMarkClick={() => {}} />,
    )
    expect(html).toContain("604.3K") // shortened as the workbook shortens it
    expect(html).toContain("Sum of Sales")
  })

  test("a number card's number is shortened as the workbook shortens it", () => {
    expect(shortNumber(204_114, null)).toBe("204.1K")
    expect(shortNumber(-2_500_000, "integer")).toBe("-2.5M")
    expect(shortNumber(3e9, null)).toBe("3.0B")
    expect(shortNumber(9_999, "integer")).toBe("9,999")
    expect(shortNumber(250_000, "percent")).toBe("25,000,000.0%")
    expect(shortNumber(null, null)).toBe("Null")
  })

  test("bars show their values and charts draw no grid or axis lines, as in the workbook", () => {
    const rows = [{ x: "West", y: 1200 }, { x: "East", y: 800 }]
    type Layer = { mark: { type: string }; encoding: { text?: { field: string } } }
    const bars = toVegaLite(chart(), rows, profile.columns, look) as never as { layer: Layer[]; config: { axis: Record<string, unknown> } }
    expect(bars.layer.map((l) => l.mark.type)).toEqual(["bar", "text"])
    expect(bars.layer[1].encoding.text?.field).toBe("y")
    expect(bars.config.axis).toMatchObject({ grid: false, domain: false, ticks: false })
    // Bars split by a color have no labels (the workbook shows none either).
    const split = toVegaLite(chart({ color: { field: "Region", value: null } }), rows, profile.columns, look) as never as { layer?: unknown }
    expect(split.layer).toBeUndefined()
  })
})

describe("start", () => {
  test("only data files up to 50 MB", () => {
    for (const name of ["sales.csv", "sales.XLSX", "sales.tsv", "notes.txt", "a.ods", "a.xlsm", "a.xlsb", "a.json", "a.ndjson", "a.parquet"]) {
      expect(fileProblem(new File(["a"], name))).toBeNull()
    }
    expect(fileProblem(new File(["a"], "report.pdf"))).toBe(TYPES_MESSAGE)
  })

  test("dashboards list and dates", () => {
    const now = new Date(2026, 11, 5)
    expect(formatDate(new Date(2025, 10, 2).toISOString(), now)).toBe("2 Nov 2025")
    const html = renderToStaticMarkup(<Library items={[summary({ title: "Sales overview" })]} othersLabel="Shared with you" onOpen={() => {}} />)
    expect(html).toContain("Sales overview")
    expect(renderToStaticMarkup(<Library items={[]} othersLabel="Shared with you" onOpen={() => {}} />)).toContain("No dashboards yet")
  })

  test("own dashboards and shared ones are listed apart, with the owner's name", () => {
    const items = [summary({ id: "a", shared: true }), summary({ id: "b", mine: false, owner: { user_id: "u2", name: "Bea Test" } })]
    const member = splitDashboards(items, false)
    expect(member.mine.map((d) => d.id)).toEqual(["a"])
    expect(member.others.map((d) => d.id)).toEqual(["b"])
    expect(member.othersTitle).toBe("Shared with you")
    expect(splitDashboards(items, true).othersTitle).toBe("In your organization")
    const html = renderToStaticMarkup(<Library items={items} othersLabel={member.othersTitle} onOpen={() => {}} />)
    expect(html).toContain("Bea Test") // someone else's: their name, and "Team"
    expect(html).toContain(">Team<")
    expect(html).toContain(">Shared<") // one's own, shared
    expect(html).toContain("Shared with you <span")
    // Tabs and search: own, others, and by title, file or owner.
    expect(libraryItems(items, "mine", "").map((d) => d.id)).toEqual(["a"])
    expect(libraryItems(items, "others", "").map((d) => d.id)).toEqual(["b"])
    expect(libraryItems(items, "all", "bea").map((d) => d.id)).toEqual(["b"])
  })

  test("history labels and the model picker", () => {
    expect(describeSource("ai_create")).toBe("Upload (AI)")
    expect(describeSource("restore")).toBe("Restored")
    const now = new Date(2026, 11, 14, 18, 0)
    expect(when(new Date(2026, 11, 14, 9, 5).toISOString(), now)).toBe("Today 09:05")
    expect(when(new Date(2026, 11, 2, 9, 5).toISOString(), now)).toBe("2 Dec 09:05")
    const picker = renderToStaticMarkup(<ModelPicker models={["dm/a", "dm/b"]} model="dm/b" onModel={() => {}} />)
    expect(picker).toContain('aria-label="AI model"')
    expect(picker).toContain('<span class="dd-value">b</span>')
    expect(modelName("gemini/gemini-3.8-flash")).toBe("gemini-3.8-flash")
    expect(initials("Ana Test")).toBe("AT")
    expect(initials("bea")).toBe("B")
    expect(initials(" ")).toBe("?")
  })

  test("a chart whose values are all the same still gets an axis, not NaN", () => {
    expect(flatScale([{ y: 0 }, { y: 0 }])).toEqual({ scale: { domain: [0, 1] } })
    expect(flatScale([{ y: -5 }])).toEqual({ scale: { domain: [-5, 0] } })
    expect(flatScale([])).toEqual({ scale: { domain: [0, 1] } })
    expect(flatScale([{ y: 1 }, { y: 2 }])).toEqual({})
  })

  test("the share panel starts from who the dashboard is shared with", () => {
    const api = { members: async () => [], share: async () => ({}) as Dashboard }
    const dash = { id: "d", sharing: { org: true, people: [{ user_id: "u2", name: "Bea Test" }] } } as Dashboard
    const html = renderToStaticMarkup(<SharePanel api={api} dashboard={dash} onShared={() => {}} onClose={() => {}} />)
    expect(html).toContain("Everyone in your organization")
    expect(html).toContain('checked=""')
    expect(html).toContain("Bea Test")
    expect(html).toContain('aria-label="Remove Bea Test"')
    expect(html).toContain("Shared with 1 person")
  })

  test("a search result is one button that adds or takes out the person", () => {
    const ana = { user_id: "u1", name: "Ana Long-Name", email: "ana.with.a.very.long.address@example.com" }
    const row = renderToStaticMarkup(<PersonRow member={ana} added={false} onToggle={() => {}} />)
    expect(row.startsWith("<button")).toBe(true)
    expect(row).toContain('aria-pressed="false"')
    expect(row).toContain(">Add<")
    expect(renderToStaticMarkup(<PersonRow member={ana} added onToggle={() => {}} />)).toContain(">Added</span>")
    const once = togglePerson([], ana)
    expect(once).toEqual([{ user_id: "u1", name: "Ana Long-Name" }])
    expect(togglePerson(once, ana)).toEqual([])
    // Someone with no name in DataMondo shows their email once, not twice.
    const bare = { user_id: "u3", name: "x@example.com", email: "x@example.com" }
    expect(renderToStaticMarkup(<PersonRow member={bare} added={false} onToggle={() => {}} />).split("x@example.com").length).toBe(2)
  })
})

describe("AI usage", () => {
  test("tokens read short and each AI action says what it used", async () => {
    const { formatTokens, describeUsage } = await import("./components/UsagePanel")
    expect([formatTokens(850), formatTokens(1234), formatTokens(10_000), formatTokens(54_321), formatTokens(1_250_000)]).toEqual([
      "850", "1.2k", "10k", "54k", "1.3M",
    ])
    expect(formatTokens(2000)).toBe("2k")
    expect(describeUsage({ calls: 1, input_tokens: 1000, output_tokens: 200, models: ["anthropic/claude-haiku-5-5"] })).toBe("1.2k tokens · claude-haiku-5-5")
    expect(describeUsage({ calls: 2, input_tokens: 100, output_tokens: 20, models: ["m"] })).toBe("120 tokens · m · 2 tries")
    expect(describeUsage({ calls: 0, input_tokens: 0, output_tokens: 0, models: [] })).toBeNull()
    expect(describeUsage(undefined)).toBeNull()
  })
})

describe("layout", () => {
  test("the chat's width stays between its limits", async () => {
    const { clampWidth, CHAT_MIN, CHAT_MAX, savedWidth, CHAT_DEFAULT } = await import("./components/Splitter")
    expect(clampWidth(100)).toBe(CHAT_MIN)
    expect(clampWidth(5000)).toBe(CHAT_MAX)
    expect(clampWidth(401.6)).toBe(402)
    expect(savedWidth()).toBe(CHAT_DEFAULT) // nothing kept yet, or no storage in the frame
  })

  test("the composer names the chart it edits and can let go of it", async () => {
    const { ChatPanel } = await import("./components/ChatPanel")
    const html = renderToStaticMarkup(
      <ChatPanel messages={[]} selectedTitle="Sales by region" onClearSelection={() => {}} busy={false} onSend={async () => true} models={["dm/a"]} onModel={() => {}} />,
    )
    expect(html).toContain("Editing <strong>Sales by region</strong>")
    expect(html).toContain('aria-label="Stop editing this chart"')
    expect(html).toContain("What should change in this chart?")
    const plain = renderToStaticMarkup(<ChatPanel messages={[]} selectedTitle={null} busy={false} onSend={async () => true} />)
    expect(plain).not.toContain("Editing")
  })
})

describe("several data files", () => {
  const targets: Profile = {
    row_count: 12,
    columns: [
      { name: "Region", type: "text", role: "dimension", nulls: 0, distinct: 4, min: null, max: null, top_values: [], geo: null },
      { name: "Target", type: "number", role: "measure", nulls: 0, distinct: 12, min: 101, max: 403, top_values: [], geo: null },
    ],
  } as Profile
  const sources = [
    { id: "a", key: "s1", file_name: "orders.csv", sheet: null, sheets: [], row_count: 600, profile },
    { id: "b", key: "s2", file_name: "targets.csv", sheet: null, sheets: [], row_count: 12, profile: targets },
  ]
  const spec = { spec_version: 1, title: "T", dataset_id: "d", grid: { columns: 12, row_height: 80 },
    filters: [{ id: "f1", source: "s2", field: "Region", op: "in", values: ["West"] }],
    charts: [chart(), { ...chart(), id: "c2", source: "s2", x: { field: "Region", date_part: null }, y: { field: "Target", agg: "sum" } }],
    theme: { palette: "tableau10", font_size: "normal" } } as Spec

  test("each chart reads its own file; old dashboards use the first", () => {
    const dash = { dataset: sources[0], sources } as unknown as Dashboard
    expect(sourceOf(dash, spec.charts[1]).file_name).toBe("targets.csv")
    expect(sourceOf(dash, spec.charts[0]).file_name).toBe("orders.csv")
    const old = { dataset: sources[0] } as unknown as Dashboard
    expect(sourceOf(old, spec.charts[1]).key).toBe("s1")
  })

  test("moving a chart to another file keeps the fields it has, picks others, drops its own filters", () => {
    const c = { ...chart(), filters: [{ id: "f9", field: "Category", op: "in" as const, values: ["Furniture"] }] }
    expect(moveToSource(c, "s2", targets)).toEqual([
      { op: "remove_filter", scope: "c1", filter_id: "f9" },
      { op: "set_source", chart_id: "c1", source: "s2" },
      { op: "set_field", chart_id: "c1", axis: "y", field: "Target", agg: "sum" },
    ])
    // The same column names carry over.
    expect(moveToSource(spec.charts[1], "s1", profile)).toEqual([
      { op: "set_source", chart_id: "c2", source: "s1" },
      { op: "set_field", chart_id: "c2", axis: "y", field: "Sales", agg: "sum" },
    ])
  })

  test("the Data panel lists every file and lets the owner add more", () => {
    expect(fileUses(spec, "s2")).toBe(2)
    expect(fileUses(spec, "s1")).toBe(1)
    const html = renderToStaticMarkup(<DataPanel sources={sources} spec={spec} onAdd={() => {}} onRemove={() => {}} onClose={() => {}} />)
    expect(html).toContain("orders.csv")
    expect(html).toContain("targets.csv")
    expect(html).toContain("Add a data file")
    expect(html).toContain("Each file is its own data source in Tableau")
    expect(html).not.toContain("Remove this file") // the first file always stays
  })

  test("chart settings offer the data files only when there are several", () => {
    const many = renderToStaticMarkup(<ChartMenu chart={spec.charts[1]} profile={targets} sources={sources} clicked={undefined} busy={false} onOps={() => {}} onClose={() => {}} />)
    expect(many).toContain("Data file")
    expect(many).toContain("targets.csv")
    const one = renderToStaticMarkup(<ChartMenu chart={spec.charts[0]} profile={profile} sources={sources.slice(0, 1)} clicked={undefined} busy={false} onOps={() => {}} onClose={() => {}} />)
    expect(one).not.toContain("Data file")
  })

  test("several files can be dropped at once, up to eight", () => {
    const file = (name: string) => new File(["a"], name)
    expect(filesProblem([file("a.csv"), file("b.xlsx")])).toBeNull()
    expect(filesProblem([file("a.csv"), file("b.pdf")])).toBe(`b.pdf: ${TYPES_MESSAGE}`)
    expect(filesProblem(Array.from({ length: 9 }, (_, i) => file(`${i}.csv`)))).toContain("at most 8")
  })
})

describe("files too large for DataMondo", () => {
  test("text files go compressed when that makes them smaller; others go as they are", async () => {
    const csv = new File(["Region,Sales\n" + "West,100\n".repeat(20000)], "orders.csv")
    const packed = await packFile(csv)
    expect(packed.encoding).toBe("gzip")
    expect(packed.body.size).toBeLessThan(csv.size / 5)
    const back = await new Response(packed.body.stream().pipeThrough(new DecompressionStream("gzip"))).text()
    expect(back).toBe(await csv.text())
    expect((await packFile(new File([new Uint8Array(100_000)], "book.xlsx"))).encoding).toBeNull()
    expect((await packFile(new File(["a,b\n1,2"], "tiny.csv"))).encoding).toBeNull()
  })

  test("DataMondo's own size refusal says so; ours keeps its message", () => {
    const gateway = new AgentApiError("http", 413, undefined)
    expect(toAgentError(gateway, { error: { message: "Request body too large" } }).message).toBe(TOO_LARGE_FOR_DATAMONDO)
    const ours = toAgentError(gateway, { error: { code: "file_too_large", message: "The file is larger than 50 MB." } })
    expect(ours.message).toBe("The file is larger than 50 MB.")
  })

  test("a failed file is named, with how many got in", () => {
    const f = (n: string) => new File(["x"], n)
    const files = [f("a.csv"), f("b.csv"), f("big.csv")]
    expect(addedMessage(files, files[2], "Too large.")).toBe("Added 2 of 3 files. big.csv wasn't added: Too large.")
    expect(addedMessage(files, files[0], "Too large.")).toBe("Added none of 3 files. a.csv wasn't added: Too large.")
    expect(addedMessage([files[2]], files[2], "Too large.")).toBe("big.csv wasn't added: Too large.")
  })
})

describe("large files go in pieces", () => {
  test("a body is cut into ordered pieces that join back exactly", async () => {
    const bytes = new Uint8Array(PIECE * 2 + 123).map((_, i) => i % 251)
    const parts = piecesOf(new Blob([bytes]))
    expect(parts.map((p) => p.size)).toEqual([PIECE, PIECE, 123])
    const joined = new Uint8Array(await new Blob(parts).arrayBuffer())
    expect(joined).toEqual(bytes)
    expect(piecesOf(new Blob([new Uint8Array(10)]))).toHaveLength(1)
  })

  test("a 50 MB file is about a hundred pieces, each well under DataMondo's limit", () => {
    expect(Math.ceil((50 * 1024 * 1024) / PIECE)).toBe(100)
    expect(PIECE).toBeLessThan(1024 * 1024)
  })
})

describe("whole first, pieces when DataMondo refuses", () => {
  type Req = { method: string; path: string; body?: unknown }
  const fake = (limit: number) => {
    const seen: string[] = []
    const request = async ({ method, path, body }: Req) => {
      const size = body instanceof FormData ? [...body.values()].reduce((n: number, v: unknown) => n + (v instanceof Blob ? v.size : String(v).length), 0) : 0
      if (size > limit) {
        seen.push(`${path} refused`)
        throw new AgentApiError("http", 413, undefined)
      }
      seen.push(path.replace(/[0-9a-f-]{36}/, "<id>") + (body instanceof FormData && body.get("index") !== null ? `#${body.get("index")}` : ""))
      if (path === "/uploads") return { upload_id: "11111111-2222-3333-4444-555555555555" }
      return { dashboard: { id: "d" } }
    }
    const api = createApi({ request } as unknown as AgentApi, { take: () => undefined, takeWorkbook: () => undefined } as never)
    return { api, seen }
  }
  const book = new File([new Uint8Array(PIECE * 2 + 10)], "book.xlsx")

  test("a file DataMondo lets through goes in one request", async () => {
    const { api, seen } = fake(100 * 1024 * 1024)
    await api.upload(book)
    expect(seen).toEqual(["/datasets"])
  })

  test("a refused file goes again in pieces, then by its upload id", async () => {
    const { api, seen } = fake(1024 * 1024)
    const progress: number[] = []
    await api.addFile("d", book, 3, (p) => progress.push(p))
    expect(seen).toEqual(["/dashboards/d/files refused", "/uploads", "/uploads/<id>/pieces#0", "/uploads/<id>/pieces#1", "/uploads/<id>/pieces#2", "/dashboards/d/files"])
    expect(progress.at(-1)).toBe(1)
  })
})

describe("the Data pane", () => {
  test("hints say what matters: a problem first, then calculated, aggregation or values", () => {
    expect(fieldHint(col("Notes", { nulls: 450 }), 600)).toBe("75% empty")
    expect(fieldHint(col("Margin", { type: "number", role: "measure", distinct: 500, formula: "[A] / [B]" }), 600)).toBe("calculated")
    expect(fieldHint(col("Sales", { type: "number", role: "measure", distinct: 600, default_agg: "avg" }), 600)).toBe("average")
    expect(fieldHint(col("Sales", { type: "number", role: "measure", distinct: 600 }), 600)).toBe("sum")
    expect(fieldHint(col("Region"), 600)).toBe("4 values")
  })

  test("search finds names and labels; hidden fields only when asked", () => {
    const cols = [col("Region", { label: "Sales area" }), col("State", { hidden: true }), col("Category")]
    expect(visibleFields(cols, "area", false).map((c) => c.name)).toEqual(["Region"])
    expect(visibleFields(cols, "", false).map((c) => c.name)).toEqual(["Region", "Category"])
    expect(visibleFields(cols, "", true).map((c) => c.name)).toEqual(["Region", "State", "Category"])
  })

  const two = [
    { id: "a", key: "s1", file_name: "orders.csv", sheet: null, sheets: [], row_count: 600, profile },
    { id: "b", key: "s2", file_name: "targets.csv", sheet: null, sheets: [], row_count: 4, profile: { row_count: 4, columns: [col("Region"), col("Target", { type: "number", role: "measure" })] } },
  ]

  test("linking starts on a field both files have", () => {
    const html = renderToStaticMarkup(<LinkForm sources={two} main="s1" busy={false} onLink={async () => {}} onCancel={() => {}} />)
    expect(html).toContain("orders.csv")
    expect(html).toContain('aria-label="Field of orders.csv" aria-haspopup="listbox" aria-expanded="false"><span class="dd-value">Region</span>')
    expect(html).toContain("Link files")
  })

  test("stacking needs two files ticked", () => {
    const html = renderToStaticMarkup(<StackForm sources={two} busy={false} onStack={async () => {}} onCancel={() => {}} />)
    expect((html.match(/checked=""/g) ?? []).length).toBe(2)
    expect(html).toContain("Stack files")
  })
})

describe("field labels and explanations in the preview", () => {
  const labelled = profile.columns.map((c) => (c.name === "Sales" ? { ...c, label: "Revenue" } : c))

  test("charts use a field's label", () => {
    expect(shownName(labelled, "Sales")).toBe("Revenue")
    expect(shownName(labelled, "Region")).toBe("Region")
    expect(yTitle(chart(), labelled)).toBe("Sum of Revenue")
    const spec = main(toVegaLite(chart(), [{ x: "West", y: 1 }], labelled, look)) as never as { encoding: { y: { title: string } } }
    expect(spec.encoding.y.title).toBe("Sum of Revenue")
  })

  test("points an explanation names stay bright, the others fade", () => {
    const spec = main(toVegaLite(chart(), [{ x: "West", y: 1 }, { x: "East", y: 2 }], profile.columns, { ...look, highlight: ["West"] })) as never as {
      encoding: { opacity: { condition: { test: string }; value: number } }
    }
    expect(spec.encoding.opacity.condition.test).toContain('"West"')
    expect(spec.encoding.opacity.value).toBe(0.3)
    const plain = main(toVegaLite(chart(), [{ x: "West", y: 1 }], profile.columns, look)) as never as { encoding: Record<string, unknown> }
    expect(plain.encoding.opacity).toBeUndefined()
  })

  test("the selected chart shows its tools and its explanation", () => {
    const html = renderToStaticMarkup(
      <ChartCard
        chart={chart()}
        rows={[{ x: "West", y: 1 }]}
        truncated={false}
        columns={profile.columns}
        dark={false}
        selected
        onSelect={() => {}}
        onMarkClick={() => {}}
        onExplain={() => {}}
        onSettings={() => {}}
        explanation={{ version: 1, chart_id: "c1", summary: "West leads.", unusual: [{ x: "West", color: null, why: "Twice the rest." }], message: null, usage: null }}
      />,
    )
    expect(html).toContain("Explain")
    expect(html).toContain("Chart settings")
    expect(html).toContain("West leads.")
    expect(html).toContain("Twice the rest.")
    expect(html).not.toContain("Remove chart") // only the owner gets it
  })
})

describe("number formats and moving charts between files", () => {
  test("a measure's format shows in KPIs, tables and axes; counts stay whole numbers", () => {
    const cols = profile.columns.map((c) => (c.name === "Sales" ? { ...c, format: "percent" as const } : c))
    expect(valueFormat(chart(), cols)).toBe("percent")
    expect(valueFormat(chart({ y: { field: "Sales", agg: "count" } }), cols)).toBeNull()
    expect(formatAs(0.1234, "percent")).toBe("12.3%")
    expect(formatAs(1234.5, "decimal")).toBe("1,234.50")
    expect(formatAs(1234.5, "integer")).toBe("1,235")
    expect(formatAs(12345, null)).toBe("12,345")
    const spec = main(toVegaLite(chart(), [{ x: "West", y: 0.5 }], cols, look)) as never as { encoding: { y: { axis: { format: string } } } }
    expect(spec.encoding.y.axis.format).toBe(".0%")
    const kpi = renderToStaticMarkup(
      <ChartCard chart={chart({ type: "kpi", x: null })} rows={[{ y: 0.25 }]} truncated={false} columns={cols} dark={false} selected={false} onSelect={() => {}} onMarkClick={() => {}} />,
    )
    expect(kpi).toContain("25.0%")
  })

  test("charts whose fields are all in a file can move onto it, in one request", () => {
    const linked: Profile = { row_count: 600, columns: [...profile.columns, col("Target", { type: "number", role: "measure" })] }
    const spec = { charts: [chart(), chart({ id: "c2", source: "s2", y: { field: "Target", agg: "sum" } }), chart({ id: "c3", source: "s3" })] } as never as Spec
    expect(chartsThatFit(spec, "s3", linked).map((c) => c.id)).toEqual(["c1", "c2"])
    expect(chartsThatFit(spec, "s1", profile).map((c) => c.id)).toEqual(["c3"]) // Target isn't in s1
    const { ops, moved } = moveChartsOps(chartsThatFit(spec, "s3", linked), "s3", linked)
    expect(moved).toBe(2)
    expect(ops).toEqual([
      { op: "set_source", chart_id: "c1", source: "s3" },
      { op: "set_source", chart_id: "c2", source: "s3" },
    ])
  })
})

describe("Tableau pages", () => {
  test("the preview marks where the workbook starts a new page, between rows of charts", async () => {
    const { pageStarts } = await import("./logic")
    const at = (row: number, h: number, col = 0, w = 12) => ({ position: { row, h, col, w } })
    const charts = [at(0, 2, 0, 3), at(2, 4, 0, 6), at(2, 4, 6, 6), at(6, 4), at(10, 4), at(14, 10)]
    expect(pageStarts({ charts, grid: { columns: 12, row_height: 80 } } as never)).toEqual([6, 14])
    expect(pageStarts({ charts: charts.slice(0, 3), grid: { columns: 12, row_height: 80 } } as never)).toEqual([])
  })
})

describe("the Data pane as a full page, and panels that resize", () => {
  const source = { id: "a", key: "s1", file_name: "orders.csv", sheet: null, sheets: [], row_count: 600, profile }
  const dash = {
    id: "d1", version: 3, title: "T", dataset: source, sources: [source],
    spec: { spec_version: 1, title: "T", dataset_id: "d", grid: { columns: 12, row_height: 80 }, filters: [], charts: [chart()], calcs: [], fields: [] },
    access: { edit: true, share: true, delete: true }, owner: { name: "Bea" },
  } as unknown as Dashboard
  const pane = async (mode: "docked" | "full") => {
    const { DataPane } = await import("./components/DataPane")
    return renderToStaticMarkup(
      <DataPane api={{} as never} dashboard={dash} sources={[source] as never} editable busy={false} mode={mode} onMode={() => {}} onCollapse={() => {}}
        edit={async () => null} onDashboard={() => {}} onAdd={() => {}} onRemove={() => {}} chart={null} model={null} onSpent={() => {}} width={360} />,
    )
  }

  test("docked, it offers the full page and keeps its width; full, it leads back to the dashboard", async () => {
    const docked = await pane("docked")
    expect(docked).toContain("Open the Data pane full page")
    expect(docked).toContain("width:360px")
    const full = await pane("full")
    expect(full).toContain('class="data-pane full"')
    expect(full).toContain("Back to the dashboard")
    expect(full).not.toContain("width:360px")
  })

  test("a panel's width stays between its limits and is kept", async () => {
    const { Resizer } = await import("./components/Resizer")
    const html = renderToStaticMarkup(<Resizer size={{ width: 340, min: 300, max: 640, set: () => {}, reset: () => {} }} edge="left" label="Assistant panel width" />)
    expect(html).toContain('role="separator"')
    expect(html).toContain('aria-valuenow="340"')
    expect(html).toContain('aria-valuemax="640"')
  })
})

describe("the start page's box", () => {
  test("attached files show their type and size; Build needs a file", () => {
    expect(fileExt("Region.csv")).toBe("CSV")
    expect(fileExt("AdventureWorks Sales.xlsx")).toBe("XLSX")
    expect(fileSize(2.5 * 1024 * 1024)).toBe("2.5 MB")
    expect(fileSize(300)).toBe("1 KB")
    const props = { busy: false, onBuild: () => {}, onAttached: () => {}, onProblem: () => {}, input: { current: null }, box: { current: null } }
    const empty = renderToStaticMarkup(<Composer {...props} attached={[]} />)
    expect(empty).toContain("Drop data files")
    expect(empty).toMatch(/<button[^>]*disabled=""[^>]*>Build workbook/)
    const one = renderToStaticMarkup(<Composer {...props} attached={[new File(["a,b"], "Region.csv")]} />)
    expect(one).toContain("Region.csv")
    expect(one).toContain("Remove Region.csv")
    expect(one).not.toMatch(/<button[^>]*disabled=""[^>]*>Build workbook/)
    expect(one).toContain("Sales overview") // a way to start
  })

  test("continue editing goes to the person's latest own dashboard", () => {
    const items = [
      summary({ id: "old", updated_at: "2026-12-01T10:00:00Z" }),
      summary({ id: "new", updated_at: "2026-12-14T10:00:00Z" }),
      summary({ id: "theirs", mine: false, updated_at: "2026-12-15T10:00:00Z" }),
    ]
    expect(latest(items)?.id).toBe("new")
    expect(latest([])).toBeNull()
  })
})

const designed = { id: "d", access: { edit: true }, spec: { theme: { palette: "tableau10", font_size: "normal" } } } as unknown as Dashboard

describe("layouts and themes", () => {
  test("a chart takes its dashboard's theme colors, as the workbook does", () => {
    const look = { dark: false, width: 400, height: 300, theme: { palette: "ocean" as const, font_size: "normal" as const } }
    const bars = toVegaLite(chart({ type: "bar_stacked", color: { field: "Category", value: null } }), [], profile.columns, look) as never as {
      config: { range: { category: string[] }; mark: { color: string } }
    }
    expect(bars.config.range.category).toEqual(THEMES.ocean.colors)
    expect(bars.config.mark.color).toBe(THEMES.ocean.colors[0])
    const heat = toVegaLite(chart({ type: "heatmap", color: { field: "Category", value: null } }), [], profile.columns, look) as never as {
      encoding: { color: { scale: { range: string[] } } }
    }
    expect(heat.encoding.color.scale.range).toEqual(THEMES.ocean.ramp)
    expect(paletteOf({ palette: "custom", colors: ["#0B5394", "#f1c232"], font_size: "normal" })).toEqual(["#0b5394", "#f1c232"])
    expect(paletteOf(undefined)).toEqual(THEMES.tableau10.colors)
  })

  test("brand colors are read from what was typed, at most 10", () => {
    expect(brandColors("#0B5394, f1c232 and #6aa84f")).toEqual(["#0b5394", "#f1c232", "#6aa84f"])
    expect(brandColors("red, blue")).toEqual([])
    expect(brandColors(Array(12).fill("#123456").join(" "))).toHaveLength(10)
  })

  test("the Design panel offers every layout and theme, and the saved designs", () => {
    const html = renderToStaticMarkup(
      <DesignPanel api={{ templates: async () => [], saveTemplate: async () => { throw new Error() }, deleteTemplate: async () => {} }} dashboard={designed} busy={false} onOps={() => {}} onClose={() => {}} />,
    )
    for (const label of Object.values(LAYOUTS)) expect(html).toContain(label)
    for (const t of Object.values(THEMES)) expect(html).toContain(t.label)
    expect(html).toContain("Save this design")
    expect(html).toContain("The Tableau workbook gets the same layout and colors.")
  })

  test("the start page offers a layout and colors, saved designs among them", () => {
    const saved = { id: "t1", name: "Board pack", boxes: [{ kind: "kpi" as const, col: 0, row: 0, w: 3, h: 2 }], theme: { palette: "sunset" as const, font_size: "normal" as const }, mine: true, can_delete: true }
    const html = renderToStaticMarkup(
      <Composer busy={false} onBuild={() => {}} attached={[]} onAttached={() => {}} onProblem={() => {}} input={{ current: null }} box={{ current: null }} design={{ boxes: saved.boxes, theme: saved.theme }} onDesign={() => {}} templates={[saved]} />,
    )
    expect(html).toContain('<span class="dd-value">Board pack</span>')
    expect(html).toMatch(/<span class="dd-value">(?:(?!<\/button>).)*Sunset<\/span>/)
    expect(layoutValue({ boxes: saved.boxes }, [saved])).toBe("saved:t1")
    expect(layoutValue({ layout: "report" })).toBe("report")
    expect(layoutValue({})).toBe("")
  })
})

describe("ready-made designs", () => {
  test("a design's page and cards drive the grid, as in the workbook", () => {
    // The standard look, light and dark (backend spec.py CARD_COLORS).
    expect(cardLook({ palette: "tableau10", font_size: "normal" })).toEqual({
      "--page": "#f4f5f7", "--card": "#ffffff", "--card-radius": "12px", "--card-border": "transparent",
    })
    expect(cardLook({ palette: "tableau10", font_size: "normal", background: "dark" })["--page"]).toBe("#16191d")
    // A design's own: square outlined cards.
    expect(cardLook({ palette: "custom", colors: ["#32548a", "#75b2c2"], font_size: "normal", page: "#f7f8fa", radius: 0, border: "#b4b4b4" })).toEqual({
      "--page": "#f7f8fa", "--card": "#ffffff", "--card-radius": "0px", "--card-border": "#b4b4b4",
    })
  })

  test("the start page shows a ready-made design once picked", () => {
    const ready = {
      id: "builtin:finance-grid", name: "Finance grid", built_in: true, description: "Square outlined cards.",
      boxes: [{ kind: "kpi" as const, col: 0, row: 0, w: 3, h: 2 }],
      theme: { palette: "custom" as const, colors: ["#32548a", "#75b2c2"], font_size: "normal" as const, radius: 0, border: "#b4b4b4" },
      mine: false, can_delete: false,
    }
    const html = renderToStaticMarkup(
      <Composer busy={false} onBuild={() => {}} attached={[]} onAttached={() => {}} onProblem={() => {}} input={{ current: null }} box={{ current: null }} design={{ boxes: ready.boxes, theme: ready.theme }} onDesign={() => {}} templates={[ready]} />,
    )
    expect(html).toContain('<span class="dd-value">Finance grid</span>')
    expect(layoutValue({ boxes: ready.boxes }, [ready])).toBe("saved:builtin:finance-grid")
    // Its colors are named after it, not "brand colors", with their swatches.
    expect(html).toMatch(/<span class="dd-value">(?:(?!<\/button>).)*Finance grid colors<\/span>/)
    expect(html).toContain("background:#32548a")
  })

  test("a number card's number keeps the card's width", () => {
    // The number's column measures its own width (container-type), so it must be told to
    // fill the card: without it the column shrank to nothing and the number to 14 px.
    const css = readFileSync(new URL("./styles.css", import.meta.url), "utf-8")
    const rule = css.match(/\.kpi-main \{[^}]*\}/)?.[0] ?? ""
    expect(rule).toContain("container-type: inline-size")
    expect(rule).toContain("width: 100%")
  })
})

describe("start page", () => {
  test("the sample file is the same every time and reads as a table", async () => {
    const { sampleCsv, sampleFile, SAMPLE_NAME } = await import("./sample")
    expect(sampleCsv()).toBe(sampleCsv())
    const lines = sampleCsv().trim().split("\n")
    expect(lines[0]).toBe("Order Date,Region,Category,Product,Quantity,Sales,Profit")
    expect(lines).toHaveLength(481)
    expect(lines.every((l) => l.split(",").length === 7)).toBe(true)
    expect(sampleFile().name).toBe(SAMPLE_NAME)
  })

  test("the box offers a sample until a file is attached, and Build workbook", () => {
    const props = { busy: false, onBuild: () => {}, onAttached: () => {}, onProblem: () => {}, input: { current: null }, box: { current: null }, onSample: () => {} }
    const empty = renderToStaticMarkup(<Composer {...props} attached={[]} />)
    expect(empty).toContain("Try sample data")
    expect(empty).toContain("Drop data files here or ")
    const one = renderToStaticMarkup(<Composer {...props} attached={[new File(["a,b"], "Region.csv")]} />)
    expect(one).not.toContain("Try sample data")
    expect(one).toContain("Add more data files here")
  })

  test("cards: sheets, the actions, sorting", () => {
    expect(sheets(1)).toBe("1 sheet")
    expect(sheets(4)).toBe("4 sheets")
    const cards = [
      { ...summaryOf("a", "Zeta", "2026-12-01T00:00:00Z") },
      { ...summaryOf("b", "Alpha", "2026-12-10T00:00:00Z") },
    ]
    expect(libraryItems(cards, "all", "", "recent").map((d) => d.id)).toEqual(["b", "a"])
    expect(libraryItems(cards, "all", "", "oldest").map((d) => d.id)).toEqual(["a", "b"])
    expect(libraryItems(cards, "all", "", "name").map((d) => d.id)).toEqual(["b", "a"])
    const html = renderToStaticMarkup(<Library items={cards} othersLabel="Shared with you" onOpen={() => {}} onDownload={() => {}} />)
    expect(html).toContain("Download Zeta as .twbx")
    expect(html).toContain(">Open<")
    expect(html).toContain("Dashboards <span class=\"head-count\">2</span>")
  })
})

function summaryOf(id: string, title: string, updated_at: string): DashboardSummary {
  return { id, title, file_name: "f.csv", updated_at, owner: { user_id: "u", name: "Ana Test" }, mine: true, shared: false, layout: [{ type: "kpi", col: 0, row: 0, w: 3, h: 2 }] }
}

describe("dropdowns", () => {
  test("a dropdown reads its options like a native select, groups included", async () => {
    const { optionsOf } = await import("./components/Select")
    const opts = optionsOf(
      <>
        <option value="">Auto</option>
        {false}
        {["a", "b"].map((v) => (
          <option key={v} value={v}>{v.toUpperCase()}</option>
        ))}
        <optgroup label="Saved">
          <option value="saved:1">Board pack</option>
        </optgroup>
      </>,
    )
    expect(opts.map((o) => [o.value, o.text, o.group ?? ""])).toEqual([["", "Auto", ""], ["a", "A", ""], ["b", "B", ""], ["saved:1", "Board pack", "Saved"]])
  })

  test("no browser list is left on the screen", async () => {
    const { readdirSync, readFileSync } = await import("node:fs")
    const dir = new URL("./components/", import.meta.url)
    const files = [...readdirSync(dir).map((f) => new URL(f, dir)), new URL("./App.tsx", import.meta.url)]
    for (const f of files) if (!String(f).endsWith("Select.tsx")) expect(readFileSync(f, "utf8")).not.toMatch(/<select\b/)
  })
})

describe("pages and filters", () => {
  test("a dashboard has one Overview page until it gets more", async () => {
    const { pageList, pageOf, chartsOn } = await import("./logic")
    expect(pageList({})).toEqual([{ id: "p1", name: "Overview" }])
    const pages = [{ id: "p1", name: "Summary" }, { id: "p3", name: "Detail" }]
    const charts = [{ page: null }, { page: "p3" }, {}]
    expect(charts.map((c) => pageOf({ pages }, c))).toEqual(["p1", "p3", "p1"])
    expect(chartsOn({ pages, charts }, "p3")).toHaveLength(1)
  })

  test("a new page gets the next id and a free name", async () => {
    const { nextPage } = await import("./components/PageBar")
    expect(nextPage({})).toEqual({ id: "p2", name: "Page 2" })
    expect(nextPage({ pages: [{ id: "p1", name: "Overview" }, { id: "p4", name: "Page 3" }] })).toEqual({ id: "p5", name: "Page 4" })
  })

  test("the bar shows the tabs, the filters and their buttons", async () => {
    const { PageBar } = await import("./components/PageBar")
    const spec = { title: "T", pages: [{ id: "p1", name: "Overview" }, { id: "p2", name: "Detail" }], filters: [{ id: "f1", field: "Region", op: "in" as const, values: ["West"] }], charts: [] } as unknown as Spec
    const html = renderToStaticMarkup(<PageBar spec={spec} sources={[]} editable busy={false} active="p2" onActive={() => {}} onOps={() => {}} />)
    expect(html).toContain('aria-selected="true" title="Double-click to rename">Detail</button>')
    expect(html).toContain('aria-label="Remove page Detail"')
    expect(html).toContain("Region: West")
    expect(html).toContain("Add filter")
    const view = renderToStaticMarkup(<PageBar spec={spec} sources={[]} editable={false} busy={false} active="p1" onActive={() => {}} onOps={() => {}} />)
    expect(view).not.toContain("Add filter")
    expect(view).not.toContain("Remove page")
  })
})

describe("selected chart bar", () => {
  test("shows metric, group by, format and Explain; view-only gets Explain alone", async () => {
    const { SelectedBar } = await import("./components/SelectedBar")
    const profile = {
      rows: 3,
      columns: [
        { name: "Region", type: "string", role: "dimension", distinct: 3, nulls: 0, top_values: [] },
        { name: "Sales", type: "number", role: "measure", distinct: 3, nulls: 0, format: "decimal" },
      ],
    } as unknown as Profile
    const chart = { id: "c1", title: "Sales by region", type: "bar", x: { field: "Region" }, y: { field: "Sales", agg: "sum" }, color: { field: null, value: null }, sort: null, filters: [], position: null } as unknown as Chart
    const html = renderToStaticMarkup(<SelectedBar chart={chart} profile={profile} source="s1" editable busy={false} onOps={() => {}} onExplain={() => {}} onClose={() => {}} />)
    for (const text of ["Selected chart", "Sales by region", "Metric", "Group by", "Format", "1,234.56", "Explain"]) expect(html).toContain(text)
    const view = renderToStaticMarkup(<SelectedBar chart={chart} profile={profile} source="s1" editable={false} busy={false} onOps={() => {}} onExplain={() => {}} onClose={() => {}} />)
    expect(view).not.toContain("Metric")
    expect(view).toContain("Explain")
  })
})

describe("number card trend", () => {
  test("the change is the last period against the one before", async () => {
    const { kpiChange, sparkPath } = await import("./components/ChartCard")
    expect(kpiChange([{ x: "a", y: 10 }, { x: "b", y: 12 }])).toBeCloseTo(20)
    expect(kpiChange([{ x: "a", y: 12 }, { x: "b", y: 9 }])).toBeCloseTo(-25)
    expect(kpiChange([{ x: "a", y: 0 }, { x: "b", y: 5 }])).toBeNull()
    expect(kpiChange([{ x: "a", y: 5 }])).toBeNull()
    expect(sparkPath([{ x: "a", y: 1 }, { x: "b", y: 3 }])).toBe("M0.0,28.0 L100.0,2.0")
  })

  test("a card shows its change and line", async () => {
    const { KpiValue } = await import("./components/ChartCard")
    const chart = { id: "k", title: "Sales", type: "kpi", x: { field: "Date", date_part: "month" }, y: { field: "Sales", agg: "sum" }, color: { field: null, value: null }, sort: null, filters: [], position: null } as unknown as Chart
    const html = renderToStaticMarkup(<KpiValue chart={chart} rows={[{ y: 22 }]} series={[{ x: "2025-01-01", y: 10 }, { x: "2025-02-01", y: 12 }]} />)
    expect(html).toContain("▲ 20%")
    expect(html).toContain("vs last month")
    expect(html).toContain("kpi-spark")
  })
})

describe("data page", () => {
  const src = (key: string, file: string, rows: number, cols: [string, number][]) =>
    ({ key, id: key, file_name: file, sheet: null, sheets: [], row_count: rows, profile: { row_count: rows, columns: cols.map(([name, distinct]) => ({ name, type: "text", role: "dimension", distinct, nulls: 0 })) } }) as unknown as Source
  test("files that share a column show how they join, one or many on each side", async () => {
    const { joinsOf } = await import("./components/DataPane")
    const orders = src("s1", "orders.csv", 100, [["Region", 4], ["Order ID", 100]])
    const targets = src("s2", "targets.csv", 4, [["Region", 4], ["Target", 4]])
    const joins = joinsOf([orders, targets])
    expect(joins.map((j) => [j.field, ...j.sides])).toEqual([["Region", "many", "1"]])
    expect(joinsOf([orders])).toEqual([])
  })
})

describe("before download", () => {
  test("lists what may differ in Tableau", async () => {
    const { preflight } = await import("./logic")
    const at = (row: number, h = 4) => ({ col: 0, row, w: 12, h })
    const spec = {
      grid: { columns: 12, row_height: 80 },
      pages: [{ id: "p1", name: "Overview" }, { id: "p2", name: "Later" }],
      charts: [
        { id: "a", title: "Sales map", type: "map", page: "p1", position: at(0) },
        { id: "b", title: "Orders", type: "bar", page: "p1", position: at(4) },
        { id: "c", title: "Long", type: "bar", page: "p1", position: at(8) },
      ],
    } as unknown as Spec
    const checks = preflight({ spec, sources: [{ file_name: "big.csv", row_count: 2_000_000 }] as unknown as Source[] }, { charts: { b: { truncated: true } } })
    const text = checks.map((c) => c.text).join("\n")
    expect(text).toContain('Page "Later" is empty')
    expect(text).toContain('Page "Overview" is taller than a screen: it becomes 2 dashboard tabs')
    expect(text).toContain('"Orders" shows its top 5,000 rows')
    expect(text).toContain('"Sales map" is a bar chart here')
    expect(checks.find((c) => c.text.startsWith("big.csv"))?.level).toBe("warn")
    expect(preflight({ spec: { ...spec, pages: [], charts: [spec.charts[1]] }, sources: [] })).toEqual([])
  })
})

describe("analytics, parameters and story (spec 5.8)", () => {
  test("a share of total reads as a percent, a rank as a whole number, with Tableau's axis names", () => {
    expect(valueFormat(chart({ calc: "pct_total" }), profile.columns)).toBe("percent")
    expect(valueFormat(chart({ calc: "rank" }), profile.columns)).toBe("integer")
    expect(yTitle(chart({ calc: "pct_total" }), profile.columns)).toBe("% of Total Sum of Sales")
    expect(yTitle(chart({ calc: "running_total" }), profile.columns)).toBe("Running Total of Sum of Sales")
  })

  test("reference lines and a second axis draw as layers; plain charts stay one layer", () => {
    const rows = [{ x: "West", y: 10, y2: 3, t0: 5 }, { x: "East", y: 4, y2: 1, t0: 2 }]
    const lines = [{ kind: "average" as const, label: null, values: [7] }, { kind: "constant" as const, label: "Goal", values: [9] }]
    type Layer = { mark: { type: string }; data?: { values: { v: number; label: string }[] }; encoding: { y?: { field: string; axis?: unknown }; tooltip?: { field: string; title: string }[] } }
    const spec = toVegaLite(chart({ y2: { field: "Profit", agg: "sum" }, tooltip: ["Profit"] }), rows, profile.columns, { ...look, lines }) as never as {
      layer: [{ layer: Layer[] }, Layer]
      resolve: { scale: { y: string } }
    }
    // The bars and their lines share one scale; the second measure has its own.
    const [shared, second] = spec.layer
    expect(shared.layer.map((l) => l.mark.type)).toEqual(["bar", "rule", "text"])
    expect(shared.layer[1].encoding.y?.axis).toEqual(shared.layer[0].encoding.y?.axis)
    expect(second.mark.type).toBe("line")
    expect(second.encoding.y?.field).toBe("y2")
    expect(spec.resolve.scale.y).toBe("independent")
    expect(shared.layer[1].data?.values).toEqual([{ v: 7, label: "Average" }, { v: 9, label: "Goal" }])
    const lineOnly = toVegaLite(chart(), rows, profile.columns, { ...look, lines }) as never as { layer: Layer[]; resolve?: unknown }
    expect(lineOnly.layer.map((l) => l.mark.type)).toEqual(["bar", "text", "rule", "text"]) // bars, their values, lines
    expect(lineOnly.resolve).toBeUndefined()
    const tips = shared.layer[0].encoding.tooltip!.map((t) => t.title)
    expect(tips).toContain("Sum of Profit")
    expect(tips).toContain("Profit")
    const plain = toVegaLite(chart({ type: "line" }), rows, profile.columns, look) as never as { layer?: unknown; encoding: object }
    expect(plain.layer).toBeUndefined()
    expect(plain.encoding).toBeDefined()
  })

  test("chart settings offer calculation, second value, lines and tooltip fields", () => {
    const html = renderToStaticMarkup(
      <ChartMenu chart={chart({ lines: [{ kind: "parameter", parameter: "Target" }], calc: "rank" })} profile={profile} clicked={undefined} busy={false} onOps={() => {}} onClose={() => {}} parameters={[{ name: "Target", type: "number", value: 5 }]} />,
    )
    for (const text of ["Analytics", "Calculation", "Rank", "Second value", "Reference lines", "A parameter", "Target", "Add a line", "Tooltip also shows"]) expect(html).toContain(text)
    const kpi = renderToStaticMarkup(<ChartMenu chart={chart({ type: "kpi", x: null })} profile={profile} clicked={undefined} busy={false} onOps={() => {}} onClose={() => {}} />)
    expect(kpi).not.toContain("Calculation")
    expect(kpi).not.toContain("Reference lines")
  })

  test("the pages bar shows each parameter as its control, and the filter's card style button", async () => {
    const { PageBar } = await import("./components/PageBar")
    const spec = {
      title: "T", charts: [],
      filters: [{ id: "f1", field: "Region", op: "in", values: ["West"], control: "multi" }],
      parameters: [
        { name: "Growth", type: "number", value: 0.1, min: 0, max: 1, step: 0.05 },
        { name: "Target", type: "number", value: 500 },
        { name: "View", type: "text", value: "All", values: ["All", "Top"] },
      ],
    } as unknown as Spec
    const html = renderToStaticMarkup(<PageBar spec={spec} sources={[]} editable busy={false} active="p1" onActive={() => {}} onOps={() => {}} />)
    expect(html).toContain('type="range"')
    expect(html).toContain('type="number"')
    expect(html).toContain("Card style for Region: West")
    expect(html).toContain("Remove parameter View")
    expect(html).toContain("Parameter")
    const view = renderToStaticMarkup(<PageBar spec={spec} sources={[]} editable={false} busy={false} active="p1" onActive={() => {}} onOps={() => {}} />)
    expect(view).not.toContain("Remove parameter")
    expect(view).toContain("Growth")
  })

  test("the Design panel has a story with a caption per page", () => {
    const dash = {
      id: "d", title: "T", version: 1, mine: true, access: { edit: true }, file_name: "s.csv",
      spec: { title: "Sales", theme: { palette: "tableau10", font_size: "normal" }, charts: [], filters: [], pages: [{ id: "p1", name: "Overview" }, { id: "p2", name: "Detail" }], story: { title: "Q4", points: [{ page: "p2", caption: "West leads." }] } },
    } as unknown as Dashboard
    const api = { templates: async () => [], saveTemplate: async () => ({}), deleteTemplate: async () => {} } as never
    const html = renderToStaticMarkup(<DesignPanel api={api} dashboard={dash} busy={false} onOps={() => {}} onClose={() => {}} />)
    for (const text of ["Story", "Story title", "Overview", "Detail", "West leads.", "Update story", "No story"]) expect(html).toContain(text)
  })
})

describe("data prep", () => {
  test("picked fixes go out in list order, with the fill method and value", async () => {
    const { cleanActions, fixCount } = await import("./components/DataPane")
    const found = [
      { action: "trim", field: "Region", count: 1, examples: [" East "] },
      { action: "fill", field: "Qty", count: 2, examples: [], methods: ["median", "mode", "value"] },
      { action: "fill", field: "Tag", count: 1, examples: [], methods: ["mode", "value"] },
      { action: "dedupe", count: 3, examples: [] },
    ] as const
    const picked = new Set(["dedupe:", "fill:Qty", "fill:Tag", "trim:Region"])
    const actions = cleanActions([...found] as never, picked, { "fill:Tag": "value" }, { "fill:Tag": "none" })
    expect(actions).toEqual([
      { action: "trim", field: "Region" },
      { action: "fill", field: "Qty", method: "median" },
      { action: "fill", field: "Tag", method: "value", value: "none" },
      { action: "dedupe" },
    ])
    expect(fixCount(found[0] as never)).toBe("1 value")
    expect(fixCount(found[1] as never)).toBe("2 empty values")
    expect(fixCount(found[3] as never)).toBe("3 rows")
  })

  test("a relationship check reads as unmatched rows and warnings", async () => {
    const { MatchReport } = await import("./components/DataPane")
    const check: RelationshipCheck = { main_rows: 100, other_rows: 3, main_unmatched: 40, other_unmatched: 1, main_side: "many", other_side: "1", warnings: ["40 rows of orders.csv have no match in goals.csv."] }
    const html = renderToStaticMarkup(<MatchReport check={check} main="orders.csv" other="goals.csv" />)
    expect(html).toContain("Unmatched: 40 of 100 rows in orders.csv, 1 of 3 in goals.csv.")
    expect(html).toContain("40 rows of orders.csv have no match in goals.csv.")
    expect(html).toContain("match-report warn")
    const clean = renderToStaticMarkup(<MatchReport check={{ ...check, main_unmatched: 0, other_unmatched: 0, warnings: [] }} main="a" other="b" />)
    expect(clean).toContain("Every row has a match")
  })

  test("the api calls the clean and relationship routes", async () => {
    const seen: string[] = []
    const kit: AgentApi = {
      async request({ method, path, body }) {
        seen.push(`${method} ${path} ${JSON.stringify(body ?? null)}`)
        return { key: "s2", suggestions: [], changes: [], dashboard: null } as never
      },
      stream: async () => {
        throw new Error("unused")
      },
    }
    const api = createApi(kit, capturingFetch(fetch))
    await api.cleanSuggestions("d1", "s1")
    await api.clean("d1", "s1", [{ action: "dedupe" }], 3)
    await api.checkRelationship("d1", "s1", "s2", [["Region", "Region"]])
    expect(seen).toEqual([
      "GET /dashboards/d1/files/s1/clean null",
      'POST /dashboards/d1/files/s1/clean {"actions":[{"action":"dedupe"}],"base_version":3}',
      'POST /dashboards/d1/relationships/check {"main":"s1","other":"s2","on":[["Region","Region"]]}',
    ])
  })
})
