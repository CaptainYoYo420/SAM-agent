/**
 * Utility to strip raw system syntax wrappers like:
 * - user_message {"..."}
 * - user_message: "..."
 * - user {"..."}
 * - user {configuration and root cause analysis complete}
 *
 * Ensures the user sees completely clean, natural text with no internal system syntax,
 * and unescapes literal \n, \r\n, \t, and escaped quotes into properly formatted Markdown.
 */
export function cleanMessageText(text: string): string {
  if (!text) return ''
  let cleaned = text.trim()

  // Match leading user_message {...} or user {...}
  const match = cleaned.match(
    /^(?:user_message|user_massge|user_massege|user)\s*\{\s*["']?([\s\S]*?)["']?\s*\}([\s\S]*)$/i
  )
  if (match) {
    let header = match[1].trim()
    if (header.endsWith('"') || header.endsWith("'")) {
      header = header.slice(0, -1).trim()
    }
    let rest = match[2].trim().replace(/^(?:---\s*|\*\*\*\s*)+/, '').trim()

    const isInternal = /^(config|system|internal|root cause analysis complete|completed task)/i.test(header)
    if (!rest) {
      cleaned = header
    } else if (isInternal) {
      cleaned = rest
    } else if (rest.toLowerCase().includes(header.toLowerCase().slice(0, 40))) {
      cleaned = rest
    } else {
      cleaned = `${header}\n\n${rest}`
    }
  } else {
    // Also strip user_message: prefix if present
    cleaned = cleaned.replace(/^(?:user_message|user_massge|user_massege|user)\s*:\s*/i, '').trim()
    if ((cleaned.startsWith('"') && cleaned.endsWith('"')) || (cleaned.startsWith("'") && cleaned.endsWith("'"))) {
      cleaned = cleaned.slice(1, -1).trim()
    }
  }

  // Convert literal escaped newlines and tabs from JSON string payloads into real characters
  if (cleaned.includes('\\n') || cleaned.includes('\\r\\n') || cleaned.includes('\\t')) {
    cleaned = cleaned
      .replace(/\\r\\n/g, '\n')
      .replace(/\\n/g, '\n')
      .replace(/\\t/g, '\t')
  }

  // Unescape escaped quotes (e.g. \" -> ")
  if (cleaned.includes('\\"')) {
    cleaned = cleaned.replace(/\\"/g, '"')
  }

  return cleaned.trim()
}
