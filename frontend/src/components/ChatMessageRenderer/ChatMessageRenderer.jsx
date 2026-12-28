import { useMemo, useState } from 'react'
import './ChatMessageRenderer.css'

function cleanMermaidLabel(raw) {
  if (!raw) return ''
  return String(raw)
    .replace(/<br\s*\/?>/gi, '\n')
    .replace(/<\/?[^>]+(>|$)/g, '')
    .replace(/^["'`]+|["'`]+$/g, '')
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/\s*\*\*\s*/g, '')
    .trim()
}

function parseNodeToken(token, nodeMap) {
  const trimmed = token.trim()
  if (!trimmed) return null

  // Match patterns: A["label"], A[label], A(label), A((label)), A{label}, or plain ID
  const shapeMatch = trimmed.match(
    /^([A-Za-z0-9_.-]+)\s*(?:\(\(([\s\S]*?)\)\)|\[([\s\S]*?)\]|\(([\s\S]*?)\)|\{([\s\S]*?)\})$/,
  )
  if (shapeMatch) {
    const id = shapeMatch[1]
    const rawLabel =
      shapeMatch[2] ?? shapeMatch[3] ?? shapeMatch[4] ?? shapeMatch[5] ?? id
    const label = cleanMermaidLabel(rawLabel) || id
    nodeMap.set(id, { id, label })
    return id
  }

  const plainMatch = trimmed.match(/^([A-Za-z0-9_.-]+)$/)
  if (plainMatch) {
    const id = plainMatch[1]
    if (!nodeMap.has(id)) {
      nodeMap.set(id, { id, label: id })
    }
    return id
  }

  return null
}

function parseMermaidDiagram(source) {
  const lines = String(source || '')
    .replace(/\r\n/g, '\n')
    .split('\n')
    .map((l) => l.trimEnd())
    .filter((l) => l.trim() && !l.trim().startsWith('%%'))

  if (lines.length === 0) return null

  const first = lines[0].trim().toLowerCase()
  const isMindmap = first.startsWith('mindmap')
  const direction = /\b(lr|rl)\b/i.test(first) ? 'LR' : 'TD'

  const nodeMap = new Map()
  const edges = []

  if (isMindmap) {
    const stack = []
    lines.slice(1).forEach((line, idx) => {
      const indent = line.length - line.trimStart().length
      const label = cleanMermaidLabel(
        line.trim().replace(/^root\(\((.*)\)\)$/, '$1').replace(/^["'[(]+|["'\])]+$/g, ''),
      )
      if (!label) return
      const id = `mm_${idx}`
      nodeMap.set(id, { id, label })
      while (stack.length > 0 && stack[stack.length - 1].indent >= indent) {
        stack.pop()
      }
      if (stack.length > 0) {
        edges.push({ from: stack[stack.length - 1].id, to: id, label: '' })
      }
      stack.push({ indent, id })
    })
    return nodeMap.size > 0
      ? { direction: 'TD', nodes: Array.from(nodeMap.values()), edges }
      : null
  }

  const startIdx = /^(graph|flowchart)\b/i.test(first) ? 1 : 0
  const arrowRegex =
    /\s*(?:-->|-\.->|==>|--+>|---|\u2192|\u21d2|\u27f6)\s*(?:\|([^|]+)\|)?\s*/

  for (const rawLine of lines.slice(startIdx)) {
    const line = rawLine.trim().replace(/;+$/, '')
    if (
      !line ||
      /^(subgraph|end|classDef|class|style|linkStyle|click)\b/i.test(line)
    ) {
      continue
    }

    // Handle edge-labeled syntax `-- text -->`
    const normalized = line.replace(
      /\s+--\s+([^-\n]+?)\s+-->\s+/g,
      ' -->|$1| ',
    )

    // Split chained edges like A --> B --> C cleanly
    const segments = []
    let rest = normalized
    while (rest.length > 0) {
      const m = arrowRegex.exec(rest)
      if (!m) {
        segments.push({ token: rest, edgeLabelAfter: null })
        break
      }
      const left = rest.slice(0, m.index).trim()
      segments.push({ token: left, edgeLabelAfter: (m[1] || '').trim() })
      rest = rest.slice(m.index + m[0].length).trim()
    }

    if (segments.length === 1) {
      parseNodeToken(segments[0].token, nodeMap)
      continue
    }

    for (let i = 0; i < segments.length - 1; i++) {
      const fromId = parseNodeToken(segments[i].token, nodeMap)
      const toId = parseNodeToken(segments[i + 1].token, nodeMap)
      if (fromId && toId) {
        edges.push({
          from: fromId,
          to: toId,
          label: cleanMermaidLabel(segments[i].edgeLabelAfter || ''),
        })
      }
    }
  }

  const nodes = Array.from(nodeMap.values())
  if (nodes.length === 0 || edges.length === 0) {
    return null
  }
  return { direction, nodes, edges }
}

function wrapSvgLines(text, maxChars = 24, maxLines = 3) {
  const parts = String(text || '').split('\n')
  const out = []
  for (const part of parts) {
    const words = part.trim().split(/\s+/).filter(Boolean)
    let current = ''
    for (const word of words) {
      const candidate = current ? `${current} ${word}` : word
      if (candidate.length <= maxChars) {
        current = candidate
      } else {
        if (current) out.push(current)
        current = word.length > maxChars ? `${word.slice(0, maxChars - 1)}…` : word
      }
    }
    if (current) out.push(current)
  }
  if (out.length > maxLines) {
    const trimmed = out.slice(0, maxLines)
    trimmed[maxLines - 1] = `${trimmed[maxLines - 1].slice(0, maxChars - 1)}…`
    return trimmed
  }
  return out.length > 0 ? out : ['']
}

function layoutDiagram(parsed) {
  const { direction, nodes, edges } = parsed
  const inDegree = new Map(nodes.map((n) => [n.id, 0]))
  const adj = new Map(nodes.map((n) => [n.id, []]))

  for (const edge of edges) {
    adj.get(edge.from)?.push(edge.to)
    inDegree.set(edge.to, (inDegree.get(edge.to) || 0) + 1)
  }

  const roots = nodes.filter((n) => (inDegree.get(n.id) || 0) === 0).map((n) => n.id)
  const queue = roots.length > 0 ? [...roots] : [nodes[0].id]
  const levelMap = new Map(queue.map((id) => [id, 0]))

  let head = 0
  while (head < queue.length) {
    const curr = queue[head++]
    const currLvl = levelMap.get(curr) || 0
    for (const nxt of adj.get(curr) || []) {
      const proposed = currLvl + 1
      if (!levelMap.has(nxt) || (levelMap.get(nxt) < proposed && proposed < nodes.length)) {
        levelMap.set(nxt, proposed)
        queue.push(nxt)
      }
    }
  }

  // Ensure any disconnected nodes still get placed
  nodes.forEach((n) => {
    if (!levelMap.has(n.id)) levelMap.set(n.id, 0)
  })

  const layers = new Map()
  for (const node of nodes) {
    const lvl = levelMap.get(node.id) || 0
    if (!layers.has(lvl)) layers.set(lvl, [])
    const lines = wrapSvgLines(node.label, direction === 'LR' ? 20 : 22, 3)
    const boxW = Math.max(
      146,
      Math.min(230, Math.max(...lines.map((l) => l.length)) * 7.6 + 28),
    )
    const boxH = 24 + lines.length * 17
    layers.get(lvl).push({ ...node, lines, w: boxW, h: boxH, level: lvl })
  }

  const sortedLevels = Array.from(layers.keys()).sort((a, b) => a - b)
  const gapX = 24
  const gapY = 48
  const pad = 24
  const positioned = new Map()

  if (direction === 'LR') {
    const colWidths = sortedLevels.map((lvl) =>
      Math.max(...layers.get(lvl).map((n) => n.w)),
    )
    const colHeights = sortedLevels.map((lvl) => {
      const arr = layers.get(lvl)
      return arr.reduce((acc, n) => acc + n.h, 0) + Math.max(0, arr.length - 1) * gapX
    })
    const maxColH = Math.max(...colHeights, 120)
    let curX = pad
    sortedLevels.forEach((lvl, idx) => {
      const arr = layers.get(lvl)
      let curY = pad + (maxColH - colHeights[idx]) / 2
      for (const n of arr) {
        positioned.set(n.id, {
          ...n,
          x: curX + (colWidths[idx] - n.w) / 2,
          y: curY,
        })
        curY += n.h + gapX
      }
      curX += colWidths[idx] + gapY
    })
    const width = curX - gapY + pad
    const height = maxColH + pad * 2
    return { width, height, positioned, edges, direction }
  }

  const rowWidths = sortedLevels.map((lvl) => {
    const arr = layers.get(lvl)
    return arr.reduce((acc, n) => acc + n.w, 0) + Math.max(0, arr.length - 1) * gapX
  })
  const rowHeights = sortedLevels.map((lvl) =>
    Math.max(...layers.get(lvl).map((n) => n.h)),
  )
  const maxRowW = Math.max(...rowWidths, 240)
  let curY = pad

  sortedLevels.forEach((lvl, idx) => {
    const arr = layers.get(lvl)
    let curX = pad + (maxRowW - rowWidths[idx]) / 2
    for (const n of arr) {
      positioned.set(n.id, {
        ...n,
        x: curX,
        y: curY + (rowHeights[idx] - n.h) / 2,
      })
      curX += n.w + gapX
    }
    curY += rowHeights[idx] + gapY
  })

  const width = maxRowW + pad * 2
  const height = curY - gapY + pad
  return { width, height, positioned, edges, direction }
}

function MermaidDiagramPreview({ code, isPending }) {
  const [showCode, setShowCode] = useState(false)
  const [copied, setCopied] = useState(false)

  const parsed = useMemo(() => parseMermaidDiagram(code), [code])
  const layout = useMemo(() => (parsed ? layoutDiagram(parsed) : null), [parsed])

  const handleCopy = () => {
    navigator.clipboard?.writeText(code).then(() => {
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    }).catch(() => {})
  }

  if (isPending && !layout) {
    return (
      <div className="cmr-diagram-card cmr-diagram-loading">
        <div className="cmr-diagram-header">
          <span className="cmr-diagram-title">Visual Diagram Preview</span>
          <span className="cmr-diagram-pill">Generating...</span>
        </div>
        <div className="cmr-diagram-shimmer">
          Building interactive visual diagram from lecture concepts...
        </div>
      </div>
    )
  }

  if (!layout) {
    return (
      <div className="cmr-code-card">
        <div className="cmr-code-header">
          <span>Diagram Specification</span>
          <button type="button" className="cmr-mini-btn" onClick={handleCopy}>
            {copied ? 'Copied' : 'Copy'}
          </button>
        </div>
        <pre className="cmr-pre">
          <code>{code}</code>
        </pre>
      </div>
    )
  }

  const markerId = `arrow-${Math.abs(code.length * 31 + layout.positioned.size)}`
  const allNodes = Array.from(layout.positioned.values())

  return (
    <div className="cmr-diagram-card">
      <div className="cmr-diagram-header">
        <span className="cmr-diagram-title">Visual Diagram Preview</span>
        <div className="cmr-diagram-actions">
          <button
            type="button"
            className={`cmr-mini-btn ${!showCode ? 'active' : ''}`}
            onClick={() => setShowCode(false)}
          >
            Preview
          </button>
          <button
            type="button"
            className={`cmr-mini-btn ${showCode ? 'active' : ''}`}
            onClick={() => setShowCode(true)}
          >
            Code
          </button>
          <button type="button" className="cmr-mini-btn" onClick={handleCopy}>
            {copied ? 'Copied' : 'Copy'}
          </button>
        </div>
      </div>

      {showCode ? (
        <pre className="cmr-pre cmr-pre-inset">
          <code>{code}</code>
        </pre>
      ) : (
        <div className="cmr-diagram-canvas">
          <svg
            viewBox={`0 0 ${layout.width} ${layout.height}`}
            className="cmr-diagram-svg"
            role="img"
            aria-label="Visual concept flowchart diagram"
          >
            <defs>
              <marker
                id={markerId}
                markerWidth="8"
                markerHeight="8"
                refX="7"
                refY="4"
                orient="auto"
              >
                <path d="M0,1 L7,4 L0,7 Z" fill="#00A8CC" />
              </marker>
            </defs>

            {layout.edges.map((edge, idx) => {
              const from = layout.positioned.get(edge.from)
              const to = layout.positioned.get(edge.to)
              if (!from || !to) return null

              let pathD = ''
              let midX = 0
              let midY = 0
              if (layout.direction === 'LR') {
                const x1 = from.x + from.w
                const y1 = from.y + from.h / 2
                const x2 = to.x
                const y2 = to.y + to.h / 2
                const cx = (x1 + x2) / 2
                pathD = `M ${x1} ${y1} C ${cx} ${y1}, ${cx} ${y2}, ${x2 - 2} ${y2}`
                midX = cx
                midY = (y1 + y2) / 2
              } else {
                const x1 = from.x + from.w / 2
                const y1 = from.y + from.h
                const x2 = to.x + to.w / 2
                const y2 = to.y
                const cy = (y1 + y2) / 2
                pathD = `M ${x1} ${y1} C ${x1} ${cy}, ${x2} ${cy}, ${x2} ${y2 - 2}`
                midX = (x1 + x2) / 2
                midY = cy
              }

              return (
                <g key={`${edge.from}-${edge.to}-${idx}`}>
                  <path
                    d={pathD}
                    fill="none"
                    stroke="#00A8CC"
                    strokeWidth="2"
                    markerEnd={`url(#${markerId})`}
                  />
                  {edge.label && (
                    <g>
                      <rect
                        x={midX - Math.min(60, edge.label.length * 3.5 + 8)}
                        y={midY - 10}
                        width={Math.min(120, edge.label.length * 7 + 16)}
                        height="18"
                        rx="6"
                        fill="#FFFFFF"
                        stroke="#CBD5E1"
                      />
                      <text
                        x={midX}
                        y={midY + 3}
                        textAnchor="middle"
                        fontSize="10.5"
                        fontWeight="600"
                        fill="#334155"
                      >
                        {edge.label.slice(0, 18)}
                      </text>
                    </g>
                  )}
                </g>
              )
            })}

            {allNodes.map((node) => {
              const isRoot = node.level === 0
              const fill = isRoot ? '#0D1B2A' : '#FFFFFF'
              const stroke = isRoot ? '#00E0FF' : '#CBD5E1'
              const textFill = isRoot ? '#FFFFFF' : '#0D1B2A'
              const startY = node.y + (node.h - node.lines.length * 16) / 2 + 12

              return (
                <g key={node.id}>
                  <rect
                    x={node.x}
                    y={node.y}
                    width={node.w}
                    height={node.h}
                    rx="10"
                    fill={fill}
                    stroke={stroke}
                    strokeWidth={isRoot ? '2.2' : '1.5'}
                  />
                  {node.lines.map((line, lIdx) => (
                    <text
                      key={lIdx}
                      x={node.x + node.w / 2}
                      y={startY + lIdx * 16}
                      textAnchor="middle"
                      fontSize="12"
                      fontWeight={isRoot || lIdx === 0 ? '600' : '500'}
                      fill={textFill}
                    >
                      {line}
                    </text>
                  ))}
                </g>
              )
            })}
          </svg>
        </div>
      )}
    </div>
  )
}

function CodeBlock({ language, code }) {
  const [copied, setCopied] = useState(false)
  const handleCopy = () => {
    navigator.clipboard?.writeText(code).then(() => {
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    }).catch(() => {})
  }
  return (
    <div className="cmr-code-card">
      <div className="cmr-code-header">
        <span>{language || 'code'}</span>
        <button type="button" className="cmr-mini-btn" onClick={handleCopy}>
          {copied ? 'Copied' : 'Copy'}
        </button>
      </div>
      <pre className="cmr-pre">
        <code>{code}</code>
      </pre>
    </div>
  )
}

function parseTimestampString(str) {
  const parts = String(str || '').trim().split(':')
  if (parts.length === 2) {
    return Number(parts[0]) * 60 + Number(parts[1])
  }
  if (parts.length === 3) {
    return Number(parts[0]) * 3600 + Number(parts[1]) * 60 + Number(parts[2])
  }
  return null
}

function renderInlineFormatted(text, onJumpToTimestamp) {
  if (!text) return null
  // Clean unmatched stray markdown asterisks cleanly so stars never leak between text
  const cleaned = String(text)
    .replace(/\*\*(.+?)\*\*/g, '\uE000B\uE001$1\uE000/B\uE001')
    .replace(/__(.+?)__/g, '\uE000B\uE001$1\uE000/B\uE001')
    .replace(/`([^`]+)`/g, '\uE000C\uE001$1\uE000/C\uE001')
    .replace(/(^|\s)\*([^\s*][^*]*?)\*(?=\s|[.,;:!?)]|$)/g, '$1$2')
    .replace(/\*/g, '')

  const tokenRegex =
    /(\uE000B\uE001[\s\S]*?\uE000\/B\uE001|\uE000C\uE001[\s\S]*?\uE000\/C\uE001|\[\d{1,2}:\d{2}(?::\d{2})?(?:\s*-\s*\d{1,2}:\d{2}(?::\d{2})?)?\])/g

  const parts = cleaned.split(tokenRegex)
  return parts.map((part, idx) => {
    if (!part) return null
    if (part.startsWith('\uE000B\uE001') && part.endsWith('\uE000/B\uE001')) {
      const inner = part.slice(3, -4)
      return <strong key={idx}>{inner}</strong>
    }
    if (part.startsWith('\uE000C\uE001') && part.endsWith('\uE000/C\uE001')) {
      const inner = part.slice(3, -4)
      return (
        <code key={idx} className="cmr-inline-code">
          {inner}
        </code>
      )
    }
    if (part.startsWith('[') && part.endsWith(']')) {
      const tsMatch = part.match(/^\[(\d{1,2}:\d{2}(?::\d{2})?)/)
      if (tsMatch && onJumpToTimestamp) {
        const secs = parseTimestampString(tsMatch[1])
        if (secs != null && !Number.isNaN(secs)) {
          return (
            <button
              key={idx}
              type="button"
              className="cmr-ts-pill"
              onClick={() => onJumpToTimestamp(secs)}
              title="Jump to this timestamp in the lecture player"
            >
              {part}
            </button>
          )
        }
      }
      return (
        <span key={idx} className="cmr-ts-static">
          {part}
        </span>
      )
    }
    return <span key={idx}>{part}</span>
  })
}

function splitTopLevelBlocks(text) {
  const src = String(text || '').replace(/\r\n/g, '\n')
  const blocks = []
  const fenceRegex = /```([A-Za-z0-9_-]*)[ \t]*\n([\s\S]*?)(?:```|$)/g
  let lastIndex = 0
  let match

  while ((match = fenceRegex.exec(src)) !== null) {
    if (match.index > lastIndex) {
      blocks.push({ type: 'markdown', content: src.slice(lastIndex, match.index) })
    }
    const lang = (match[1] || '').trim().toLowerCase()
    const body = match[2] || ''
    const isClosed = match[0].endsWith('```')
    if (lang === 'mermaid') {
      blocks.push({ type: 'mermaid', content: body, isClosed })
    } else {
      blocks.push({ type: 'code', language: lang, content: body, isClosed })
    }
    lastIndex = fenceRegex.lastIndex
  }

  if (lastIndex < src.length) {
    blocks.push({ type: 'markdown', content: src.slice(lastIndex) })
  }

  return blocks
}

function renderMarkdownSegment(text, keyPrefix, onJumpToTimestamp) {
  const lines = String(text || '').split('\n')
  const elements = []
  let i = 0

  while (i < lines.length) {
    const line = lines[i]
    const trimmed = line.trim()

    if (!trimmed) {
      i++
      continue
    }

    if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      elements.push(<hr key={`${keyPrefix}-hr-${i}`} className="cmr-divider" />)
      i++
      continue
    }

    const headingMatch = trimmed.match(/^(#{1,4})\s+(.+)$/)
    if (headingMatch) {
      const level = headingMatch[1].length
      elements.push(
        <div
          key={`${keyPrefix}-h-${i}`}
          className={`cmr-heading cmr-heading-${level}`}
        >
          {renderInlineFormatted(headingMatch[2], onJumpToTimestamp)}
        </div>,
      )
      i++
      continue
    }

    // Markdown Table
    if (
      trimmed.startsWith('|') &&
      i + 1 < lines.length &&
      /^\|?[\s:|-]+\|/.test(lines[i + 1].trim())
    ) {
      const parseRow = (row) =>
        row
          .trim()
          .replace(/^\|/, '')
          .replace(/\|$/, '')
          .split('|')
          .map((c) => c.trim())
      const headers = parseRow(trimmed)
      i += 2
      const rows = []
      while (i < lines.length && lines[i].trim().startsWith('|')) {
        rows.push(parseRow(lines[i]))
        i++
      }
      elements.push(
        <div key={`${keyPrefix}-tbl-${i}`} className="cmr-table-wrap">
          <table className="cmr-table">
            <thead>
              <tr>
                {headers.map((h, idx) => (
                  <th key={idx}>{renderInlineFormatted(h, onJumpToTimestamp)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, rIdx) => (
                <tr key={rIdx}>
                  {headers.map((_, cIdx) => (
                    <td key={cIdx}>
                      {renderInlineFormatted(r[cIdx] || '', onJumpToTimestamp)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      )
      continue
    }

    // Unordered list
    if (/^[-*\u2022]\s+/.test(trimmed)) {
      const items = []
      while (i < lines.length && /^[-*\u2022]\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^[-*\u2022]\s+/, ''))
        i++
      }
      elements.push(
        <ul key={`${keyPrefix}-ul-${i}`} className="cmr-list">
          {items.map((item, idx) => (
            <li key={idx}>{renderInlineFormatted(item, onJumpToTimestamp)}</li>
          ))}
        </ul>,
      )
      continue
    }

    // Ordered list
    if (/^\d+[.)]\s+/.test(trimmed)) {
      const items = []
      while (i < lines.length && /^\d+[.)]\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^\d+[.)]\s+/, ''))
        i++
      }
      elements.push(
        <ol key={`${keyPrefix}-ol-${i}`} className="cmr-list cmr-list-ordered">
          {items.map((item, idx) => (
            <li key={idx}>{renderInlineFormatted(item, onJumpToTimestamp)}</li>
          ))}
        </ol>,
      )
      continue
    }

    // Paragraph (coalesce contiguous plain lines)
    const paraLines = []
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^#{1,4}\s+/.test(lines[i].trim()) &&
      !/^[-*\u2022]\s+/.test(lines[i].trim()) &&
      !/^\d+[.)]\s+/.test(lines[i].trim()) &&
      !(lines[i].trim().startsWith('|') && i + 1 < lines.length && /^\|?[\s:|-]+\|/.test(lines[i + 1].trim()))
    ) {
      paraLines.push(lines[i].trim())
      i++
    }
    elements.push(
      <p key={`${keyPrefix}-p-${i}`} className="cmr-para">
        {renderInlineFormatted(paraLines.join(' '), onJumpToTimestamp)}
      </p>,
    )
  }

  return elements
}

export default function ChatMessageRenderer({
  content,
  isStreaming = false,
  onJumpToTimestamp = null,
}) {
  const blocks = useMemo(() => splitTopLevelBlocks(content), [content])

  if (!content) {
    return null
  }

  return (
    <div className="cmr-root">
      {blocks.map((block, idx) => {
        if (block.type === 'mermaid') {
          return (
            <MermaidDiagramPreview
              key={`mermaid-${idx}`}
              code={block.content}
              isPending={isStreaming && !block.isClosed}
            />
          )
        }
        if (block.type === 'code') {
          return (
            <CodeBlock
              key={`code-${idx}`}
              language={block.language}
              code={block.content}
            />
          )
        }
        return (
          <div key={`md-${idx}`} className="cmr-markdown-section">
            {renderMarkdownSegment(block.content, `b${idx}`, onJumpToTimestamp)}
          </div>
        )
      })}
    </div>
  )
}
