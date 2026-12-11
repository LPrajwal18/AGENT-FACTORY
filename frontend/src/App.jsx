import { useEffect, useState } from 'react'
import { SessionCtx, Icon, Toaster, tok } from './ui.jsx'
import Brief from './pages/Brief.jsx'
import Team from './pages/Team.jsx'
import Blueprint from './pages/Blueprint.jsx'
import Soon from './pages/Soon.jsx'
const [Build, Evaluate, Run, Outputs, Fleet, Memory, Data, Schedules, Templates, Settings, Budget] = Array(11).fill(Soon)

const STEPS = [
  { id: 'brief', label: 'Brief', C: Brief },
  { id: 'team', label: 'Team & graph', C: Team },
  { id: 'blueprint', label: 'Blueprint', C: Blueprint },
  { id: 'build', label: 'Build', C: Build },
  { id: 'evaluate', label: 'Evaluate', C: Evaluate },
  { id: 'run', label: 'Run & observe', C: Run },
  { id: 'outputs', label: 'Outputs', C: Outputs },
  { id: 'deploy', label: 'Deploy & fleet', C: Fleet },
]
const WORKSPACE = [
  { id: 'memory', label: 'Memory', icon: 'memory', C: Memory, count: '412' },
  { id: 'data', label: 'Data', icon: 'data', C: Data, count: '6' },
  { id: 'schedules', label: 'Schedules', icon: 'clock', C: Schedules, count: '5' },
  { id: 'templates', label: 'Templates', icon: 'templates', C: Templates },
  { id: 'settings', label: 'Settings', icon: 'settings', C: Settings },
]
const ALL = [...STEPS, ...WORKSPACE]

function useRoute() {
  const read = () => (window.location.hash.replace(/^#\/?/, '').split('?')[0] || 'brief')
  const [r, setR] = useState(read)
  useEffect(() => {
    const on = () => setR(read())
    window.addEventListener('hashchange', on)
    return () => window.removeEventListener('hashchange', on)
  }, [])
  return r
}

function useTheme() {
  const initial = new URLSearchParams(window.location.search).get('theme') || localStorage.getItem('af-theme') || 'dark'
  const [theme, setTheme] = useState(initial)
  useEffect(() => {
    document.documentElement.dataset.theme = theme
    localStorage.setItem('af-theme', theme)
  }, [theme])
  return [theme, setTheme]
}

export default function App() {
  const [session, setSession] = useState(null)
  const [error, setError] = useState(null)
  const route = useRoute()
  const [theme, setTheme] = useTheme()

  useEffect(() => {
    fetch('/api/session').then((r) => r.json()).then(setSession).catch((e) => setError(String(e)))
  }, [])

  if (error) return <div className="content">Could not load the session: {error}</div>
  if (!session) return <div className="content muted">Loading factory session…</div>

  const page = ALL.find((p) => p.id === route) || STEPS[0]
  const stepIdx = STEPS.findIndex((s) => s.id === page.id)
  const Page = page.C
  const pct = session.budget.used / session.budget.cap

  return (
    <SessionCtx.Provider value={session}>
      <div className="app">
        <aside className="side">
          <div className="brand">
            <span className="brand-mark"><Icon name="sparkle" size={13} stroke={2.2} style={{ color: 'white' }} /></span>
            <div>Agent Factory<small>local · single owner</small></div>
          </div>

          <div className="side-label">Session · {session.id}</div>
          {STEPS.map((s, i) => {
            const state = stepIdx === -1 || i < stepIdx ? 'done' : i === stepIdx ? 'current' : ''
            return (
              <a key={s.id} href={`#/${s.id}`} className={`nav${page.id === s.id ? ' active' : ''}`}>
                <span className={`step ${state}`}>{state === 'done' ? <Icon name="check" size={10} stroke={3} /> : i + 1}</span>
                {s.label}
              </a>
            )
          })}

          <div className="side-label">Workspace</div>
          {WORKSPACE.map((w) => (
            <a key={w.id} href={`#/${w.id}`} className={`nav${page.id === w.id ? ' active' : ''}`}>
              <span className="ico"><Icon name={w.icon} /></span>
              {w.label}
              {w.count && <span className="count">{w.count}</span>}
            </a>
          ))}

          <div className="side-foot">
            <div className="row"><span>Tokens</span><span className="right mono">{tok(session.budget.used)} / {tok(session.budget.cap)}</span></div>
            <div className="bar"><i style={{ width: `${pct * 100}%` }} /></div>
            <div className="row"><span className="pill ok"><span className="dot" />mock mode</span><span className="right">v0.1</span></div>
          </div>
        </aside>

        <main className="main">
          <header className="top">
            <div className="crumbs">
              <span>Sessions</span><span>/</span><b>{session.title}</b><span>/</span><span>{page.label}</span>
            </div>
            <div className="spacer" />
            <span className="pill accent"><span className="dot" />9 agents · claude-sonnet-4-5</span>
            <span className="pill">started {session.started}</span>
            <button className="btn ghost sm" title="Command menu"><Icon name="search" size={13} /><span className="kbd">Ctrl K</span></button>
            <button className="btn ghost sm" onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')} title="Toggle theme">
              <Icon name={theme === 'dark' ? 'sun' : 'moon'} size={14} />
            </button>
          </header>
          <div className="content fade-in" key={page.id}>
            <Page />
          </div>
        </main>
      </div>
      <Toaster />
    </SessionCtx.Provider>
  )
}
