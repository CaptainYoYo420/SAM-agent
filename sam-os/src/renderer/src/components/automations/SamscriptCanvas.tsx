import React, { createContext, useContext, useMemo, useCallback, useEffect, useRef, useState } from 'react'
import {
  ReactFlow,
  ReactFlowProvider,
  Background,
  Controls,
  MiniMap,
  Handle,
  Position,
  BaseEdge,
  EdgeLabelRenderer,
  getBezierPath,
  useNodesState,
  useEdgesState,
  useUpdateNodeInternals,
  useReactFlow,
  SelectionMode,
  type Node,
  type Edge,
  type Connection,
  type EdgeProps,
  type NodeProps,
  type OnNodesChange,
  type OnEdgesChange,
  type OnSelectionChangeFunc,
  MarkerType,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import {
  Plus,
  Play,
  Trash2,
  Maximize2,
  Minimize2,
  Copy,
  ClipboardPaste,
  CheckSquare,
  Search,
  Keyboard,
  Link2,
  Unlink,
  Variable,
  Lock,
  X,
  Sun,
  Moon,
} from 'lucide-react'
import { SamTheme, useSamTheme } from '../../utils/samTheme'
import {
  NodeManifest,
  NodeRunStatus,
  SamscriptType,
  WorkflowEdgeDef,
  WorkflowNodeDef,
  WorkflowVariable,
} from './types'

const CanvasThemeContext = createContext<SamTheme>('dark')

type SamNodeData = {
  wfNode: WorkflowNodeDef
  manifest?: NodeManifest
  runStatus?: NodeRunStatus
}

type SamFlowNode = Node<SamNodeData, 'samNode'>

function isEditableTarget(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null
  if (!el) return false
  const tag = el.tagName
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || Boolean(el.isContentEditable)
}

const SamscriptNodeCard: React.FC<NodeProps<SamFlowNode>> = ({ id, data, selected }) => {
  const { wfNode, manifest, runStatus } = data
  const canvasTheme = useContext(CanvasThemeContext)
  const isLight = canvasTheme === 'light'
  const updateNodeInternals = useUpdateNodeInternals()
  const color = manifest?.color || '#6366f1'
  const status = runStatus?.status || 'idle'

  const hasInputs = (manifest?.ports?.inputs?.length ?? 1) > 0
  const dynamicKey = manifest?.ports?.dynamic_outputs_from
  const dynamicOptions: Array<{ id: string; label: string }> = useMemo(() => {
    if (dynamicKey && Array.isArray(wfNode.config?.[dynamicKey])) {
      return wfNode.config[dynamicKey].map((o: any, idx: number) => ({
        id: String(o?.id || `opt_${idx}`),
        label: String(o?.label || o?.id || `Opt ${idx + 1}`),
      }))
    }
    return manifest?.ports?.outputs || [{ id: 'out', label: 'Next' }]
  }, [dynamicKey, manifest, wfNode.config])

  const outputsSignature = useMemo(
    () => dynamicOptions.map((o) => o.id).join('|'),
    [dynamicOptions]
  )

  useEffect(() => {
    updateNodeInternals(id)
  }, [id, hasInputs, outputsSignature, updateNodeInternals])

  const statusRing =
    status === 'running'
      ? 'ring-2 ring-cyan-400 border-cyan-400 shadow-lg shadow-cyan-500/25'
      : status === 'success'
      ? 'ring-2 ring-emerald-500/70 border-emerald-500'
      : status === 'failed'
      ? 'ring-2 ring-rose-500 border-rose-500'
      : selected
      ? 'ring-2 ring-violet-500 border-violet-400 shadow-lg shadow-violet-500/20'
      : isLight
      ? 'border-slate-300 hover:border-slate-400'
      : 'border-gray-700/90 hover:border-gray-500'

  const configSummary = useMemo(() => {
    const cfg = wfNode.config || {}
    const shortModel = cfg.ai_model ? String(cfg.ai_model).split(':::').pop() : ''
    if (wfNode.kind === 'navigate') return cfg.url || 'Set URL...'
    if (wfNode.kind === 'tab_action') return `${cfg.action || 'click'}: ${cfg.selector || 'Pick element...'}`
    if (wfNode.kind === 'close_tab') return cfg.tab_id || 'Active tab'
    if (wfNode.kind === 'read_text') return `-> ${cfg.output_var || '[web_text]'}`
    if (wfNode.kind === 'wait_for_text') return cfg.target_text || 'Text to wait...'
    if (wfNode.kind === 'wait') return `${cfg.seconds || '3'}s delay`
    if (wfNode.kind === 'set_variable') {
      if (cfg.target_var) {
        return `${cfg.target_var} = ${String(cfg.value_template || '').slice(0, 26) || '...'}`
      }
      const firstLine = String(cfg.extra_assignments || '').trim().split('\n')[0] || ''
      return firstLine ? firstLine.slice(0, 36) : 'Initialize variable...'
    }
    if (wfNode.kind === 'get_api') return cfg.endpoint || 'All API calls'
    if (wfNode.kind === 'send_api') return `${cfg.method || 'GET'} ${cfg.endpoint || ''}`.trim()
    if (wfNode.kind === 'decision') {
      const eng =
        cfg.model === 'gemini_decision_1'
          ? shortModel || 'Gemini Decision 1'
          : cfg.model === 'local_gguf_decision'
          ? cfg.local_decision_model || 'Local GGUF Decision'
          : cfg.laya_reasoning
          ? 'Laya Vega (Reasoning)'
          : 'Laya 421M (Fast)'
      return `${eng} (${dynamicOptions.length} branches)`
    }
    if (wfNode.kind === 'ai_scrap') {
      return `${(cfg.extractions || []).length} field(s)${shortModel ? ` · ${shortModel}` : ''}`
    }
    if (wfNode.kind === 'ai_mind') {
      const txt = cfg.task_input ? String(cfg.task_input).slice(0, 34) : 'Agent task...'
      return shortModel ? `${shortModel}: ${txt}` : txt
    }
    if (wfNode.kind === 'ai_node') {
      const outVar = cfg.output_var || '[ai_output]'
      const inst = cfg.instruction ? String(cfg.instruction).slice(0, 26) : 'Instruction...'
      return `${shortModel ? `${shortModel} · ` : ''}${inst} -> ${outVar}`
    }
    if (wfNode.kind === 'subsamscript') return cfg.script_id ? `Call ${cfg.script_id}` : 'Pick M-samscript'
    if (wfNode.kind === 'end') return cfg.remark ? String(cfg.remark).slice(0, 48) : 'Finish'
    return manifest?.description?.slice(0, 46) || wfNode.kind
  }, [wfNode, manifest, dynamicOptions.length])

  return (
    <div
      className={`relative overflow-visible select-none min-w-[215px] max-w-[265px] rounded-xl border text-left transition-shadow duration-150 ${
        isLight ? 'bg-white' : 'bg-[#111827]'
      } ${statusRing}`}
      style={{
        borderColor: status === 'idle' && !selected ? `${color}${isLight ? '99' : '80'}` : undefined,
        boxShadow:
          status === 'idle' && !selected
            ? isLight
              ? `0 0 0 1px ${color}28, 0 8px 18px -10px ${color}55, 0 2px 6px rgba(15, 23, 42, 0.06)`
              : `0 0 0 1px ${color}25, 0 8px 20px -12px ${color}66`
            : undefined,
      }}
    >
      {hasInputs && (
        <Handle
          type="target"
          position={Position.Top}
          id="in"
          isConnectable={true}
          title="Input connection"
          className={`sam-handle nodrag nopan !w-4 !h-4 !border-[2.5px] shadow-md ${
            isLight
              ? '!bg-slate-400 hover:!bg-cyan-500 !border-white'
              : '!bg-slate-200 hover:!bg-cyan-300 !border-[#0B0F19]'
          }`}
        />
      )}

      {/* Color accent bar + Header */}
      <div
        className={`px-3 py-2 rounded-t-xl flex items-center justify-between gap-2 border-b ${
          isLight ? 'border-slate-200' : 'border-gray-800/90'
        }`}
        style={{
          background: isLight
            ? `linear-gradient(135deg, ${color}22, ${color}0a 65%, #ffffff)`
            : `linear-gradient(135deg, ${color}3d, ${color}14 65%, transparent)`,
          borderTop: `3px solid ${color}`,
        }}
      >
        <div className="min-w-0">
          <div className="flex items-center gap-1.5">
            <span
              className="w-2.5 h-2.5 rounded-full flex-shrink-0"
              style={{ backgroundColor: color, boxShadow: `0 0 8px ${color}` }}
            />
            <span className={`text-xs font-bold truncate ${isLight ? 'text-slate-900' : 'text-white'}`}>
              {wfNode.label || manifest?.title || wfNode.kind}
            </span>
          </div>
          <div
            className="text-[9px] font-mono uppercase tracking-wider font-semibold"
            style={{ color: isLight ? color : `${color}dd` }}
          >
            {manifest?.category || 'Addon'} • {wfNode.kind}
          </div>
        </div>
        {status !== 'idle' && (
          <span
            className={`text-[9px] font-bold px-1.5 py-0.5 rounded uppercase ${
              status === 'running'
                ? isLight
                  ? 'bg-cyan-100 text-cyan-800'
                  : 'bg-cyan-500/20 text-cyan-300'
                : status === 'success'
                ? isLight
                  ? 'bg-emerald-100 text-emerald-800'
                  : 'bg-emerald-500/20 text-emerald-300'
                : isLight
                ? 'bg-rose-100 text-rose-800'
                : 'bg-rose-500/20 text-rose-300'
            }`}
          >
            {status}
          </span>
        )}
      </div>

      {/* Preview Body */}
      <div className={`px-3 py-2 text-[11px] font-mono truncate ${isLight ? 'text-slate-600' : 'text-gray-300'}`}>
        {configSummary}
      </div>

      {/* Output Port Labels (centered symmetrically above bottom handles) */}
      {dynamicOptions.length > 0 && (
        <div
          className={`px-2 pb-2.5 pt-1 border-t grid gap-1 text-center ${
            isLight ? 'border-slate-200' : 'border-gray-800/70'
          }`}
          style={{ gridTemplateColumns: `repeat(${dynamicOptions.length}, minmax(0, 1fr))` }}
        >
          {dynamicOptions.map((opt) => (
            <span
              key={opt.id}
              className={`text-[9px] font-semibold truncate px-0.5 ${isLight ? 'text-slate-500' : 'text-gray-400'}`}
              title={opt.label}
            >
              {opt.label}
            </span>
          ))}
        </div>
      )}

      {/* Direct Bottom Source Handles — clean placement preserves React Flow handleBounds */}
      {dynamicOptions.map((opt, idx) => (
        <Handle
          key={opt.id}
          type="source"
          position={Position.Bottom}
          id={opt.id}
          isConnectable={true}
          style={{ left: `${((idx + 0.5) / dynamicOptions.length) * 100}%` }}
          title={`Drag from "${opt.label}" to next node`}
          className={`sam-handle nodrag nopan !w-4 !h-4 !border-[2.5px] shadow-md ${
            isLight
              ? '!bg-cyan-500 hover:!bg-emerald-500 !border-white'
              : '!bg-cyan-400 hover:!bg-emerald-300 !border-[#0B0F19]'
          }`}
        />
      ))}
    </div>
  )
}

const EdgeDisconnectContext = createContext<(edgeId: string) => void>(() => {})

const SamWireEdge: React.FC<EdgeProps> = ({
  id,
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
  style,
  markerEnd,
  selected,
  data,
}) => {
  const onDisconnect = useContext(EdgeDisconnectContext)
  const canvasTheme = useContext(CanvasThemeContext)
  const isLight = canvasTheme === 'light'
  const [hovered, setHovered] = useState(false)
  const [edgePath, labelX, labelY] = getBezierPath({
    sourceX,
    sourceY,
    sourcePosition,
    targetX,
    targetY,
    targetPosition,
  })
  const branchLabel = (data as { branchLabel?: string } | undefined)?.branchLabel
  const strokeColor = selected
    ? '#f43f5e'
    : hovered
    ? isLight
      ? '#0891b2'
      : '#22d3ee'
    : String(style?.stroke || (isLight ? '#0284c7' : '#38bdf8'))

  return (
    <>
      <BaseEdge
        id={id}
        path={edgePath}
        markerEnd={markerEnd}
        interactionWidth={28}
        style={{
          ...(style || {}),
          stroke: strokeColor,
          strokeWidth: selected || hovered ? 3 : 2.2,
        }}
      />
      <EdgeLabelRenderer>
        <div
          onMouseEnter={() => setHovered(true)}
          onMouseLeave={() => setHovered(false)}
          style={{
            position: 'absolute',
            transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)`,
            pointerEvents: 'all',
          }}
          className="nodrag nopan flex items-center gap-1"
        >
          {branchLabel && (
            <span
              className={`px-1.5 py-0.5 rounded border text-[10px] font-bold shadow ${
                isLight
                  ? 'bg-white/95 border-slate-300 text-slate-700'
                  : 'bg-[#0F172A]/95 border-gray-700 text-slate-200'
              }`}
            >
              {branchLabel}
            </span>
          )}
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation()
              onDisconnect(id)
            }}
            title="Disconnect wire"
            className={`flex items-center justify-center rounded-full border shadow-md transition cursor-pointer ${
              selected
                ? 'px-2 py-0.5 bg-rose-600 hover:bg-rose-500 border-rose-300 text-white text-[10px] font-bold gap-1 sam-keep-white'
                : isLight
                ? 'w-5 h-5 bg-white/95 hover:bg-rose-600 border-cyan-500/60 hover:border-rose-400 text-cyan-700 hover:text-white opacity-90 hover:opacity-100'
                : 'w-5 h-5 bg-[#0F172A]/95 hover:bg-rose-600 border-cyan-500/50 hover:border-rose-300 text-cyan-300 hover:text-white opacity-80 hover:opacity-100'
            }`}
          >
            <X size={10} />
            {selected && <span>Disconnect</span>}
          </button>
        </div>
      </EdgeLabelRenderer>
    </>
  )
}

const nodeTypes = { samNode: SamscriptNodeCard }
const edgeTypes = { samEdge: SamWireEdge }

interface SamscriptCanvasProps {
  workflowType: SamscriptType
  nodes: WorkflowNodeDef[]
  edges: WorkflowEdgeDef[]
  nodeManifests: NodeManifest[]
  variables?: WorkflowVariable[]
  selectedNodeId: string | null
  runStatuses: Record<string, NodeRunStatus>
  isFullscreen?: boolean
  theme?: SamTheme
  onToggleTheme?: () => void
  onToggleFullscreen?: () => void
  onRunWorkflow?: () => void
  onSelectNode: (nodeId: string | null) => void
  onChangeNodes: (nodes: WorkflowNodeDef[]) => void
  onChangeEdges: (edges: WorkflowEdgeDef[]) => void
  onChangeVariables?: (variables: WorkflowVariable[]) => void
}

const SamscriptCanvasInner: React.FC<SamscriptCanvasProps> = ({
  workflowType,
  nodes,
  edges,
  nodeManifests,
  variables = [],
  selectedNodeId,
  runStatuses,
  isFullscreen = false,
  theme: propTheme,
  onToggleTheme: propToggleTheme,
  onToggleFullscreen,
  onRunWorkflow,
  onSelectNode,
  onChangeNodes,
  onChangeEdges,
  onChangeVariables,
}) => {
  const { theme: storedTheme, toggleTheme: toggleStoredTheme } = useSamTheme()
  const activeTheme = propTheme ?? storedTheme
  const isLight = activeTheme === 'light'
  const handleToggleTheme = propToggleTheme ?? toggleStoredTheme
  const { getNodes, screenToFlowPosition } = useReactFlow<SamFlowNode, Edge>()
  const [rfNodes, setRfNodes, onRfNodesChange] = useNodesState<SamFlowNode>([])
  const [rfEdges, setRfEdges, onRfEdgesChange] = useEdgesState<Edge>([])

  const [quickAddOpen, setQuickAddOpen] = useState(false)
  const [quickAddQuery, setQuickAddQuery] = useState('')
  const [quickAddIndex, setQuickAddIndex] = useState(0)
  const [quickVarOpen, setQuickVarOpen] = useState(false)
  const [quickVarName, setQuickVarName] = useState('')
  const [quickVarDefault, setQuickVarDefault] = useState('')
  const [quickVarType, setQuickVarType] = useState<'text' | 'file'>('text')
  const [quickVarError, setQuickVarError] = useState<string | null>(null)
  const [showShortcutsHelp, setShowShortcutsHelp] = useState(false)
  const [shortcutToast, setShortcutToast] = useState<string | null>(null)
  const [hasClipboard, setHasClipboard] = useState(false)
  const [selectedEdgeId, setSelectedEdgeId] = useState<string | null>(null)
  const [selectedNodeIds, setSelectedNodeIds] = useState<string[]>(() =>
    selectedNodeId ? [selectedNodeId] : []
  )
  const [autoConnect, setAutoConnect] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem('sam_canvas_autoconnect') === 'true'
    } catch {
      return false
    }
  })

  const paneWrapperRef = useRef<HTMLDivElement>(null)
  const quickInputRef = useRef<HTMLInputElement>(null)
  const quickVarInputRef = useRef<HTMLInputElement>(null)
  const toastTimerRef = useRef<number | null>(null)
  const clipboardRef = useRef<{
    nodes: WorkflowNodeDef[]
    edges: WorkflowEdgeDef[]
    pasteCount: number
  } | null>(null)

  const nodesRef = useRef(nodes)
  nodesRef.current = nodes
  const edgesRef = useRef(edges)
  edgesRef.current = edges
  const variablesRef = useRef(variables)
  variablesRef.current = variables
  const selectedNodeIdRef = useRef(selectedNodeId)
  selectedNodeIdRef.current = selectedNodeId
  const selectedNodeIdsRef = useRef(selectedNodeIds)
  selectedNodeIdsRef.current = selectedNodeIds

  const showToast = useCallback((msg: string) => {
    setShortcutToast(msg)
    if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current)
    toastTimerRef.current = window.setTimeout(() => setShortcutToast(null), 2200)
  }, [])

  const manifestMap = useMemo(() => {
    const m: Record<string, NodeManifest> = {}
    for (const item of nodeManifests) m[item.kind] = item
    return m
  }, [nodeManifests])

  // Sync parent workflow nodes into React Flow state while preserving internal `measured`, `dragging`, and multi-selection.
  useEffect(() => {
    setRfNodes((prev) => {
      const prevMap = new Map(prev.map((n) => [n.id, n]))
      const refSel = selectedNodeIdsRef.current
      const activeSel = new Set(
        refSel.length > 0 ? refSel : selectedNodeId ? [selectedNodeId] : []
      )
      return nodes.map((wfNode) => {
        const existing = prevMap.get(wfNode.id)
        const isDragging = Boolean(existing?.dragging)
        return {
          ...(existing || {}),
          id: wfNode.id,
          type: 'samNode' as const,
          position: isDragging
            ? existing!.position
            : wfNode.position || { x: 120, y: 120 },
          deletable: wfNode.kind !== 'start',
          selected: isDragging ? Boolean(existing?.selected) : activeSel.has(wfNode.id),
          data: {
            wfNode,
            manifest: manifestMap[wfNode.kind],
            runStatus: runStatuses[wfNode.id],
          },
        }
      })
    })
  }, [nodes, manifestMap, selectedNodeId, runStatuses, setRfNodes])

  // Sync parent workflow edges into React Flow state while preserving selection state.
  useEffect(() => {
    setRfEdges((prev) => {
      const prevMap = new Map(prev.map((e) => [e.id, e]))
      return edges.map((e) => {
        const srcNode = nodes.find((n) => n.id === e.source)
        const srcManifest = srcNode ? manifestMap[srcNode.kind] : undefined
        const dynKey = srcManifest?.ports?.dynamic_outputs_from
        let label: string | undefined
        if (dynKey && Array.isArray(srcNode?.config?.[dynKey])) {
          const found = srcNode!.config[dynKey].find((o: any) => o.id === e.sourceHandle)
          if (found?.label) label = String(found.label)
        }
        const existing = prevMap.get(e.id)
        const wireColor = isLight ? '#0284c7' : '#38bdf8'
        return {
          ...(existing || {}),
          id: e.id,
          type: 'samEdge',
          source: e.source,
          sourceHandle: e.sourceHandle || 'out',
          target: e.target,
          targetHandle: e.targetHandle || 'in',
          data: { branchLabel: label },
          interactionWidth: 28,
          animated: e.sourceHandle !== 'out',
          style: { stroke: wireColor, strokeWidth: 2.2 },
          markerEnd: { type: MarkerType.ArrowClosed, color: wireColor },
        }
      })
    })
  }, [edges, nodes, manifestMap, isLight, setRfEdges])

  const handleNodesChange: OnNodesChange<SamFlowNode> = useCallback(
    (changes) => {
      onRfNodesChange(changes)
    },
    [onRfNodesChange]
  )

  const handleNodeDragStop = useCallback(() => {
    const liveMap = new Map(getNodes().map((n) => [n.id, n.position]))
    onChangeNodes(
      nodesRef.current.map((wfNode) => ({
        ...wfNode,
        position: liveMap.get(wfNode.id) || wfNode.position,
      }))
    )
  }, [getNodes, onChangeNodes])

  const handleNodesDelete = useCallback(
    (deleted: SamFlowNode[]) => {
      const deletedIds = new Set(deleted.filter((n) => n.data?.wfNode?.kind !== 'start').map((n) => n.id))
      if (deletedIds.size === 0) return
      onChangeNodes(nodesRef.current.filter((n) => !deletedIds.has(n.id)))
      onChangeEdges(
        edgesRef.current.filter((e) => !deletedIds.has(e.source) && !deletedIds.has(e.target))
      )
      setSelectedNodeIds((prev) => prev.filter((id) => !deletedIds.has(id)))
      if (selectedNodeIdRef.current && deletedIds.has(selectedNodeIdRef.current)) {
        onSelectNode(null)
      }
      showToast(`Deleted ${deletedIds.size} node(s)`)
    },
    [onChangeNodes, onChangeEdges, onSelectNode, showToast]
  )

  const handleEdgesChange: OnEdgesChange<Edge> = useCallback(
    (changes) => {
      onRfEdgesChange(changes)
    },
    [onRfEdgesChange]
  )

  const handleDeleteEdgeById = useCallback(
    (edgeId: string) => {
      onChangeEdges(edgesRef.current.filter((e) => e.id !== edgeId))
      setSelectedEdgeId((prev) => (prev === edgeId ? null : prev))
      showToast('Disconnected wire')
    },
    [onChangeEdges, showToast]
  )

  const handleToggleAutoConnect = useCallback(() => {
    setAutoConnect((prev) => {
      const next = !prev
      try {
        window.localStorage.setItem('sam_canvas_autoconnect', String(next))
      } catch {}
      showToast(next ? 'Auto-Connect ON: new nodes auto-wire' : 'Auto-Connect OFF')
      return next
    })
  }, [showToast])

  const handleEdgesDelete = useCallback(
    (deleted: Edge[]) => {
      const deletedIds = new Set(deleted.map((e) => e.id))
      if (deletedIds.size === 0) return
      onChangeEdges(edgesRef.current.filter((e) => !deletedIds.has(e.id)))
      setSelectedEdgeId((prev) => (prev && deletedIds.has(prev) ? null : prev))
    },
    [onChangeEdges]
  )

  const handleSelectionChange: OnSelectionChangeFunc<SamFlowNode, Edge> = useCallback(
    ({ nodes: selNodes, edges: selEdges }) => {
      const ids = selNodes.map((n) => n.id)
      selectedNodeIdsRef.current = ids
      setSelectedNodeIds((prev) =>
        prev.length === ids.length && prev.every((v, i) => v === ids[i]) ? prev : ids
      )
      const nextId = ids[0] ?? null
      if (nextId !== selectedNodeIdRef.current) {
        onSelectNode(nextId)
      }
      setSelectedEdgeId(selEdges[0]?.id ?? null)
    },
    [onSelectNode]
  )

  const handleConnect = useCallback(
    (conn: Connection) => {
      if (!conn.source || !conn.target || conn.source === conn.target) return
      const sourceHandle = conn.sourceHandle || 'out'
      const targetHandle = conn.targetHandle || 'in'
      const alreadyExists = edgesRef.current.some(
        (e) =>
          e.source === conn.source &&
          (e.sourceHandle || 'out') === sourceHandle &&
          e.target === conn.target &&
          (e.targetHandle || 'in') === targetHandle
      )
      if (alreadyExists) return
      const newEdge: WorkflowEdgeDef = {
        id: `e_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 5)}`,
        source: conn.source,
        sourceHandle,
        target: conn.target,
        targetHandle,
      }
      onChangeEdges([...edgesRef.current, newEdge])
    },
    [onChangeEdges]
  )

  const getNodeOutputHandles = useCallback(
    (wfNode: WorkflowNodeDef): string[] => {
      if (wfNode.kind === 'end') return []
      const man = manifestMap[wfNode.kind]
      const dynKey = man?.ports?.dynamic_outputs_from
      if (dynKey && Array.isArray(wfNode.config?.[dynKey])) {
        const list = wfNode.config[dynKey].map((o: any, idx: number) => String(o?.id || `opt_${idx}`))
        if (list.length > 0) return list
      }
      if (Array.isArray(man?.ports?.outputs)) {
        return man!.ports!.outputs!.map((o) => String(o.id || 'out'))
      }
      return ['out']
    },
    [manifestMap]
  )

  const handleAddNode = useCallback(
    (manifest: NodeManifest, atCenter = false) => {
      const current = nodesRef.current
      if (manifest.singleton && current.some((n) => n.kind === manifest.kind)) return
      const defaultCfg: Record<string, any> = {}
      for (const f of manifest.fields || []) {
        if (f.default !== undefined) {
          defaultCfg[f.key] = JSON.parse(JSON.stringify(f.default))
        }
      }

      const newNodeHasInput = (manifest.ports?.inputs?.length ?? 1) > 0
      const newInputHandle = manifest.ports?.inputs?.[0]?.id || 'in'

      // Determine auto-connect source node & open output port if Auto-Connect is enabled
      let autoSource: { node: WorkflowNodeDef; handleId: string } | null = null
      if (autoConnect && newNodeHasInput && current.length > 0) {
        const currentEdges = edgesRef.current
        const isHandleFree = (nodeId: string, handleId: string) =>
          !currentEdges.some((e) => e.source === nodeId && (e.sourceHandle || 'out') === handleId)

        const findFreeHandle = (cand: WorkflowNodeDef): string | null => {
          const outs = getNodeOutputHandles(cand)
          for (const h of outs) {
            if (isHandleFree(cand.id, h)) return h
          }
          return null
        }

        const selNode = selectedNodeIdRef.current
          ? current.find((n) => n.id === selectedNodeIdRef.current)
          : undefined

        if (selNode && selNode.kind !== 'end') {
          const free = findFreeHandle(selNode)
          if (free) autoSource = { node: selNode, handleId: free }
        }

        if (!autoSource) {
          // Prefer most recently added non-end node that has an open output port (covers Start too)
          for (let i = current.length - 1; i >= 0; i--) {
            const cand = current[i]
            if (cand.kind === 'end') continue
            const free = findFreeHandle(cand)
            if (free) {
              autoSource = { node: cand, handleId: free }
              break
            }
          }
        }

        if (!autoSource) {
          const fallback =
            (selNode && getNodeOutputHandles(selNode).length > 0 ? selNode : null) ||
            current.find((n) => getNodeOutputHandles(n).length > 0)
          if (fallback) {
            autoSource = { node: fallback, handleId: getNodeOutputHandles(fallback)[0] || 'out' }
          }
        }
      }

      let pos = {
        x: 260,
        y: current.reduce((acc, n) => Math.max(acc, n.position?.y || 0), 40) + 130,
      }
      if (autoSource) {
        let candX = autoSource.node.position?.x ?? 260
        let candY = (autoSource.node.position?.y ?? 40) + 150
        while (current.some((n) => Math.abs((n.position?.x || 0) - candX) < 120 && Math.abs((n.position?.y || 0) - candY) < 85)) {
          candY += 135
        }
        pos = { x: candX, y: candY }
      } else if (atCenter && paneWrapperRef.current) {
        const rect = paneWrapperRef.current.getBoundingClientRect()
        if (rect.width > 0 && rect.height > 0) {
          const offset = (current.length % 5) * 24 - 48
          const centerFlow = screenToFlowPosition({
            x: rect.left + rect.width / 2 + offset,
            y: rect.top + rect.height / 2 + offset,
          })
          pos = {
            x: Math.round(centerFlow.x - 110),
            y: Math.round(centerFlow.y - 45),
          }
        }
      }

      const displayTitle = manifest.title || manifest.kind
      const newNode: WorkflowNodeDef = {
        id: `node_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 5)}`,
        kind: manifest.kind,
        label: displayTitle,
        position: pos,
        config: defaultCfg,
        inputModes: {},
      }
      selectedNodeIdsRef.current = [newNode.id]
      setSelectedNodeIds([newNode.id])
      onChangeNodes([...current, newNode])
      if (autoSource) {
        const autoEdge: WorkflowEdgeDef = {
          id: `e_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 5)}`,
          source: autoSource.node.id,
          sourceHandle: autoSource.handleId,
          target: newNode.id,
          targetHandle: newInputHandle,
        }
        onChangeEdges([...edgesRef.current, autoEdge])
      }
      onSelectNode(newNode.id)
      showToast(
        autoSource
          ? `Added ${displayTitle} (wired from ${autoSource.node.label || autoSource.node.kind})`
          : `Added ${displayTitle}`
      )
    },
    [autoConnect, getNodeOutputHandles, onChangeNodes, onChangeEdges, onSelectNode, screenToFlowPosition, showToast]
  )

  const handleSelectAllNodes = useCallback(() => {
    const live = getNodes()
    if (live.length === 0) return
    const allIds = live.map((n) => n.id)
    selectedNodeIdsRef.current = allIds
    setSelectedNodeIds(allIds)
    setRfNodes((prev) => prev.map((n) => ({ ...n, selected: true })))
    if (!selectedNodeIdRef.current || !allIds.includes(selectedNodeIdRef.current)) {
      onSelectNode(allIds[0])
    }
    showToast(`Selected ${live.length} node(s)`)
  }, [getNodes, setRfNodes, onSelectNode, showToast])

  const getSelectedWorkflowNodes = useCallback((): WorkflowNodeDef[] => {
    const liveSelectedIds = new Set(
      getNodes()
        .filter((n) => n.selected)
        .map((n) => n.id)
    )
    for (const sid of selectedNodeIdsRef.current) {
      liveSelectedIds.add(sid)
    }
    if (liveSelectedIds.size === 0 && selectedNodeIdRef.current) {
      liveSelectedIds.add(selectedNodeIdRef.current)
    }
    return nodesRef.current.filter((n) => liveSelectedIds.has(n.id))
  }, [getNodes])

  const handleDeleteSelectedNodes = useCallback(() => {
    const targets = getSelectedWorkflowNodes().filter((n) => n.kind !== 'start')
    if (targets.length === 0) return
    const delIds = new Set(targets.map((n) => n.id))
    selectedNodeIdsRef.current = []
    setSelectedNodeIds([])
    onChangeNodes(nodesRef.current.filter((n) => !delIds.has(n.id)))
    onChangeEdges(edgesRef.current.filter((e) => !delIds.has(e.source) && !delIds.has(e.target)))
    onSelectNode(null)
    showToast(`Deleted ${targets.length} node(s)`)
  }, [getSelectedWorkflowNodes, onChangeNodes, onChangeEdges, onSelectNode, showToast])

  const handleCopyNodes = useCallback((): boolean => {
    const selected = getSelectedWorkflowNodes().filter((n) => n.kind !== 'start')
    if (selected.length === 0) {
      showToast('Select at least one non-Start node to copy')
      return false
    }
    const selIds = new Set(selected.map((n) => n.id))
    const internalEdges = edgesRef.current.filter(
      (e) => selIds.has(e.source) && selIds.has(e.target)
    )
    clipboardRef.current = {
      nodes: JSON.parse(JSON.stringify(selected)),
      edges: JSON.parse(JSON.stringify(internalEdges)),
      pasteCount: 0,
    }
    setHasClipboard(true)
    showToast(`Copied ${selected.length} node(s)`)
    return true
  }, [getSelectedWorkflowNodes, showToast])

  const handlePasteNodes = useCallback(() => {
    const clip = clipboardRef.current
    if (!clip || clip.nodes.length === 0) {
      showToast('Clipboard is empty')
      return
    }
    clip.pasteCount += 1
    const shift = 45 * clip.pasteCount
    const idMap = new Map<string, string>()
    const pastedNodes: WorkflowNodeDef[] = clip.nodes.map((src, idx) => {
      const newId = `node_${Date.now().toString(36)}_${idx}_${Math.random().toString(36).slice(2, 5)}`
      idMap.set(src.id, newId)
      const cloned: WorkflowNodeDef = JSON.parse(JSON.stringify(src))
      cloned.id = newId
      cloned.position = {
        x: (src.position?.x || 180) + shift,
        y: (src.position?.y || 120) + shift,
      }
      return cloned
    })
    const pastedEdges: WorkflowEdgeDef[] = clip.edges
      .map((e, idx) => {
        const s = idMap.get(e.source)
        const t = idMap.get(e.target)
        if (!s || !t) return null
        return {
          ...e,
          id: `e_${Date.now().toString(36)}_${idx}_${Math.random().toString(36).slice(2, 4)}`,
          source: s,
          target: t,
        }
      })
      .filter(Boolean) as WorkflowEdgeDef[]

    const nextNodes = [...nodesRef.current, ...pastedNodes]
    const nextEdges = [...edgesRef.current, ...pastedEdges]
    const pastedIdList = pastedNodes.map((n) => n.id)
    selectedNodeIdsRef.current = pastedIdList
    setSelectedNodeIds(pastedIdList)
    onChangeNodes(nextNodes)
    if (pastedEdges.length > 0) onChangeEdges(nextEdges)
    onSelectNode(pastedNodes[0].id)
    showToast(`Pasted ${pastedNodes.length} node(s)`)
  }, [onChangeNodes, onChangeEdges, onSelectNode, showToast])

  const handleDuplicateNodes = useCallback(() => {
    if (handleCopyNodes()) {
      handlePasteNodes()
    }
  }, [handleCopyNodes, handlePasteNodes])

  const availableAddons = useMemo(() => {
    return nodeManifests.filter((m) => {
      if (!m.script_types || m.script_types.length === 0) return true
      return m.script_types.includes(workflowType)
    })
  }, [nodeManifests, workflowType])

  const filteredQuickAddons = useMemo(() => {
    const q = quickAddQuery.trim().toLowerCase()
    const currentNodes = nodesRef.current
    return availableAddons.filter((m) => {
      if (!m || !m.kind) return false
      if (m.singleton && currentNodes.some((n) => n.kind === m.kind)) return false
      if (!q) return true
      return (
        String(m.title || m.kind || '').toLowerCase().includes(q) ||
        String(m.kind || '').toLowerCase().includes(q) ||
        String(m.category || '').toLowerCase().includes(q) ||
        String(m.description || '').toLowerCase().includes(q)
      )
    })
  }, [availableAddons, quickAddQuery, nodes])

  useEffect(() => {
    if (quickAddOpen) {
      setQuickAddIndex(0)
      window.setTimeout(() => quickInputRef.current?.focus(), 20)
    }
  }, [quickAddOpen])

  useEffect(() => {
    if (quickVarOpen) {
      setQuickVarError(null)
      window.setTimeout(() => quickVarInputRef.current?.focus(), 20)
    }
  }, [quickVarOpen])

  const handleQuickAddVariableSubmit = useCallback(() => {
    if (!onChangeVariables) return
    const clean = quickVarName.trim().replace(/^\[|\]$/g, '').trim()
    if (!clean) {
      setQuickVarError('Enter a variable name (e.g. mobile_number)')
      return
    }
    if (variablesRef.current.some((v) => v.name.toLowerCase() === clean.toLowerCase())) {
      setQuickVarError(`Variable [${clean}] already exists`)
      return
    }
    onChangeVariables([
      ...variablesRef.current,
      { name: clean, defaultValue: quickVarDefault, description: '', varType: quickVarType },
    ])
    setQuickVarName('')
    setQuickVarDefault('')
    setQuickVarType('text')
    setQuickVarError(null)
    showToast(`Added ${quickVarType === 'file' ? 'file ' : ''}variable [${clean}]`)
  }, [onChangeVariables, quickVarName, quickVarDefault, quickVarType, showToast])

  // Global keyboard shortcuts for Canvas ergonomics
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (quickAddOpen) {
          e.preventDefault()
          setQuickAddOpen(false)
          return
        }
        if (quickVarOpen) {
          e.preventDefault()
          setQuickVarOpen(false)
          return
        }
        if (showShortcutsHelp) {
          e.preventDefault()
          setShowShortcutsHelp(false)
          return
        }
        if (isFullscreen && onToggleFullscreen) {
          e.preventDefault()
          onToggleFullscreen()
          return
        }
        if (!isEditableTarget(e.target)) {
          selectedNodeIdsRef.current = []
          setSelectedNodeIds([])
          setRfNodes((prev) => prev.map((n) => ({ ...n, selected: false })))
          onSelectNode(null)
        }
        return
      }

      const mod = e.ctrlKey || e.metaKey
      const key = e.key.toLowerCase()

      if (mod && e.key === 'Enter' && !quickAddOpen && !quickVarOpen) {
        if (onRunWorkflow) {
          e.preventDefault()
          showToast('Opening Run Samscript...')
          onRunWorkflow()
        }
        return
      }

      if (mod && e.shiftKey && key === 'k') {
        if (onChangeVariables) {
          e.preventDefault()
          setQuickAddOpen(false)
          setQuickVarOpen(true)
        }
        return
      }

      if (isEditableTarget(e.target)) return

      if (!mod && !e.altKey && !e.shiftKey && key === 'r' && !quickAddOpen && !quickVarOpen) {
        if (onRunWorkflow) {
          e.preventDefault()
          showToast('Opening Run Samscript...')
          onRunWorkflow()
        }
        return
      }

      if (!mod && !e.altKey && key === 'v') {
        if (onChangeVariables) {
          e.preventDefault()
          setQuickVarOpen(true)
        }
        return
      }
      if (mod && !e.shiftKey && key === 'k') {
        e.preventDefault()
        setQuickAddQuery('')
        setQuickAddOpen(true)
        return
      }
      if (!mod && !e.altKey && key === 'a') {
        e.preventDefault()
        setQuickAddQuery('')
        setQuickAddOpen(true)
        return
      }
      if (mod && key === 'a') {
        e.preventDefault()
        handleSelectAllNodes()
        return
      }
      if (mod && key === 'c') {
        e.preventDefault()
        handleCopyNodes()
        return
      }
      if (mod && key === 'v') {
        e.preventDefault()
        handlePasteNodes()
        return
      }
      if (mod && key === 'd') {
        e.preventDefault()
        handleDuplicateNodes()
        return
      }
      if (e.key === 'Delete' || e.key === 'Backspace') {
        if (selectedNodeIdsRef.current.length > 0 || selectedNodeIdRef.current) {
          e.preventDefault()
          handleDeleteSelectedNodes()
          return
        }
      }
      if ((!mod && !e.altKey && key === 'f') || e.key === 'F11') {
        if (onToggleFullscreen) {
          e.preventDefault()
          onToggleFullscreen()
        }
      }
    }

    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [
    quickAddOpen,
    quickVarOpen,
    showShortcutsHelp,
    isFullscreen,
    onToggleFullscreen,
    onRunWorkflow,
    onSelectNode,
    onChangeVariables,
    showToast,
    setRfNodes,
    handleSelectAllNodes,
    handleCopyNodes,
    handlePasteNodes,
    handleDuplicateNodes,
    handleDeleteSelectedNodes,
  ])

  const groupedAddons = useMemo(() => {
    const groups: Record<string, NodeManifest[]> = {}
    for (const m of availableAddons) {
      const cat = m.category || 'Custom'
      if (!groups[cat]) groups[cat] = []
      groups[cat].push(m)
    }
    return groups
  }, [availableAddons])

  const selectedDeletableCount = useMemo(() => {
    const selSet = new Set(selectedNodeIds.length > 0 ? selectedNodeIds : selectedNodeId ? [selectedNodeId] : [])
    return nodes.filter((n) => selSet.has(n.id) && n.kind !== 'start').length
  }, [nodes, selectedNodeIds, selectedNodeId])

  return (
    <CanvasThemeContext.Provider value={activeTheme}>
    <div data-sam-theme={activeTheme} className="sam-themed-root flex-1 flex min-h-0 overflow-hidden">
      {/* Left Pluggable Node Addon Palette (hidden in Full Screen mode) */}
      {!isFullscreen && (
      <div
        className={`w-60 border-r overflow-y-auto p-3 space-y-4 flex-shrink-0 ${
          isLight ? 'border-slate-200 bg-slate-50' : 'border-gray-800 bg-[#0B0F19]'
        }`}
      >
        <div className="flex items-center justify-between">
          <div className={`text-[11px] font-bold uppercase tracking-wider ${isLight ? 'text-slate-600' : 'text-gray-300'}`}>
            Node Palette ({availableAddons.length})
          </div>
          <button
            type="button"
            onClick={() => {
              setQuickAddQuery('')
              setQuickAddOpen(true)
            }}
            className={`text-[10px] font-mono px-1.5 py-0.5 rounded cursor-pointer ${
              isLight
                ? 'bg-cyan-50 hover:bg-cyan-100 text-cyan-700 border border-cyan-200'
                : 'bg-gray-800 hover:bg-cyan-900/50 text-cyan-300'
            }`}
            title="Quick Add Node (A or Ctrl+K)"
          >
            [A] Quick
          </button>
        </div>

        {Object.entries(groupedAddons).map(([cat, list]) => (
          <div key={cat} className="space-y-1.5">
            <div className={`text-[10px] font-bold uppercase tracking-wider px-1 ${isLight ? 'text-slate-500' : 'text-gray-500'}`}>
              {cat}
            </div>
            {list.map((m) => {
              const disabled = Boolean(m.singleton && nodes.some((n) => n.kind === m.kind))
              return (
                <button
                  key={m.kind}
                  type="button"
                  disabled={disabled}
                  onClick={() => handleAddNode(m, true)}
                  className={`w-full text-left px-2.5 py-2 rounded-xl border disabled:opacity-35 transition cursor-pointer flex items-center justify-between gap-2 group ${
                    isLight
                      ? 'border-slate-200 bg-white hover:bg-slate-100 hover:border-slate-300 shadow-2xs'
                      : 'border-gray-800 bg-gray-900/70 hover:bg-gray-800 hover:border-gray-600'
                  }`}
                  title={m.description || m.title}
                >
                  <div className="flex items-center gap-2 min-w-0">
                    <span
                      className="w-2.5 h-2.5 rounded-full flex-shrink-0"
                      style={{ backgroundColor: m.color || '#6366f1' }}
                    />
                    <span className={`text-xs font-semibold truncate ${isLight ? 'text-slate-800' : 'text-gray-200'}`}>
                      {m.title || m.kind}
                    </span>
                  </div>
                  <Plus
                    size={13}
                    className={`flex-shrink-0 ${
                      isLight ? 'text-slate-400 group-hover:text-cyan-600' : 'text-gray-500 group-hover:text-cyan-400'
                    }`}
                  />
                </button>
              )
            })}
          </div>
        ))}
      </div>
      )}

      {/* Main Interactive Node Flow Canvas */}
      <div ref={paneWrapperRef} className={`flex-1 relative ${isLight ? 'bg-slate-100' : 'bg-[#080C14]'}`}>
        <EdgeDisconnectContext.Provider value={handleDeleteEdgeById}>
        <ReactFlow
          nodes={rfNodes}
          edges={rfEdges}
          nodeTypes={nodeTypes}
          edgeTypes={edgeTypes}
          onNodesChange={handleNodesChange}
          onNodeDragStop={handleNodeDragStop}
          onSelectionDragStop={handleNodeDragStop}
          onNodesDelete={handleNodesDelete}
          onEdgesChange={handleEdgesChange}
          onEdgesDelete={handleEdgesDelete}
          onEdgeDoubleClick={(_e, edge) => handleDeleteEdgeById(edge.id)}
          onSelectionChange={handleSelectionChange}
          onConnect={handleConnect}
          onPaneClick={() => {
            selectedNodeIdsRef.current = []
            setSelectedNodeIds([])
            onSelectNode(null)
            setSelectedEdgeId(null)
          }}
          isValidConnection={(conn) => Boolean(conn.source && conn.target && conn.source !== conn.target)}
          connectionRadius={34}
          nodeDragThreshold={3}
          connectOnClick={true}
          nodesDraggable={true}
          nodesConnectable={true}
          elementsSelectable={true}
          multiSelectionKeyCode={['Shift', 'Control', 'Meta']}
          selectionKeyCode="Shift"
          selectionMode={SelectionMode.Partial}
          connectionLineStyle={{ stroke: isLight ? '#0891b2' : '#22d3ee', strokeWidth: 2.5 }}
          fitView
          fitViewOptions={{ padding: 0.25, maxZoom: 1 }}
          deleteKeyCode={['Backspace', 'Delete']}
          className={isLight ? 'bg-slate-100' : 'bg-[#080C14]'}
        >
          <Background color={isLight ? '#cbd5e1' : '#1e293b'} gap={20} />
          <Controls
            className={
              isLight
                ? '!bg-white !border-slate-300 !text-slate-700 !shadow-md'
                : '!bg-gray-900 !border-gray-700 !text-gray-200'
            }
          />
          <MiniMap
            nodeColor={(n) => (n.data as SamNodeData)?.manifest?.color || '#38bdf8'}
            maskColor={isLight ? 'rgba(226, 232, 240, 0.65)' : 'rgba(11, 15, 25, 0.75)'}
            className={
              isLight
                ? '!bg-white/95 !border !border-slate-300 !shadow-md'
                : '!bg-[#0F172A] !border !border-gray-800'
            }
          />
        </ReactFlow>
        </EdgeDisconnectContext.Provider>

        {/* Top-Right Floating Canvas Actions & Full-Screen Toggle */}
        <div
          className={`absolute top-3 right-3 z-20 flex flex-wrap items-center gap-1.5 px-2 py-1.5 rounded-xl shadow-lg backdrop-blur-sm border ${
            isLight ? 'bg-white/95 border-slate-300' : 'bg-gray-900/95 border-gray-800'
          }`}
        >
          {onRunWorkflow && (
            <button
              type="button"
              onClick={onRunWorkflow}
              className="px-2.5 py-1 rounded-lg bg-gradient-to-r from-cyan-600 to-emerald-600 hover:from-cyan-500 hover:to-emerald-500 text-white text-[11px] font-bold flex items-center gap-1 cursor-pointer shadow-sm sam-keep-white"
              title="Save & Run Samscript (R or Ctrl+Enter)"
            >
              <Play size={11} />
              <span>Run</span>
            </button>
          )}

          <button
            type="button"
            onClick={handleToggleAutoConnect}
            className={`px-2.5 py-1 rounded-lg border text-[11px] font-bold flex items-center gap-1.5 cursor-pointer transition ${
              autoConnect
                ? 'bg-emerald-600/25 border-emerald-400/60 text-emerald-200 shadow-sm'
                : 'bg-gray-800 border-gray-700 text-gray-300 hover:bg-gray-700'
            }`}
            title="Auto-Connect toggle: automatically wire each newly added node from an open output port (e.g. Start -> new node)"
          >
            <Link2 size={12} />
            <span>Auto-Connect: {autoConnect ? 'ON' : 'OFF'}</span>
          </button>

          <button
            type="button"
            onClick={() => {
              setQuickAddQuery('')
              setQuickAddOpen(true)
            }}
            className="px-2.5 py-1 rounded-lg bg-cyan-600/20 hover:bg-cyan-600/35 border border-cyan-500/40 text-cyan-200 text-[11px] font-bold flex items-center gap-1 cursor-pointer"
            title="Quick Add Node (A or Ctrl+K)"
          >
            <Plus size={12} /> Add Node
          </button>

          {onChangeVariables && (
            <button
              type="button"
              onClick={() => setQuickVarOpen(true)}
              className="px-2.5 py-1 rounded-lg bg-violet-600/20 hover:bg-violet-600/35 border border-violet-500/40 text-violet-200 text-[11px] font-bold flex items-center gap-1 cursor-pointer"
              title="Quick Add Variable (V or Ctrl+Shift+K)"
            >
              <Variable size={12} /> Variable ({variables.length})
            </button>
          )}

          <button
            type="button"
            onClick={handleSelectAllNodes}
            className="px-2 py-1 rounded-lg bg-gray-800 hover:bg-gray-700 text-gray-200 text-[11px] font-semibold flex items-center gap-1 cursor-pointer"
            title="Select All Nodes (Ctrl+A)"
          >
            <CheckSquare size={12} /> All
          </button>

          {selectedNodeIds.length > 1 && (
            <span className="px-2 py-0.5 rounded-full bg-violet-950/70 border border-violet-500/40 text-[10px] font-mono text-violet-200">
              {selectedNodeIds.length} selected
            </span>
          )}

          <button
            type="button"
            onClick={() => handleCopyNodes()}
            className="p-1.5 rounded-lg bg-gray-800 hover:bg-gray-700 text-gray-200 cursor-pointer"
            title="Copy Selected Nodes (Ctrl+C)"
          >
            <Copy size={12} />
          </button>

          <button
            type="button"
            disabled={!hasClipboard}
            onClick={handlePasteNodes}
            className="p-1.5 rounded-lg bg-gray-800 hover:bg-gray-700 disabled:opacity-40 text-gray-200 cursor-pointer"
            title="Paste Nodes (Ctrl+V)"
          >
            <ClipboardPaste size={12} />
          </button>

          {selectedDeletableCount > 0 && (
            <button
              type="button"
              onClick={handleDeleteSelectedNodes}
              className="p-1.5 rounded-lg bg-rose-950/60 hover:bg-rose-800/70 border border-rose-500/40 text-rose-200 cursor-pointer"
              title={`Delete Selected (${selectedDeletableCount}) (Del)`}
            >
              <Trash2 size={12} />
            </button>
          )}

          <button
            type="button"
            onClick={() => setShowShortcutsHelp((v) => !v)}
            className={`p-1.5 rounded-lg cursor-pointer ${
              showShortcutsHelp ? 'bg-violet-600 text-white' : 'bg-gray-800 hover:bg-gray-700 text-gray-300'
            }`}
            title="Keyboard Shortcuts"
          >
            <Keyboard size={12} />
          </button>

          {onToggleFullscreen && (
            <button
              type="button"
              onClick={onToggleFullscreen}
              className={`px-2.5 py-1 rounded-lg text-[11px] font-bold flex items-center gap-1 cursor-pointer border ${
                isFullscreen
                  ? 'bg-amber-600/25 border-amber-500/50 text-amber-200 hover:bg-amber-600/40'
                  : 'bg-gray-800 border-gray-700 text-gray-200 hover:bg-gray-700'
              }`}
              title={isFullscreen ? 'Exit Full Screen (F or Esc)' : 'Expand Canvas Full Screen (F)'}
            >
              {isFullscreen ? <Minimize2 size={12} /> : <Maximize2 size={12} />}
              <span>{isFullscreen ? 'Exit Full Screen' : 'Full Screen'}</span>
            </button>
          )}
        </div>

        {/* Shortcut Help Popover */}
        {showShortcutsHelp && (
          <div className="absolute top-14 right-3 z-30 w-72 rounded-xl border border-gray-700 bg-[#0F172A]/95 p-3 shadow-2xl text-[11px] space-y-1.5">
            <div className="font-bold text-white border-b border-gray-800 pb-1">Canvas Shortcuts</div>
            <div className="flex justify-between text-gray-300"><span>Run Samscript</span><kbd className="font-mono text-emerald-300">R / Ctrl+Enter</kbd></div>
            <div className="flex justify-between text-gray-300"><span>Add Node Menu</span><kbd className="font-mono text-cyan-300">A / Ctrl+K</kbd></div>
            <div className="flex justify-between text-gray-300"><span>Add Variable Menu</span><kbd className="font-mono text-violet-300">V / Ctrl+Shift+K</kbd></div>
            <div className="flex justify-between text-gray-300"><span>Multi-Select Nodes</span><kbd className="font-mono text-cyan-300">Shift+Click / Drag</kbd></div>
            <div className="flex justify-between text-gray-300"><span>Select All Nodes</span><kbd className="font-mono text-cyan-300">Ctrl+A</kbd></div>
            <div className="flex justify-between text-gray-300"><span>Copy Selected</span><kbd className="font-mono text-cyan-300">Ctrl+C</kbd></div>
            <div className="flex justify-between text-gray-300"><span>Paste Nodes</span><kbd className="font-mono text-cyan-300">Ctrl+V</kbd></div>
            <div className="flex justify-between text-gray-300"><span>Duplicate Selected</span><kbd className="font-mono text-cyan-300">Ctrl+D</kbd></div>
            <div className="flex justify-between text-gray-300"><span>Full Screen</span><kbd className="font-mono text-cyan-300">F / Esc</kbd></div>
            <div className="flex justify-between text-gray-300"><span>Delete Selected</span><kbd className="font-mono text-rose-300">Del / Backspace</kbd></div>
          </div>
        )}

        {/* Quick Feedback Toast */}
        {shortcutToast && (
          <div className="absolute top-14 left-1/2 -translate-x-1/2 z-30 px-3 py-1 rounded-full bg-cyan-950/90 border border-cyan-500/50 text-cyan-200 text-xs font-semibold shadow-lg pointer-events-none">
            {shortcutToast}
          </div>
        )}

        {/* Quick Add Variable Overlay (V / Ctrl+Shift+K) */}
        {quickVarOpen && onChangeVariables && (
          <div
            className="absolute inset-0 z-40 bg-black/45 flex items-start justify-center pt-16 px-4"
            onClick={() => setQuickVarOpen(false)}
          >
            <div
              className="w-full max-w-md rounded-2xl border border-violet-500/45 bg-[#0F172A] shadow-2xl overflow-hidden p-4 space-y-3"
              onClick={(e) => e.stopPropagation()}
            >
              <div className="flex items-center justify-between border-b border-gray-800 pb-2">
                <div className="flex items-center gap-2 text-xs font-bold text-white">
                  <Variable size={14} className="text-violet-400" />
                  <span>Add Workflow Variable</span>
                  <kbd className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-gray-800 text-violet-300">
                    V / Ctrl+Shift+K
                  </kbd>
                </div>
                <button
                  type="button"
                  onClick={() => setQuickVarOpen(false)}
                  className="text-gray-400 hover:text-white cursor-pointer"
                >
                  <X size={14} />
                </button>
              </div>

              <div className="space-y-2">
                <div className="flex items-center gap-2">
                  <select
                    value={quickVarType}
                    onChange={(e) => setQuickVarType(e.target.value === 'file' ? 'file' : 'text')}
                    className="bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-2 text-xs text-cyan-300 font-semibold cursor-pointer focus:outline-none focus:border-violet-400"
                    title="Variable Type (Text or File)"
                  >
                    <option value="text">Text Var</option>
                    <option value="file">File Var</option>
                  </select>
                  <input
                    ref={quickVarInputRef}
                    type="text"
                    value={quickVarName}
                    onChange={(e) => {
                      setQuickVarName(e.target.value)
                      setQuickVarError(null)
                    }}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        e.preventDefault()
                        handleQuickAddVariableSubmit()
                      } else if (e.key === 'Escape') {
                        e.preventDefault()
                        e.stopPropagation()
                        e.nativeEvent.stopImmediatePropagation()
                        setQuickVarOpen(false)
                      }
                    }}
                    placeholder={quickVarType === 'file' ? 'File variable name (e.g. reel_video)' : 'Variable name (e.g. mobile_number)'}
                    className="flex-1 min-w-0 bg-gray-900 border border-gray-700 rounded-lg px-3 py-2 text-xs text-white font-mono focus:outline-none focus:border-violet-400"
                  />
                </div>
                <input
                  type="text"
                  value={quickVarDefault}
                  onChange={(e) => setQuickVarDefault(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      e.preventDefault()
                      handleQuickAddVariableSubmit()
                    } else if (e.key === 'Escape') {
                      e.preventDefault()
                      e.stopPropagation()
                      e.nativeEvent.stopImmediatePropagation()
                      setQuickVarOpen(false)
                    }
                  }}
                  placeholder={quickVarType === 'file' ? 'File path (optional — leave blank to prompt/populate at run time)' : 'Initial value (optional — leave blank for extracted/dynamic vars)'}
                  className="w-full bg-gray-900 border border-gray-700 rounded-lg px-3 py-1.5 text-xs text-gray-200 font-mono focus:outline-none focus:border-violet-400"
                />
                {quickVarError && (
                  <div className="text-[11px] text-rose-300 font-semibold">{quickVarError}</div>
                )}
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setQuickVarOpen(false)}
                    className="px-3 py-1.5 rounded-lg bg-gray-800 hover:bg-gray-700 text-xs text-gray-300 cursor-pointer"
                  >
                    Done
                  </button>
                  <button
                    type="button"
                    onClick={handleQuickAddVariableSubmit}
                    className="px-3.5 py-1.5 rounded-lg bg-violet-600 hover:bg-violet-500 text-white text-xs font-bold flex items-center gap-1 cursor-pointer"
                  >
                    <Plus size={12} /> Add Variable
                  </button>
                </div>
              </div>

              {variables.length > 0 && (
                <div className="pt-2 border-t border-gray-800 space-y-1.5">
                  <div className="text-[10px] font-bold uppercase tracking-wider text-gray-400">
                    Declared Variables ({variables.length})
                  </div>
                  <div className="flex flex-wrap gap-1.5 max-h-32 overflow-y-auto">
                    {variables.map((v) => {
                      const locked = v.defaultValue.trim().length > 0
                      return (
                        <span
                          key={v.name}
                          className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md border text-[11px] font-mono ${
                            locked
                              ? 'bg-amber-950/30 border-amber-500/40 text-amber-200'
                              : 'bg-gray-900 border-gray-700 text-cyan-200'
                          }`}
                        >
                          {locked && <Lock size={9} className="text-amber-400" />}
                          {v.varType === 'file' && (
                            <span className="text-[8px] font-bold uppercase px-1 rounded bg-emerald-500/20 text-emerald-300">
                              FILE
                            </span>
                          )}
                          <span>[{v.name}]</span>
                          <button
                            type="button"
                            onClick={() =>
                              onChangeVariables(variables.filter((x) => x.name !== v.name))
                            }
                            className="text-gray-500 hover:text-rose-400 cursor-pointer ml-0.5"
                            title={`Delete [${v.name}]`}
                          >
                            <X size={10} />
                          </button>
                        </span>
                      )
                    })}
                  </div>
                </div>
              )}
            </div>
          </div>
        )}

        {/* Quick Add Node Spotlight Overlay (A / Shift+A / Ctrl+K) */}
        {quickAddOpen && (
          <div
            className="absolute inset-0 z-40 bg-black/45 flex items-start justify-center pt-16 px-4"
            onClick={() => setQuickAddOpen(false)}
          >
            <div
              className="w-full max-w-md rounded-2xl border border-cyan-500/40 bg-[#0F172A] shadow-2xl overflow-hidden"
              onClick={(e) => e.stopPropagation()}
            >
              <div className="flex items-center gap-2 px-3 py-2.5 border-b border-gray-800">
                <Search size={14} className="text-cyan-400" />
                <input
                  ref={quickInputRef}
                  type="text"
                  value={quickAddQuery}
                  onChange={(e) => {
                    setQuickAddQuery(e.target.value)
                    setQuickAddIndex(0)
                  }}
                  onKeyDown={(e) => {
                    if (e.key === 'ArrowDown') {
                      e.preventDefault()
                      setQuickAddIndex((i) => Math.min(i + 1, Math.max(0, filteredQuickAddons.length - 1)))
                    } else if (e.key === 'ArrowUp') {
                      e.preventDefault()
                      setQuickAddIndex((i) => Math.max(i - 1, 0))
                    } else if (e.key === 'Enter' && filteredQuickAddons[quickAddIndex]) {
                      e.preventDefault()
                      handleAddNode(filteredQuickAddons[quickAddIndex], true)
                      setQuickAddOpen(false)
                    } else if (e.key === 'Escape') {
                      e.preventDefault()
                      e.stopPropagation()
                      e.nativeEvent.stopImmediatePropagation()
                      setQuickAddOpen(false)
                    }
                  }}
                  placeholder="Type node name to add (Navigate, AI Scrap, AI Mind...)"
                  className="flex-1 bg-transparent text-xs text-white focus:outline-none"
                />
                <kbd className="text-[10px] font-mono text-gray-500">Esc</kbd>
              </div>
              <div className="max-h-72 overflow-y-auto p-1.5 space-y-1">
                {filteredQuickAddons.length === 0 ? (
                  <div className="p-4 text-center text-xs text-gray-500">No matching nodes available.</div>
                ) : (
                  filteredQuickAddons.map((m, idx) => (
                    <button
                      key={m.kind}
                      type="button"
                      onClick={() => {
                        handleAddNode(m, true)
                        setQuickAddOpen(false)
                      }}
                      className={`w-full text-left px-3 py-2 rounded-xl flex items-center justify-between gap-2 cursor-pointer ${
                        idx === quickAddIndex
                          ? 'bg-cyan-600/25 border border-cyan-500/40 text-white'
                          : 'hover:bg-gray-800/70 text-gray-200 border border-transparent'
                      }`}
                    >
                      <div className="flex items-center gap-2 min-w-0">
                        <span
                          className="w-2.5 h-2.5 rounded-full flex-shrink-0"
                          style={{ backgroundColor: m.color || '#6366f1' }}
                        />
                        <span className="text-xs font-bold truncate">{m.title || m.kind}</span>
                        <span className="text-[10px] font-mono text-gray-400">{m.kind}</span>
                      </div>
                      <span className="text-[10px] text-gray-500">{m.category || 'Custom'}</span>
                    </button>
                  ))
                )}
              </div>
            </div>
          </div>
        )}

        <div className="absolute bottom-3 left-3 z-10 flex items-center gap-2 bg-gray-900/90 border border-gray-800 px-3 py-1.5 rounded-lg text-[11px] text-gray-400 pointer-events-auto">
          <span>
            <strong className="text-emerald-300">R / Ctrl+Enter</strong> Run •{' '}
            <strong className="text-gray-300">Shift+Click / Drag</strong> Multi-Select •{' '}
            <strong className="text-gray-300">Ctrl+K / A</strong> Node •{' '}
            <strong className="text-gray-300">Ctrl+Shift+K / V</strong> Variable •{' '}
            <strong className="text-gray-300">F</strong> Full Screen
          </span>
          {selectedEdgeId && (
            <button
              type="button"
              onClick={() => handleDeleteEdgeById(selectedEdgeId)}
              className="text-rose-400 hover:text-rose-300 font-bold flex items-center gap-1 cursor-pointer ml-1"
            >
              <Unlink size={12} /> Disconnect Wire
            </button>
          )}
          {selectedDeletableCount > 0 && (
            <button
              type="button"
              onClick={handleDeleteSelectedNodes}
              className="text-rose-400 hover:text-rose-300 font-bold flex items-center gap-1 cursor-pointer ml-1"
            >
              <Trash2 size={12} />{' '}
              {selectedDeletableCount > 1 ? `Delete Nodes (${selectedDeletableCount})` : 'Delete Node'}
            </button>
          )}
        </div>
      </div>
    </div>
    </CanvasThemeContext.Provider>
  )
}

export const SamscriptCanvas: React.FC<SamscriptCanvasProps> = (props) => (
  <ReactFlowProvider>
    <SamscriptCanvasInner {...props} />
  </ReactFlowProvider>
)
