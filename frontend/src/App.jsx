import { useEffect, useState } from 'react'
import { SessionCtx, Icon, Toaster, tok, titleFromBrief, BudgetLine } from './ui.jsx'
import Brief from './pages/Brief.jsx'
import Team from './pages/Team.jsx'
import Blueprint from './pages/Blueprint.jsx'
import Build from './pages/Build.jsx'
import Evaluate from './pages/Evaluate.jsx'
import Run from './pages/Run.jsx'
import Outputs from './pages/Outputs.jsx'
import Fleet from './pages/Fleet.jsx'
import Memory from './pages/Memory.jsx'
import Data from './pages/Data.jsx'
import Budget from './pages/Budget.jsx'
import Schedules from './pages/Schedules.jsx'
import Templates from './pages/Templates.jsx'
import Settings from './pages/Settings.jsx'
import { LIVE, CURRENT, adapt } from './live.js'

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
  { id: 'budget', label: 'Budget', icon: 'chart', C: Budget },
  { id: 'memory', label: 'Memory', icon: 'memory', C: Memory, count: '412' },
  { id: 'data', label: 'Data', icon: 'data', C: Data, count: '6' },
  { id: 'schedules', label: 'Schedules', icon: 'clock', C: Schedules, count: '5' },
  { id: 'templates', label: 'Templates', icon: 'templates', C: Templates },
  { id: 'settings', label: 'Settings', icon: 'settings', C: Settings },
]
const ALL = [...STEPS, ...WORKSPACE]

const SCREEN_KEY = { team: 'team', blueprint: 'blueprint', build: 'build', evaluate: 'evals', run: 'trace', outputs: 'outputs', deploy: 'fleet', budget: 'budget', memory: 'memory', data: 'data', schedules: 'schedules', templates: 'fleet' }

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
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [brief, setBriefState] = useState(() => localStorage.getItem('af-brief') || '')
  const route = useRoute()
  const [theme, setTheme] = useTheme()

  const [live, setLive] = useState({})
  const [current, setCurrent] = useState(null)
  useEffect(() => {
    fetch('/api/session').then((r) => r.json()).then(setData).catch((e) => setError(String(e)))
    const get = (url) => fetch(url).then((r) => (r.ok ? r.json() : null)).catch(() => null)
    const poll = () => {
      Object.entries(LIVE).forEach(([k, url]) => get(url).then((v) => v && setLive((l) => ({ ...l, [k]: v }))))
      get(CURRENT).then(setCurrent)
    }
    poll()
    const id = setInterval(poll, 3000)
    return () => clearInterval(id)
  }, [])

  if (error) return <div className="content">Could not load the session: {error}</div>
  if (!data) return <div className="content muted">Loading factory session…</div>

  const setBrief = (t) => { localStorage.setItem('af-brief', t); setBriefState(t) }
  const briefText = brief || data.brief.text
  const liveAdapted = Object.fromEntries(Object.entries(live).map(([k, v]) => [k, adapt(k, v, data[k])]))
  const liveBrief = current?.brief
  const session = {
    ...data, ...liveAdapted, live, current, id: current?.id || data.id,
    title: titleFromBrief(liveBrief || brief || '') === 'Untitled brief' ? data.title : titleFromBrief(liveBrief || brief),
    brief: { ...data.brief, text: liveBrief || briefText }, setBrief,
  }

  const page = ALL.find((p) => p.id === route) || STEPS[0]
  const stepIdx = STEPS.findIndex((s) => s.id === page.id)
  const Page = page.C
  const b = session.budget
  const pool = b.phases.find((p) => p.active)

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
                {live[SCREEN_KEY[s.id]] && <span className="live-dot" title="live data" />}
              </a>
            )
          })}

          <div className="side-label">Workspace</div>
          {WORKSPACE.map((w) => (
            <a key={w.id} href={`#/${w.id}`} className={`nav${page.id === w.id ? ' active' : ''}`}>
              <span className="ico"><Icon name={w.icon} /></span>
              {w.label}
              {live[SCREEN_KEY[w.id]] && <span className="live-dot" title="live data" />}
              {w.count && <span className="count">{w.count}</span>}
            </a>
          ))}

          <div className="side-foot">
            <div className="row"><span>{pool.name}</span><span className="right mono">{tok(pool.used)} / {tok(pool.pool)}</span></div>
            <div className="bar"><i style={{ width: `${(pool.used / pool.pool) * 100}%` }} /></div>
            <div className="row"><span>Total</span><span className="right mono">{tok(b.used)} / {tok(b.cap)}</span></div>
            <div className="row"><span className={`pill ${Object.keys(live).length ? 'ok' : ''}`}><span className="dot" />{Object.keys(live).length ? `live ${Object.keys(live).length}/${Object.keys(LIVE).length}` : 'mock data'}</span><span className="right">v0.1</span></div>
          </div>
        </aside>

        <main className="main">
          <header className="top">
            <div className="crumbs">
              <span>Sessions</span><span>/</span><b>{session.title}</b><span>/</span><span>{page.label}</span>
            </div>
            <div className="spacer" />
            {current && <span className={`pill ${current.status === 'failed' ? 'err' : current.status === 'done' ? 'ok' : 'info'}`} title={current.error || ''}><span className="dot" />{current.status}</span>}
            <span className="pill accent"><span className="dot" />{session.team.agents.filter((a) => a.status !== 'fired').length} agents</span>
            {!current && <span className="pill">started {session.started}</span>}
            <button className="btn ghost sm" title="Command menu"><Icon name="search" size={13} /><span className="kbd">Ctrl K</span></button>
            <button className="btn ghost sm" onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')} title="Toggle theme">
              <Icon name={theme === 'dark' ? 'sun' : 'moon'} size={14} />
            </button>
          </header>
          <div className="content fade-in" key={page.id}>
            {stepIdx !== -1 && <BudgetLine />}
            {stepIdx !== -1 && current && current.status !== 'done' && (
              <div className={`budget-line ${current.status === 'failed' ? 'status-err' : ''}`}>
                <span className={`pill ${current.status === 'failed' ? 'err' : 'info'}`}><span className="dot" />{current.status}</span>
                <span className="t2">{current.status === 'failed' ? current.error
                  : current.status === 'awaiting approval' ? 'The Manager drafted a blueprint. Review and approve it to start the team.'
                  : current.status === 'planning' ? 'The Manager is planning the team…'
                  : current.status === 'evaluating' ? 'The run finished. Generating eval cases and scoring the result…'
                  : current.status === 'improving' ? 'Hill-climbing: the Manager tries improved team versions against the evals and promotes the best.'
                  : 'The team is working. Screens update every few seconds.'}</span>
                {current.status === 'awaiting approval' && page.id !== 'blueprint' && <a href="#/blueprint" className="right" style={{ color: 'var(--accent-2)' }}>Review blueprint →</a>}
              </div>
            )}
            <Page />
          </div>
        </main>
      </div>
      <Toaster />
    </SessionCtx.Provider>
  )
}
