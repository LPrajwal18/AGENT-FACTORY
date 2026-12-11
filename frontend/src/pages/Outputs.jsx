import { useSession, PageHead, Card, NextBtn, Pill, Icon, AgentChip } from '../ui.jsx'

const KIND = { report: ['chart', 'Report'], pr: ['pr', 'Pull request'], doc: ['file', 'Document'], email: ['mail', 'Email'], slack: ['slack', 'Slack'], file: ['file', 'File'], ticket: ['ticket', 'Ticket'] }
const tone = (s) => (s.startsWith('await') ? 'warn' : s.startsWith('approved') || s === 'ready' || s === 'closed' ? 'ok' : 'info')

function Bars({ rows, color }) {
  const max = Math.max(...rows.map((r) => r[1]))
  return (
    <div className="stack" style={{ gap: 6 }}>
      {rows.map(([k, v]) => (
        <div key={k} className="row small">
          <span style={{ width: 120 }} className="t2">{k}</span>
          <div className="bar" style={{ flex: 1, height: 8 }}><i style={{ width: `${(v / max) * 100}%`, background: color }} /></div>
          <span className="mono" style={{ width: 64, textAlign: 'right' }}>${v.toFixed(2)}</span>
        </div>
      ))}
    </div>
  )
}

export default function Outputs() {
  const { outputs } = useSession()
  const report = outputs.find((o) => o.kind === 'report')

  return (
    <>
      <PageHead title="Outputs" desc="Everything the team produced. Anything that leaves this PC (PR, email, Slack) went through an approval.">
        <button className="btn"><Icon name="folder" size={13} />Open outputs/</button>
        <NextBtn to="deploy" label="Deploy" />
      </PageHead>

      <div className="grid g-main-side">
        {!report && <Card title={outputs[0]?.title || 'Deliverable'} sub={outputs[0]?.by}>
          <div className="note-body" style={{ maxHeight: 640, overflowY: 'auto' }}>{outputs[0]?.text || outputs[0]?.detail}</div>
        </Card>}
        {report && <Card title={report.title} sub="Dex · from Chinook, read-only" right={<button className="btn sm"><Icon name="file" size={12} />report.pdf</button>}>
          <div className="grid g2">
            <div><div className="muted xs" style={{ marginBottom: 8 }}>Revenue by genre (USD)</div><Bars rows={report.preview.genres} color="var(--accent)" /></div>
            <div><div className="muted xs" style={{ marginBottom: 8 }}>Revenue by country (USD)</div><Bars rows={report.preview.countries} color="#14b8a6" /></div>
          </div>
          <div className="muted xs" style={{ margin: '16px 0 6px' }}>Track price vs. public stores (Scout + Hal, cited)</div>
          <table className="tbl">
            <tbody>{report.preview.prices.map(([s, p, src]) => <tr key={s}><td>{s}</td><td className="mono">{p}</td><td className="muted small">{src}</td></tr>)}</tbody>
          </table>
        </Card>}

        <Card title="All outputs" sub={`${outputs.length} items`} tight>
          {outputs.map((o) => (
            <div key={o.title + o.file} className="list-item">
              <Icon name={(KIND[o.kind] || KIND.file)[0]} size={15} style={{ marginTop: 2, color: 'var(--muted)' }} />
              <div style={{ minWidth: 0, flex: 1 }}>
                <div className="row"><b className="small">{o.title}</b></div>
                <div className="muted xs">{(KIND[o.kind] || KIND.file)[1]} · {o.detail}</div>
                <div className="row xs" style={{ marginTop: 3 }}><AgentChip id={o.by} /><span className="mono muted">{o.file}</span></div>
              </div>
              <Pill tone={tone(o.status)}>{o.status}</Pill>
            </div>
          ))}
        </Card>
      </div>
    </>
  )
}
