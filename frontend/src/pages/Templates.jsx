import { useSession, PageHead, Card, Icon, go } from '../ui.jsx'

export default function Templates() {
  const { fleet, setBrief } = useSession()
  return (
    <>
      <PageHead title="Templates" desc="Starting points for common teams. Picking one pre-fills the brief; the Manager still re-plans it for you." />
      <div className="grid g4">
        {fleet.templates.map((t) => (
          <Card key={t.name} title={t.name} right={<span className="muted xs">{t.uses} uses</span>}>
            <p className="t2" style={{ margin: '0 0 10px', minHeight: 40 }}>{t.desc}</p>
            <div className="row" style={{ flexWrap: 'wrap', gap: 4, marginBottom: 10 }}>{t.agents.map((a) => <span key={a} className="tag">{a}</span>)}</div>
            <button className="btn sm" onClick={() => { setBrief(`Build me ${t.name.toLowerCase()}: ${t.desc}`); go('brief') }}>Use template<Icon name="arrow" size={11} /></button>
          </Card>
        ))}
      </div>
    </>
  )
}
