import { useEffect, useMemo, useState } from 'react'
import { useSession, useSSE, useAgent, PageHead, Card, NextBtn, Pill, Stat, Icon, AgentChip, Avatar, toast, post, money, tok, fmtMs } from '../ui.jsx'

const TYPE_COLOR = { llm: 'var(--accent)', tool: 'var(--info)', memory: '#a78bfa', handoff: 'var(--muted)', debate: '#ec4899', critic: '#e11d48', approval: 'var(--warn)', plan: '#8b5cf6', desktop: '#a3a3a3', retry: 'var(--err)', merge: '#14b8a6' }

function Shot({ s, i }) {
  const pos = [{ l: 24, t: 14 }, { l: 18, t: 50 }, { l: 150, t: 62 }][i % 3]
  return (
    <div className="shot">
      <div className="shot-bar"><i /><i /><i /><span>apple.com/itunes · {s.step}</span></div>
      <div className="shot-body">
        <div className="blk" style={{ width: '60%' }} /><div className="blk" style={{ width: '85%' }} /><div className="blk" style={{ width: '40%' }} /><div className="blk" style={{ width: '70%' }} />
        <span className="shot-target" style={{ left: pos.l, top: pos.t }}>{s.target}</span>
        <span className="shot-cursor" style={{ left: pos.l + 40, top: pos.t + 16 }} />
      </div>
      <div className="muted xs" style={{ padding: '5px 8px', borderTop: '1px solid var(--border)' }}>{s.action}</div>
    </div>
  )
}

export function PonytailBand({ p }) {
  const total = p.new_lines + p.reuse_lines
  return (
    <div className="pony">
      <span className="brand-p">PONYTAIL</span>
      <span>{p.task}</span>
      <span>cost <b>{money(p.cost)}</b></span>
      <span>tokens <b>{tok(p.tokens)}</b></span>
      <span>agent time <b>{p.time}</b></span>
      <span>reuse <b>{p.reuse_lines}</b> / new <b>{p.new_lines}</b> lines</span>
      <div className="bar" style={{ width: 70 }}><i style={{ width: `${total ? (p.reuse_lines / total) * 100 : 0}%`, background: 'var(--ok)' }} /></div>
      <span>tests <b style={{ color: 'var(--ok)' }}>{p.tests}</b></span>
      <span className="muted" style={{ flexBasis: '100%' }}>ladder: {p.ladder} · skipped: {p.skipped}</span>
    </div>
  )
}

function SpanDetail({ s }) {
  const a = useAgent(s.agent)
  return (
    <div className="fade-in" key={s.id}>
      <div className="row" style={{ marginBottom: 8 }}><Avatar agent={a} lg /><div><b>{s.name}</b><div className="muted small">{a?.name} · {a?.role}</div></div></div>
      <div className="grid g4" style={{ gap: 8, marginBottom: 6 }}>
        <div><div className="muted xs">Duration</div><b>{fmtMs(s.dur)}</b></div>
        <div><div className="muted xs">Tokens</div><b>{tok(s.tokens)}</b></div>
        <div><div className="muted xs">Cost</div><b>{money(s.cost)}</b></div>
        <div><div className="muted xs">Context</div><b>{s.ctx ? tok(s.ctx) : '—'}</b></div>
      </div>
      {s.recall && <div className="recall small"><div className="muted xs" style={{ marginBottom: 4 }}>Memory recall (mem0 + LanceDB)</div>{s.recall.map((r) => <div key={r}>{r}</div>)}</div>}
      {s.sql && <pre className="log" style={{ margin: '8px 0 0', padding: 10, borderRadius: 6, whiteSpace: 'pre-wrap' }}>{s.sql}</pre>}
      {s.shots && <div className="grid g3" style={{ gap: 8, marginTop: 8 }}>{s.shots.map((x, i) => <Shot key={i} s={x} i={i} />)}</div>}
      {s.critique && (
        <table className="tbl" style={{ marginTop: 8 }}>
          <tbody>{s.critique.map((c) => <tr key={c.claim}><td>{c.claim}</td><td><Pill tone={c.verdict === 'accepted' ? 'ok' : 'info'}>{c.verdict}</Pill></td><td className="muted small">{c.note}</td></tr>)}</tbody>
        </table>
      )}
      {s.ponytail && <PonytailBand p={s.ponytail} />}
    </div>
  )
}

// Streamed model text per agent while a run is live; the stored trace arrives through polling.
function useDeltas(current) {
  const [buf, setBuf] = useState({ id: null, text: {} })
  // hillclimb candidates run under their own run ids, so only the main run streams here
  const on = current?.status === 'running'
  useSSE(on ? `/api/runs/${current.id}/events` : null, {
    delta: (d) => setBuf((b) => {
      const text = b.id === current.id ? b.text : {}
      return { id: current.id, text: { ...text, [d.agent_id]: ((text[d.agent_id] || '') + d.text).slice(-4000) } }
    }),
    trace: (ev, close) => { if (ev.type === 'run.end' && ev.agent_id === 'manager') close() },
  })
  return buf.id === current?.id ? buf.text : {}
}

export default function Run() {
  const { trace: t, budget: b, current } = useSession()
  const deltas = useDeltas(current)
  const end = useMemo(() => Math.max(1, ...t.spans.map((s) => s.start + s.dur)), [t])
  const [pos, setCursor] = useState(null)
  const cursor = pos ?? end
  const [playing, setPlaying] = useState(false)
  const [picked, setSel] = useState(null)
  const sel = picked || (t.spans.find((s) => s.shots || s.ponytail) || t.spans[0])?.id
  const [answered, setApproved] = useState({})
  const pending = t.approval && answered[t.approval.id || 'mock'] === undefined

  useEffect(() => {
    if (!playing) return
    const id = setInterval(() => setCursor((c) => {
      const next = Math.min(end, (c ?? 0) + end / 120)
      if (next >= end) setPlaying(false)
      return next
    }), 50)
    return () => clearInterval(id)
  }, [playing, end])

  const decide = async (ok) => {
    const id = t.approval.id || 'mock'
    const r = t.approval.id ? await post(`/api/approvals/${id}`, { approved: ok }) : null
    if (r?.error) return toast(r.error)
    setApproved((a) => ({ ...a, [id]: ok }))
    toast(`${ok ? 'Approved' : 'Denied'}${r ? '' : ' (mock)'} · ${t.approval.title}`)
  }
  const selected = t.spans.find((s) => s.id === sel)
  const bands = t.spans.filter((s) => s.ponytail)

  return (
    <>
      <PageHead title={`Run ${t.run_id}`} desc={`Started ${t.started}. Every agent, tool call, handoff and critic step on one timeline. Drag to replay.`}>
        <button className="btn" onClick={() => { setCursor(0); setPlaying(true) }}><Icon name="rollback" size={13} />Replay</button>
        <NextBtn to="outputs" label="See outputs" />
      </PageHead>

      <div className="grid" style={{ gridTemplateColumns: 'repeat(6, 1fr)', marginBottom: 14 }}>
        <Stat k="Tokens" v={tok(t.totals.tokens)} d={`slice ${tok(b.brief.slice)}`} />
        <Stat k="Cost" v={money(t.totals.cost)} d="at list price" />
        <Stat k="Wall time" v={t.totals.wall} d={`${t.spans.length} spans`} />
        <Stat k="LLM calls" v={t.totals.llm_calls} d={`${t.spans.filter((s) => s.type === 'memory').length} memory recalls`} />
        <Stat k="Tool calls" v={t.totals.tool_calls} d={`${t.spans.filter((s) => s.type === 'retry').length} retries`} />
        <Stat k="Handoffs" v={t.totals.handoffs} d={`${t.spans.filter((s) => s.type === 'critic' || s.type === 'debate').length} critic/debate steps`} />
      </div>

      {pending && (
        <section className="card approval" style={{ marginBottom: 14 }}>
          <div className="card-b row" style={{ alignItems: 'flex-start', gap: 14 }}>
            <Icon name="shield" size={20} style={{ color: 'var(--warn)', marginTop: 2 }} />
            <div style={{ flex: 1 }}>
              <div className="row"><b>Approval needed · L{t.approval.level ?? 3} external write</b>{t.approval.agent && <AgentChip id={t.approval.agent} />}<span className="muted small">also emailed to you</span></div>
              <div style={{ marginTop: 4 }}><span className="mono">{t.approval.action}</span> · <b>{t.approval.title}</b></div>
              <div className="muted small">{t.approval.repo} · {t.approval.branch} · {t.approval.diff} · {t.approval.checks}</div>
              <div className="t2 small" style={{ marginTop: 4 }}>{t.approval.risk}</div>
            </div>
            <div className="row">
              <button className="btn danger" onClick={() => decide(false)}>Deny</button>
              <button className="btn primary" onClick={() => decide(true)}><Icon name="check" size={13} />Approve</button>
            </div>
          </div>
        </section>
      )}

      <div className="grid g-main-side">
        <Card title="Trace" sub={`${t.spans.length} spans`} tight
          right={<>
            <button className="btn sm" onClick={() => setPlaying(!playing)}><Icon name={playing ? 'pause' : 'play'} size={11} />{playing ? 'Pause' : 'Play'}</button>
            <span className="mono xs muted" style={{ width: 64, textAlign: 'right' }}>{fmtMs(Math.round(cursor))}</span>
          </>}>
          <div style={{ padding: '8px 14px', borderBottom: '1px solid var(--border)' }}>
            <input type="range" min={0} max={end} value={cursor} onChange={(e) => { setPlaying(false); setCursor(+e.target.value) }} />
          </div>
          {t.spans.map((s) => (
            <div key={s.id} className={`wf-row${sel === s.id ? ' sel' : ''}${s.start > cursor ? ' future' : ''}`} onClick={() => setSel(s.id)}>
              <div className="wf-name"><AgentChip id={s.agent} /><span className={`type-chip ${s.type}`}>{s.type}</span><span className="n t2 small">{s.name}</span></div>
              <div className="wf-track">
                <div className="wf-bar" style={{ left: `${(s.start / end) * 100}%`, width: `${Math.max(0.4, (s.dur / end) * 100)}%`, background: TYPE_COLOR[s.type] }} />
                <div className="wf-cursor" style={{ left: `${(cursor / end) * 100}%` }} />
              </div>
              <span className="mono xs muted num">{s.dur ? fmtMs(s.dur) : 'gate'}</span>
              <span className="mono xs muted num">{s.tokens ? tok(s.tokens) : '—'}</span>
            </div>
          ))}
        </Card>

        <div className="stack">
          {Object.keys(deltas).length > 0 && <Card title="Live output" sub="streaming" right={<Pill tone="info" dot>live</Pill>} tight>
            {Object.entries(deltas).map(([agent, text]) => (
              <div key={agent} className="list-item" style={{ display: 'block' }}>
                <AgentChip id={agent} />
                <div className="stream mono t2">{text}</div>
              </div>
            ))}
          </Card>}
          <Card title="Span" sub={selected?.type}>{selected && <SpanDetail s={selected} />}</Card>
          {b.calls.length > 0 && <Card title="Context per call" sub={`ceiling ${tok(b.per_call_ceiling)} of ${tok(b.model_context)}`} tight>
            {b.calls.map((c, i) => (
              <div key={i} className="list-item" style={{ display: 'block' }}>
                <div className="row small"><AgentChip id={c.agent} /><span className="t2">{c.what}</span><span className="right mono">{tok(c.ctx)}</span></div>
                <div className="bar" style={{ marginTop: 5, position: 'relative' }}>
                  <i style={{ width: `${(c.ctx / b.per_call_ceiling) * 100}%`, background: 'var(--border-2)', position: 'absolute' }} />
                  <i style={{ width: `${(c.cached / b.per_call_ceiling) * 100}%`, position: 'absolute' }} />
                </div>
              </div>
            ))}
            <div className="list-item muted xs">Purple = cached prefix. Savings this run: {tok(b.savings.reduce((a, s) => a + s.saved, 0))} tokens.</div>
          </Card>}
          {bands.length > 0 && <Card title="Ponytail bands" sub="coding tasks">
            {bands.map((s) => <PonytailBand key={s.id} p={s.ponytail} />)}
          </Card>}
        </div>
      </div>
    </>
  )
}
