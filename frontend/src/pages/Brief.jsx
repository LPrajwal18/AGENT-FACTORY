import { useState } from 'react'
import { useSession, PageHead, Card, Icon, NextBtn, Pill } from '../ui.jsx'

export default function Brief() {
  const s = useSession()
  const [text, setText] = useState(s.brief.text)

  return (
    <>
      <PageHead title="What should the factory build?" desc="Describe the outcome in plain language. Atlas, the manager agent, will hire a team, draft a blueprint and ask you to approve it before anything runs.">
        <NextBtn to="team" label="Hire team" />
      </PageHead>

      <div className="grid g-main-side">
        <div className="stack">
          <Card title="Brief" sub="chat · you → Atlas" right={<Pill tone="ok" dot>parsed</Pill>}>
            <textarea className="textarea" rows={7} value={text} onChange={(e) => setText(e.target.value)} />
            <div className="row" style={{ marginTop: 10 }}>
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
          <Card title="Atlas understood" sub="editable on the next steps">
            <div className="kv">
              {s.brief.parsed.map((p) => (
                <div key={p.k} style={{ display: 'contents' }}>
                  <span className="k">{p.k}</span><span>{p.v}</span>
                </div>
              ))}
            </div>
          </Card>
          <Card title="Demo data in this session">
            <div className="stack" style={{ gap: 8 }}>
              <div className="row"><Icon name="data" size={14} /><span>Chinook sample DB</span><span className="right muted xs">public · SQLite</span></div>
              <div className="row"><Icon name="github" size={14} /><span>vercel/commerce fork</span><span className="right muted xs">MIT</span></div>
              <div className="row"><Icon name="globe" size={14} /><span>Public pricing pages</span><span className="right muted xs">3 sites</span></div>
            </div>
          </Card>
          <div className="empty-hint small">
            Atlas asks follow-up questions only when the brief is ambiguous. This one had none, so it went straight to hiring.
          </div>
        </div>
      </div>
    </>
  )
}
