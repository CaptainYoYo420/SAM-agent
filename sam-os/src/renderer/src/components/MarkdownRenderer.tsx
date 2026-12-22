import React, { useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Copy, Check, Terminal } from 'lucide-react'
import { cleanMessageText } from '../utils/cleanMessage'

interface MarkdownRendererProps {
  content: string
  className?: string
  variant?: 'light' | 'dark'
}

export const MarkdownRenderer: React.FC<MarkdownRendererProps> = ({
  content,
  className = '',
  variant = 'light',
}) => {
  const isDark = variant === 'dark'
  const [copiedCodeId, setCopiedCodeId] = useState<string | null>(null)
  const cleanContent = cleanMessageText(content)

  const handleCopy = (codeText: string, id: string) => {
    navigator.clipboard.writeText(codeText)
    setCopiedCodeId(id)
    setTimeout(() => setCopiedCodeId(null), 2000)
  }

  return (
    <div
      className={`prose max-w-none text-sm leading-relaxed ${
        isDark ? 'prose-invert text-slate-200' : 'prose-purple text-slate-800'
      } ${className}`}
    >
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          h1: ({ children }) => (
            <h1
              className={`text-lg font-bold mt-3 mb-1.5 pb-1 border-b flex items-center gap-1.5 ${
                isDark ? 'text-cyan-200 border-slate-700' : 'text-purple-950 border-purple-100'
              }`}
            >
              {children}
            </h1>
          ),
          h2: ({ children }) => (
            <h2
              className={`text-base font-bold mt-2.5 mb-1 flex items-center gap-1.5 ${
                isDark ? 'text-cyan-300' : 'text-purple-900'
              }`}
            >
              {children}
            </h2>
          ),
          h3: ({ children }) => (
            <h3
              className={`text-sm font-semibold mt-2 mb-0.5 ${
                isDark ? 'text-indigo-200' : 'text-purple-800'
              }`}
            >
              {children}
            </h3>
          ),
          h4: ({ children }) => (
            <h4
              className={`text-xs font-semibold uppercase tracking-wide mt-1.5 mb-0.5 font-mono ${
                isDark ? 'text-indigo-300' : 'text-purple-700'
              }`}
            >
              {children}
            </h4>
          ),
          p: ({ children }) => (
            <p className={`my-1.5 leading-relaxed ${isDark ? 'text-slate-200' : 'text-slate-800'}`}>
              {children}
            </p>
          ),
          strong: ({ children }) => (
            <strong className={`font-bold ${isDark ? 'text-white' : 'text-slate-900'}`}>
              {children}
            </strong>
          ),
          em: ({ children }) => (
            <em className={`italic ${isDark ? 'text-slate-300' : 'text-slate-700'}`}>{children}</em>
          ),
          ul: ({ children }) => (
            <ul
              className={`list-disc list-outside pl-5 my-1.5 space-y-0.5 ${
                isDark ? 'text-slate-200' : 'text-slate-800'
              }`}
            >
              {children}
            </ul>
          ),
          ol: ({ children }) => (
            <ol
              className={`list-decimal list-outside pl-5 my-1.5 space-y-0.5 font-medium ${
                isDark ? 'text-slate-200' : 'text-slate-800'
              }`}
            >
              {children}
            </ol>
          ),
          li: ({ children }) => (
            <li className="leading-relaxed">{children}</li>
          ),
          blockquote: ({ children }) => (
            <blockquote
              className={`border-l-4 pl-3 py-1.5 my-2 rounded-r-lg italic text-xs ${
                isDark
                  ? 'border-cyan-500 bg-cyan-950/30 text-cyan-100'
                  : 'border-purple-400 bg-purple-50/60 text-purple-900'
              }`}
            >
              {children}
            </blockquote>
          ),
          table: ({ children }) => (
            <div
              className={`overflow-x-auto my-3 rounded-lg border shadow-2xs ${
                isDark ? 'border-slate-700' : 'border-purple-200'
              }`}
            >
              <table
                className={`min-w-full divide-y text-xs text-left ${
                  isDark ? 'divide-slate-700' : 'divide-purple-200'
                }`}
              >
                {children}
              </table>
            </div>
          ),
          thead: ({ children }) => (
            <thead
              className={`font-bold tracking-wide ${
                isDark ? 'bg-slate-800/90 text-cyan-200' : 'bg-purple-100/80 text-purple-950'
              }`}
            >
              {children}
            </thead>
          ),
          tbody: ({ children }) => (
            <tbody
              className={`divide-y ${
                isDark ? 'divide-slate-800 bg-slate-900/70' : 'divide-purple-100 bg-white'
              }`}
            >
              {children}
            </tbody>
          ),
          tr: ({ children }) => (
            <tr
              className={`transition-colors ${
                isDark ? 'hover:bg-slate-800/60' : 'hover:bg-purple-50/50'
              }`}
            >
              {children}
            </tr>
          ),
          th: ({ children }) => (
            <th className={`px-3 py-2 text-xs font-bold ${isDark ? 'text-cyan-200' : 'text-purple-900'}`}>
              {children}
            </th>
          ),
          td: ({ children }) => (
            <td className={`px-3 py-2 text-xs align-top ${isDark ? 'text-slate-300' : 'text-slate-700'}`}>
              {children}
            </td>
          ),
          hr: () => (
            <hr className={`my-3 ${isDark ? 'border-slate-800' : 'border-purple-100'}`} />
          ),
          a: ({ href, children }) => {
            const lowerHref = (href || '').toLowerCase()
            const isLocalPath =
              href &&
              (href.startsWith('file://') ||
                href.startsWith('/home/') ||
                href.startsWith('/tmp/') ||
                href.startsWith('~') ||
                /\.(pdf|xlsx|xls|csv|docx|pptx|mp4|webm|mp3|wav|png|jpe?g|webp|html?|py|tsx?|jsx?|json|md)$/i.test(
                  lowerHref
                ))

            const handleClick = (e: React.MouseEvent) => {
              if (isLocalPath && href) {
                e.preventDefault()
                let cleanPath = href.trim()
                if (cleanPath.startsWith('file://')) {
                  cleanPath = cleanPath.slice(7)
                }
                if (
                  /\.(pdf|xlsx|xls|csv|docx|pptx|mp4|webm|mov|mp3|wav|ogg|png|jpe?g|webp|svg|html?|py|tsx?|jsx?|json|md|txt)$/i.test(
                    cleanPath
                  )
                ) {
                  window.dispatchEvent(new CustomEvent('sam:open-artifact', { detail: { path: cleanPath } }))
                } else {
                  window.samAPI?.openPath?.(cleanPath)
                }
              }
            }

            return (
              <a
                href={href}
                onClick={handleClick}
                target="_blank"
                rel="noopener noreferrer"
                className={`underline font-medium inline-flex items-center gap-1 cursor-pointer ${
                  isDark ? 'text-cyan-400 hover:text-cyan-300' : 'text-purple-600 hover:text-purple-800'
                }`}
              >
                {children}
              </a>
            )
          },
          code({ inline, className: codeClass, children, ...props }: any) {
            const rawCode = String(children).replace(/\n$/, '')
            const isMultiline = rawCode.includes('\n') || (codeClass && codeClass.startsWith('language-'))

            if (inline || !isMultiline) {
              return (
                <code
                  className={`font-mono text-[11px] px-1.5 py-0.5 rounded border font-semibold ${
                    isDark
                      ? 'bg-slate-800/90 text-cyan-300 border-slate-700'
                      : 'bg-purple-50 text-purple-700 border-purple-200/60'
                  }`}
                  {...props}
                >
                  {children}
                </code>
              )
            }

            const langMatch = /language-(\w+)/.exec(codeClass || '')
            const language = langMatch ? langMatch[1] : 'code'
            const codeId = `code-${rawCode.slice(0, 16)}-${rawCode.length}`

            return (
              <div className="my-2.5 rounded-lg overflow-hidden border border-slate-700/80 bg-slate-900 shadow-xs">
                <div className="flex items-center justify-between px-3 py-1.5 bg-slate-800/90 border-b border-slate-700 text-slate-300 text-[10px] font-mono">
                  <span className="flex items-center gap-1.5 text-cyan-300 font-semibold uppercase">
                    <Terminal size={11} />
                    <span>{language}</span>
                  </span>
                  <button
                    onClick={() => handleCopy(rawCode, codeId)}
                    className="flex items-center gap-1 px-1.5 py-0.5 rounded bg-slate-700 hover:bg-slate-600 text-slate-200 transition cursor-pointer text-[10px]"
                    title="Copy code"
                  >
                    {copiedCodeId === codeId ? (
                      <>
                        <Check size={11} className="text-emerald-400" />
                        <span className="text-emerald-400 font-semibold">Copied</span>
                      </>
                    ) : (
                      <>
                        <Copy size={11} />
                        <span>Copy</span>
                      </>
                    )}
                  </button>
                </div>
                <pre className="p-3 overflow-x-auto text-xs leading-relaxed text-slate-100 font-mono">
                  <code>{children}</code>
                </pre>
              </div>
            )
          },
        }}
      >
        {cleanContent}
      </ReactMarkdown>
    </div>
  )
}

export default MarkdownRenderer
