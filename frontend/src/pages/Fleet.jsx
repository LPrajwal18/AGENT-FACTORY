import { useState } from 'react'
import { useSession, PageHead, Card, Pill, Icon, Stat, toast, post, money } from '../ui.jsx'

const HEALTH = { healthy: 'ok', degraded: 'warn', paused: '' }

export default function Fleet() {
  const { fleet } = useSession()
  const [picked, setCurrent] = useState(null)
  const current = picked || fleet.versions.find((v) => v.current)?.v

  return (
    <>
      <PageHead title="Deploy & fleet" desc="Deployed teams run as local processes on this PC. Better versions auto-promote; you can roll back any time.">
        <a className="btn" href="#/templates"><Icon name="templates" size={13} />Templates</a>
        <button className="btn primary" onClick={() => toast('Deployed v7 · webhook + schedule active')}><Icon name="deploy" size={13} />Deploy {current}</button>
      </PageHead>

      <div className="grid g4" style={{ marginBottom: 14 }}>
        <Stat k="Deployed teams" v={fleet.agents.length} d={`${fleet.agents.reduce((a, x) => a + x.agents, 0)} agents total`} />
        <Stat k="Runs (7d)" v={fleet.agents.reduce((a, x) => a + x.runs7d, 0)} d={`${fleet.agents.filter((x) => x.health !== 'healthy').length} teams degraded`} />
        <Stat k="Success (7d)" v={`${Math.round((fleet.agents.reduce((a, x) => a + x.success, 0) / Math.max(1, fleet.agents.length)) * 100)}%`} d="average eval score of current versions" />
        <Stat k="Cost (7d)" v={money(fleet.agents.reduce((a, x) => a + x.cost7d, 0))} d="list price, tokens from build pool" />
      </div>

      <div className="grid g-main-side">
        <Card title="Fleet" tight>
          <table className="tbl">
            <thead><tr><th>Team</th><th>Version</th><th>Trigger</th><th>Health</th><th className="num">Runs 7d</th><th className="num">Success</th><th className="num">Cost 7d</th><th>Last run</th></tr></thead>
            <tbody>
              {fleet.agents.map((a) => (
                <tr key={a.name} className="click">
                  <td><b>{a.name}</b><div className="muted xs">{a.agents} agents</div></td>
                  <td><span className="tag">{a.version}</span></td>
                  <td className="t2 small">{a.trigger}</td>
                  <td><Pill tone={HEALTH[a.health]} dot>{a.health}</Pill></td>
                  <td className="num">{a.runs7d}</td>
                  <td className="num">{a.runs7d ? `${Math.round(a.success * 100)}%` : '—'}</td>
                  <td className="num">{money(a.cost7d)}</td>
                  <td className="muted small">{a.last}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>

        <Card title="Versions" sub={fleet.agents[0]?.name} tight>
          {fleet.versions.map((v) => (
            <div key={v.v} className="list-item" style={{ alignItems: 'center' }}>
              <span className="tag">{v.v}</span>
              <div style={{ flex: 1 }}><div className="small">{v.note}</div><div className="muted xs">{v.when} · score {v.score.toFixed(2)}</div></div>
              {v.v === current
                ? <Pill tone="accent">live{v.current ? ' · auto-promoted' : ''}</Pill>
                : <button className="btn sm" onClick={async () => {
                    const r = await post(`/api/fleet/${fleet.agents[0].id || 'storefront-growth-team'}/rollback`, { version: v.v })
                    if (r?.error) return toast(r.error)
                    setCurrent(v.v); toast(`Rolled back to ${v.v}${r ? '' : ' (mock)'}`)
                  }}><Icon name="rollback" size={11} />Roll back</button>}
            </div>
          ))}
        </Card>
      </div>
    </>
  )
}
