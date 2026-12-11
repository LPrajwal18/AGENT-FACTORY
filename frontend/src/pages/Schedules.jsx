import { useState } from 'react'
import { useSession, PageHead, Card, Pill, Icon, AgentChip, LineChart } from '../ui.jsx'

const TICON = { schedule: 'clock', webhook: 'hook', email: 'mail', chat: 'chat' }
const ETONE = { ok: 'ok', warn: 'warn', info: 'info' }

export default function Schedules() {
  const { schedules: s } = useSession()
  const [tr, setTr] = useState(s.triggers)
  const m = s.monitor

  return (
    <>
      <PageHead title="Schedules & long-running agents" desc="Schedules run while this PC is on and catch up missed runs on start. Webhooks are local. Alerts go to your email." />

      <div className="grid g-main-side">
        <div className="stack">
          <Card title="Triggers" tight>
            <table className="tbl">
              <thead><tr><th>Name</th><th>Agent</th><th>Spec</th><th>Last</th><th>Next</th><th /></tr></thead>
              <tbody>
                {tr.map((t, i) => (
                  <tr key={t.name}>
                    <td><span className="row"><Icon name={TICON[t.type]} size={14} />{t.name}</span></td>
                    <td><AgentChip id={t.agent} /></td>
                    <td className="mono xs t2">{t.spec}</td>
                    <td className="small">{t.last}</td>
                    <td className="small">{t.next}</td>
                    <td><label className="row xs muted"><input type="checkbox" checked={t.enabled} onChange={() => setTr(tr.map((x, j) => (j === i ? { ...x, enabled: !x.enabled } : x)))} />{t.enabled ? 'on' : 'off'}</label></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
          <Card title="Sentinel · p75 LCP (s)" sub="last 12 checks">
            <LineChart min={1} max={2.5} height={150} fmt={(v) => v.toFixed(1)} series={[{ name: 'lcp', color: '#14b8a6', data: m.series, dots: true }, { name: 'budget', color: 'var(--err)', dashed: true, data: m.series.map(() => 2.0) }]} />
          </Card>
        </div>

        <div className="stack">
          <Card title="Long-running: Sentinel" right={<Pill tone="ok" dot>running · pid {m.pid}</Pill>}>
            <div className="row small"><span>{m.started}</span><span className="right">{m.ends}</span></div>
            <div className="bar" style={{ margin: '6px 0 12px' }}><i style={{ width: `${Math.max(3, m.progress * 100)}%` }} /></div>
            <div className="kv small">
              <span className="k">Checks</span><span>{m.checks}</span>
              <span className="k">Incidents</span><span>{m.incidents} (ticket + email)</span>
              <span className="k">Checkpoint</span><span className="mono">{m.checkpoint}</span>
              <span className="k">Heartbeat</span><span>{m.heartbeat}</span>
              <span className="k">Alerts</span><span>email → owner Gmail</span>
            </div>
          </Card>
          <Card title="Events" tight>
            {m.events.map((e) => (
              <div key={e.t + e.msg} className="list-item">
                <Pill tone={ETONE[e.kind]}>{e.t}</Pill>
                <span className="small t2">{e.msg}</span>
              </div>
            ))}
          </Card>
        </div>
      </div>
    </>
  )
}
