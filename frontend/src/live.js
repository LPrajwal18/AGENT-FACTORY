// Live endpoints per session key (docs/UI-API.md). Adapters map a module's native shape onto the
// screen's shape; fields the backend does not have yet keep their mock values.
export const LIVE = {
  team: '/api/team', blueprint: '/api/blueprint', build: '/api/build', evals: '/api/evals', trace: '/api/runs/latest',
  outputs: '/api/outputs', budget: '/api/budget', memory: '/api/memory', data: '/api/data', schedules: '/api/schedules', fleet: '/api/fleet',
}
export const CURRENT = '/api/briefs/current'

function budget(s, mock) {
  if (!('build_pool' in s)) return { ...mock, ...s }
  const build = s.phase === 'build'
  const briefs = Object.entries(s.briefs || {})
  const [, cur] = briefs.at(-1) || []
  return {
    ...mock,
    cap: s.cap,
    used: s.spent,
    reserve: s.reserve,
    today: s.spent_today,
    daily_allowance: s.daily ?? mock.daily_allowance,
    per_call_ceiling: s.context_target,
    model_context: s.context_hard,
    downshift_now: s.downshift,
    phases: [
      { ...mock.phases[0], pool: s.build_pool, used: build ? s.spent : s.build_pool, active: build, window: `now → ${s.build_ends}` },
      { ...mock.phases[1], pool: s.cap - s.build_pool, used: build ? 0 : Math.max(0, s.spent - s.build_pool), active: !build },
    ],
    brief: cur ? { slice: cur.budget, used: cur.spent } : mock.brief,
    slices: briefs.length ? briefs.map(([id, b]) => ({ name: id, slice: b.budget, used: b.spent })) : mock.slices,
    agents: cur && Object.keys(cur.slices).length ? Object.entries(cur.slices).map(([agent, slice]) => ({ agent, slice, used: 0 })) : mock.agents,
    alerts: s.alerts,
    savings: s.savings || [],
    calls: [],
    downshifts: (s.alerts || []).map((a) => ({
      t: s.today, who: 'factory', saved: 0,
      what: `${a.scope} reached ${Math.round(a.threshold * 100)}% (${(a.spent / 1e6).toFixed(1)}M of ${(a.limit / 1e6).toFixed(0)}M)`,
    })),
    // no per-day history endpoint yet: today's spend against an even split of what is left of the pool
    burn: {
      days: [s.today.slice(5)],
      actual: [s.spent_today / 1e6],
      plan: [build ? (s.build_pool - s.spent) / 1e6 / Math.max(1, (new Date(s.build_ends) - new Date(s.today)) / 864e5) : (s.daily || 0) / 1e6],
    },
  }
}

const schedules = (list, mock) => (Array.isArray(list) ? {
  ...mock,
  triggers: list.map((s) => ({
    name: s.id, brief: s.brief, agent: 'manager', type: s.cron ? 'schedule' : 'chat', spec: s.cron || (s.long_running ? 'long-running' : 'manual'),
    next: s.enabled ? 'on schedule' : 'paused', last: s.last_run ? s.last_run.slice(5, 16).replace('T', ' ') : '—', enabled: !!s.enabled,
  })),
} : { ...mock, ...list })

const fleet = (f, mock) => ({ ...mock, ...f, templates: f.templates?.length ? f.templates : mock.templates })

const ADAPT = { budget, schedules, fleet }

export function adapt(key, value, mock) {
  return (ADAPT[key] || ((v) => v))(value, mock)
}
