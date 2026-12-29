import React, { useState, useEffect, useRef } from 'react'
import {
  Plus,
  Send,
  Square,
  Folder,
  FileText,
  FileSpreadsheet,
  FileCode,
  File as FileIcon,
  Workflow,
  MessageSquarePlus,
  History,
  FlaskConical,
  Mic,
  AudioLines,
  Cpu,
  Settings,
  Trash2,
  Timer,
  Bell,
  X,
  NotebookPen,
  Radio,
  Bot,
  ArrowUp,
  SlidersHorizontal,
  Layers,
} from 'lucide-react'
import LiveTextareaOverlay from './LiveTextareaOverlay'
import { useOptionalLiveVoice } from '../context/LiveVoiceContext'
import { useSamTheme } from '../utils/samTheme'
import { AlarmItem, TimerItem } from '../types'
import { ArtifactSelectionQuote } from './ArtifactViewerPanel'
import {
  MentionFile,
  MentionOption,
  MentionSubagent,
  MentionToolGroup,
  SlashAutomationItem,
  detectTriggerAtCursor,
  extractUnresolvedAtTokens,
  fetchMentionSubagents,
  fetchMentionToolGroups,
  fetchSlashAutomations,
  filterSlashAutomationsForQuery,
  filterSubagentsForMention,
  filterToolGroupsForMention,
  normalizeGroupMentionToken,
  replaceMentionToken,
} from '../utils/mentions'

interface InputBarProps {
  onSend: (text: string) => void
  onStop?: () => void
  isLoading: boolean
  onOpenDrawer?: () => void
  onNewChat?: () => void
  onOpenHistory?: () => void
  onOpenLab?: () => void
  onOpenConfig?: () => void
  onToggleLive?: () => void
  onClearChatAndMemory?: () => void
  isLiveMode?: boolean
  wakeWordEnabled?: boolean
  wakeWordListening?: boolean
  wakeWordMode?: string
  wakeWordSensitivity?: number
  wakeWordMicLevel?: number
  wakeWordLastTranscript?: string
  wakeWordError?: string | null
  onToggleWakeWord?: () => void
  onChangeWakeWordSensitivity?: (value: number) => void
  onOpenNotepad?: () => void
  activeTimers?: TimerItem[]
  activeAlarms?: AlarmItem[]
  onCancelTimer?: (id: string) => void
  onCancelAlarm?: (id: string) => void
  artifactQuote?: ArtifactSelectionQuote | null
  onClearArtifactQuote?: () => void
  centered?: boolean
}

function getFileIcon(fileName: string, isDirectory: boolean) {
  if (isDirectory) return <Folder size={15} className="text-amber-500 flex-shrink-0" />
  const lower = fileName.toLowerCase()
  if (lower.endsWith('.csv') || lower.endsWith('.xlsx') || lower.endsWith('.xls')) {
    return <FileSpreadsheet size={15} className="text-emerald-500 flex-shrink-0" />
  }
  if (lower.endsWith('.pdf')) {
    return <FileText size={15} className="text-rose-500 flex-shrink-0" />
  }
  if (
    lower.endsWith('.py') ||
    lower.endsWith('.ts') ||
    lower.endsWith('.tsx') ||
    lower.endsWith('.js') ||
    lower.endsWith('.json') ||
    lower.endsWith('.html') ||
    lower.endsWith('.css')
  ) {
    return <FileCode size={15} className="text-cyan-500 flex-shrink-0" />
  }
  return <FileIcon size={15} className="text-purple-500 flex-shrink-0" />
}

const InputBar: React.FC<InputBarProps> = ({
  onSend,
  onStop,
  isLoading,
  onOpenDrawer,
  onNewChat,
  onOpenHistory,
  onOpenLab,
  onOpenConfig,
  onToggleLive,
  onClearChatAndMemory,
  isLiveMode = false,
  wakeWordEnabled = true,
  wakeWordListening = false,
  wakeWordMode = 'off',
  wakeWordSensitivity = 65,
  wakeWordMicLevel = 0,
  wakeWordLastTranscript = '',
  wakeWordError = null,
  onToggleWakeWord,
  onChangeWakeWordSensitivity,
  onOpenNotepad,
  activeTimers = [],
  activeAlarms = [],
  onCancelTimer,
  onCancelAlarm,
  artifactQuote = null,
  onClearArtifactQuote,
  centered = false,
}) => {
  const { theme } = useSamTheme()
  const isDark = theme === 'dark'
  const [input, setInput] = useState('')
  const inputRef = useRef<HTMLTextAreaElement>(null)

  // + Action Menu state
  const [isPlusMenuOpen, setIsPlusMenuOpen] = useState(false)
  const plusMenuRef = useRef<HTMLDivElement>(null)
  const [isWakePanelOpen, setIsWakePanelOpen] = useState(false)
  const wakePanelRef = useRef<HTMLDivElement>(null)

  // Mentions autocomplete state (Subagents + Tool Groups + Files/Folders)
  const [mentionActive, setMentionActive] = useState(false)
  const [mentionQuery, setMentionQuery] = useState('')
  const [mentionStartIndex, setMentionStartIndex] = useState<number>(-1)
  const [suggestedFiles, setSuggestedFiles] = useState<MentionFile[]>([])
  const [suggestedSubagents, setSuggestedSubagents] = useState<MentionSubagent[]>([])
  const [suggestedToolGroups, setSuggestedToolGroups] = useState<MentionToolGroup[]>([])
  const [selectedIndex, setSelectedIndex] = useState(0)
  const [mentionsMap, setMentionsMap] = useState<Record<string, string>>({})
  const allSubagentsRef = useRef<MentionSubagent[]>([])
  const mentionedSubagentsRef = useRef<Set<string>>(new Set())
  const allToolGroupsRef = useRef<MentionToolGroup[]>([])
  const mentionedToolGroupsRef = useRef<Set<string>>(new Set())

  // Slash (/) Samscripts & Nodes autocomplete state
  const [slashActive, setSlashActive] = useState(false)
  const [slashQuery, setSlashQuery] = useState('')
  const [slashStartIndex, setSlashStartIndex] = useState<number>(-1)
  const [suggestedSlashItems, setSuggestedSlashItems] = useState<SlashAutomationItem[]>([])
  const [slashIndex, setSlashIndex] = useState(0)
  const [slashSyncTick, setSlashSyncTick] = useState(0)
  const allSlashItemsRef = useRef<SlashAutomationItem[]>([])
  const liveVoice = useOptionalLiveVoice()

  // Close + menu or Wake sensitivity popover on click outside or Escape
  useEffect(() => {
    if (!isPlusMenuOpen && !isWakePanelOpen) return
    const handleOutside = (e: MouseEvent) => {
      if (isPlusMenuOpen && plusMenuRef.current && !plusMenuRef.current.contains(e.target as Node)) {
        setIsPlusMenuOpen(false)
      }
      if (isWakePanelOpen && wakePanelRef.current && !wakePanelRef.current.contains(e.target as Node)) {
        setIsWakePanelOpen(false)
      }
    }
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setIsPlusMenuOpen(false)
        setIsWakePanelOpen(false)
      }
    }
    document.addEventListener('mousedown', handleOutside)
    document.addEventListener('keydown', handleEsc)
    return () => {
      document.removeEventListener('mousedown', handleOutside)
      document.removeEventListener('keydown', handleEsc)
    }
  }, [isPlusMenuOpen, isWakePanelOpen])

  // Pre-warm Samscripts & automation nodes cache and sync live whenever Automations/SAM saves or deletes workflows
  useEffect(() => {
    let active = true
    const refreshSlashCatalog = () => {
      fetchSlashAutomations('', 50).then((items) => {
        if (!active) return
        allSlashItemsRef.current = items
        setSlashSyncTick((prev) => prev + 1)
      })
    }

    refreshSlashCatalog()

    const unsubEvents = liveVoice?.subscribeEvents((evt) => {
      if (evt.type === 'workflow_updated' || evt.type === 'addons_updated') {
        refreshSlashCatalog()
        fetchMentionToolGroups().then((grps) => {
          if (active && grps.length > 0) allToolGroupsRef.current = grps
        })
      }
    })

    const onVisChange = () => {
      if (document.visibilityState === 'visible') {
        refreshSlashCatalog()
      }
    }
    window.addEventListener('focus', refreshSlashCatalog)
    document.addEventListener('visibilitychange', onVisChange)
    return () => {
      active = false
      unsubEvents?.()
      window.removeEventListener('focus', refreshSlashCatalog)
      document.removeEventListener('visibilitychange', onVisChange)
    }
  }, [liveVoice?.subscribeEvents])

  // Debounced / slash search for Samscripts & Nodes (instant cached hits + fresh backend fetch)
  useEffect(() => {
    if (!slashActive) {
      setSuggestedSlashItems([])
      return
    }
    if (allSlashItemsRef.current.length > 0) {
      setSuggestedSlashItems(filterSlashAutomationsForQuery(allSlashItemsRef.current, slashQuery, 25))
      setSlashIndex(0)
    }
    let active = true
    const timer = setTimeout(async () => {
      try {
        const results = await fetchSlashAutomations(slashQuery, 25)
        if (!active) return
        if (!slashQuery.trim()) {
          allSlashItemsRef.current = results
        }
        setSuggestedSlashItems(results)
        setSlashIndex(0)
      } catch {}
    }, 80)
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [slashActive, slashQuery, slashSyncTick])

  // Pre-warm subagent handles and tool/node groups so typing @ shows both without delay
  useEffect(() => {
    let active = true
    Promise.all([fetchMentionSubagents(), fetchMentionToolGroups()]).then(([subs, grps]) => {
      if (!active) return
      if (subs.length > 0) allSubagentsRef.current = subs
      if (grps.length > 0) allToolGroupsRef.current = grps
    })
    return () => {
      active = false
    }
  }, [])

  // Debounced subagent + tool group + file search when typing @query
  useEffect(() => {
    if (!mentionActive) {
      setSuggestedFiles([])
      setSuggestedSubagents([])
      setSuggestedToolGroups([])
      return
    }

    if (allSubagentsRef.current.length > 0) {
      setSuggestedSubagents(filterSubagentsForMention(allSubagentsRef.current, mentionQuery))
      setSelectedIndex(0)
    }
    if (allToolGroupsRef.current.length > 0) {
      setSuggestedToolGroups(filterToolGroupsForMention(allToolGroupsRef.current, mentionQuery))
      setSelectedIndex(0)
    }

    let cancelled = false
    const timer = setTimeout(async () => {
      try {
        const [subs, grps, filesRes] = await Promise.all([
          fetchMentionSubagents(),
          fetchMentionToolGroups(),
          window.samAPI?.searchFiles ? window.samAPI.searchFiles(mentionQuery) : Promise.resolve(null),
        ])
        if (cancelled) return
        if (subs.length > 0) {
          allSubagentsRef.current = subs
          setSuggestedSubagents(filterSubagentsForMention(subs, mentionQuery))
        } else if (allSubagentsRef.current.length > 0) {
          setSuggestedSubagents(filterSubagentsForMention(allSubagentsRef.current, mentionQuery))
        } else {
          setSuggestedSubagents([])
        }
        if (grps.length > 0) {
          allToolGroupsRef.current = grps
          setSuggestedToolGroups(filterToolGroupsForMention(grps, mentionQuery))
        } else if (allToolGroupsRef.current.length > 0) {
          setSuggestedToolGroups(filterToolGroupsForMention(allToolGroupsRef.current, mentionQuery))
        } else {
          setSuggestedToolGroups([])
        }
        if (filesRes?.success && Array.isArray(filesRes.files)) {
          setSuggestedFiles(filesRes.files)
        } else {
          setSuggestedFiles([])
        }
        setSelectedIndex(0)
      } catch (err) {
        console.error('Mention search failed:', err)
      }
    }, 100)

    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [mentionActive, mentionQuery])

  const mentionOptions: MentionOption[] = React.useMemo(
    () => [
      ...suggestedSubagents.map((subagent) => ({ kind: 'subagent' as const, subagent })),
      ...suggestedToolGroups.map((group) => ({ kind: 'tool_group' as const, group })),
      ...suggestedFiles.map((file) => ({ kind: 'file' as const, file })),
    ],
    [suggestedSubagents, suggestedToolGroups, suggestedFiles]
  )

  useEffect(() => {
    const el = inputRef.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(168, Math.max(40, el.scrollHeight))}px`
  }, [input])

  const handleInputChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    const val = e.target.value
    const cursorPos = e.target.selectionStart ?? val.length
    setInput(val)

    const atMatch = detectTriggerAtCursor(val, cursorPos, '@')
    if (atMatch) {
      setMentionActive(true)
      setMentionQuery(atMatch.query)
      setMentionStartIndex(atMatch.index)
      setSlashActive(false)
      return
    }

    const slashMatch = detectTriggerAtCursor(val, cursorPos, '/')
    if (slashMatch) {
      setSlashActive(true)
      setSlashQuery(slashMatch.query)
      setSlashStartIndex(slashMatch.index)
      setMentionActive(false)
      setMentionStartIndex(-1)
      return
    }

    setMentionActive(false)
    setMentionStartIndex(-1)
    setSlashActive(false)
    setSlashStartIndex(-1)
  }

  const selectSlashItem = (item: SlashAutomationItem) => {
    if (slashStartIndex === -1) return
    const beforeSlash = input.slice(0, slashStartIndex)
    const cursorPos = inputRef.current?.selectionStart || input.length
    const afterCursor = input.slice(cursorPos)
    const slug = (item.title || item.id).trim().replace(/\s+/g, '_')
    const token = `/${slug}`
    const nextInput = `${beforeSlash}${token} ${afterCursor}`
    setInput(nextInput)
    setSlashActive(false)
    setSlashStartIndex(-1)
    setTimeout(() => {
      inputRef.current?.focus()
      const newCursor = beforeSlash.length + token.length + 1
      inputRef.current?.setSelectionRange(newCursor, newCursor)
    }, 10)
  }

  const selectMention = (option: MentionOption) => {
    if (mentionStartIndex === -1) return

    const beforeAt = input.slice(0, mentionStartIndex)
    const cursorPos = inputRef.current?.selectionStart ?? input.length
    const afterCursor = input.slice(cursorPos)

    const mentionToken =
      option.kind === 'subagent'
        ? `@${option.subagent.handle}`
        : option.kind === 'tool_group'
        ? `@${normalizeGroupMentionToken(option.group.name)}`
        : `@${option.file.name}`
    const nextInput = `${beforeAt}${mentionToken} ${afterCursor}`
    setInput(nextInput)

    if (option.kind === 'subagent') {
      mentionedSubagentsRef.current.add(option.subagent.handle.toLowerCase())
    } else if (option.kind === 'tool_group') {
      mentionedToolGroupsRef.current.add(normalizeGroupMentionToken(option.group.name).toLowerCase())
      mentionedToolGroupsRef.current.add(option.group.name.toLowerCase())
    } else {
      const targetPath = option.file.path
      setMentionsMap((prev) => ({
        ...prev,
        [mentionToken]: targetPath,
        [`@${option.file.name.toLowerCase()}`]: targetPath,
      }))
    }

    setMentionActive(false)
    setMentionStartIndex(-1)

    setTimeout(() => {
      inputRef.current?.focus()
      const newCursor = beforeAt.length + mentionToken.length + 1
      inputRef.current?.setSelectionRange(newCursor, newCursor)
    }, 10)
  }

  const handleSend = async () => {
    const trimmed = input.trim()
    if (!trimmed || isLoading) return

    let resolvedText = trimmed

    // Replace selected file mentions longest-first on token boundaries so subagent handles stay intact
    const sortedFileMentions = Object.entries(mentionsMap).sort(
      (a, b) => b[0].length - a[0].length
    )
    for (const [token, fullPath] of sortedFileMentions) {
      resolvedText = replaceMentionToken(resolvedText, token, fullPath)
    }

    const knownReservedTokens = new Set<string>([
      'sam',
      ...mentionedSubagentsRef.current,
      ...mentionedToolGroupsRef.current,
    ])
    let knownList = allSubagentsRef.current
    if (knownList.length === 0 && resolvedText.includes('@')) {
      knownList = await fetchMentionSubagents()
      if (knownList.length > 0) allSubagentsRef.current = knownList
    }
    for (const s of knownList) {
      if (s?.handle) knownReservedTokens.add(s.handle.toLowerCase())
    }
    let knownGroupList = allToolGroupsRef.current
    if (knownGroupList.length === 0 && resolvedText.includes('@')) {
      knownGroupList = await fetchMentionToolGroups()
      if (knownGroupList.length > 0) allToolGroupsRef.current = knownGroupList
    }
    for (const g of knownGroupList) {
      if (g?.name) {
        knownReservedTokens.add(g.name.toLowerCase())
        knownReservedTokens.add(normalizeGroupMentionToken(g.name).toLowerCase())
      }
    }

    const remainingTokens = extractUnresolvedAtTokens(resolvedText)
    if (remainingTokens.length > 0 && window.samAPI?.searchFiles) {
      for (const queryName of remainingTokens) {
        if (knownReservedTokens.has(queryName.toLowerCase())) {
          continue
        }
        try {
          const res = await window.samAPI.searchFiles(queryName)
          if (res?.success && res.files && res.files.length > 0) {
            const bestMatch = res.files[0]
            resolvedText = replaceMentionToken(resolvedText, queryName, bestMatch.path)
          }
        } catch {}
      }
    }

    const finalToSend = artifactQuote
      ? `[Quoted Context from ${artifactQuote.contextLabel} (${artifactQuote.filePath})]:\n"""\n${artifactQuote.excerpt}\n"""\n\n${resolvedText}`
      : resolvedText
    onSend(finalToSend)
    setInput('')
    setMentionActive(false)
    setMentionsMap({})
    mentionedSubagentsRef.current.clear()
    mentionedToolGroupsRef.current.clear()
    if (artifactQuote && onClearArtifactQuote) {
      onClearArtifactQuote()
    }
  }

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (slashActive && suggestedSlashItems.length > 0) {
      if (e.key === 'ArrowDown') {
        e.preventDefault()
        setSlashIndex((prev) => (prev + 1) % suggestedSlashItems.length)
        return
      }
      if (e.key === 'ArrowUp') {
        e.preventDefault()
        setSlashIndex((prev) => (prev - 1 + suggestedSlashItems.length) % suggestedSlashItems.length)
        return
      }
      if (e.key === 'Enter' || e.key === 'Tab') {
        e.preventDefault()
        const safeSlashIdx = Math.min(slashIndex, suggestedSlashItems.length - 1)
        const target = suggestedSlashItems[safeSlashIdx]
        if (target) selectSlashItem(target)
        return
      }
      if (e.key === 'Escape') {
        e.preventDefault()
        setSlashActive(false)
        return
      }
    }

    if (mentionActive && mentionOptions.length > 0) {
      const safeIndex = Math.min(selectedIndex, mentionOptions.length - 1)
      if (e.key === 'ArrowDown') {
        e.preventDefault()
        setSelectedIndex((prev) => (prev + 1) % mentionOptions.length)
        return
      }
      if (e.key === 'ArrowUp') {
        e.preventDefault()
        setSelectedIndex((prev) => (prev - 1 + mentionOptions.length) % mentionOptions.length)
        return
      }
      if (e.key === 'Enter' || e.key === 'Tab') {
        e.preventDefault()
        selectMention(mentionOptions[safeIndex])
        return
      }
      if (e.key === 'Escape') {
        e.preventDefault()
        setMentionActive(false)
        return
      }
    }

    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      handleSend()
    }
  }

  const runMenuAction = (fn?: () => void) => {
    setIsPlusMenuOpen(false)
    fn?.()
  }

  const isSendDisabled = isLoading || input.trim() === ''

  return (
    <div
      className={
        centered
          ? 'relative w-full max-w-2xl mx-auto px-2 py-1'
          : `relative backdrop-blur-md px-3 sm:px-4 py-3 border-t transition-colors ${
              isDark ? 'bg-[#070B12]/95 border-slate-800' : 'bg-slate-50/95 border-slate-200'
            }`
      }
    >
      <div className={centered ? 'w-full' : 'max-w-4xl mx-auto relative'}>
        {/* Floating / Slash Samscripts & Nodes Autocomplete Popover */}
        {slashActive && suggestedSlashItems.length > 0 && (
          <div className="sam-popover-enter absolute bottom-full mb-2 left-0 right-0 max-w-3xl mx-auto bg-white rounded-xl shadow-xl border border-slate-200 overflow-hidden z-50 max-h-64 flex flex-col">
            <div className="px-3 py-2 bg-slate-50 border-b border-slate-200 flex items-center justify-between text-[0.6875rem] font-semibold text-slate-700 font-mono">
              <span className="flex items-center gap-1.5">
                <span className="text-violet-700 font-bold">/</span> Run Samscript or Automation Node
              </span>
              <span className="text-[0.625rem] text-slate-400">↑↓ to navigate • ↵ or Tab to select</span>
            </div>

            <div className="overflow-y-auto p-1.5 space-y-0.5">
              {suggestedSlashItems.map((item, idx) => {
                const isSelected = idx === Math.min(slashIndex, suggestedSlashItems.length - 1)
                return (
                  <button
                    key={`${item.item_type}:${item.id}`}
                    onClick={() => selectSlashItem(item)}
                    onMouseEnter={() => setSlashIndex(idx)}
                    className={`w-full flex items-center justify-between gap-2.5 px-3 py-2 rounded-lg text-left transition cursor-pointer btn-tactile ${
                      isSelected
                        ? 'bg-violet-50 text-violet-950 font-medium border-l-2 border-violet-600'
                        : 'hover:bg-slate-50 text-slate-700'
                    }`}
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <Workflow size={15} className="text-violet-600 flex-shrink-0" />
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5">
                          <span className="text-xs font-semibold truncate text-slate-900">
                            {item.title}
                          </span>
                          <span className="text-[9px] px-1.5 py-0.5 rounded font-mono bg-violet-100 text-violet-700 uppercase">
                            {item.item_type === 'auto_samscript'
                              ? 'Auto-Excel/CSV'
                              : item.item_type === 'm_samscript'
                              ? 'M-Script'
                              : item.group || item.item_type}
                          </span>
                        </div>
                        <p className="text-[10px] truncate font-mono text-slate-500">
                          {item.inputs ? `Inputs: ${item.inputs}` : item.description || item.id}
                        </p>
                      </div>
                    </div>
                  </button>
                )
              })}
            </div>
          </div>
        )}

        {/* Floating @ Mention Autocomplete Popover (Subagents + Tool Groups + Files/Folders) */}
        {mentionActive && mentionOptions.length > 0 && (
          <div className="sam-popover-enter absolute bottom-full mb-2 left-0 right-0 max-w-3xl mx-auto bg-white rounded-xl shadow-xl border border-slate-200 overflow-hidden z-50 max-h-64 flex flex-col">
            <div className="px-3 py-2 bg-slate-50 border-b border-slate-200 flex items-center justify-between text-[0.6875rem] font-semibold text-slate-700 font-mono">
              <span className="flex items-center gap-1.5">
                <span className="text-[#0e7490] font-bold">@</span> Mention Subagent, Tool Group, File or Folder
              </span>
              <span className="text-[0.625rem] text-slate-400">↑↓ to navigate • ↵ or Tab to select</span>
            </div>

            <div className="overflow-y-auto p-1.5 space-y-0.5">
              {mentionOptions.map((option, idx) => {
                const isSelected = idx === Math.min(selectedIndex, mentionOptions.length - 1)
                const prevKind = idx > 0 ? mentionOptions[idx - 1]?.kind : null
                const isFirstSubagent = option.kind === 'subagent' && prevKind !== 'subagent'
                const isFirstGroup = option.kind === 'tool_group' && prevKind !== 'tool_group'
                const isFirstFile = option.kind === 'file' && prevKind !== 'file'

                if (option.kind === 'subagent') {
                  const sub = option.subagent
                  const nodeCount = sub.allowed_nodes?.length || 0
                  return (
                    <React.Fragment key={`subagent:${sub.handle}`}>
                      {isFirstSubagent && (
                        <div className="px-2.5 pt-1 pb-0.5 text-[9px] font-bold uppercase tracking-wider text-violet-600">
                          Specialist Subagents
                        </div>
                      )}
                      <button
                        type="button"
                        onClick={() => selectMention(option)}
                        onMouseEnter={() => setSelectedIndex(idx)}
                        className={`w-full flex items-center justify-between gap-2.5 px-3 py-2 rounded-lg text-left transition cursor-pointer btn-tactile ${
                          isSelected
                            ? 'bg-violet-50 text-violet-950 font-medium border-l-2 border-violet-600'
                            : 'hover:bg-slate-50 text-slate-700'
                        }`}
                      >
                        <div className="flex items-center gap-2.5 min-w-0">
                          <Bot size={15} className="text-violet-600 flex-shrink-0" />
                          <div className="min-w-0">
                            <div className="flex items-center gap-1.5 flex-wrap">
                              <span
                                className={`text-xs font-mono font-bold ${
                                  isSelected ? 'text-violet-700' : 'text-slate-900'
                                }`}
                              >
                                @{sub.handle}
                              </span>
                              <span className="text-xs font-medium text-slate-700 truncate">
                                {sub.name}
                              </span>
                              <span className="text-[9px] px-1.5 py-0.2 rounded font-mono bg-violet-100 text-violet-700 border border-violet-200 uppercase">
                                Subagent
                              </span>
                              {sub.status && sub.status !== 'active' && (
                                <span className="text-[9px] px-1 py-0.2 rounded font-mono bg-amber-100 text-amber-700 border border-amber-200 uppercase">
                                  {sub.status}
                                </span>
                              )}
                            </div>
                            <p className="text-[10px] truncate text-slate-500">
                              {sub.role || 'Specialist subagent'}
                            </p>
                          </div>
                        </div>

                        <span className="text-[10px] font-mono flex-shrink-0 text-slate-400">
                          {nodeCount > 0 ? `${nodeCount} node${nodeCount === 1 ? '' : 's'}` : 'built-in'}
                        </span>
                      </button>
                    </React.Fragment>
                  )
                }

                if (option.kind === 'tool_group') {
                  const grp = option.group
                  const token = normalizeGroupMentionToken(grp.name)
                  const itemWord = grp.source === 'tool_group' ? 'tool' : 'node'
                  const previewStr = (grp.items_preview || []).join(', ')
                  return (
                    <React.Fragment key={`tool_group:${grp.source}:${grp.name}`}>
                      {isFirstGroup && (
                        <div className="px-2.5 pt-1.5 pb-0.5 text-[9px] font-bold uppercase tracking-wider text-teal-600">
                          Tool &amp; Node Groups
                        </div>
                      )}
                      <button
                        type="button"
                        onClick={() => selectMention(option)}
                        onMouseEnter={() => setSelectedIndex(idx)}
                        className={`w-full flex items-center justify-between gap-2.5 px-3 py-2 rounded-lg text-left transition cursor-pointer btn-tactile ${
                          isSelected
                            ? 'bg-teal-50 text-teal-950 font-medium border-l-2 border-teal-600'
                            : 'hover:bg-slate-50 text-slate-700'
                        }`}
                      >
                        <div className="flex items-center gap-2.5 min-w-0">
                          <Layers size={15} className="text-teal-600 flex-shrink-0" />
                          <div className="min-w-0">
                            <div className="flex items-center gap-1.5 flex-wrap">
                              <span
                                className={`text-xs font-mono font-bold ${
                                  isSelected ? 'text-teal-700' : 'text-slate-900'
                                }`}
                              >
                                @{token}
                              </span>
                              <span className="text-[9px] px-1.5 py-0.2 rounded font-mono bg-teal-100 text-teal-700 border border-teal-200 uppercase">
                                Group · {grp.count || 0} {itemWord}
                                {grp.count === 1 ? '' : 's'}
                              </span>
                            </div>
                            <p className="text-[10px] truncate text-slate-500 font-mono">
                              {previewStr || `Import all ${grp.name} ${itemWord}s at once`}
                            </p>
                          </div>
                        </div>

                        <span className="text-[10px] font-mono flex-shrink-0 text-teal-600">
                          Import all
                        </span>
                      </button>
                    </React.Fragment>
                  )
                }

                const file = option.file
                return (
                  <React.Fragment key={`file:${file.path}`}>
                    {isFirstFile && (
                      <div className="px-2.5 pt-1.5 pb-0.5 text-[9px] font-bold uppercase tracking-wider text-slate-400">
                        Files &amp; Folders
                      </div>
                    )}
                    <button
                      type="button"
                      onClick={() => selectMention(option)}
                      onMouseEnter={() => setSelectedIndex(idx)}
                      className={`w-full flex items-center justify-between gap-2.5 px-3 py-2 rounded-lg text-left transition cursor-pointer btn-tactile ${
                        isSelected
                          ? 'bg-cyan-50 text-cyan-950 font-medium border-l-2 border-[#0e7490]'
                          : 'hover:bg-slate-50 text-slate-700'
                      }`}
                    >
                      <div className="flex items-center gap-2.5 min-w-0">
                        {getFileIcon(file.name, file.isDirectory)}
                        <div className="min-w-0">
                          <div className="flex items-center gap-1.5">
                            <span
                              className={`text-xs font-semibold truncate ${
                                isSelected ? 'text-[#0e7490]' : 'text-slate-900'
                              }`}
                            >
                              {file.name}
                            </span>
                            {file.isDirectory && (
                              <span className="text-[9px] px-1 py-0.2 rounded font-mono bg-slate-100 text-slate-600 border border-slate-200">
                                DIR
                              </span>
                            )}
                          </div>
                          <p className="text-[10px] truncate font-mono text-slate-400">
                            {file.path}
                          </p>
                        </div>
                      </div>

                      {file.size !== undefined && !file.isDirectory && (
                        <span className="text-[10px] font-mono flex-shrink-0 text-slate-400">
                          {file.size > 1048576
                            ? `${(file.size / 1048576).toFixed(1)} MB`
                            : `${Math.round(file.size / 1024)} KB`}
                        </span>
                      )}
                    </button>
                  </React.Fragment>
                )
              })}
            </div>
          </div>
        )}

        <div
          className={`relative rounded-2xl border transition-all duration-200 ${
            isDark
              ? 'bg-[#0F141B] border-slate-700/80 shadow-[0_12px_36px_rgba(0,0,0,0.45)] focus-within:border-cyan-500/60 focus-within:ring-2 focus-within:ring-cyan-500/15'
              : 'bg-white/95 border-slate-200/90 shadow-[0_10px_30px_rgba(14,116,144,0.08)] focus-within:border-[#0e7490]/55 focus-within:ring-2 focus-within:ring-[#0e7490]/15'
          } p-2.5 sm:p-3 space-y-2`}
          ref={plusMenuRef}
        >
          {/* Upward Master Menu Popover triggered by (+) Icon */}
          {isPlusMenuOpen && (
            <div className="sam-popover-enter absolute bottom-full left-0 mb-3 w-80 max-w-[92vw] bg-white border border-slate-200 rounded-2xl shadow-2xl overflow-hidden z-50 text-slate-800 divide-y divide-slate-100" style={{ transformOrigin: 'bottom left' }}>
              <div className="px-4 py-2.5 bg-slate-50 flex items-center justify-between">
                <span className="text-[11px] font-bold text-slate-600 uppercase tracking-wider">
                  SAM Control Menu
                </span>
                <div className="flex items-center gap-1.5 text-[10px] text-slate-500 font-mono">
                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-breath" />
                  <span>Ready</span>
                </div>
              </div>

              {/* Section 1: Chats */}
              <div className="p-1.5 space-y-0.5">
                <div className="px-2.5 py-1 text-[10px] font-bold text-slate-400 uppercase tracking-wider">
                  Conversations
                </div>

                {onNewChat && (
                  <button
                    type="button"
                    onClick={() => runMenuAction(onNewChat)}
                    className="w-full flex items-center gap-2.5 px-3 py-2 rounded-xl text-xs font-medium hover:bg-cyan-50 text-slate-700 hover:text-[#0e7490] transition cursor-pointer text-left btn-tactile"
                  >
                    <MessageSquarePlus size={15} className="text-[#0e7490] flex-shrink-0" />
                    <div>
                      <div className="font-semibold leading-tight">New Chat</div>
                      <div className="text-[10px] text-slate-400">Start a fresh isolated session</div>
                    </div>
                  </button>
                )}

                {onOpenHistory && (
                  <button
                    type="button"
                    onClick={() => runMenuAction(onOpenHistory)}
                    className="w-full flex items-center gap-2.5 px-3 py-2 rounded-xl text-xs font-medium hover:bg-slate-50 text-slate-700 hover:text-[#0e7490] transition cursor-pointer text-left btn-tactile"
                  >
                    <History size={15} className="text-[#0e7490] flex-shrink-0" />
                    <div>
                      <div className="font-semibold leading-tight">Chat History &amp; Saved Chats</div>
                      <div className="text-[10px] text-slate-400">Switch threads or view logs</div>
                    </div>
                  </button>
                )}
              </div>

              {/* Section 2: Tools & System */}
              <div className="p-1.5 space-y-0.5">
                <div className="px-2.5 py-1 text-[10px] font-bold text-slate-400 uppercase tracking-wider">
                  Tools &amp; System
                </div>

                <button
                  type="button"
                  onClick={() => runMenuAction(onOpenLab || (() => window.samAPI?.openLabWindow?.()))}
                  className="w-full flex items-center gap-2.5 px-3 py-2 rounded-xl text-xs font-medium hover:bg-slate-50 text-slate-700 hover:text-[#0e7490] transition cursor-pointer text-left btn-tactile"
                >
                  <FlaskConical size={15} className="text-[#0e7490] flex-shrink-0" />
                  <div>
                    <div className="font-semibold leading-tight">Developer Laboratory</div>
                    <div className="text-[10px] text-slate-400">Workbench, tools &amp; memory</div>
                  </div>
                </button>

                <button
                  type="button"
                  onClick={() => runMenuAction(() => window.samAPI?.openAutomationsWindow?.())}
                  className="w-full flex items-center gap-2.5 px-3 py-2 rounded-xl text-xs font-medium hover:bg-slate-50 text-slate-700 hover:text-[#0e7490] transition cursor-pointer text-left btn-tactile"
                >
                  <Workflow size={15} className="text-violet-600 flex-shrink-0" />
                  <div>
                    <div className="font-semibold leading-tight">SAM Automations</div>
                    <div className="text-[10px] text-slate-400">Node workflows (samscript) &amp; Labs</div>
                  </div>
                </button>

                {onToggleLive && (
                  <button
                    type="button"
                    onClick={() => runMenuAction(onToggleLive)}
                    className={`w-full flex items-center justify-between px-3 py-2 rounded-xl text-xs font-medium transition cursor-pointer btn-tactile ${
                      isLiveMode
                        ? 'bg-cyan-50 text-[#0e7490] font-semibold'
                        : 'hover:bg-slate-50 text-slate-700 hover:text-[#0e7490]'
                    }`}
                  >
                    <div className="flex items-center gap-2.5">
                      <Mic size={15} className="text-[#0e7490] flex-shrink-0" />
                      <div className="text-left">
                        <div className="font-semibold leading-tight">Live Voice Mode</div>
                        <div className="text-[10px] text-slate-400">Real-time speech interaction</div>
                      </div>
                    </div>
                    {isLiveMode && (
                      <span className="w-2 h-2 rounded-full bg-[#0e7490] animate-breath" />
                    )}
                  </button>
                )}

                {onOpenNotepad && (
                  <button
                    type="button"
                    onClick={() => runMenuAction(onOpenNotepad)}
                    className="w-full flex items-center gap-2.5 px-3 py-2 rounded-xl text-xs font-medium hover:bg-emerald-50 text-slate-700 hover:text-emerald-700 transition cursor-pointer text-left btn-tactile"
                  >
                    <NotebookPen size={15} className="text-emerald-600 flex-shrink-0" />
                    <div>
                      <div className="font-semibold leading-tight">Live Notepad Window</div>
                      <div className="text-[10px] text-slate-400">
                        Auto-saved Markdown notes, tables &amp; graphs
                      </div>
                    </div>
                  </button>
                )}

                {onToggleWakeWord && (
                  <button
                    type="button"
                    onClick={() => runMenuAction(onToggleWakeWord)}
                    className={`w-full flex items-center justify-between px-3 py-2 rounded-xl text-xs font-medium transition cursor-pointer btn-tactile ${
                      wakeWordEnabled
                        ? 'bg-cyan-50 text-[#0e7490] font-semibold'
                        : 'hover:bg-slate-50 text-slate-700 hover:text-[#0e7490]'
                    }`}
                  >
                    <div className="flex items-center gap-2.5">
                      <Radio
                        size={15}
                        className={wakeWordEnabled ? 'text-cyan-600 flex-shrink-0' : 'text-slate-400 flex-shrink-0'}
                      />
                      <div className="text-left">
                        <div className="font-semibold leading-tight">
                          Auto Wake-Up (&quot;Wake up SAM&quot;)
                        </div>
                        <div className="text-[10px] text-slate-400">
                          {wakeWordEnabled ? 'Hands-free voice wake is ON' : 'Hands-free voice wake is OFF'}
                        </div>
                      </div>
                    </div>
                    <span
                      className={`px-1.5 py-0.5 text-[9px] font-bold rounded-md ${
                        wakeWordEnabled
                          ? 'bg-cyan-100 text-[#0e7490]'
                          : 'bg-slate-100 text-slate-500'
                      }`}
                    >
                      {wakeWordEnabled ? 'ON' : 'OFF'}
                    </span>
                  </button>
                )}

                <button
                  type="button"
                  onClick={() => runMenuAction(onOpenConfig || onOpenDrawer)}
                  className="w-full flex items-center gap-2.5 px-3 py-2 rounded-xl text-xs font-medium hover:bg-slate-50 text-slate-700 hover:text-[#0e7490] transition cursor-pointer text-left btn-tactile"
                >
                  <Cpu size={15} className="text-slate-500 flex-shrink-0" />
                  <div>
                    <div className="font-semibold leading-tight">System &amp; AI Models</div>
                    <div className="text-[10px] text-slate-400">Provider &amp; API keys</div>
                  </div>
                </button>

                {onClearChatAndMemory && (
                  <button
                    type="button"
                    onClick={() => runMenuAction(onClearChatAndMemory)}
                    className="w-full flex items-center gap-2.5 px-3 py-2 rounded-xl text-xs font-semibold text-rose-700 hover:bg-rose-50 transition cursor-pointer text-left btn-tactile"
                  >
                    <Trash2 size={15} className="text-rose-600 flex-shrink-0" />
                    <div>
                      <div className="leading-tight">Clear Chat &amp; Memory</div>
                      <div className="text-[10px] text-rose-400 font-normal">
                        Reset all chats &amp; HippoGraph
                      </div>
                    </div>
                  </button>
                )}
              </div>
            </div>
          )}

          {/* Active Timer / Alarm Neon Strip */}
          {(activeTimers.length > 0 || activeAlarms.length > 0) && (
            <div className="flex flex-wrap items-center gap-1.5 pb-1">
              {activeTimers.map((t) => {
                const goalText = (t.goal || t.label || '').trim()
                return (
                  <div
                    key={t.id}
                    title={`Timer (${t.formatted_remaining}): ${goalText}`}
                    className="flex items-center gap-1.5 px-2.5 py-1 rounded-xl bg-[#070B14] border border-cyan-400/75 shadow-[0_0_10px_rgba(34,211,238,0.3)] max-w-[240px]"
                  >
                    <Timer
                      size={11}
                      className="text-cyan-300 flex-shrink-0"
                    />
                    <span className="text-[0.6875rem] font-mono font-bold text-[#67e8f9] truncate tracking-tight">
                      {t.formatted_remaining}
                      {goalText ? ` · ${goalText}` : ''}
                    </span>
                    {onCancelTimer && (
                      <button
                        type="button"
                        onClick={() => onCancelTimer(t.id)}
                        title="Cancel timer"
                        className="text-cyan-300/75 hover:text-rose-400 transition cursor-pointer flex-shrink-0"
                      >
                        <X size={10} />
                      </button>
                    )}
                  </div>
                )
              })}

              {activeAlarms.map((a) => {
                const goalText = (a.goal || a.label || '').trim()
                return (
                  <div
                    key={a.id}
                    title={`Alarm at ${a.target_clock} (${a.formatted_remaining} left): ${goalText}`}
                    className="flex items-center gap-1.5 px-2.5 py-1 rounded-xl bg-[#090818] border border-violet-400/75 shadow-[0_0_10px_rgba(167,139,250,0.3)] max-w-[240px]"
                  >
                    <Bell
                      size={11}
                      className="text-violet-300 flex-shrink-0"
                    />
                    <span className="text-[0.6875rem] font-mono font-bold text-[#c4b5fd] truncate tracking-tight">
                      {a.target_clock}
                      {goalText ? ` · ${goalText}` : ''}
                    </span>
                    {onCancelAlarm && (
                      <button
                        type="button"
                        onClick={() => onCancelAlarm(a.id)}
                        title="Cancel alarm"
                        className="text-violet-300/75 hover:text-rose-400 transition cursor-pointer flex-shrink-0"
                      >
                        <X size={10} />
                      </button>
                    )}
                  </div>
                )
              })}
            </div>
          )}

          {/* Artifact Selection Context Chip */}
          {artifactQuote && !isLiveMode && (
            <div
              className={`flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-xl border text-xs ${
                isDark
                  ? 'bg-cyan-950/40 border-cyan-500/40 text-cyan-200'
                  : 'bg-cyan-50 border-cyan-200 text-cyan-950'
              }`}
            >
              <div className="min-w-0">
                <div className="text-[10px] font-bold uppercase tracking-wider text-cyan-500 truncate">
                  {artifactQuote.contextLabel}
                </div>
                <div className="text-[11px] truncate opacity-85">&ldquo;{artifactQuote.excerpt}&rdquo;</div>
              </div>
              {onClearArtifactQuote && (
                <button
                  type="button"
                  onClick={onClearArtifactQuote}
                  title="Remove quoted selection"
                  className="p-1 rounded hover:bg-slate-500/20 cursor-pointer flex-shrink-0"
                >
                  <X size={12} />
                </button>
              )}
            </div>
          )}

          {/* Tier 1: Auto-Growing Multi-line Prompt Field or Non-Circular Live Agent Stage */}
          {isLiveMode ? (
            <LiveTextareaOverlay onOpenConfig={onOpenConfig} />
          ) : (
            <>
            <div className="flex items-start gap-2 px-1">
              {isLoading && <span className="w-2 h-2 mt-2.5 rounded-full bg-cyan-400 animate-pulse flex-shrink-0" />}
              <textarea
                ref={inputRef}
                rows={1}
                value={input}
                onChange={handleInputChange}
                onKeyDown={handleKeyDown}
                placeholder={
                  isLoading
                    ? 'SAM is thinking & executing actions...'
                    : wakeWordListening
                    ? 'Ask SAM anything, say "Wake up SAM", or type @ / ...'
                    : 'Ask SAM anything, type @ for subagents & files, or / for automations...'
                }
                disabled={isLoading}
                className={`w-full bg-transparent text-sm leading-relaxed outline-none resize-none py-1.5 max-h-[168px] disabled:opacity-60 ${
                  isDark ? 'text-slate-100 placeholder-slate-500' : 'text-slate-800 placeholder-slate-400'
                }`}
              />
            </div>

          {/* Tier 2: Structured Responsive Action Toolbar */}
          <div
            className={`flex items-center justify-between flex-wrap gap-2 pt-2 border-t ${
              isDark ? 'border-slate-800/90' : 'border-slate-100'
            }`}
          >
            {/* Left Action Cluster */}
            <div className="flex items-center gap-1.5 flex-wrap">
              <button
                type="button"
                onClick={() => setIsPlusMenuOpen((prev) => !prev)}
                title="Open SAM Menu (New Chat, History & Tools)"
                aria-label="Open SAM Menu"
                aria-expanded={isPlusMenuOpen}
                className={`relative h-9 w-9 rounded-xl flex items-center justify-center cursor-pointer transition-all duration-200 flex-shrink-0 shadow-2xs btn-tactile ${
                  isPlusMenuOpen
                    ? 'bg-[#155e75] text-white sam-keep-white ring-2 ring-cyan-400/40'
                    : 'bg-[#0e7490] hover:bg-[#155e75] text-white sam-keep-white'
                }`}
              >
                <Plus
                  size={17}
                  className={`transition-transform duration-200 ${isPlusMenuOpen ? 'rotate-45' : ''}`}
                />
              </button>

              {onNewChat && (
                <button
                  type="button"
                  onClick={onNewChat}
                  title="New Chat"
                  className={`h-9 px-2.5 rounded-xl border text-xs font-medium flex items-center gap-1.5 cursor-pointer transition btn-tactile ${
                    isDark
                      ? 'border-slate-700/80 bg-[#181C23] hover:bg-[#262A32] text-slate-300'
                      : 'border-slate-200 bg-slate-50/80 hover:bg-slate-100 text-slate-600'
                  }`}
                >
                  <MessageSquarePlus size={14} className={isDark ? 'text-cyan-300' : 'text-[#0e7490]'} />
                  <span className="hidden sm:inline">New Chat</span>
                </button>
              )}

              {onOpenHistory && (
                <button
                  type="button"
                  onClick={onOpenHistory}
                  title="Chat History"
                  className={`h-9 px-2.5 rounded-xl border text-xs font-medium flex items-center gap-1.5 cursor-pointer transition btn-tactile ${
                    isDark
                      ? 'border-slate-700/80 bg-[#181C23] hover:bg-[#262A32] text-slate-300'
                      : 'border-slate-200 bg-slate-50/80 hover:bg-slate-100 text-slate-600'
                  }`}
                >
                  <History size={14} className={isDark ? 'text-slate-400' : 'text-slate-500'} />
                  <span className="hidden md:inline">History</span>
                </button>
              )}

              {onOpenLab && (
                <button
                  type="button"
                  onClick={onOpenLab}
                  title="Open Developer Laboratory"
                  className={`h-9 px-2.5 rounded-xl border text-xs font-medium flex items-center gap-1.5 cursor-pointer transition btn-tactile ${
                    isDark
                      ? 'border-slate-700/80 bg-[#181C23] hover:bg-[#262A32] text-slate-300'
                      : 'border-slate-200 bg-slate-50/80 hover:bg-slate-100 text-slate-600'
                  }`}
                >
                  <FlaskConical size={14} className={isDark ? 'text-indigo-300' : 'text-indigo-600'} />
                  <span className="hidden lg:inline">Lab</span>
                </button>
              )}
            </div>

            {/* Right Voice & Send Cluster */}
            <div className="flex items-center gap-1.5 flex-shrink-0">
              {onToggleWakeWord && (
                <div className="relative flex items-center" ref={wakePanelRef}>
                  <button
                    type="button"
                    onClick={onToggleWakeWord}
                    aria-pressed={wakeWordEnabled}
                    title={
                      wakeWordEnabled
                        ? 'Auto Wake-Up ("Wake up SAM") is ON — Click to turn OFF'
                        : 'Auto Wake-Up ("Wake up SAM") is OFF — Click to turn ON'
                    }
                    className={`h-9 pl-2.5 pr-2 ${onChangeWakeWordSensitivity ? 'rounded-l-xl border-r-0' : 'rounded-xl'} border flex items-center gap-1.5 cursor-pointer transition flex-shrink-0 btn-tactile text-[0.6875rem] font-semibold ${
                      wakeWordEnabled
                        ? isDark
                          ? 'bg-cyan-950/60 border-cyan-500/50 text-cyan-200 hover:bg-cyan-950'
                          : 'bg-[#061826] border-cyan-400/70 text-cyan-200 sam-keep-white hover:bg-[#092438]'
                        : isDark
                          ? 'bg-[#181C23] border-slate-700/80 text-slate-400 hover:text-slate-200'
                          : 'bg-white border-slate-200 text-slate-400 hover:text-slate-600 hover:bg-slate-50'
                    }`}
                  >
                    <Radio
                      size={13}
                      className={wakeWordEnabled && wakeWordListening ? 'text-cyan-300 animate-pulse' : 'text-slate-400'}
                    />
                    <span className="hidden sm:inline">{wakeWordEnabled ? 'Wake ON' : 'Wake OFF'}</span>
                  </button>
                  {onChangeWakeWordSensitivity && (
                    <button
                      type="button"
                      onClick={() => setIsWakePanelOpen((p) => !p)}
                      title={`Adjust Wake Voice Sensitivity (${wakeWordSensitivity}%)`}
                      className={`h-9 px-2 rounded-r-xl border flex items-center justify-center cursor-pointer transition flex-shrink-0 ${
                        wakeWordEnabled
                          ? isDark
                            ? 'bg-cyan-950/60 border-cyan-500/50 text-cyan-200 hover:bg-cyan-900/70'
                            : 'bg-[#061826] border-cyan-400/70 text-cyan-200 sam-keep-white hover:bg-[#092438]'
                          : isDark
                            ? 'bg-[#181C23] border-slate-700/80 text-slate-400 hover:text-slate-200'
                            : 'bg-white border-slate-200 text-slate-500 hover:bg-slate-50'
                      }`}
                    >
                      <SlidersHorizontal size={12} />
                    </button>
                  )}

                  {isWakePanelOpen && onChangeWakeWordSensitivity && (
                    <div
                      className={`absolute bottom-full right-0 mb-2 w-72 rounded-2xl border p-3.5 shadow-xl z-50 space-y-3 ${
                        isDark
                          ? 'bg-[#151A24] border-slate-700 text-slate-100'
                          : 'bg-white border-slate-200 text-slate-800'
                      }`}
                    >
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-bold flex items-center gap-1.5">
                          <Radio size={13} className={wakeWordEnabled ? 'text-cyan-400' : 'text-slate-400'} />
                          Wake-Up Voice Sensitivity
                        </span>
                        <span className="text-[11px] font-mono font-bold text-cyan-500">
                          {wakeWordSensitivity}%
                        </span>
                      </div>

                      <div className="space-y-1.5">
                        <input
                          type="range"
                          min={0}
                          max={100}
                          step={5}
                          value={wakeWordSensitivity}
                          onChange={(e) => onChangeWakeWordSensitivity(Number(e.target.value))}
                          className="w-full accent-cyan-500 cursor-pointer"
                        />
                        <div className="flex justify-between text-[10px] opacity-65">
                          <span>Low (Noisy Room)</span>
                          <span>High (Soft Voice)</span>
                        </div>
                      </div>

                      <div className="space-y-1">
                        <div className="flex items-center justify-between text-[10px]">
                          <span className="opacity-75">Live Mic Input</span>
                          <span className="font-mono opacity-80">
                            {wakeWordListening ? `Active (${wakeWordMode})` : wakeWordMode}
                          </span>
                        </div>
                        <div
                          className={`h-1.5 w-full rounded-full overflow-hidden ${
                            isDark ? 'bg-slate-800' : 'bg-slate-200'
                          }`}
                        >
                          <div
                            className="h-full bg-gradient-to-r from-cyan-500 to-emerald-400 transition-all duration-100"
                            style={{ width: `${Math.min(100, Math.max(0, wakeWordMicLevel))}%` }}
                          />
                        </div>
                      </div>

                      {wakeWordError && (
                        <div className="text-[10px] text-rose-400 bg-rose-950/30 border border-rose-500/30 rounded-lg px-2 py-1">
                          {wakeWordError}
                        </div>
                      )}
                      {wakeWordLastTranscript && (
                        <div className="text-[10px] opacity-75 truncate" title={wakeWordLastTranscript}>
                          Last heard: &ldquo;{wakeWordLastTranscript}&rdquo;
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}

              <button
                type="button"
                onClick={() => onToggleLive?.()}
                className={`relative h-9 px-2.5 rounded-xl border flex items-center justify-center gap-1.5 cursor-pointer transition flex-shrink-0 btn-tactile text-xs font-medium ${
                  isLiveMode
                    ? 'bg-gradient-to-br from-[#06b6d4] to-[#0e7490] border-cyan-300 text-white sam-keep-white ring-2 ring-cyan-400/40 shadow-[0_0_14px_rgba(34,211,238,0.45)]'
                    : isDark
                      ? 'bg-[#181C23] border-slate-700/80 text-slate-200 hover:bg-[#262A32] hover:border-cyan-500/40'
                      : 'bg-white border-slate-200 text-slate-700 hover:border-slate-300 hover:bg-slate-50'
                }`}
                title={
                  isLiveMode
                    ? 'Live Voice Active — Click to end'
                    : wakeWordListening
                    ? `Live Voice Mode (Wake Word listening via ${wakeWordMode}: say "Wake up SAM" or click)`
                    : 'Live Voice Mode (Gemini 3.8 Live)'
                }
              >
                {isLiveMode || wakeWordListening ? <AudioLines size={15} className="text-cyan-400" /> : <Mic size={15} />}
                <span className="hidden md:inline text-[0.75rem]">Voice</span>
                {!isLiveMode && wakeWordListening && (
                  <span
                    className="absolute -top-0.5 -right-0.5 w-2.5 h-2.5 rounded-full bg-cyan-400 ring-2 ring-white animate-pulse"
                    title='Say "Wake up SAM" to start Live Voice'
                  />
                )}
              </button>

              {isLoading ? (
                <button
                  type="button"
                  onClick={onStop}
                  title="Immediately stop and halt SAM's execution (Hard Stop)"
                  className="px-3.5 h-9 rounded-xl bg-rose-600/15 text-rose-500 border border-rose-500/35 hover:bg-rose-600/25 font-semibold text-xs flex items-center gap-1.5 cursor-pointer shadow-xs transition btn-tactile flex-shrink-0"
                >
                  <Square size={12} className="fill-current" />
                  <span>Stop</span>
                </button>
              ) : (
                <button
                  type="button"
                  onClick={handleSend}
                  disabled={isSendDisabled}
                  title="Send message (Enter)"
                  className={`h-9 px-3.5 rounded-xl bg-[#0e7490] hover:bg-[#155e75] active:bg-[#164e63] text-white sam-keep-white font-semibold text-xs flex items-center justify-center gap-1.5 transition flex-shrink-0 shadow-xs btn-tactile ${
                    isSendDisabled ? 'opacity-40 cursor-not-allowed' : 'cursor-pointer'
                  }`}
                >
                  <ArrowUp size={15} />
                  <span className="hidden xs:inline sm:inline">Send</span>
                </button>
              )}
            </div>
          </div>
            </>
          )}
        </div>
      </div>
    </div>
  )
}

export default InputBar
