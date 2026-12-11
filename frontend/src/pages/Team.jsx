import { useState } from 'react'
import { useSession, PageHead, Card, Icon, NextBtn, Avatar, Pill, toast } from '../ui.jsx'
import AgentGraph from './AgentGraph.jsx'

const PALETTE = ['Coding', 'Research', 'Data / SQL', 'Support', 'Browser', 'Sales / Email', 'QA Tester', 'Monitor', 'Manager', 'Product Manager', 'Designer']

export default function Team() {
  const s = useSession()
  const { agents, edges, not_hired } = s.team
  const [sel, setSel] = useState('atlas')
  const a = agents.find((x) => x.id === sel)
  const active = agents.filter((x) => x.status !== 'fired').length

  return (
    <>
      <PageHead title={`Atlas hired ${active} agents for “${s.title}”`} desc="Roles come from the brief and are re-staffed from eval scores. Drag nodes, connect handles to add a handoff, or click an agent to inspect it.">

        <button className="btn" onClick={() => toast('Atlas re-planned the team: no changes suggested')}><Icon name="sparkle" size={13} />Ask Atlas to re-plan</button>
        <NextBtn to="blueprint" label="Review blueprint" />
      </PageHead>

      <div className="grid g-main-side">
        <Card title="Agent graph" sub={`${agents.length} nodes · ${edges.length} edges · parallel + critic`}
          right={<>
            <Pill tone="accent">handoff</Pill>
            <span className="pill" style={{ color: '#14b8a6' }}>parallel</span>
            <span className="pill" style={{ color: '#ec4899' }}>debate / critic</span>
            <Pill tone="warn">loop</Pill>
          </>} tight>
          <AgentGraph agents={agents} edges={edges} onSelect={setSel} />
        </Card>

        <div className="stack">
          {a && (
            <Card title={<span className="row"><Avatar agent={a} />{a.name}</span>} sub={a.role} right={<button className="btn sm">Edit</button>}>
              <p className="t2" style={{ margin: '0 0 10px' }}>{a.why}</p>
              <div className="muted xs" style={{ marginBottom: 4 }}>Tools</div>
              <div className="row" style={{ flexWrap: 'wrap', gap: 4 }}>{a.tools.map((t) => <span key={t} className="tag">{t}</span>)}</div>
              <div className="muted xs" style={{ margin: '10px 0 4px' }}>Model</div>
              <span className="tag">claude-sonnet-4-5 (workspace default)</span>
            </Card>
          )}

          <Card title="Hiring log" sub="Atlas" tight>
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
          </Card>

          <Card title="Add an agent">
            <div className="row" style={{ flexWrap: 'wrap', gap: 5 }}>
              {PALETTE.map((p) => <button key={p} className="btn sm" onClick={() => toast(`${p} agent added to graph (mock)`)}><Icon name="plus" size={11} />{p}</button>)}
            </div>
          </Card>
        </div>
      </div>
    </>
  )
}
