import { useState } from 'react'
import { useSession, PageHead, Card, Icon, NextBtn, Pill, AgentChip, toast, post, tok } from '../ui.jsx'

const TRIGGER_ICON = { chat: 'chat', webhook: 'hook', schedule: 'clock', email: 'mail' }

export default function Blueprint() {
  const { blueprint: b, budget, current, live } = useSession()
  const [clicked, setApproved] = useState(false)
  const approved = clicked || (current && current.status !== 'awaiting approval')
  const [off, setOff] = useState({})
  const triggers = b.triggers.map((t, i) => ({ ...t, enabled: off[i] === undefined ? t.enabled : !off[i] }))
  const setTriggers = (next) => setOff(Object.fromEntries(next.map((t, i) => [i, !t.enabled])))
  // never offer to approve the demo blueprint while a live server is up (it may still be loading or planning)
  const canApprove = live.blueprint || !Object.keys(live).length

  if (current?.status === 'planning') {
    return (
      <>
        <PageHead title="Blueprint" desc="The Manager is planning the team for your brief. It appears here for review when ready." />
        <div className="empty-hint small">Planning… roles, tasks, tools, permissions and success criteria come next.</div>
      </>
    )
  }

  return (
    <>
      <PageHead title={`Blueprint ${b.version}`} desc="The spec the Manager builds from. Nothing runs until you approve.">
        <button className="btn"><Icon name="file" size={13} />View as YAML</button>
        {approved
          ? <NextBtn to="build" label="Go to build" />
          : canApprove && <button className="btn primary" onClick={async () => {
              const r = await post('/api/blueprint/approve')
              if (r?.error) return toast(r.error)
              setApproved(true); toast(`Blueprint ${b.version} approved${r ? '' : ' (mock)'} · team is running`)
            }}><Icon name="check" size={13} />Approve & build</button>}
      </PageHead>

      <div className="grid g2">
        <Card title="Permission ladder" sub="least privilege by default" tight>
          <table className="tbl">
            <thead><tr><th>Level</th><th>Allows</th><th>Agents</th><th>Approval</th></tr></thead>
            <tbody>
              {b.permissions.map((p) => (
                <tr key={p.level}>
                  <td className="nowrap"><span className="tag">L{p.level}</span> {p.name}</td>
                  <td className="t2 small">{p.desc}</td>
                  <td>
                    <div className="row" style={{ gap: 4, flexWrap: 'wrap' }}>
                      {p.agents.length === 0 ? <span className="muted">none</span> : p.agents[0] === 'all' ? <span className="t2">all</span> : p.agents.map((id) => <AgentChip key={id} id={id} />)}
                    </div>
                  </td>
                  <td>{p.level === 4 ? <Pill tone="err">blocked</Pill> : p.approval ? <Pill tone="warn">you</Pill> : <span className="muted">auto</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>

        <div className="stack">
          <Card title="Triggers" tight>
            {triggers.map((t, i) => (
              <div key={t.type} className="list-item" style={{ alignItems: 'center' }}>
                <Icon name={TRIGGER_ICON[t.type]} size={14} />
                <div><div style={{ textTransform: 'capitalize' }}>{t.type}</div><div className="muted small">{t.detail}</div></div>
                <label className="right row small muted">
                  <input type="checkbox" checked={t.enabled} onChange={() => setTriggers(triggers.map((x, j) => (j === i ? { ...x, enabled: !x.enabled } : x)))} />
                  {t.enabled ? 'on' : 'off'}
                </label>
              </div>
            ))}
          </Card>
          <Card title="Token budget & limits" right={<a href="#/budget" className="small" style={{ color: 'var(--accent-2)' }}>Governor →</a>}>
            <div className="grid g4" style={{ gap: 10 }}>
              <div><div className="muted xs">Brief slice</div><b>{tok(budget.brief.slice)}</b></div>
              <div><div className="muted xs">Per call</div><b>≤ {tok(budget.per_call_ceiling)}</b></div>
              <div><div className="muted xs">Max steps</div><b>{b.budget.max_steps}</b></div>
              <div><div className="muted xs">Wall clock</div><b>{b.budget.max_wall_minutes} min</b></div>
            </div>
          </Card>
        </div>

        <Card title="Memory" tight>
          <table className="tbl">
            <tbody>
              {b.memory.map((m) => (
                <tr key={m.layer}><td className="nowrap"><b>{m.layer}</b></td><td className="t2 small">{m.detail}</td><td><span className="tag">{m.lib}</span></td></tr>
              ))}
            </tbody>
          </table>
        </Card>

        <Card title="Success criteria" sub="become the eval suite">
          <div className="stack" style={{ gap: 7 }}>
            {b.success.map((c) => (
              <div key={c} className="row" style={{ alignItems: 'flex-start' }}>
                <Icon name="check" size={14} style={{ color: 'var(--ok)', marginTop: 2 }} /><span>{c}</span>
              </div>
            ))}
          </div>
        </Card>
      </div>
    </>
  )
}
