import { useEffect, useState } from 'react'
import { useSession, PageHead, Card, NextBtn, Pill } from '../ui.jsx'

export default function Build() {
  const { build } = useSession()
  const [n, setN] = useState(0)
  useEffect(() => {
    if (n >= build.log.length) return
    const t = setTimeout(() => setN(n + 1), 140)
    return () => clearTimeout(t)
  }, [n, build.log.length])
  const done = n >= build.log.length

  return (
    <>
      <PageHead title="Build" desc="The factory generates code, prompts and tool wiring for every agent, provisions tools on the permission ladder, and opens memory.">
        <button className="btn" onClick={() => setN(0)}>Replay log</button>
        <NextBtn to="evaluate" label="Run evals" />
      </PageHead>

      <div className="grid g-main-side">
        <Card title="Build log" sub="b-12" tight right={done ? <Pill tone="ok" dot>ready · 18.4 s</Pill> : <Pill tone="info" dot>building {Math.round((n / build.log.length) * 100)}%</Pill>}>
          <div className="log">
            {build.log.slice(0, n).map((l, i) => (
              <div key={i} className="ln">
                <span className="muted">{l.t}</span>
                <span className={`lvl-${l.level}`}>{l.level}</span>
                <span className="muted">{l.src}</span>
                <span>{l.msg}</span>
              </div>
            ))}
            {!done && <div className="ln"><span /><span /><span /><span className="cursor-blink" /></div>}
          </div>
        </Card>

        <div className="stack">
          <Card title="Tool provisioning" sub="permission ladder" tight>
            <table className="tbl">
              <tbody>
                {build.ladder.map((t) => (
                  <tr key={t.tool}>
                    <td><div>{t.tool}</div><div className="muted xs">{t.scope}</div></td>
                    <td><span className="tag">L{t.level}</span></td>
                    <td>{t.status === 'blocked' ? <Pill tone="err">blocked</Pill> : t.approval === 'none' ? <Pill tone="ok">auto</Pill> : <Pill tone="warn">{t.approval}</Pill>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
          <Card title="Generated">
            <div className="stack mono" style={{ gap: 4 }}>
              {['agents/*.py · 11 files', 'prompts/p-1/*.md · 11 prompts', 'rules/ponytail/AGENTS.md → forge', 'graph.toon · 11 nodes, 14 edges', 'evals/top-genres@28.yaml'].map((f) => <div key={f} className="t2">{f}</div>)}
            </div>
          </Card>
        </div>
      </div>
    </>
  )
}
