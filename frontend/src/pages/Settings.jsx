import { useEffect, useState } from 'react'
import { PageHead, Card, Icon, Pill, toast, post, AUTH } from '../ui.jsx'

const NAMES = { google: 'Google (Gmail, Drive, Docs, Sheets)', github: 'GitHub', slack: 'Slack' }
const ICONS = { google: 'mail', github: 'github', slack: 'slack' }
const HINT = {
  github: 'GitHub PAT — scopes: repo (or public_repo) + read:user',
  slack: 'Slack bot token — starts with xoxb-',
}

// OAuth redirects back to /?connected=google#/settings or /?connect_error=…#/settings
function oauthResult() {
  const q = new URLSearchParams(window.location.search)
  const r = { ok: q.get('connected'), err: q.get('connect_error') }
  if (r.ok || r.err) window.history.replaceState(null, '', window.location.pathname + window.location.hash)
  return r
}

function Connectors() {
  const [list, setList] = useState(null)
  const [sources, setSources] = useState({})
  const [denied, setDenied] = useState('')
  const [input, setInput] = useState({})
  const [busy, setBusy] = useState('')
  const [msg, setMsg] = useState({})

  const load = async () => {
    const r = await fetch('/api/connectors', { headers: { ...AUTH } }).catch(() => null)
    if (!r) return
    if (r.status === 403) {
      const d = await r.json().catch(() => ({}))
      return setDenied(d.detail || 'local only')
    }
    if (!r.ok) return
    const d = await r.json()
    setDenied('')
    setList(d.connectors)
    setSources(d.sync_sources || {})
  }

  useEffect(() => {
    const o = oauthResult()
    if (o.ok) toast(`Connected ${o.ok}`)
    if (o.err) setMsg({ google: `Google did not connect (${o.err.replace('google_', '')}). Save the client again, check the redirect URI, then retry Connect.` })
    load()
  }, [])

  if (!list && !denied) return null

  const call = async (id, method, url, body) => {
    setBusy(id); setMsg((m) => ({ ...m, [id]: '' }))
    const r = await fetch(url, { method, headers: { 'Content-Type': 'application/json', ...AUTH }, body: body && JSON.stringify(body) }).catch(() => null)
    const d = r && await r.json().catch(() => ({}))
    setBusy('')
    if (!r?.ok) {
      const detail = typeof d?.detail === 'string' ? d.detail : (Array.isArray(d?.detail) ? d.detail.map((x) => x.msg || x).join('; ') : null)
      setMsg((m) => ({ ...m, [id]: detail || 'Could not reach the server' }))
      return null
    }
    await load()
    return d
  }
  const set = (k) => (e) => setInput((i) => ({ ...i, [k]: e.target.value }))

  const copyRedirect = async () => {
    const uri = `${window.location.origin}/api/connectors/google/callback`
    try {
      await navigator.clipboard.writeText(uri)
      toast('Redirect URI copied')
    } catch {
      setMsg((m) => ({ ...m, google: `Copy this URI: ${uri}` }))
    }
  }

  const startGoogle = async () => {
    setBusy('google'); setMsg((m) => ({ ...m, google: '' }))
    // json=1 so LAN token (X-AF-Token) is sent; plain <a> cannot carry the header
    const r = await fetch('/api/connectors/google/start?json=1', { headers: { ...AUTH } }).catch(() => null)
    const d = r && await r.json().catch(() => ({}))
    setBusy('')
    if (!r?.ok || !d?.url) {
      setMsg((m) => ({ ...m, google: d?.detail || 'Could not start Google sign-in' }))
      return
    }
    window.location.href = d.url
  }

  const checkConn = async (id) => {
    const d = await call(id, 'GET', `/api/connectors/${id}/check`)
    if (d?.ok) toast(`${id} ok · ${d.account}`)
    else if (d) setMsg((m) => ({ ...m, [id]: d.error || 'check failed' }))
  }

  const saveGithubRepos = async () => {
    const repo = (input.ghrepo || '').trim()
    if (!repo || !/^[\w.-]+\/[\w.-]+$/.test(repo)) {
      setMsg((m) => ({ ...m, github: 'Use owner/repo (e.g. acme/app)' }))
      return
    }
    const repos = [...new Set([...(sources.github || []), repo])]
    const d = await call('github', 'POST', '/api/connectors/sync-sources', { ...sources, github: repos })
    if (d) {
      setInput((i) => ({ ...i, ghrepo: '' }))
      toast(`Will sync ${repos.join(', ')}`)
    }
  }

  const syncNow = async () => {
    const d = await call('sync', 'POST', '/api/connectors/sync')
    if (!d) return
    const entries = Object.entries(d.results || {})
    if (!entries.length) {
      toast('Nothing to sync yet — connect Google or add a GitHub owner/repo below')
      return
    }
    toast(`Synced: ${entries.map(([k, v]) => v.error ? `${k} failed` : `${k} +${v.added || 0}`).join(', ')}`)
  }

  const anyConnected = list?.some((c) => c.connected)

  return (
    <Card title="Connectors" sub="Save credentials only here — never in chat. Stored in .local/settings.json on this PC."
      right={anyConnected && <button className="btn sm" disabled={!!busy} onClick={syncNow}>Sync now</button>}>
      {denied && <div className="small muted">{denied}. Open http://localhost:8790 on this PC (or pass ?token= once) to connect accounts.</div>}
      {!denied && (
        <div className="muted xs" style={{ marginBottom: 10 }}>
          Connect in any order. Google needs a Cloud OAuth client once, then Sign in. GitHub and Slack take a token.
          After connect, Sync now pulls mail/Drive/repos into Memory.
        </div>
      )}
      <div className="stack" style={{ gap: 14 }}>
        {list?.map((c) => (
          <div key={c.id} style={{ borderTop: '1px solid var(--line)', paddingTop: 10 }}>
            <div className="row small">
              <Icon name={ICONS[c.id]} size={14} /><b>{NAMES[c.id] || c.id}</b>
              <span className="right">{c.connected
                ? <Pill tone="ok" dot>{c.account || 'connected'}</Pill>
                : <Pill tone="warn">{c.id === 'google' && !c.has_client ? 'step 1 · OAuth client' : 'not connected'}</Pill>}</span>
            </div>

            {c.connected ? (
              <div className="stack" style={{ gap: 6, marginTop: 8 }}>
                <div className="row muted xs">
                  since {c.connected_at || '—'}
                  {Object.entries(c.sync || {}).map(([k, v]) => (
                    <span key={k} className="tag" title={v.error || ''} style={v.error ? { color: 'var(--err)' } : undefined}>
                      {k} · {v.error ? 'error' : `${v.total ?? 0} items`}
                    </span>
                  ))}
                  {!Object.keys(c.sync || {}).length && <span className="tag">no sync yet</span>}
                </div>
                <div className="row" style={{ gap: 6 }}>
                  <button className="btn sm" disabled={busy === c.id} onClick={() => checkConn(c.id)}>Check</button>
                  <button className="btn sm" disabled={busy === c.id} onClick={() => call(c.id, 'DELETE', `/api/connectors/${c.id}`).then((d) => d && toast(`Disconnected ${c.id}`))}>Disconnect</button>
                </div>
                {c.id === 'github' && (
                  <div className="stack" style={{ gap: 6 }}>
                    <div className="muted xs">Repos to sync into Memory (owner/repo). Add as many as you need.</div>
                    {(sources.github || []).length > 0 && (
                      <div className="row" style={{ flexWrap: 'wrap', gap: 4 }}>
                        {(sources.github || []).map((repo) => <span key={repo} className="tag mono">{repo}</span>)}
                      </div>
                    )}
                    <div className="row">
                      <input className="input mono" style={{ flex: 1, minWidth: 0 }} placeholder="owner/repo" value={input.ghrepo || ''} onChange={set('ghrepo')} />
                      <button className="btn sm" disabled={busy === 'github'} onClick={saveGithubRepos}>Add repo</button>
                    </div>
                  </div>
                )}
                {c.id === 'google' && (
                  <div className="muted xs">Gmail inbox + Drive (Docs/Sheets/files) sync on Sync now. Defaults were enabled when you connected.</div>
                )}
              </div>
            ) : c.id === 'google' ? (
              c.has_client ? (
                <div className="stack" style={{ gap: 6, marginTop: 8 }}>
                  <div className="muted xs">Step 2 · Sign in with Google. Scopes: Gmail, Drive, Docs, Sheets. You return to this page.</div>
                  <button className="btn sm primary" disabled={busy === 'google'} onClick={startGoogle}>Connect Google</button>
                </div>
              ) : (
                <div className="stack" style={{ gap: 6, marginTop: 8 }}>
                  <div className="muted xs">Step 1 · In Google Cloud Console create an OAuth client (Web application), enable Gmail + Drive + Docs + Sheets APIs, then paste the client here.</div>
                  <input className="input mono" placeholder="Client ID (….apps.googleusercontent.com)" value={input.gid || ''} onChange={set('gid')} />
                  <input className="input mono" type="password" autoComplete="off" placeholder="Client secret" value={input.gsecret || ''} onChange={set('gsecret')} />
                  <div className="muted xs" style={{ wordBreak: 'break-all' }}>
                    Authorized redirect URI:{' '}
                    <span className="mono">{window.location.origin}/api/connectors/google/callback</span>{' '}
                    <button type="button" className="btn sm" onClick={copyRedirect}>Copy</button>
                  </div>
                  <div className="row">
                    <button className="btn sm primary right" disabled={busy === 'google' || !input.gid || !input.gsecret}
                      onClick={() => call('google', 'POST', '/api/connectors/google/client', { client_id: input.gid, client_secret: input.gsecret })
                        .then((d) => d && (setInput((i) => ({ ...i, gsecret: '' })), toast('Client saved — click Connect Google')))}>
                      Save client
                    </button>
                  </div>
                </div>
              )
            ) : (
              <div className="stack" style={{ gap: 6, marginTop: 8 }}>
                <div className="row">
                  <input className="input mono" style={{ flex: 1, minWidth: 0 }} type="password" autoComplete="off"
                    placeholder={HINT[c.id]} value={input[c.id] || ''} onChange={set(c.id)} />
                  <button className="btn sm primary" disabled={busy === c.id || !input[c.id]}
                    onClick={() => call(c.id, 'POST', `/api/connectors/${c.id}`, { token: input[c.id] })
                      .then((d) => d && (setInput((i) => ({ ...i, [c.id]: '' })), toast(`Connected ${d.account}`)))}>
                    Connect
                  </button>
                </div>
                <div className="muted xs">Verified with {c.id === 'github' ? 'api.github.com' : 'Slack auth.test'} before save. Token never leaves this PC.</div>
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
                  placeholder={saved?.has_key ? `stored ${saved.key_hint} · leave blank to keep` : (provider === 'gemini' ? 'Gemini API key from aistudio.google.com' : 'paste key')} />
              </label>
              {provider !== 'anthropic' && (
                <label className="field">Base URL (OpenAI-compatible proxy, optional)
                  <input className="input mono" value={baseUrl} onChange={(e) => { setBaseUrl(e.target.value); setError('') }}
                    placeholder={provider === 'gemini' ? 'default · https://generativelanguage.googleapis.com/v1beta/openai' : 'default endpoint · e.g. https://api.proxion.in/v1'} />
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
