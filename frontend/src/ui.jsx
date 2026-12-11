import { createContext, useContext, useEffect, useRef, useState } from 'react'

export const SessionCtx = createContext(null)
export const useSession = () => useContext(SessionCtx)

export function useAgent(id) {
  const s = useSession()
  return s.team.agents.find((a) => a.id === id)
}

const P = {
  brief: 'M4 5h16M4 10h16M4 15h10',
  team: 'M16 19v-1a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v1M9 10a3 3 0 1 0 0-6 3 3 0 0 0 0 6M22 19v-1a4 4 0 0 0-3-3.9M16 4.1a3 3 0 0 1 0 5.8',
  blueprint: 'M3 3h7v7H3zM14 3h7v7h-7zM14 14h7v7h-7zM3 14h7v7H3z',
  build: 'M14.7 6.3a4 4 0 0 0 5 5L22 14l-8 8-6-6 8-8zM2 22l6-6',
  eval: 'M3 3v18h18M7 15l4-4 3 3 5-6',
  run: 'M5 3l14 9-14 9V3z',
  outputs: 'M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3',
  deploy: 'M12 2l9 5v10l-9 5-9-5V7zM12 22V12M21 7l-9 5-9-5',
  memory: 'M12 3a4 4 0 0 0-4 4v1a4 4 0 0 0-3 6.5A4 4 0 0 0 8 21h1M12 3a4 4 0 0 1 4 4v1a4 4 0 0 1 3 6.5A4 4 0 0 1 16 21h-1M12 3v18',
  data: 'M12 3c4.4 0 8 1.3 8 3s-3.6 3-8 3-8-1.3-8-3 3.6-3 8-3M4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3',
  clock: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18M12 7v5l3 2',
  templates: 'M4 4h16v6H4zM4 14h7v6H4zM15 14h5v6h-5z',
  settings: 'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z',
  sun: 'M12 17a5 5 0 1 0 0-10 5 5 0 0 0 0 10M12 1v2M12 21v2M4.2 4.2l1.4 1.4M18.4 18.4l1.4 1.4M1 12h2M21 12h2M4.2 19.8l1.4-1.4M18.4 5.6l1.4-1.4',
  moon: 'M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z',
  check: 'M20 6L9 17l-5-5',
  x: 'M18 6L6 18M6 6l12 12',
  arrow: 'M5 12h14M13 6l6 6-6 6',
  play: 'M6 4l14 8-14 8z',
  pause: 'M6 4h4v16H6zM14 4h4v16h-4z',
  shield: 'M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10',
  plus: 'M12 5v14M5 12h14',
  search: 'M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16M21 21l-4.3-4.3',
  file: 'M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8zM14 2v6h6',
  pr: 'M6 3v12M18 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6M6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6M18 9a9 9 0 0 1-9 9',
  mail: 'M4 4h16a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2M22 6l-10 7L2 6',
  ticket: 'M3 7a2 2 0 0 0 2-2h14a2 2 0 0 0 2 2v3a2 2 0 0 0 0 4v3a2 2 0 0 0-2 2H5a2 2 0 0 0-2-2v-3a2 2 0 0 0 0-4z',
  chart: 'M18 20V10M12 20V4M6 20v-6',
  chat: 'M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z',
  hook: 'M18 16.1A4 4 0 1 1 14 20H8M6 13.9A4 4 0 1 1 10 4l3 5.2M12 9.1l3 5.2a4 4 0 1 1 5.5 2.1',
  folder: 'M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z',
  github: 'M9 19c-5 1.5-5-2.5-7-3m14 6v-3.9a3.4 3.4 0 0 0-.9-2.6c3.1-.4 6.4-1.5 6.4-6.9A5.4 5.4 0 0 0 20 4.8 5 5 0 0 0 19.9 1S18.7.6 16 2.5a13.4 13.4 0 0 0-7 0C6.3.6 5.1 1 5.1 1A5 5 0 0 0 5 4.8a5.4 5.4 0 0 0-1.5 3.7c0 5.4 3.3 6.5 6.4 6.9a3.4 3.4 0 0 0-.9 2.6V22',
  globe: 'M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20M2 12h20M12 2a15 15 0 0 1 4 10 15 15 0 0 1-4 10 15 15 0 0 1-4-10 15 15 0 0 1 4-10',
  key: 'M21 2l-2 2m-7.6 7.6a5.5 5.5 0 1 1-7.8 7.8 5.5 5.5 0 0 1 7.8-7.8zm0 0L15.5 7.5m0 0l3 3L22 7l-3-3m-3.5 3.5L19 4',
  rollback: 'M3 7v6h6M21 17a9 9 0 0 0-15-6.7L3 13',
  sparkle: 'M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z',
  lock: 'M5 11h14v10H5zM8 11V7a4 4 0 0 1 8 0v4',
  slack: 'M14.5 10c-.8 0-1.5-.7-1.5-1.5v-5c0-.8.7-1.5 1.5-1.5s1.5.7 1.5 1.5v5c0 .8-.7 1.5-1.5 1.5zM20.5 10H19V8.5c0-.8.7-1.5 1.5-1.5s1.5.7 1.5 1.5-.7 1.5-1.5 1.5zM9.5 14c.8 0 1.5.7 1.5 1.5v5c0 .8-.7 1.5-1.5 1.5S8 21.3 8 20.5v-5c0-.8.7-1.5 1.5-1.5zM3.5 14H5v1.5c0 .8-.7 1.5-1.5 1.5S2 16.3 2 15.5 2.7 14 3.5 14zM14 14.5c0-.8.7-1.5 1.5-1.5h5c.8 0 1.5.7 1.5 1.5s-.7 1.5-1.5 1.5h-5c-.8 0-1.5-.7-1.5-1.5zM10 9.5C10 10.3 9.3 11 8.5 11h-5C2.7 11 2 10.3 2 9.5S2.7 8 3.5 8h5c.8 0 1.5.7 1.5 1.5z',
}

export function Icon({ name, size = 15, stroke = 1.7, style }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={stroke}
      strokeLinecap="round" strokeLinejoin="round" style={{ flex: 'none', ...style }} aria-hidden>
      <path d={P[name] || P.file} />
    </svg>
  )
}

export function Avatar({ agent, lg }) {
  if (!agent) return null
  return <span className={`avatar${lg ? ' lg' : ''}`} style={{ background: agent.color }}>{agent.name[0]}</span>
}

export function AgentChip({ id }) {
  const a = useAgent(id)
  if (!a) return <span className="muted">{id}</span>
  return <span className="chip-agent"><Avatar agent={a} />{a.name}</span>
}

export function Pill({ tone, children, dot }) {
  return <span className={`pill ${tone || ''}`}>{dot && <span className="dot" />}{children}</span>
}

export function Card({ title, sub, right, children, tight, className = '', style }) {
  return (
    <section className={`card ${className}`} style={style}>
      {title && (
        <div className="card-h">
          <span>{title}</span>
          {sub && <span className="sub">{sub}</span>}
          {right && <div className="right">{right}</div>}
        </div>
      )}
      <div className={`card-b${tight ? ' tight' : ''}`}>{children}</div>
    </section>
  )
}

export function Stat({ k, v, d, up }) {
  return (
    <div className="card stat">
      <div className="k">{k}</div>
      <div className="v">{v}</div>
      {d && <div className={`d${up ? ' up' : ''}`}>{d}</div>}
    </div>
  )
}

export function PageHead({ title, desc, children }) {
  return (
    <div className="page-head">
      <div>
        <h1>{title}</h1>
        {desc && <p>{desc}</p>}
      </div>
      {children && <div className="actions">{children}</div>}
    </div>
  )
}

// Calls an action endpoint: JSON on success, null if the route does not exist (mock fallback), { error } otherwise.
// Server-sent events: handlers maps event name -> fn(data, close). A null url opens nothing.
export function useSSE(url, handlers) {
  useEffect(() => {
    if (!url) return
    const es = new EventSource(url)
    const close = () => es.close()
    Object.entries(handlers).forEach(([ev, fn]) => es.addEventListener(ev, (e) => fn(JSON.parse(e.data), close)))
    return close
  }, [url])
}

export const ACTIVE = ['planning', 'running', 'evaluating', 'improving']

// LAN access (AGENT_FACTORY_ALLOW_LAN=1): open the UI once with ?token=<.local/lan-token>; it is kept for later visits
const TOKEN = new URLSearchParams(window.location.search).get('token') || localStorage.getItem('af-token') || ''
if (TOKEN) localStorage.setItem('af-token', TOKEN)
export const AUTH = TOKEN ? { 'X-AF-Token': TOKEN } : {}

export async function post(url, body = {}) {
  try {
    const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json', ...AUTH }, body: JSON.stringify(body) })
    if (r.ok) return await r.json().catch(() => ({}))
    if (r.status === 404 || r.status === 405) return null
    const e = await r.json().catch(() => ({}))
    return { error: e.detail || `HTTP ${r.status}` }
  } catch { return null }
}

export function go(route) {
  window.location.hash = `#/${route}`
}

export function NextBtn({ to, label }) {
  return <button className="btn primary" onClick={() => go(to)}>{label}<Icon name="arrow" size={14} /></button>
}

const ACCEPT = '.txt,.md,.csv,.tsv,.json,.jsonl,.yaml,.yml,.xml,.html,.py,.js,.ts,.sql,.log,.png,.jpg,.jpeg,.gif,.webp,.bmp,.pdf,.docx,.xlsx,.xlsm' // tools.files.INGESTABLE

// Files go to .local/uploads and through the watched-folder ingest into memory (POST /api/data/upload).
export function UploadButton({ onDone }) {
  const input = useRef(null)
  const [busy, setBusy] = useState(false)
  const send = async (files) => {
    if (!files.length) return
    const body = new FormData()
    for (const f of files) body.append('files', f)
    setBusy(true)
    const r = await fetch('/api/data/upload', { method: 'POST', headers: AUTH, body }).catch(() => null)
    const j = r && (await r.json().catch(() => ({})))
    setBusy(false)
    input.current.value = ''
    if (!r) return toast('Upload needs the live server')
    if (!r.ok) return toast(j.detail || `Upload failed: HTTP ${r.status}`)
    toast(j.error ? `Saved ${j.saved.length}; indexing failed: ${j.error}` : `Indexed ${j.indexed} of ${j.saved.length} file(s) into memory`)
    onDone && onDone()
  }
  return (
    <>
      <input ref={input} type="file" multiple accept={ACCEPT} hidden onChange={(e) => send([...e.target.files])} />
      <button className="btn" disabled={busy} onClick={() => input.current.click()}><Icon name="plus" size={13} />{busy ? 'Indexing…' : 'Upload files'}</button>
    </>
  )
}

let toastSet = null
export function toast(msg) { toastSet && toastSet(msg) }
export function Toaster() {
  const [msg, setMsg] = useState(null)
  useEffect(() => { toastSet = setMsg; return () => { toastSet = null } }, [])
  useEffect(() => {
    if (!msg) return
    const t = setTimeout(() => setMsg(null), 2600)
    return () => clearTimeout(t)
  }, [msg])
  return msg ? <div className="toast fade-in row"><Icon name="check" size={14} style={{ color: 'var(--ok)' }} />{msg}</div> : null
}

export function titleFromBrief(text) {
  const t = text.trim()
    .replace(/^(please\s+)?(build|make|create|ship|give)\s+(me\s+)?/i, '')
    .replace(/^(an?|the)\s+/i, '')
    .split(/[.,;:\n]/)[0]
    .split(/\s+/).slice(0, 8).join(' ')
  return t ? t[0].toUpperCase() + t.slice(1) : 'Untitled brief'
}

export function LineChart({ series, height = 180, min = 0, max = 1, labels = [], fmt = (v) => v }) {
  const w = 600, h = height, pad = { l: 34, r: 10, t: 10, b: 22 }
  const n = Math.max(...series.map((s) => s.data.length))
  const x = (i) => pad.l + (i * (w - pad.l - pad.r)) / Math.max(1, n - 1)
  const y = (v) => pad.t + (1 - (v - min) / (max - min)) * (h - pad.t - pad.b)
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => min + f * (max - min))
  return (
    <svg viewBox={`0 0 ${w} ${h}`} width="100%" height={h} style={{ display: 'block' }}>
      {ticks.map((t) => (
        <g key={t}>
          <line x1={pad.l} x2={w - pad.r} y1={y(t)} y2={y(t)} stroke="var(--border)" />
          <text x={pad.l - 6} y={y(t) + 3} textAnchor="end" fontSize="10" fill="var(--muted)">{fmt(t)}</text>
        </g>
      ))}
      {labels.map((l, i) => l && <text key={i} x={x(i)} y={h - 6} textAnchor="middle" fontSize="10" fill="var(--muted)">{l}</text>)}
      {series.map((s) => (
        <g key={s.name}>
          {s.bars
            ? s.data.map((v, i) => <rect key={i} x={x(i) - 9} y={y(v)} width={18} height={y(min) - y(v)} rx={3} fill={s.color} opacity={0.85} />)
            : <polyline fill="none" stroke={s.color} strokeWidth={2} strokeDasharray={s.dashed ? '5 4' : undefined} points={s.data.map((v, i) => `${x(i)},${y(v)}`).join(' ')} />}
          {s.dots && s.data.map((v, i) => <circle key={i} cx={x(i)} cy={y(v)} r={4} fill={s.dotColor ? s.dotColor(i) : s.color} stroke="var(--panel)" strokeWidth={2} />)}
        </g>
      ))}
    </svg>
  )
}

export function BudgetLine() {
  const { budget: b } = useSession()
  const pool = b.phases.find((p) => p.active)
  return (
    <div className="budget-line">
      <Icon name="chart" size={13} />
      <span>This brief <b className="mono">{tok(b.brief.used)}</b> / {tok(b.brief.slice)}</span>
      <div className="bar" style={{ width: 80 }}><i style={{ width: `${(b.brief.used / b.brief.slice) * 100}%` }} /></div>
      <span className="muted">·</span>
      <span>{pool.name} <b className="mono">{tok(pool.used)}</b> / {tok(pool.pool)} <span className="muted">({pool.window})</span></span>
      <span className="muted">·</span>
      <span>Total <b className="mono">{tok(b.used)}</b> / {tok(b.cap)}</span>
      <span className="muted">·</span>
      <span className="muted">per call ≤ {tok(b.per_call_ceiling)} of {tok(b.model_context)}</span>
      <a href="#/budget" className="right" style={{ color: 'var(--accent-2)' }}>Budget →</a>
    </div>
  )
}

export const money = (n) => `$${n.toFixed(2)}`
export const tok = (n) => (n >= 1e9 ? `${+(n / 1e9).toFixed(2)}B` : n >= 1e6 ? `${+(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${+(n / 1e3).toFixed(1)}k` : `${n}`)
export const fmtMs = (ms) => (ms >= 60000 ? `${Math.floor(ms / 60000)}m ${String(Math.round((ms % 60000) / 1000)).padStart(2, '0')}s` : ms >= 1000 ? `${(ms / 1000).toFixed(1)}s` : `${ms}ms`)
