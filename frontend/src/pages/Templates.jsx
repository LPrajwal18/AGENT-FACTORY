import { useSession, PageHead, Card, Icon, go, post, toast } from '../ui.jsx'

export default function Templates() {
  const { fleet, setBrief } = useSession()
  const start = async (t) => {
    if (!t.id) { setBrief(`Build me ${t.name.toLowerCase()}: ${t.desc}`); return go('brief') }
    const r = await post('/api/briefs', { template: t.id })
    if (r?.error) return toast(r.error)
    if (!r) return toast('Starting from a template needs the live API')
    toast(`Started ${t.name} · ${r.session_id} · review its blueprint`); go('blueprint')
  }
  const deploy = async (t) => {
    const r = await post('/api/fleet/deploy', { template: t.id, name: t.name })
    if (r?.error) return toast(r.error)
    toast(r ? `Deployed ${t.name} to the fleet` : 'Deploying needs the live API'); r && go('deploy')
  }
  return (
    <>
      <PageHead title="Templates" desc="Ready team blueprints. Start one as a brief (you review its blueprint first), or deploy it straight to the fleet." />
      <div className="grid g4">
        {fleet.templates.map((t) => (
          <Card key={t.id || t.name} title={t.name} right={<span className="muted xs">{t.uses} {t.id ? 'deployed' : 'uses'}</span>}>
            <p className="t2" style={{ margin: '0 0 10px', minHeight: 40 }}>{t.desc}</p>
            <div className="row" style={{ flexWrap: 'wrap', gap: 4, marginBottom: 10 }}>{t.agents.map((a, i) => <span key={i} className="tag">{a}</span>)}</div>
            {t.trigger && <div className="muted xs" style={{ marginBottom: 10 }}>trigger: {t.trigger}</div>}
            <div className="row" style={{ gap: 6 }}>
              <button className="btn sm primary" onClick={() => start(t)}>Start from template<Icon name="arrow" size={11} /></button>
              {t.id && <button className="btn sm" onClick={() => deploy(t)}><Icon name="deploy" size={11} />Deploy</button>}
            </div>
          </Card>
        ))}
      </div>
    </>
  )
}
