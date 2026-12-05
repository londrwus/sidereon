import { Fragment, memo, type ReactNode } from 'react'

function inline(text: string, key = 0): ReactNode[] {
  const out: ReactNode[] = []
  const re = /(\*\*[^*]+\*\*|\*[^*\s][^*]*\*|`[^`]+`|\[[^\]]+\]\([^)\s]+\))/g
  let last = 0
  let m: RegExpExecArray | null
  let i = 0
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index))
    const t = m[0]
    const k = `${key}-${i++}`
    if (t.startsWith('**')) out.push(<strong key={k} className="font-semibold text-text-light">{t.slice(2, -2)}</strong>)
    else if (t.startsWith('`')) out.push(<code key={k} className="rounded-[4px] bg-[#1F1D1B] px-1 py-0.5 font-mono text-[0.85em] text-gold-light">{t.slice(1, -1)}</code>)
    else if (t.startsWith('[')) {
      const mm = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(t)
      const href = mm?.[2] ?? '#'
      const safe = /^(https?:|\/)/.test(href) ? href : '#'
      out.push(
        <a key={k} href={safe} target={safe.startsWith('http') ? '_blank' : undefined} rel="noreferrer" className="text-gold-light underline decoration-gold/40 underline-offset-2 hover:decoration-gold">
          {mm?.[1]}
        </a>,
      )
    } else out.push(<em key={k} className="text-[#D8D4CC] not-italic underline decoration-[#4A4844] underline-offset-[3px]">{t.slice(1, -1)}</em>)
    last = m.index + t.length
  }
  if (last < text.length) out.push(text.slice(last))
  return out
}

/** Tiny markdown: paragraphs, -/1. lists, ### headings, **bold**, *em*, `code`, [links](url). */
export const Markdown = memo(function Markdown({ text, className }: { text: string; className?: string }) {
  const blocks: ReactNode[] = []
  const lines = text.replace(/\r/g, '').split('\n')
  let list: { ordered: boolean; items: string[] } | null = null
  let para: string[] = []
  const flushPara = () => {
    if (para.length) blocks.push(<p key={`p${blocks.length}`}>{inline(para.join(' '), blocks.length)}</p>)
    para = []
  }
  const flushList = () => {
    if (!list) return
    const Tag = list.ordered ? 'ol' : 'ul'
    blocks.push(
      <Tag key={`l${blocks.length}`} className={list.ordered ? 'list-decimal space-y-1 pl-5' : 'space-y-1.5'}>
        {list.items.map((it, i) => (
          <li key={i} className={list!.ordered ? '' : 'relative pl-4 before:absolute before:top-[0.62em] before:left-0 before:size-1 before:rounded-full before:bg-gold/70'}>
            {inline(it, i)}
          </li>
        ))}
      </Tag>,
    )
    list = null
  }
  for (const raw of lines) {
    const line = raw.trimEnd()
    const bullet = /^\s*[-*•]\s+(.*)$/.exec(line)
    const num = /^\s*\d+[.)]\s+(.*)$/.exec(line)
    const head = /^#{1,4}\s+(.*)$/.exec(line)
    if (!line.trim()) {
      flushPara()
      flushList()
    } else if (head) {
      flushPara()
      flushList()
      blocks.push(<div key={`h${blocks.length}`} className="pt-1 font-display text-[18px] leading-snug text-text-light">{inline(head[1])}</div>)
    } else if (bullet || num) {
      flushPara()
      const ordered = !!num
      if (list && list.ordered !== ordered) flushList()
      if (!list) list = { ordered, items: [] }
      list.items.push((bullet ?? num)![1])
    } else if (list && /^\s{2,}/.test(raw)) {
      list.items[list.items.length - 1] += ' ' + line.trim()
    } else {
      flushList()
      para.push(line.trim())
    }
  }
  flushPara()
  flushList()
  return <div className={className ?? 'space-y-3 text-[14px] leading-relaxed text-[#D8D4CC]'}>{blocks.map((b, i) => <Fragment key={i}>{b}</Fragment>)}</div>
})
