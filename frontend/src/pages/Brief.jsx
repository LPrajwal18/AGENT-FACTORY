import { useState } from 'react'
import { useSession, PageHead, Card, Icon, Pill, go, post, toast, titleFromBrief } from '../ui.jsx'

export default function Brief() {
  const s = useSession()
  const [text, setText] = useState(s.brief.text)
  const start = async () => {
    const r = await post('/api/briefs', { text })
    if (r?.error) return toast(r.error)
    s.setBrief(text)
    toast(r ? `Factory started · ${r.session_id} · Manager is planning` : 'Mock: scripted session continues with your title')
    go(r ? 'blueprint' : 'team')
  }

  return (
    <>
      <PageHead title="What should the factory build?" desc="Type any brief. The Manager agent plans it, hires a team, builds and evaluates it, and asks you before anything risky. You only approve.">
        <button className="btn primary" onClick={start} disabled={!text.trim()}><Icon name="play" size={12} />Start factory</button>
      </PageHead>

      <div className="grid g-main-side">
        <div className="stack">
          <Card title="Brief" sub="chat · you → Manager" right={<Pill tone="accent">“{titleFromBrief(text)}”</Pill>}>
            <textarea className="textarea" rows={7} value={text} onChange={(e) => setText(e.target.value)} placeholder="Build me…" autoFocus />
            <div className="row" style={{ marginTop: 10, flexWrap: 'wrap' }}>
              <span className="muted small">Attach:</span>
              <button className="btn sm"><Icon name="github" size={12} />af-demo/commerce</button>
              <button className="btn sm"><Icon name="data" size={12} />Chinook DB</button>
              <button className="btn sm"><Icon name="folder" size={12} />~/AgentFactory/inbox</button>
              <button className="btn sm ghost"><Icon name="plus" size={12} />Source</button>
              <span className="right muted xs">Secrets and personal data are redacted before the model sees them.</span>
            </div>
          </Card>

          <Card title="Or start from an example" tight>
            {s.brief.examples.map((e) => (
              <div key={e} className="list-item" style={{ cursor: 'pointer' }} onClick={() => setText(e)}>
                <Icon name="sparkle" size={14} style={{ color: 'var(--accent-2)' }} />
                <span className="t2">{e}</span>
                <span className="right muted"><Icon name="arrow" size={13} /></span>
              </div>
            ))}
          </Card>
        </div>

        <div className="stack">
          <Card title="The Manager understood" sub="editable in the blueprint">
            <div className="kv">
              <span className="k">Title</span><span>{titleFromBrief(text)}</span>
              {s.brief.parsed.slice(1).map((p) => (
                <div key={p.k} style={{ display: 'contents' }}>
                  <span className="k">{p.k}</span><span>{p.v}</span>
                </div>
              ))}
            </div>
          </Card>
          <Card title="How autonomous">
            <div className="stack small" style={{ gap: 6 }}>
              <div className="row"><Icon name="check" size={13} style={{ color: 'var(--ok)' }} />Fully autonomous inside the token budget</div>
              <div className="row"><Icon name="mail" size={13} />Approvals and alerts arrive by email</div>
              <div className="row"><Icon name="rollback" size={13} />Failures: retry → the Manager re-plans → email you</div>
            </div>
          </Card>
          <div className="empty-hint small">
            Mock: any brief you type renames the session; the team, data and trace stay the scripted golden path.
          </div>
        </div>
      </div>
    </>
  )
}
