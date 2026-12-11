import { useState } from 'react'
import { useSession, PageHead, Card, NextBtn, Pill, Stat, LineChart, AgentChip, Icon } from '../ui.jsx'

const ACTION_TONE = { fired: 'err', hired: 'ok', reverted: 'warn', promoted: 'accent' }

export default function Evaluate() {
  const { evals: e, current, live } = useSession()
  const climbing = current?.status === 'improving' || current?.status === 'evaluating'
  const [open, setOpen] = useState(e.failures[0]?.id)
  const it = e.iterations.length ? e.iterations : [{ v: 'v1', score: 0, cost: 0, change: 'not scored yet', kept: false }]
  const best = it.filter((x) => x.kept).at(-1) || it.at(-1)
  const n = (a) => e.team_changes.filter((c) => c.action === a).length
  const cases = e.categories.reduce((a, c) => a + c.cases, 0)
  const pass = e.categories.reduce((a, c) => a + c.pass, 0)

  return (
    <>
      <PageHead title="Evaluate & improve" desc="Cases come from the brief's success criteria plus real checks: tests pass, SQL matches ground truth, links resolve. Hillclimb changes prompts, tools and team; better versions auto-promote.">
        {climbing
          ? <Pill tone="info" dot>{current.status === 'improving' ? 'hill-climbing · trying new versions' : 'scoring baseline'}</Pill>
          : !live.evals && <button className="btn"><Icon name="play" size={12} />Run another iteration</button>}
        <NextBtn to="run" label="Run it" />
      </PageHead>

      <div className="grid g4" style={{ marginBottom: 14 }}>
        <Stat k="Score (promoted)" v={best.score.toFixed(2)} d={`${best.v} · +${(best.score - it[0].score).toFixed(2)} vs v1`} up />
        <Stat k="Cases passing" v={`${pass}/${cases}`} d={e.suite} />
        <Stat k="Iterations" v={it.length} d={`${it.filter((x) => !x.kept).length} rejected`} />
        <Stat k="Team changes" v={e.team_changes.length} d={`${n('fired')} fired · ${n('hired')} hired`} />
      </div>

      <div className="grid g-main-side">
        <div className="stack">
          <Card title="Hillclimb" sub="score per version · ● promoted ○ rejected" right={<span className="muted xs">{e.promotion}</span>}>
            <LineChart min={0.5} max={1} labels={it.map((x) => x.v)} fmt={(v) => v.toFixed(2)}
              series={[{ name: 'score', color: 'var(--accent)', data: it.map((x) => x.score), dots: true, dotColor: (i) => (it[i].kept ? 'var(--accent)' : 'var(--err)') }]} />
          </Card>
          <Card title="Iterations" tight>
            <table className="tbl">
              <thead><tr><th>Version</th><th>Change</th><th className="num">Score</th><th className="num">$/run</th><th /></tr></thead>
              <tbody>
                {it.map((x) => (
                  <tr key={x.v}>
                    <td><span className="tag">{x.v}</span></td>
                    <td className="t2">{x.change}</td>
                    <td className="num">{x.score.toFixed(2)}</td>
                    <td className="num">{x.cost.toFixed(2)}</td>
                    <td>{x.v === best.v ? <Pill tone="accent">auto-promoted</Pill> : x.kept ? <Pill>kept</Pill> : <Pill tone="err">rejected</Pill>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
          <Card title="Failure traces" tight>
            {e.failures.length === 0 && <div className="list-item muted small">No failing cases.</div>}
            {e.failures.map((f) => (
              <div key={f.id} className="list-item" style={{ display: 'block', cursor: 'pointer' }} onClick={() => setOpen(f.id)}>
                <div className="row"><AgentChip id={f.agent} /><b>{f.case}</b><span className="right"><Pill tone={f.got.startsWith('Present') || f.got.includes('pass') ? 'ok' : 'err'}>{f.id}</Pill></span></div>
                {open === f.id && (
                  <div className="fade-in" style={{ marginTop: 8 }}>
                    <div className="kv small"><span className="k">Expected</span><span>{f.expected}</span><span className="k">Got</span><span>{f.got}</span></div>
                    {f.trace.length > 0 && <div className="log" style={{ marginTop: 8, borderRadius: 6 }}>
                      {f.trace.map((t, i) => <div key={i} className="ln" style={{ gridTemplateColumns: '24px 1fr' }}><span className="muted">{i + 1}</span><span>{t}</span></div>)}
                    </div>}
                  </div>
                )}
              </div>
            ))}
          </Card>
        </div>

        <div className="stack">
          <Card title="The Manager re-staffed the team" sub="from eval scores" tight>
            {e.team_changes.length === 0 && <div className="list-item muted small">No hires or fires in this run.</div>}
            {e.team_changes.map((c, i) => (
              <div key={i} className="list-item" style={{ display: 'block' }}>
                <div className="row"><span className="tag">{c.v}</span><Pill tone={ACTION_TONE[c.action]}>{c.action}</Pill><AgentChip id={c.agent} /></div>
                <div className="muted small" style={{ marginTop: 4 }}>{c.reason}</div>
              </div>
            ))}
          </Card>
          <Card title="By category" tight>
            {e.categories.map((c) => (
              <div key={c.name} className="list-item" style={{ display: 'block' }}>
                <div className="row small"><span>{c.name}</span><span className="right mono">{c.pass}/{c.cases}</span></div>
                <div className="bar" style={{ marginTop: 5 }}><i style={{ width: `${(c.pass / c.cases) * 100}%`, background: c.pass === c.cases ? 'var(--ok)' : 'var(--warn)' }} /></div>
              </div>
            ))}
          </Card>
        </div>
      </div>
    </>
  )
}
