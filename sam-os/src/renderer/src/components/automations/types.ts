const _runnerParams =
  typeof window !== 'undefined' ? new URLSearchParams(window.location.search) : null
export const RUNNER_API_ORIGIN =
  _runnerParams?.get('api')?.replace(/\/+$/, '') || 'http://127.0.0.1:8765'
export const AUTOMATIONS_API = `${RUNNER_API_ORIGIN}/lab/automations`
export const SUBAGENTS_API = `${RUNNER_API_ORIGIN}/api/subagents`
export const TRIGGERS_API = `${RUNNER_API_ORIGIN}/api/triggers`

export type SamscriptType = 'manual' | 'auto'

export interface WorkflowVariable {
  name: string
  defaultValue: string
  description?: string
  varType?: 'text' | 'file'
}

export async function uploadAutomationFile(file: File): Promise<string> {
  const form = new FormData()
  form.append('file', file)
  const res = await fetch(`${AUTOMATIONS_API}/files/upload`, {
    method: 'POST',
    body: form,
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok || !data?.file_path) {
    throw new Error(data?.detail || data?.error || 'File upload failed')
  }
  return String(data.file_path)
}

export interface NodeManifestField {
  key: string
  label: string
  type:
    | 'string'
    | 'textarea'
    | 'number'
    | 'select'
    | 'var_output'
    | 'selector_with_picker'
    | 'api_endpoint_picker'
    | 'decision_options'
    | 'key_rule_pairs'
    | 'tool_multi_select'
    | 'memorybase_picker'
    | 'subsamscript_picker'
    | 'var_multi_select'
    | 'ai_model_picker'
    | 'local_decision_model_picker'
  default?: any
  placeholder?: string
  help?: string
  supports_vars?: boolean
  supports_mode?: boolean
  options?: Array<{ value: string; label: string }>
  show_if?: { field: string; equals: string | string[] }
}

export interface NodeManifest {
  kind: string
  title: string
  category: string
  group?: string
  color?: string
  icon?: string
  description?: string
  script_types?: SamscriptType[]
  singleton?: boolean
  order?: number
  file_name?: string
  file_path?: string
  has_builtin_default?: boolean
  ports: {
    inputs: Array<{ id: string; label: string }>
    outputs: Array<{ id: string; label: string }>
    dynamic_outputs_from?: string
  }
  fields: NodeManifestField[]
}

export interface WorkflowNodeDef {
  id: string
  kind: string
  label: string
  position: { x: number; y: number }
  config: Record<string, any>
  inputModes?: Record<string, 'dynamic' | 'static'>
}

export interface WorkflowEdgeDef {
  id: string
  source: string
  sourceHandle: string
  target: string
  targetHandle: string
}

export interface SamscriptWorkflow {
  id: string
  type: SamscriptType
  name: string
  description: string
  variables: WorkflowVariable[]
  nodes: WorkflowNodeDef[]
  edges: WorkflowEdgeDef[]
  created_at?: number
  updated_at?: number
}

export interface AutomationToolDef {
  name: string
  group: string
  description: string
  parameters?: any
  is_addon?: boolean
  file_name?: string
}

export interface MemorybaseMeta {
  id: string
  name: string
  description?: string
  chunk_count: number
  line_count: number
  approx_tokens: number
  backend?: string
  updated_at?: number
}

export interface NodeRunStatus {
  status: 'idle' | 'running' | 'success' | 'failed'
  remarks?: string
  duration_sec?: number
}

function cleanVarToken(raw: unknown): string {
  const s = String(raw || '').trim()
  if (s.startsWith('[') && s.endsWith(']') && s.length >= 2) {
    return s.slice(1, -1).trim().toLowerCase()
  }
  return s.toLowerCase()
}

/** Collect lowercase variable names written dynamically by nodes during workflow execution. */
export function collectNodeOutputVarNames(nodes: WorkflowNodeDef[] = []): Set<string> {
  const out = new Set<string>()
  const outputKeys = ['output_var', 'status_var', 'save_tab_id_var', 'save_decision_var', 'target_var', 'first_file_var']
  for (const node of nodes) {
    const cfg = node?.config || {}
    for (const k of outputKeys) {
      const cleaned = cleanVarToken(cfg[k])
      if (cleaned && !cleaned.includes('=')) out.add(cleaned)
    }
    for (const arrKey of ['extractions', 'variable_inits']) {
      const arr = cfg[arrKey]
      if (Array.isArray(arr)) {
        for (const item of arr) {
          const cleaned = cleanVarToken(item?.variable_name || item?.name)
          if (cleaned) out.add(cleaned)
        }
      }
    }
    for (const tplKey of ['target_var', 'value_template', 'extra_assignments']) {
      const raw = cfg[tplKey]
      if (typeof raw === 'string' && raw.includes('=')) {
        for (const line of raw.split('\n')) {
          const trimmed = line.trim()
          if (!trimmed || trimmed.startsWith('#') || !trimmed.includes('=')) continue
          const lhs = cleanVarToken(trimmed.split('=', 1)[0])
          if (lhs) out.add(lhs)
        }
      }
    }
  }
  return out
}
