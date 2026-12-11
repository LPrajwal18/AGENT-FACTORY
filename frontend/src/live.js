// Live endpoints per session key (docs/UI-API.md). Adapters map a module's native shape onto the
// screen's shape; fields the backend does not have yet keep their mock values.
export const LIVE = {
  team: '/api/team', blueprint: '/api/blueprint', build: '/api/build', evals: '/api/evals', trace: '/api/runs/latest',
  outputs: '/api/outputs', budget: '/api/budget', memory: '/api/memory', data: '/api/data', schedules: '/api/schedules', fleet: '/api/fleet',
}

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
  }
}

const ADAPT = { budget }

export function adapt(key, value, mock) {
  return (ADAPT[key] || ((v) => v))(value, mock)
}
