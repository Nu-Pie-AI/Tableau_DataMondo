// Share a dashboard (docs/spec.md sections 2 and 11): with everyone in the organization, or with
// colleagues picked from DataMondo's member directory. Only the owner sees this.

import { Icon } from "./Icon"
import { useEffect, useState } from "react"
import type { Api } from "../api"
import { Avatar } from "./Avatar"
import type { Dashboard, Member, Person, Sharing } from "../types"

type Props = {
  api: Pick<Api, "members" | "share">
  dashboard: Dashboard
  onShared: (next: Dashboard) => void
  onClose: () => void
}

export function SharePanel({ api, dashboard, onShared, onClose }: Props) {
  const start: Sharing = dashboard.sharing ?? { org: false, people: [] }
  const [org, setOrg] = useState(start.org)
  const [people, setPeople] = useState<Person[]>(start.people)
  const [search, setSearch] = useState("")
  const [found, setFound] = useState<Member[]>([])
  const [error, setError] = useState<string>()
  const [busy, setBusy] = useState(false)

  // Search DataMondo's directory as the person types (2+ characters), a moment after they stop.
  useEffect(() => {
    const term = search.trim()
    if (term.length < 2) {
      setFound([])
      return
    }
    let live = true
    const timer = setTimeout(() => {
      api.members(term).then(
        (members) => {
          if (!live) return
          setFound(members)
          setError(undefined)
        },
        (e: Error) => live && setError(e.message),
      )
    }, 250)
    return () => {
      live = false
      clearTimeout(timer)
    }
  }, [api, search])

  const chosen = new Set(people.map((p) => p.user_id))
  const changed =
    org !== start.org ||
    people.length !== start.people.length ||
    people.some((p) => !start.people.some((s) => s.user_id === p.user_id))
  const searching = search.trim().length >= 2

  async function save() {
    setBusy(true)
    setError(undefined)
    try {
      onShared(await api.share(dashboard.id, org, people.map((p) => p.user_id)))
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <aside className="panel side-panel" aria-label="Share">
      <div className="pane-head panel-head">
        <h2>Share</h2>
        <button type="button" className="btn btn-quiet btn-icon" aria-label="Close" onClick={onClose}>
          <Icon name="close" />
        </button>
      </div>
      <p className="muted small">People you share with can view and download it, and make their own copy to change.</p>
      <label className="check">
        <input type="checkbox" checked={org} onChange={(e) => setOrg(e.target.checked)} />
        Everyone in your organization
      </label>
      <label className="field">
        <span>Add people</span>
        <input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search by name or email" aria-label="Find people" />
      </label>
      {found.length > 0 && (
        <ul className="people" aria-label="Matching people">
          {found.map((m) => (
            <li key={m.user_id}>
              <PersonRow member={m} added={chosen.has(m.user_id)} onToggle={() => setPeople((p) => togglePerson(p, m))} />
            </li>
          ))}
        </ul>
      )}
      {searching && found.length === 0 && !error && <p className="muted small">No one found yet. Keep typing a name or email.</p>}
      {people.length > 0 && (
        <div className="chosen" aria-label="Shared with">
          <span className="small muted">Shared with {people.length === 1 ? "1 person" : `${people.length} people`}</span>
          <div className="chips">
            {people.map((p) => (
              <span key={p.user_id} className="chip">
                <Avatar name={p.name} />
                <span className="chip-name">{p.name}</span>
                <button type="button" className="chip-x" aria-label={`Remove ${p.name}`} onClick={() => setPeople((all) => all.filter((x) => x.user_id !== p.user_id))}>
                  <Icon name="close" size={12} />
                </button>
              </span>
            ))}
          </div>
        </div>
      )}
      {error && (
        <p className="error small" role="alert">
          {error}
        </p>
      )}
      <button type="button" className="btn btn-primary" disabled={busy || !changed} onClick={save}>
        {busy ? "Saving…" : changed ? "Save sharing" : "Saved"}
      </button>
    </aside>
  )
}

/** Adds the member, or takes them out when already chosen. */
export function togglePerson(people: Person[], member: Member): Person[] {
  return people.some((p) => p.user_id === member.user_id)
    ? people.filter((p) => p.user_id !== member.user_id)
    : [...people, { user_id: member.user_id, name: member.name }]
}

/** One search result: the whole row is the button, so nothing hides off to the side. */
export function PersonRow({ member, added, onToggle }: { member: Member; added: boolean; onToggle: () => void }) {
  return (
    <button type="button" className={`person${added ? " added" : ""}`} aria-pressed={added} onClick={onToggle}>
      <Avatar name={member.name} />
      <span className="person-text">
        <span className="person-name">{member.name}</span>
        {member.email && member.email !== member.name && <span className="person-email">{member.email}</span>}
      </span>
      <span className="person-tag">{added ? <><Icon name="check" size={13} />Added</> : "Add"}</span>
    </button>
  )
}
