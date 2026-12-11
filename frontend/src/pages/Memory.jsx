import { useMemo, useState } from 'react'
import { ReactFlow, Background } from '@xyflow/react'
import { useSession, PageHead, UploadButton, Card, Icon, AgentChip } from '../ui.jsx'

const LINK = /\[\[([^\]]+)\]\]/g
const key = (path) => path.replace(/\.md$/, '')

function Body({ text, open }) {
  return (
    <div className="note-body">
      {text.split(LINK).map((part, i) => (i % 2 ? <span key={i} className="wikilink" onClick={() => open(part)}>{part}</span> : part))}
    </div>
  )
}

export default function Memory() {
  const { memory: m } = useSession()
  const notes = m.notes
  const byKey = Object.fromEntries(notes.map((n) => [key(n.path), n]))
  const links = useMemo(() => notes.flatMap((n) => [...n.body.matchAll(LINK)].map((x) => [key(n.path), x[1]])).filter(([, t]) => byKey[t]), [notes])
  const [picked, setSel] = useState(null)
  const sel = byKey[picked] ? picked : key(notes[0].path)
  const note = byKey[sel]
  const backlinks = links.filter(([, t]) => t === sel).map(([s]) => s)

  const folderOf = (p) => (p.includes('/') ? p.split('/')[0] : '')
  const folders = [...new Set(notes.map((n) => folderOf(n.path)))]
  const graph = useMemo(() => {
    const nodes = notes.map((n, i) => {
      const a = (i / notes.length) * Math.PI * 2
      const k = key(n.path)
      return { id: k, position: { x: 170 * Math.cos(a), y: 165 * Math.sin(a) }, data: { label: n.title.replace(/^\w+ · /, '') }, className: `nnode${k === sel ? ' sel' : ''}` }
    })
    const edges = links.map(([s, t], i) => ({ id: `l${i}`, source: s, target: t, style: { stroke: 'var(--border-2)' } }))
    return { nodes, edges }
  }, [notes, links, sel])

  return (
    <>
      <PageHead title="Memory" desc="Team knowledge lives in a Markdown vault you can open in Obsidian. mem0 extracts facts per agent after each run; LanceDB serves recall.">
        <UploadButton />
        <button className="btn"><Icon name="folder" size={13} />Open vault in Obsidian</button>
      </PageHead>

      <div className="grid g4" style={{ marginBottom: 14 }}>
        {m.stack.map((s) => (
          <div key={s.layer} className="card stat">
            <div className="k">{s.layer}</div>
            <div style={{ fontWeight: 600, marginTop: 2 }}>{s.lib}</div>
            <div className="muted xs"><span className="mono">{s.path}</span> · {s.note}</div>
          </div>
        ))}
      </div>

      <div className="grid" style={{ gridTemplateColumns: '240px minmax(0,1fr) 420px', marginBottom: 14 }}>
        <Card title="Vault" sub="~/AgentFactoryVault" tight>
          <div style={{ padding: 6 }}>
            {folders.map((f) => (
              <div key={f}>
                <div className="folder">{f ? `${f}/` : '/'}</div>
                {notes.filter((n) => folderOf(n.path) === f).map((n) => (
                  <div key={n.path} className={`tree-item small${key(n.path) === sel ? ' sel' : ''}`} onClick={() => setSel(key(n.path))}>
                    <Icon name="file" size={12} />{(f ? n.path.slice(f.length + 1) : n.path).replace('.md', '')}
                  </div>
                ))}
              </div>
            ))}
          </div>
        </Card>

        <Card title={note.title} sub={note.path} right={<span className="muted xs">updated {note.updated}</span>}>
          <div className="row" style={{ gap: 4, marginBottom: 10 }}>{note.tags.map((t) => <span key={t} className="tag">#{t}</span>)}</div>
          <Body text={note.body} open={(k) => byKey[k] && setSel(k)} />
          <div className="muted xs" style={{ margin: '16px 0 6px' }}>Backlinks ({backlinks.length})</div>
          {backlinks.length === 0 ? <div className="muted small">None yet.</div> : backlinks.map((b) => (
            <div key={b} className="tree-item small" onClick={() => setSel(b)}><Icon name="arrow" size={11} style={{ transform: 'rotate(180deg)' }} />{byKey[b].title}</div>
          ))}
        </Card>

        <Card title="Graph view" sub={`${notes.length} notes · ${links.length} links`} tight>
          <div style={{ height: 380 }}>
            <ReactFlow nodes={graph.nodes} edges={graph.edges} fitView onNodeClick={(_, n) => setSel(n.id)} proOptions={{ hideAttribution: true }} nodesConnectable={false}>
              <Background gap={18} size={1} color="var(--border)" />
            </ReactFlow>
          </div>
        </Card>
      </div>

      <Card title="What each agent remembers" sub="mem0 · long-term, kept forever" tight>
        <table className="tbl">
          <thead><tr><th>Agent</th><th>Fact</th><th>Source</th><th className="num">Score</th><th className="num">Recalled</th></tr></thead>
          <tbody>
            {m.agent_memories.map((x) => (
              <tr key={x.fact}><td><AgentChip id={x.agent} /></td><td>{x.fact}</td><td className="muted small">{x.source}</td><td className="num">{x.score.toFixed(2)}</td><td className="num">{x.recalled}×</td></tr>
            ))}
          </tbody>
        </table>
      </Card>
    </>
  )
}
