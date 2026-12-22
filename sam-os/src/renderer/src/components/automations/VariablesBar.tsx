import React, { useState } from 'react'
import { Plus, Trash2, Lock, Unlock, Copy, Check, Variable, FileUp } from 'lucide-react'
import { SamscriptType, uploadAutomationFile, WorkflowVariable } from './types'

interface VariablesBarProps {
  workflowType: SamscriptType
  variables: WorkflowVariable[]
  onChange: (next: WorkflowVariable[]) => void
}

export const VariablesBar: React.FC<VariablesBarProps> = ({
  workflowType,
  variables,
  onChange,
}) => {
  const [newVarName, setNewVarName] = useState('')
  const [newDefaultVal, setNewDefaultVal] = useState('')
  const [newVarType, setNewVarType] = useState<'text' | 'file'>('text')
  const [copiedName, setCopiedName] = useState<string | null>(null)

  const handleAdd = () => {
    const clean = newVarName.trim().replace(/^\[|\]$/g, '').trim()
    if (!clean) return
    if (variables.some((v) => v.name.toLowerCase() === clean.toLowerCase())) {
      setNewVarName('')
      return
    }
    onChange([
      ...variables,
      {
        name: clean,
        defaultValue: newDefaultVal,
        description: '',
        varType: newVarType,
      },
    ])
    setNewVarName('')
    setNewDefaultVal('')
    setNewVarType('text')
  }

  const handleUpdate = (idx: number, patch: Partial<WorkflowVariable>) => {
    const next = [...variables]
    next[idx] = { ...next[idx], ...patch }
    onChange(next)
  }

  const handleDelete = (idx: number) => {
    onChange(variables.filter((_, i) => i !== idx))
  }

  const handleCopyToken = (name: string) => {
    navigator.clipboard?.writeText(`[${name}]`).catch(() => {})
    setCopiedName(name)
    setTimeout(() => setCopiedName(null), 1500)
  }

  return (
    <div className="bg-[#0F172A]/95 border-b border-gray-800 px-4 py-2.5 space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Variable size={14} className="text-cyan-400" />
          <span className="text-xs font-bold text-white tracking-wide">
            Workflow Variables ({variables.length})
          </span>
          <span className="text-[11px] text-gray-400 hidden md:inline">
            {workflowType === 'auto'
              ? '• Every variable adds a CSV column. Declared initialized values stay locked & never get overwritten by CSV or cleared.'
              : '• Use [variable_name] inside any node input. Empty variables prompt at Run time.'}
          </span>
        </div>

        {/* Add variable bar */}
        <div className="flex items-center gap-1.5">
          <select
            value={newVarType}
            onChange={(e) => setNewVarType(e.target.value === 'file' ? 'file' : 'text')}
            className="bg-gray-900 border border-gray-700 rounded-lg px-2 py-1 text-xs text-cyan-300 font-semibold cursor-pointer focus:outline-none focus:border-cyan-500"
            title="Variable type (Text or File)"
          >
            <option value="text">Text</option>
            <option value="file">File</option>
          </select>
          <input
            type="text"
            value={newVarName}
            onChange={(e) => setNewVarName(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault()
                handleAdd()
              }
            }}
            placeholder={newVarType === 'file' ? 'File var name (e.g. reel_video)' : 'Variable name (e.g. lead_id)'}
            className="w-44 bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1 text-xs text-white focus:outline-none focus:border-cyan-500 font-mono"
          />
          <input
            type="text"
            value={newDefaultVal}
            onChange={(e) => setNewDefaultVal(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault()
                handleAdd()
              }
            }}
            placeholder={newVarType === 'file' ? 'File path (optional)' : 'Initial value (optional)'}
            className="w-40 bg-gray-900 border border-gray-700 rounded-lg px-2.5 py-1 text-xs text-gray-200 focus:outline-none focus:border-cyan-500 font-mono"
          />
          <button
            type="button"
            onClick={handleAdd}
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-white text-xs font-semibold cursor-pointer transition"
          >
            <Plus size={13} />
            <span>Add Var</span>
          </button>
        </div>
      </div>

      {/* Variable Chips */}
      {variables.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {variables.map((v, idx) => {
            const isLocked = v.defaultValue.trim().length > 0
            return (
              <div
                key={`${v.name}_${idx}`}
                className={`flex items-center gap-1.5 rounded-lg border px-2 py-1 text-xs transition ${
                  isLocked
                    ? 'bg-amber-950/30 border-amber-500/40 text-amber-200'
                    : 'bg-gray-900/90 border-gray-700/80 text-gray-200'
                }`}
              >
                <span
                  title={
                    isLocked
                      ? 'Initialized constant (locked across CSV rows & runs)'
                      : workflowType === 'auto'
                      ? 'CSV dynamic / runtime variable (cleared each row)'
                      : 'Prompted at Run time (or populated by node)'
                  }
                >
                  {isLocked ? (
                    <Lock size={11} className="text-amber-400" />
                  ) : (
                    <Unlock size={11} className="text-cyan-400 opacity-75" />
                  )}
                </span>

                <button
                  type="button"
                  onClick={() => handleCopyToken(v.name)}
                  className="font-mono font-bold text-[11px] text-cyan-300 hover:text-cyan-200 flex items-center gap-1 cursor-pointer"
                  title="Click to copy [variable] token"
                >
                  <span>[{v.name}]</span>
                  {copiedName === v.name ? (
                    <Check size={10} className="text-emerald-400" />
                  ) : (
                    <Copy size={10} className="opacity-50" />
                  )}
                </button>

                <button
                  type="button"
                  onClick={() =>
                    handleUpdate(idx, { varType: v.varType === 'file' ? 'text' : 'file' })
                  }
                  className={`text-[9px] font-bold uppercase px-1.5 py-0.5 rounded border cursor-pointer ${
                    v.varType === 'file'
                      ? 'bg-emerald-500/20 border-emerald-500/40 text-emerald-300'
                      : 'bg-gray-800 border-gray-700 text-gray-400'
                  }`}
                  title="Click to toggle Text / File variable"
                >
                  {v.varType === 'file' ? 'File' : 'Text'}
                </button>

                <span className="text-gray-600">=</span>

                <input
                  type="text"
                  value={v.defaultValue}
                  onChange={(e) => handleUpdate(idx, { defaultValue: e.target.value })}
                  placeholder={
                    v.varType === 'file'
                      ? 'file path (prompt)'
                      : workflowType === 'auto'
                      ? 'CSV / runtime'
                      : 'empty (prompt)'
                  }
                  className="w-28 bg-gray-950/80 border border-gray-800 rounded px-1.5 py-0.5 text-[11px] text-white font-mono focus:outline-none focus:border-cyan-500"
                />

                {v.varType === 'file' && (
                  <label
                    className="p-0.5 text-emerald-400 hover:text-emerald-300 cursor-pointer"
                    title="Attach local file (video/image/xlsx/pdf)"
                  >
                    <FileUp size={12} />
                    <input
                      type="file"
                      className="hidden"
                      onChange={async (e) => {
                        const f = e.target.files?.[0]
                        if (!f) return
                        try {
                          const savedPath = await uploadAutomationFile(f)
                          handleUpdate(idx, { defaultValue: savedPath })
                        } catch {}
                        e.target.value = ''
                      }}
                    />
                  </label>
                )}

                <button
                  type="button"
                  onClick={() => handleDelete(idx)}
                  className="p-0.5 text-gray-500 hover:text-rose-400 cursor-pointer"
                  title="Remove variable"
                >
                  <Trash2 size={11} />
                </button>
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
