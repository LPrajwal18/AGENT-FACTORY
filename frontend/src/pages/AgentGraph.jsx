import { useCallback, useEffect, useMemo, useRef } from 'react'
import { ReactFlow, Background, Controls, Handle, Position, addEdge, useEdgesState, useNodesState, MarkerType } from '@xyflow/react'

function AgentNode({ data, selected }) {
  const a = data.agent
  return (
    <div className={`anode${selected ? ' selected' : ''}`} style={data.fired ? { opacity: 0.45, borderStyle: 'dashed' } : undefined}>
      <Handle type="target" position={Position.Top} />
      <div className="row">
        <span className="avatar" style={{ background: a.color }}>{a.name[0]}</span>
        <div style={{ lineHeight: 1.25 }}>
          <div style={{ fontWeight: 600 }}>{a.name}{data.badge && <span className="tag" style={{ marginLeft: 6 }}>{data.badge}</span>}</div>
          <div className="r">{a.role}</div>
        </div>
      </div>
      <div className="tools">{a.tools.slice(0, 3).map((t) => <span key={t}>{t}</span>)}</div>
      <Handle type="source" position={Position.Bottom} />
    </div>
  )
}

const nodeTypes = { agent: AgentNode }
const EDGE_COLORS = { handoff: '#6d5efc', debate: '#ec4899', loop: '#f59e0b', report: '#22c55e', parallel: '#14b8a6' }

export function toEdge(e) {
  const color = EDGE_COLORS[e.kind] || '#6d5efc'
  return {
    ...e,
    animated: e.kind === 'loop' || e.kind === 'debate' || e.kind === 'parallel',
    style: { stroke: color, strokeWidth: 1.4, strokeDasharray: e.kind === 'debate' ? '5 4' : undefined },
    markerEnd: { type: MarkerType.ArrowClosed, color, width: 16, height: 16 },
    labelBgPadding: [4, 2],
    labelBgBorderRadius: 4,
  }
}

// onEdges(handoffs) is called with [[from, to], ...] between teammates after the user connects or deletes an edge
export default function AgentGraph({ agents, edges, onSelect, onEdges, height = 540 }) {
  const initialNodes = useMemo(
    () => agents.map((a) => ({ id: a.id, type: 'agent', position: { x: a.x, y: a.y }, data: { agent: a, fired: a.status === 'fired', badge: a.badge } })),
    [agents],
  )
  const [nodes, , onNodesChange] = useNodesState(initialNodes)
  const [es, setEdges, onEdgesChange] = useEdgesState(edges.map(toEdge))
  const dirty = useRef(false)
  const onConnect = useCallback((c) => {
    dirty.current = true
    setEdges((eds) => addEdge(toEdge({ ...c, id: `u${Date.now()}`, label: 'handoff', kind: 'handoff' }), eds))
  }, [setEdges])
  const onChange = useCallback((ch) => {
    dirty.current ||= ch.some((x) => x.type === 'remove')
    onEdgesChange(ch)
  }, [onEdgesChange])
  useEffect(() => {
    if (!dirty.current || !onEdges) return
    dirty.current = false
    onEdges(es.filter((e) => e.kind === 'handoff' && e.source !== 'manager' && e.target !== 'manager').map((e) => [e.source, e.target]))
  }, [es, onEdges])

  return (
    <div className="graph-wrap" style={{ height }}>
      <ReactFlow
        nodes={nodes}
        edges={es}
        nodeTypes={nodeTypes}
        onNodesChange={onNodesChange}
        onEdgesChange={onChange}
        onConnect={onConnect}
        onNodeClick={(_, n) => onSelect && onSelect(n.id)}
        fitView
        fitViewOptions={{ padding: 0.12 }}
        proOptions={{ hideAttribution: true }}
      >
        <Background gap={18} size={1} color="var(--border-2)" />
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  )
}
