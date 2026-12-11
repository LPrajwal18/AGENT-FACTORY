import { useEffect, useState } from 'react'
import { useSession, PageHead, Card, Pill, Icon, Stat, toast, post, money } from '../ui.jsx'

const HEALTH = { healthy: 'ok', degraded: 'warn', failing: 'err', paused: '', idle: '' }

export default function Fleet() {
  const { fleet: polled, live } = useSession()
  const [team, setTeam] = useState(null)
  const [picked, setPicked] = useState(null)
  const [busy, setBusy] = useState(false)
  const load = (tid) => fetch(`/api/fleet?team=${encodeURIComponent(tid)}`).then((r) => (r.ok ? r.json() : null)).then((f) => f && setPicked(f)).catch(() => {})
  useEffect(() => { if (live.fleet && team) load(team) }, [team])
  const fleet = picked && picked.selected === team ? { ...polled, versions: picked.versions, selected: team } : polled
  const sel = fleet.agents.find((a) => a.id === fleet.selected) || fleet.agents[0]
  const current = fleet.versions.find((v) => v.current)?.v
  const scored = fleet.agents.filter((x) => x.success != null)

  const act = async (url, body, done) => {
    setBusy(true)
    const r = await post(url, body)
    setBusy(false)
    if (r?.error) return toast(r.error)
    toast(r ? done : `${done} (mock)`)
    if (live.fleet && sel?.id) load(sel.id)
  }

  return (
    <>
      <PageHead title="Deploy & fleet" desc="Finished briefs deploy as teams on this PC. Better versions auto-promote; you can roll back, pause, or run a team now.">
        <a className="btn" href="#/templates"><Icon name="templates" size={13} />Deploy a template</a>
      </PageHead>

      <div className="grid g4" style={{ marginBottom: 14 }}>
        <Stat k="Deployed teams" v={fleet.agents.length} d={`${fleet.agents.reduce((a, x) => a + x.agents, 0)} agents total`} />
        <Stat k="Runs (7d)" v={fleet.agents.reduce((a, x) => a + x.runs7d, 0)} d={`${fleet.agents.filter((x) => x.health === 'degraded' || x.health === 'failing').length} teams degraded or failing`} />
        <Stat k="Success (7d)" v={scored.length ? `${Math.round((scored.reduce((a, x) => a + x.success, 0) / scored.length) * 100)}%` : '—'} d="runs that finished without error" />
        <Stat k="Cost (7d)" v={money(fleet.agents.reduce((a, x) => a + x.cost7d, 0))} d="list price of tokens used" />
      </div>

      <div className="grid g-main-side">
        <Card title="Fleet" tight>
          {fleet.agents.length === 0 ? <div className="card-b muted small">No teams yet. A brief deploys its team when it finishes, or deploy a template.</div> : (
            <table className="tbl">
              <thead><tr><th>Team</th><th>Version</th><th>Trigger</th><th>Health</th><th className="num">Runs 7d</th><th className="num">Success</th><th className="num">Cost 7d</th><th>Last run</th><th /></tr></thead>
              <tbody>
                {fleet.agents.map((a) => (
                  <tr key={a.id || a.name} className="click" onClick={() => a.id && setTeam(a.id)} style={a === sel ? { background: 'var(--hover)' } : undefined}>
                    <td><b>{a.name}</b><div className="muted xs">{a.agents} agents</div></td>
                    <td><span className="tag">{a.version}</span></td>
                    <td className="t2 small">{a.trigger}</td>
                    <td><Pill tone={a.running ? 'info' : HEALTH[a.health]} dot>{a.running ? 'running' : a.health}</Pill></td>
                    <td className="num">{a.runs7d}</td>
                    <td className="num">{a.runs7d && a.success != null ? `${Math.round(a.success * 100)}%` : '—'}</td>
                    <td className="num">{money(a.cost7d)}</td>
                    <td className="muted small">{a.last}{a.last_error && <div className="xs" style={{ color: 'var(--err)' }} title={a.last_error}>{a.last_error.slice(0, 50)}</div>}</td>
                    <td style={{ whiteSpace: 'nowrap', textAlign: 'right' }} onClick={(e) => e.stopPropagation()}>
                      {a.id && <>
                        <button className="btn sm" disabled={busy || a.running || a.status === 'paused'} onClick={() => act(`/api/fleet/${a.id}/run`, {}, `${a.name} started`)}><Icon name="play" size={10} />Run</button>
                        {a.status === 'paused'
                          ? <button className="btn sm" style={{ marginLeft: 4 }} disabled={busy} onClick={() => act(`/api/fleet/${a.id}/resume`, {}, `${a.name} resumed`)}>Resume</button>
                          : <button className="btn sm" style={{ marginLeft: 4 }} disabled={busy} onClick={() => act(`/api/fleet/${a.id}/pause`, {}, `${a.name} paused`)}><Icon name="pause" size={10} />Pause</button>}
                      </>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>

        <Card title="Versions" sub={sel?.name} tight>
          {fleet.versions.length === 0 && <div className="list-item muted small">No versions yet.</div>}
          {fleet.versions.map((v) => (
            <div key={v.v} className="list-item" style={{ alignItems: 'center' }}>
              <span className="tag">{v.v}</span>
              <div style={{ flex: 1 }}><div className="small">{v.note}</div><div className="muted xs">{v.when} · score {v.score.toFixed(2)}</div></div>
              {v.v === current
                ? <Pill tone="accent">live</Pill>
                : <button className="btn sm" disabled={busy} onClick={() => act(`/api/fleet/${sel?.id || 'storefront-growth-team'}/rollback`, { version: v.v }, `Rolled back to ${v.v}`)}><Icon name="rollback" size={11} />Roll back</button>}
            </div>
          ))}
        </Card>
      </div>
    </>
  )
}
