import { useCallback, useEffect, useState } from 'react'
import { useSession, PageHead, Card, Icon, NextBtn, Avatar, Pill, toast, post, money } from '../ui.jsx'
import AgentGraph from './AgentGraph.jsx'

const PALETTE = ['Coding', 'Research', 'Data / SQL', 'Support', 'Browser', 'Sales / Email', 'QA Tester', 'Monitor', 'Manager', 'Product Manager', 'Designer']
const STATUS = { active: 'ok', benched: 'warn', fired: 'err' }
const ACTION = { hire: 'accent', promote: 'ok', retrain: 'info', bench: 'warn', unbench: 'ok', fire: 'err', fired: 'err', benched: 'warn' }
const pct = (v) => (v == null ? '—' : `${Math.round(v * 100)}%`)

// The company (persistent org across briefs): GET /api/team merges it when api/ wires company.team_payload(),
// otherwise the /api/team/{org,roster,log} routes answer directly. null when neither exists (mock).
function useCompany(merged) {
  const [c, setC] = useState(null)
  const [tick, setTick] = useState(0)
  useEffect(() => {
    if (merged?.roster) return
    const get = (u) => fetch(u).then((r) => (r.ok ? r.json() : null)).catch(() => null)
    Promise.all(['/api/team/org', '/api/team/roster', '/api/team/log'].map(get))
      .then(([org, roster, hiring_log]) => setC(roster ? { org, roster, hiring_log: hiring_log || [] } : null))
    const id = setTimeout(() => setTick((t) => t + 1), 5000)
    return () => clearTimeout(id)
  }, [tick, merged?.roster])
  return [merged?.roster ? merged : c, () => setTick((t) => t + 1)]
}

export default function Team() {
  const s = useSession()
  const { agents, edges, not_hired } = s.team
  const [company, reload] = useCompany(s.live.team)
  const [view, setView] = useState('brief')
  const [picked, setSel] = useState(null)
  const [busy, setBusy] = useState(false)
  const a = agents.find((x) => x.id === picked) || agents[0]
  const active = agents.filter((x) => x.status !== 'fired').length - 1
  const color = (kind) => agents.find((x) => x.kind === kind)?.color || '#64748b'
  const org = company?.org && company.org.agents.map((n) => ({ ...n, color: color(n.kind), tools: [],
    badge: n.id === 'manager' ? null : `v${n.version}${n.score != null ? ` · ${n.score.toFixed(2)}` : ''}${n.status === 'benched' ? ' · benched' : ''}` }))
  const showOrg = view === 'org' && org
  const emp = company?.roster.find((e) => e.id === picked)
  const [model, setModel] = useState(null)
  useEffect(() => { fetch('/api/settings').then((r) => r.json()).then((x) => setModel(x.model)).catch(() => {}) }, [])
  const [detail, setDetail] = useState(null)
  useEffect(() => {
    setDetail(null)
    if (emp) fetch(`/api/team/employees/${emp.id}`).then((r) => (r.ok ? r.json() : null)).then(setDetail).catch(() => {})
  }, [emp?.id, emp?.version])

  const saveEdges = useCallback(async (handoffs) => {
    const r = await post('/api/blueprint/edit', { edges: handoffs })
    toast(r?.error || (r ? 'Handoffs saved to the blueprint' : 'Handoffs changed (mock)'))
  }, [])
  const addRole = async (p) => {
    setBusy(true)
    const r = await post('/api/blueprint/edit', { add_role: p })
    setBusy(false)
    toast(r?.error || (r ? `${p} agent added to the blueprint` : `${p} agent added to graph (mock)`))
  }

  const act = async (url, done) => {
    setBusy(true)
    const r = await post(url)
    setBusy(false)
    if (r?.error) return toast(r.error)
    if (!r) return toast('Team actions are not available on this server')
    toast(done(r)); reload()
  }

  return (
    <>
      <PageHead title={`${agents[0].name} hired ${active} agents for “${s.title}”`} desc="Roles come from the brief and are staffed from the company roster; reviews promote, retrain, bench or fire on eval scores and cost. Click an agent to inspect it.">
        {company && <button className="btn" disabled={busy} onClick={() => act('/api/team/review', (d) => d.length ? `Review: ${d.map((x) => `${x.action} ${x.employee}`).join(', ')}` : 'Review: no changes')}><Icon name="sparkle" size={13} />Run performance review</button>}
        {!s.live.team && !company && <button className="btn" onClick={() => toast('Atlas re-planned the team: no changes suggested')}><Icon name="sparkle" size={13} />Ask Atlas to re-plan</button>}
        <NextBtn to="blueprint" label="Review blueprint" />
      </PageHead>

      <div className="grid g-main-side">
        <Card title={showOrg ? 'Org chart' : 'Agent graph'} sub={showOrg ? `${org.length - 1} employees · reports to the CEO` : `${agents.length} nodes · ${edges.length} edges · parallel + critic`}
          right={<>
            {org && <>
              <button className={`btn sm${view === 'brief' ? ' primary' : ''}`} onClick={() => setView('brief')}>This brief</button>
              <button className={`btn sm${view === 'org' ? ' primary' : ''}`} onClick={() => setView('org')}>Company</button>
            </>}
            {!showOrg && <>
              <Pill tone="accent">handoff</Pill>
              <span className="pill" style={{ color: '#14b8a6' }}>parallel</span>
              <span className="pill" style={{ color: '#ec4899' }}>debate / critic</span>
            </>}
          </>} tight>
          {showOrg
            ? <AgentGraph key={'org' + org.map((x) => x.id + x.status + x.version).join()} agents={org} edges={company.org.edges} onSelect={setSel} />
            : <AgentGraph key={agents.map((x) => x.id + (x.status || '')).join()} agents={agents} edges={edges} onSelect={setSel} onEdges={saveEdges} />}
        </Card>

        <div className="stack">
          {emp ? (
            <Card title={<span className="row"><Avatar agent={{ name: emp.name, color: color(emp.role === 'product' ? 'pm' : emp.role) }} />{emp.name}</span>} sub={`${emp.rank} ${emp.role}`} right={<Pill tone={STATUS[emp.status]} dot>{emp.status}</Pill>}>
              <div className="small t2" style={{ marginBottom: 8 }}>Score {emp.score == null ? '—' : emp.score.toFixed(2)} · {emp.successes}/{emp.runs} runs succeeded · {money(emp.cost)} spent · memory scope <span className="mono">{emp.memory_scope}</span></div>
              <div className="muted xs" style={{ marginBottom: 4 }}>Prompt versions</div>
              {(detail?.versions || []).map((v) => <div key={v.version} className="small"><span className="tag">v{v.version}</span> <span className="t2">{v.reason}</span></div>)}
              {emp.skills.length > 0 && <><div className="muted xs" style={{ margin: '10px 0 4px' }}>Recent work</div>
                <div className="row" style={{ flexWrap: 'wrap', gap: 4 }}>{emp.skills.slice(0, 5).map((t) => <span key={t} className="tag">{t}</span>)}</div></>}
            </Card>
          ) : a && (
            <Card title={<span className="row"><Avatar agent={a} />{a.name}</span>} sub={a.role}>
              <p className="t2" style={{ margin: '0 0 10px' }}>{a.why}</p>
              <div className="muted xs" style={{ marginBottom: 4 }}>Tools</div>
              <div className="row" style={{ flexWrap: 'wrap', gap: 4 }}>{a.tools.map((t) => <span key={t} className="tag">{t}</span>)}</div>
              <div className="muted xs" style={{ margin: '10px 0 4px' }}>Model</div>
              <span className="tag">{model || 'claude-sonnet-4-5'} (workspace default)</span>
            </Card>
          )}

          <Card title="Hiring log" sub={company ? 'company · newest first' : agents[0].name} tight>
            {company ? (
              company.hiring_log.length ? company.hiring_log.slice(0, 30).map((x, i) => (
                <div key={i} className="list-item">
                  <Pill tone={ACTION[x.action]}>{x.action}</Pill>
                  <div className="small" style={{ flex: 1 }}>
                    <b>{x.name}</b> <span className="muted">{x.role}</span>
                    <div className="t2">{x.reason}</div>
                    <div className="muted xs">{new Date(x.ts * 1000).toLocaleString()}{x.brief && ` · ${x.brief.slice(0, 60)}`}</div>
                  </div>
                </div>
              )) : <div className="list-item muted small">No hires yet. The CEO hires when a brief needs a role nobody on the roster can fill.</div>
            ) : <>
              {agents.slice(1).map((x) => (
                <div key={x.id} className="list-item" style={{ cursor: 'pointer' }} onClick={() => setSel(x.id)}>
                  <Avatar agent={x} />
                  <div className="small">{x.status === 'fired'
                    ? <><b style={{ color: 'var(--err)' }}>Fired {x.name}</b> <span className="muted">at v4 · eval score</span></>
                    : <><b>Hired {x.name}</b> <span className="muted">as {x.role}{x.badge ? ` · ${x.badge}` : ''}</span></>}</div>
                </div>
              ))}
              {not_hired.map((n) => (
                <div key={n.role} className="list-item">
                  <span className="avatar" style={{ background: 'var(--border-2)' }}><Icon name="x" size={11} stroke={2.5} /></span>
                  <div className="small"><b>Skipped {n.role}</b><div className="muted">{n.reason}</div></div>
                </div>
              ))}
            </>}
          </Card>

          {!showOrg && (
            <Card title="Add an agent" sub="until the blueprint is approved">
              <div className="row" style={{ flexWrap: 'wrap', gap: 5 }}>
                {PALETTE.filter((p) => p !== 'Manager').map((p) => <button key={p} className="btn sm" disabled={busy} onClick={() => addRole(p)}><Icon name="plus" size={11} />{p}</button>)}
              </div>
            </Card>
          )}
        </div>
      </div>

      {company && (
        <Card title="Roster" sub={`${company.roster.filter((e) => e.status === 'active').length} active · ${company.roster.filter((e) => e.status === 'benched').length} benched · ${company.roster.filter((e) => e.status === 'fired').length} fired`} tight style={{ marginTop: 14 }}>
          {company.roster.length ? (
            <table className="tbl">
              <thead><tr><th>Employee</th><th>Rank</th><th>Status</th><th className="num">Score</th><th className="num">Success</th><th className="num">Runs</th><th className="num">Cost / success</th><th>Prompt</th><th>Skills</th><th /></tr></thead>
              <tbody>
                {company.roster.map((e) => (
                  <tr key={e.id} className="click" onClick={() => setSel(e.id)}>
                    <td><span className="row"><Avatar agent={{ name: e.name, color: color(e.role === 'product' ? 'pm' : e.role) }} /><span><b>{e.name}</b><div className="muted xs">{e.role}</div></span></span></td>
                    <td className="small">{e.rank}</td>
                    <td><Pill tone={STATUS[e.status]} dot>{e.busy ? 'working' : e.status}</Pill></td>
                    <td className="num">{e.score == null ? '—' : e.score.toFixed(2)}</td>
                    <td className="num">{pct(e.success_rate)}</td>
                    <td className="num">{e.runs}</td>
                    <td className="num">{e.cost_per_success == null ? '—' : money(e.cost_per_success)}</td>
                    <td><span className="tag">v{e.version}</span></td>
                    <td className="muted xs" style={{ maxWidth: 220 }}>{e.skills.slice(0, 2).join(' · ') || '—'}</td>
                    <td style={{ whiteSpace: 'nowrap', textAlign: 'right' }} onClick={(ev) => ev.stopPropagation()}>
                      {e.status === 'active' && <button className="btn sm" disabled={busy || e.busy} onClick={() => act(`/api/team/employees/${e.id}/bench`, () => `Benched ${e.name}`)}>Bench</button>}
                      {e.status === 'benched' && <button className="btn sm" disabled={busy} onClick={() => act(`/api/team/employees/${e.id}/unbench`, () => `${e.name} is back on the roster`)}>Unbench</button>}
                      {e.status !== 'fired' && <button className="btn sm" disabled={busy || e.busy} style={{ marginLeft: 4, color: 'var(--err)' }}
                        onClick={() => confirm(`Fire ${e.name}? Fired employees are never staffed again.`) && act(`/api/team/employees/${e.id}/fire`, () => `Fired ${e.name}`)}>Fire</button>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : <div className="card-b muted small">The roster is empty. The first brief hires its team here.</div>}
        </Card>
      )}
    </>
  )
}
