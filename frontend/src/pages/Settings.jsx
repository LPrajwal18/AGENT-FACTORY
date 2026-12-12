import { useEffect, useState } from 'react'
import { PageHead, Card, Icon, Pill, toast, post, AUTH } from '../ui.jsx'

const NAMES = { google: 'Google (Gmail, Drive, Docs, Sheets)', github: 'GitHub', slack: 'Slack' }
const ICONS = { google: 'mail', github: 'github', slack: 'slack' }
const HINT = { github: 'personal access token (repo, read:user)', slack: 'bot token xoxb-…' }

// OAuth redirects back to /?connected=google#/settings or /?connect_error=…#/settings
function oauthResult() {
  const q = new URLSearchParams(window.location.search)
  const r = { ok: q.get('connected'), err: q.get('connect_error') }
  if (r.ok || r.err) window.history.replaceState(null, '', window.location.pathname + window.location.hash)
  return r
}

function Connectors() {
  const [list, setList] = useState(null)
  const [denied, setDenied] = useState('')
  const [input, setInput] = useState({})
  const [busy, setBusy] = useState('')
  const [msg, setMsg] = useState({})
  const load = () => fetch('/api/connectors').then(async (r) => {
    if (r.status === 403) return setDenied((await r.json()).detail)
    if (r.ok) setList((await r.json()).connectors)
  }).catch(() => {})
  useEffect(() => {
    const o = oauthResult()
    if (o.ok) toast(`Connected ${o.ok}`)
    if (o.err) setMsg({ google: `Google did not connect (${o.err.replace('google_', '')}). Try again.` })
    load()
  }, [])
  if (!list && !denied) return null

  const call = async (id, method, url, body) => {
    setBusy(id); setMsg((m) => ({ ...m, [id]: '' }))
    const r = await fetch(url, { method, headers: { 'Content-Type': 'application/json', ...AUTH }, body: body && JSON.stringify(body) }).catch(() => null)
    const d = r && await r.json().catch(() => ({}))
    setBusy('')
    if (!r?.ok) { setMsg((m) => ({ ...m, [id]: d?.detail || 'Could not reach the server' })); return null }
    load()
    return d
  }
  const set = (k) => (e) => setInput((i) => ({ ...i, [k]: e.target.value }))

  return (
    <Card title="Connectors" sub="tokens stay in .local/settings.json — never paste them in chat"
      right={list?.some((c) => c.connected) && <button className="btn sm" disabled={!!busy} onClick={async () => {
        const d = await call('sync', 'POST', '/api/connectors/sync')
        if (d) toast(`Synced: ${Object.entries(d.results).map(([k, v]) => v.error ? `${k} failed` : `${k} +${v.added}`).join(', ') || 'no sources configured'}`)
      }}>Sync now</button>}>
      {denied && <div className="small muted">{denied}. Open the app at http://localhost:8790 on this PC to connect accounts.</div>}
      {list && !list.some((c) => c.connected) && (
        <div className="muted xs" style={{ marginBottom: 8 }}>
          Blocked until you save credentials here: Google OAuth client + Connect, or GitHub/Slack tokens.
          Status below is live; sync and agent tools stay idle while disconnected.
        </div>
      )}
      <div className="stack" style={{ gap: 12 }}>
        {list?.map((c) => (
          <div key={c.id}>
            <div className="row small">
              <Icon name={ICONS[c.id]} size={14} /><b>{NAMES[c.id] || c.id}</b>
              <span className="right">{c.connected
                ? <Pill tone="ok" dot>{c.account || 'connected'}</Pill>
                : <Pill tone="warn">{c.id === 'google' && !c.has_client ? 'needs OAuth client' : 'not connected'}</Pill>}</span>
            </div>
            {c.connected ? (
              <div className="row muted xs" style={{ marginTop: 6 }}>
                since {c.connected_at}
                {Object.entries(c.sync || {}).map(([k, v]) => <span key={k} className="tag" title={v.error || ''} style={v.error ? { color: 'var(--err)' } : undefined}>{k} · {v.error ? 'error' : `${v.total} items`}</span>)}
                {!Object.keys(c.sync || {}).length && <span className="tag">no sync yet</span>}
                <button className="btn sm right" disabled={busy === c.id} onClick={() => call(c.id, 'DELETE', `/api/connectors/${c.id}`).then((d) => d && toast(`Disconnected ${c.id}`))}>Disconnect</button>
              </div>
            ) : c.id === 'google' ? (
              c.has_client
                ? <div className="stack" style={{ gap: 6, marginTop: 6 }}>
                    <a className="btn sm primary" href="/api/connectors/google/start">Connect Google</a>
                    <div className="muted xs">Opens Google OAuth; tokens return to this Settings page.</div>
                  </div>
                : <div className="stack" style={{ gap: 6, marginTop: 6 }}>
                    <input className="input mono" placeholder="OAuth client id (….apps.googleusercontent.com)" value={input.gid || ''} onChange={set('gid')} />
                    <input className="input mono" type="password" autoComplete="off" placeholder="OAuth client secret" value={input.gsecret || ''} onChange={set('gsecret')} />
                    <div className="muted xs" style={{ wordBreak: 'break-all' }}>Add this redirect URI to the client: <span className="mono">{window.location.origin}/api/connectors/google/callback</span></div>
                    <div className="row">
                      <button className="btn sm right" disabled={busy === 'google' || !input.gid || !input.gsecret} onClick={() => call('google', 'POST', '/api/connectors/google/client', { client_id: input.gid, client_secret: input.gsecret })
                        .then((d) => d && (setInput((i) => ({ ...i, gsecret: '' })), toast('Google client saved. Click Connect Google.')))}>Save client</button>
                    </div>
                  </div>
            ) : (
              <div className="stack" style={{ gap: 6, marginTop: 6 }}>
                <div className="row">
                  <input className="input mono" style={{ flex: 1, minWidth: 0 }} type="password" autoComplete="off" placeholder={HINT[c.id]} value={input[c.id] || ''} onChange={set(c.id)} />
                  <button className="btn sm" disabled={busy === c.id || !input[c.id]} onClick={() => call(c.id, 'POST', `/api/connectors/${c.id}`, { token: input[c.id] })
                    .then((d) => d && (setInput((i) => ({ ...i, [c.id]: '' })), toast(`Connected ${d.account}`)))}>Connect</button>
                </div>
                <div className="muted xs">Saved only to this PC under .local/settings.json.</div>
              </div>
            )}
            {msg[c.id] && <div className="small" style={{ marginTop: 6, color: 'var(--err)' }}>{msg[c.id]}</div>}
          </div>
        ))}
        {msg.sync && <div className="small" style={{ color: 'var(--err)' }}>{msg.sync}</div>}
      </div>
    </Card>
  )
}

export default function Settings() {
  const [providers, setProviders] = useState([])
  const [saved, setSaved] = useState(null)
  const [provider, setProvider] = useState('anthropic')
  const [model, setModel] = useState('')
  const [key, setKey] = useState('')
  const [folder, setFolder] = useState('')
  const [emb, setEmb] = useState('local')
  const [baseUrl, setBaseUrl] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    Promise.all([fetch('/api/providers').then((r) => r.json()), fetch('/api/settings').then((r) => r.json())]).then(([p, s]) => {
      setProviders(p); setSaved(s); setProvider(s.provider); setModel(s.model); setFolder(s.watch_folder || ''); setEmb(s.embeddings || 'local'); setBaseUrl(s.base_url || '')
    })
  }, [])

  const current = providers.find((p) => p.id === provider)
  const pick = (p) => { setProvider(p.id); setModel(p.models[0]) }

  const save = async () => {
    const r = await post('/api/settings', { provider, model, api_key: key || null, watch_folder: folder.trim(), embeddings: emb, base_url: provider === 'anthropic' ? '' : baseUrl.trim() })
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
                <input className="input mono" list="models" value={model} onChange={(e) => setModel(e.target.value)} />
                <datalist id="models">{current?.models.map((m) => <option key={m} value={m} />)}</datalist>
              </label>
              <label className="field">API key
                <input className="input mono" type="password" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)}
                  placeholder={saved?.has_key ? `stored ${saved.key_hint} · leave blank to keep` : 'paste key'} />
              </label>
              {provider !== 'anthropic' && (
                <label className="field">Base URL (OpenAI-compatible proxy, optional)
                  <input className="input mono" value={baseUrl} onChange={(e) => { setBaseUrl(e.target.value); setError('') }}
                    placeholder="default endpoint · e.g. https://api.proxion.in/v1" />
                </label>
              )}
              <label className="field">Embeddings (memory search)
                <select className="select" value={emb} onChange={(e) => { setEmb(e.target.value); setError('') }}>
                  <option value="local">bge-small-en-v1.5 · local, free</option>
                  <option value="provider">{current?.name || 'Provider'} embeddings API</option>
                </select>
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
          <Connectors />
          <Card title="Workspace defaults">
            <div className="kv small">
              <span className="k">Execution</span><span>Local processes (no Docker)</span>
              <span className="k">Embeddings</span><span>{saved?.embeddings === 'provider' ? `${saved.provider} embeddings API` : 'bge-small-en-v1.5 (local)'}</span>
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
