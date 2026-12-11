import { useEffect, useState } from 'react'
import { PageHead, Card, Icon, Pill, toast, post } from '../ui.jsx'

export default function Settings() {
  const [providers, setProviders] = useState([])
  const [saved, setSaved] = useState(null)
  const [provider, setProvider] = useState('anthropic')
  const [model, setModel] = useState('')
  const [key, setKey] = useState('')
  const [folder, setFolder] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    Promise.all([fetch('/api/providers').then((r) => r.json()), fetch('/api/settings').then((r) => r.json())]).then(([p, s]) => {
      setProviders(p); setSaved(s); setProvider(s.provider); setModel(s.model); setFolder(s.watch_folder || '')
    })
  }, [])

  const current = providers.find((p) => p.id === provider)
  const pick = (p) => { setProvider(p.id); setModel(p.models[0]) }

  const save = async () => {
    const r = await post('/api/settings', { provider, model, api_key: key || null, watch_folder: folder.trim() })
    if (!r || r.error) {
      setError(r?.error || 'Could not reach the server')
      return toast('Could not save settings')
    }
    setError(''); setSaved(r); setKey(''); toast('Saved to .local/settings.json')
  }

  return (
    <>
      <PageHead title="Settings" desc="One model for every agent. Keys are stored only on this PC and never shown again.">
        <button className="btn primary" onClick={save}><Icon name="check" size={13} />Save</button>
      </PageHead>

      <div className="grid g-main-side">
        <div className="stack">
          <Card title="Model provider">
            <div className="grid g3" style={{ gap: 10 }}>
              {providers.map((p) => (
                <div key={p.id} className={`provider${p.id === provider ? ' sel' : ''}`} onClick={() => pick(p)}>
                  <b>{p.name}</b>
                  <span className="muted xs">{p.models.length} models · {p.docs}</span>
                </div>
              ))}
            </div>
          </Card>
          <Card title="Model and key">
            <div className="grid g2">
              <label className="field">Model (used by all agents)
                <select className="select" value={model} onChange={(e) => setModel(e.target.value)}>
                  {current?.models.map((m) => <option key={m}>{m}</option>)}
                </select>
              </label>
              <label className="field">API key
                <input className="input mono" type="password" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)}
                  placeholder={saved?.has_key ? `stored ${saved.key_hint} · leave blank to keep` : 'paste key'} />
              </label>
            </div>
            <div className="row muted xs" style={{ marginTop: 10 }}>
              <Icon name="lock" size={12} />Saved to <span className="mono">{saved?.stored_at || '.local/settings.json'}</span>. Never logged, never sent to chat or prompts.
              <span className="right">{saved?.has_key ? <Pill tone="ok" dot>key stored {saved.key_hint}</Pill> : <Pill>no key</Pill>}</span>
            </div>
          </Card>
          <Card title="Watched folder" sub="indexed into memory and kept up to date">
            <label className="field">Folder on this machine (WSL path, e.g. /home/you/AgentFactory/inbox)
              <input className="input mono" value={folder} onChange={(e) => { setFolder(e.target.value); setError('') }} placeholder="leave empty to stop watching" />
            </label>
            {error && <div className="row small" style={{ marginTop: 8, color: 'var(--err)' }}><Icon name="shield" size={12} />{error}</div>}
            <div className="row muted xs" style={{ marginTop: 8 }}>
              Files appear on the <a href="#/data" style={{ color: 'var(--accent-2)' }}>Data</a> screen as queued, then indexed.
              <span className="right">{saved?.watch_folder ? <Pill tone="ok" dot>watching</Pill> : <Pill>off</Pill>}</span>
            </div>
          </Card>
        </div>

        <div className="stack">
          <Card title="Workspace defaults">
            <div className="kv small">
              <span className="k">Execution</span><span>Local processes (no Docker)</span>
              <span className="k">Embeddings</span><span>bge-small-en-v1.5 (local)</span>
              <span className="k">Alerts</span><span>Email via Gmail (Google login)</span>
              <span className="k">Approvals</span><span>Email + in-app</span>
              <span className="k">Coding rules</span><span>Ponytail (MIT)</span>
              <span className="k">Traces</span><span>Deleted after 90 days</span>
              <span className="k">Budget</span><span><a href="#/budget" style={{ color: 'var(--accent-2)' }}>Build pool 500M → governor</a></span>
            </div>
          </Card>
          <div className="empty-hint small">{saved?.has_key ? 'Briefs run on this provider and model.' : 'No key yet: briefs are refused until you save one. Screens show demo data until then.'}</div>
        </div>
      </div>
    </>
  )
}
