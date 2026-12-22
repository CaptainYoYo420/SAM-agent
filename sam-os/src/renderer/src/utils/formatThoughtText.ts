/**
 * Format raw tool execution strings, command previews, and file paths into clean
 * human-readable action/thought descriptions without noisy special characters.
 *
 * Example:
 *   `execute read_file "/home/example/example.png"`
 *   -> `read file home example example.png`
 */
export function formatThoughtText(raw: string | null | undefined): string {
  let s = String(raw || '').trim()
  if (!s) return ''

  // Collapse duplicated "tool_name: tool_name [...]" prefixes emitted by orchestrator
  const dupPrefix = s.match(/^([a-zA-Z0-9_-]+):\s*\1(?:\s|\[|\(|$)/i)
  if (dupPrefix) {
    s = s.slice(dupPrefix[1].length + 1).trim()
  }

  // Strip leading noisy verbs like "execute ", "executing ", "calling tool ", "running command "
  // when followed by a command/path/tool call
  s = s.replace(/^(?:execute|executing|calling\s+tool|running\s+command|tool\s+call)\s*[:\-]?\s+(?=[a-zA-Z0-9_@./~"'`\[])/i, '')

  // Replace underscores with spaces in tool/file identifiers
  s = s.replace(/_/g, ' ')

  // Replace slashes, quotes, brackets, braces, colons, semicolons, parens, equals, pipes, @, backticks with spaces
  s = s.replace(/[\/\\"'`[\]{}():;=|<>~^@$#*,]+/g, ' ')

  // Clean stray standalone dots while keeping filename extensions (example.png) and ellipses (...)
  s = s.replace(/(^|\s)\.(?=\s|$)/g, '$1')
  s = s.replace(/\s+\.(?=[a-zA-Z0-9])/g, ' ')

  // Normalize whitespace
  s = s.replace(/\s{2,}/g, ' ').trim()

  return s
}
