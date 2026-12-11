import { useEffect, useState } from 'react'
import { useSession, PageHead, UploadButton, Card, Pill, Icon, Stat, go } from '../ui.jsx'

const SICON = { sql: 'data', github: 'github', web: 'globe', folder: 'folder', google: 'mail', slack: 'slack' }

export default function Data() {
  const { data: d, live } = useSession()
  const l = d.lancedb
  const [folder, setFolder] = useState('~/AgentFactory/inbox')
  useEffect(() => {
    if (live.data) fetch('/api/settings').then((r) => r.json()).then((s) => setFolder(s.watch_folder || '')).catch(() => {})
  }, [!!live.data])
  const queued = d.watched.filter((f) => f.state !== 'indexed').length

  return (
    <>
      <PageHead title="Data" desc="Sources agents can read, how they sync, what is indexed, and what is redacted before anything reaches the model.">
        <UploadButton />
        <button className="btn"><Icon name="plus" size={13} />Add source</button>
      </PageHead>

      <div className="grid g4" style={{ marginBottom: 14 }}>
        <Stat k="Factory store" v={d.store.engine} d={`${d.store.path} · ${d.store.size}`} />
        <Stat k="Vector rows (LanceDB)" v={l.tables.reduce((a, t) => a + t.rows, 0).toLocaleString()} d={`${l.size} · p95 ${l.p95_ms} ms`} />
        <Stat k="Watched folder" v={`${d.watched.length} files`} d={folder ? `${queued} queued · ${folder}` : 'off · set it in Settings'} />
        <Stat k="Trace retention" v={`${d.retention.traces_days} days`} d={`${d.retention.traces_count.toLocaleString()} traces · memories kept`} />
      </div>

      <div className="grid g-main-side" style={{ marginBottom: 14 }}>
        <Card title="Connected sources" tight>
          <table className="tbl">
            <thead><tr><th>Source</th><th>Access</th><th>Sync</th><th className="num">Items</th><th /></tr></thead>
            <tbody>
              {d.sources.map((s) => (
                <tr key={s.name}>
                  <td><div className="row"><Icon name={SICON[s.type]} size={14} /><b>{s.name}</b></div><div className="muted xs">{s.detail}</div></td>
                  <td className="small t2">{s.mode}</td>
                  <td className="small">{s.sync}</td>
                  <td className="num small">{s.items}</td>
                  <td>{s.status === 'ok' ? <Pill tone="ok" dot>synced</Pill> : <button className="btn sm" onClick={() => go('settings')}>Connect</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
        <Card title="LanceDB index" sub={l.embedder} tight>
          {l.tables.map((t) => (
            <div key={t.name} className="list-item small"><span className="mono">{t.name}</span><span className="right mono">{t.rows.toLocaleString()}</span><span className="muted" style={{ width: 44, textAlign: 'right' }}>{t.updated}</span></div>
          ))}
          <div className="list-item muted xs">Embeddings run locally by default; {l.alt}.</div>
        </Card>
      </div>

      <div className="grid g3">
        <Card title="Watched folder" sub={folder || 'off'} tight>
          {d.watched.length === 0 && <div className="list-item muted small">{folder ? 'No indexable files in this folder yet.' : <>No folder watched. Set one in <a href="#/settings" style={{ color: 'var(--accent-2)' }}>Settings</a>.</>}</div>}
          {d.watched.map((f) => (
            <div key={f.name} className="list-item small">
              <Icon name="file" size={13} />
              <div style={{ flex: 1, minWidth: 0 }}><div>{f.name}</div><div className="muted xs">{f.kind} · {f.size}{f.chunks !== '—' ? ` · ${f.chunks} chunks` : ''}</div></div>
              <Pill tone={f.state === 'indexed' || f.state === 'ok' ? 'ok' : 'info'} dot={f.state !== 'indexed'}>{f.state}</Pill>
            </div>
          ))}
        </Card>

        <Card title="Redaction preview" sub={d.redaction.engine}>
          <div className="muted xs">Original (stays on this PC)</div>
          <pre className="log" style={{ margin: '4px 0 10px', padding: 10, borderRadius: 6, whiteSpace: 'pre-wrap' }}>{d.redaction.before}</pre>
          <div className="muted xs">Sent to the model</div>
          <pre className="log" style={{ margin: '4px 0 10px', padding: 10, borderRadius: 6, whiteSpace: 'pre-wrap', color: 'var(--ok)' }}>{d.redaction.after}</pre>
          <div className="row" style={{ gap: 6, flexWrap: 'wrap' }}>{d.redaction.stats.map((s) => <Pill key={s.k}>{s.k} {s.v}</Pill>)}</div>
        </Card>

        <div className="stack">
          <Card title="Sync schedules" tight>
            {d.syncs.map((s) => (
              <div key={s.source} className="list-item small" style={{ display: 'block' }}>
                <div className="row"><b>{s.source}</b><span className="right mono xs muted">{s.cron}</span></div>
                <div className="muted xs">last {s.last} · next {s.next} · {s.result}</div>
              </div>
            ))}
          </Card>
          <Card title="Retention">
            <div className="kv small">
              <span className="k">Run traces</span><span>{d.retention.traces_days} days, then deleted</span>
              <span className="k">Oldest</span><span>{d.retention.oldest}</span>
              <span className="k">Next purge</span><span>{d.retention.next_purge}</span>
              <span className="k">Memories</span><span>{d.retention.memories}</span>
              <span className="k">Outputs</span><span>{d.retention.outputs}</span>
            </div>
          </Card>
        </div>
      </div>
    </>
  )
}
