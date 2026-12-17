import { applyTheme, connectHost, createAgentApi, loadLiveTheme, standaloneHost, type Host } from "@datamondo/agent-kit"
import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import { capturingFetch, createApi, SLUG } from "./api"
import { App } from "./App"
import "./styles.css"

/** Local development without DataMondo's page: a standalone host acting as a stand-in test
 * person (`?person=bea`), with `?theme=dark` for dark mode. */
function developmentHost(): Host {
  const query = new URLSearchParams(location.search)
  const person = query.get("person") ?? "ana"
  return standaloneHost(
    { theme: query.get("theme") === "dark" ? "dark" : "light", orgId: "00000000-0000-4000-8000-000000000002", userName: person },
    () => `person:${person}`,
  )
}

function showNotConnected() {
  const message = document.createElement("p")
  message.setAttribute("role", "alert")
  message.className = "not-connected"
  message.textContent = "Tableau Builder could not connect to DataMondo. Reload the page to try again."
  document.getElementById("root")!.replaceChildren(message)
}

async function start() {
  // A standalone host exists only in local development; a built screen needs DataMondo's page.
  const host = await connectHost().catch(() => (import.meta.env.DEV ? developmentHost() : undefined))
  applyTheme(host?.context().theme ?? "light")
  loadLiveTheme()
  if (!host) return showNotConnected()

  host.subscribe((context) => applyTheme(context.theme))
  host.title("Tableau Builder")
  const capture = capturingFetch()
  const api = createApi(createAgentApi({ slug: SLUG, host, fetch: capture.fetch }), capture)

  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <App api={api} onAgents={() => host.navigate("/agents")} />
    </StrictMode>,
  )
}

void start()
