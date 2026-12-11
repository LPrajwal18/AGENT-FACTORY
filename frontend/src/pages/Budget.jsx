import { useSession, PageHead, Card, Pill, Stat, LineChart, AgentChip, tok } from '../ui.jsx'

function Slice({ label, used, slice }) {
  const p = used / slice
  return (
    <div className="list-item" style={{ display: 'block' }}>
      <div className="row small">{label}<span className="right mono">{tok(used)} / {tok(slice)}</span></div>
      <div className="bar" style={{ marginTop: 5 }}><i style={{ width: `${p * 100}%`, background: p > 0.8 ? 'var(--warn)' : undefined }} /></div>
    </div>
  )
}

export default function Budget() {
  const { budget: b } = useSession()
  const saved = b.savings.reduce((a, s) => a + s.saved, 0)
  const top = Math.max(...b.burn.actual, ...b.burn.plan) * 1.25 || 1

  return (
    <>
      <PageHead title="Budget governor" desc={`One key, ${tok(b.cap)} tokens total, ${tok(b.model_context)} context per call. The build phase spends freely until Dec 18; then the normal governor takes over the other half.`} />

      <div className="grid g2" style={{ marginBottom: 14 }}>
        {b.phases.map((p) => (
          <section key={p.name} className="card" style={p.active ? { borderColor: 'var(--accent)', boxShadow: '0 0 0 3px var(--accent-soft)' } : undefined}>
            <div className="card-h">{p.name}<span className="sub">{p.window}</span><div className="right">{p.active ? <Pill tone="accent" dot>active</Pill> : <Pill>starts Dec 19</Pill>}</div></div>
            <div className="card-b">
              <div className="row" style={{ alignItems: 'baseline' }}><span style={{ fontSize: 22, fontWeight: 600 }} className="mono">{tok(p.used)}</span><span className="muted">/ {tok(p.pool)}</span><span className="right muted small">{Math.round((p.used / p.pool) * 100)}% used</span></div>
              <div className="bar" style={{ margin: '8px 0 10px', height: 8 }}><i style={{ width: `${(p.used / p.pool) * 100}%` }} /></div>
              <div className="t2 small">{p.rules}</div>
            </div>
          </section>
        ))}
      </div>

      <div className="grid g4" style={{ marginBottom: 14 }}>
        <Stat k="Used today" v={tok(b.today)} d="build phase: no daily cap" />
        <Stat k="Reserve (after Dec 18)" v={tok(b.reserve)} d="monitors you mark critical" />
        <Stat k="Daily allowance (after Dec 18)" v={tok(b.daily_allowance)} d="500M − reserve over 90 days" />
        <Stat k="Saved by technique" v={tok(saved)} d={b.savings.length ? b.savings.slice(0, 3).map((s) => s.how).join(', ') : 'none recorded yet'} up={saved > 0} />
      </div>

      <div className="grid g-main-side" style={{ marginBottom: 14 }}>
        <Card title="Burn rate vs plan" sub="M tokens/day · bars actual, dashed line = even spend of the 500M build pool to Dec 18">
          <LineChart min={0} max={top} height={200} labels={b.burn.days} fmt={(v) => tok(Math.round(v * 1e6))}
            series={[{ name: 'actual', color: 'var(--accent)', bars: true, data: b.burn.actual }, { name: 'plan', color: 'var(--warn)', dashed: true, data: b.burn.plan }]} />
        </Card>
        <Card title="Alert thresholds" sub="per pool and per slice" tight>
          {b.thresholds.map((t) => (
            <div key={t.at} className="list-item small"><Pill tone={t.at >= 0.95 ? 'err' : t.at >= 0.8 ? 'warn' : ''}>{Math.round(t.at * 100)}%</Pill><span className="t2">{t.action}</span></div>
          ))}
        </Card>
      </div>

      <div className="grid g3">
        <Card title="Per-brief slices" tight>{b.slices.map((s) => <Slice key={s.name} label={s.name} used={s.used} slice={s.slice} />)}</Card>
        <Card title="Per-agent slices" sub="this brief" tight>{b.agents.map((a) => <Slice key={a.agent} label={<AgentChip id={a.agent} />} used={a.used} slice={a.slice} />)}</Card>
        <div className="stack">
          <Card title="Downshift events" tight>
            {b.downshifts.length === 0 && <div className="list-item muted small">No thresholds crossed yet.</div>}
            {b.downshifts.map((d, i) => (
              <div key={i} className="list-item small" style={{ display: 'block' }}>
                <div className="row"><span className="muted xs">{d.t}</span>{d.who === 'factory' ? <span className="tag">factory</span> : <AgentChip id={d.who} />}{d.saved > 0 && <span className="right mono xs" style={{ color: 'var(--ok)' }}>−{tok(d.saved)}</span>}</div>
                <div className="t2">{d.what}</div>
              </div>
            ))}
          </Card>
          <Card title="Savings by technique" tight>
            {b.savings.length === 0 && <div className="list-item muted small">Nothing saved yet. Caching, compaction and compression savings appear here.</div>}
            {b.savings.map((s) => (
              <div key={s.how} className="list-item small"><div><div>{s.how}</div><div className="muted xs">{s.note}</div></div><span className="right mono">{tok(s.saved)}</span></div>
            ))}
          </Card>
        </div>
      </div>
    </>
  )
}
