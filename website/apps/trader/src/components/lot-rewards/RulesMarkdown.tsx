import type { ReactNode } from 'react';
import { LegalDoc, LegalP, LegalSection, legalAnchor } from '@/app/(legal)/_legal/LegalDoc';

/**
 * The published rules, from the growth service's markdown (the runner's rules_text.py output), rendered with the
 * same Legal components as every other published document. The format is fixed by the runner: a `#` title, one
 * `**Heading.** text` paragraph per rule, one pipe table (the ladder), `---`, a version line.
 */
export type RulesSection = { heading: string; paragraphs: string[]; table?: string[][] };
export type ParsedRules = { title: string; sections: RulesSection[]; footer: string };

export function parseRules(md: string): ParsedRules {
  const blocks = md.replace(/\r\n/g, '\n').split(/\n{2,}/).map((b) => b.trim()).filter(Boolean);
  const out: ParsedRules = { title: '', sections: [], footer: '' };
  let afterRule = false;
  for (const b of blocks) {
    if (b.startsWith('# ')) {
      out.title = b.slice(2).trim();
      continue;
    }
    if (b === '---') {
      afterRule = true;
      continue;
    }
    if (afterRule) {
      out.footer = [out.footer, b].filter(Boolean).join(' ');
      continue;
    }
    const current = out.sections[out.sections.length - 1];
    if (b.startsWith('|')) {
      const rows = b
        .split('\n')
        .filter((l) => l.startsWith('|') && !/^\|\s*-{2,}/.test(l))
        .map((l) => l.replace(/^\||\|$/g, '').split('|').map((c) => c.trim()));
      if (current) current.table = rows;
      continue;
    }
    const m = /^\*\*([^*]+?)\.?\*\*\s*([\s\S]*)$/.exec(b);
    if (m && !/^Risk warning:/.test(m[1])) {
      out.sections.push({ heading: m[1].trim(), paragraphs: m[2].trim() ? [m[2].trim()] : [] });
    } else if (m) {
      // "**Risk warning: ...**" keeps the whole bold sentence as its paragraph
      out.sections.push({ heading: 'Risk warning', paragraphs: [b] });
    } else if (current) {
      current.paragraphs.push(b);
    }
  }
  return out;
}

/** `**bold**` and `` `code` `` inside a paragraph; nothing else is markdown here. */
export function inline(text: string): ReactNode[] {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).filter(Boolean);
  return parts.map((p, i) => {
    if (p.startsWith('**') && p.endsWith('**')) return <strong key={i}>{p.slice(2, -2)}</strong>;
    if (p.startsWith('`') && p.endsWith('`')) return <code key={i}>{p.slice(1, -1)}</code>;
    return <span key={i}>{p}</span>;
  });
}

export function RulesMarkdown({ md }: { md: string }) {
  const rules = parseRules(md);
  const toc = rules.sections.map((s) => ({ id: legalAnchor(s.heading), label: s.heading }));
  return (
    <LegalDoc toc={toc}>
      {rules.sections.map((s) => (
        <LegalSection key={s.heading} id={legalAnchor(s.heading)} heading={s.heading}>
          {s.paragraphs.slice(0, s.table ? 1 : s.paragraphs.length).map((p) => (
            <LegalP key={p.slice(0, 40)}>{inline(p)}</LegalP>
          ))}
          {s.table && (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[560px] border-collapse text-left text-[0.95rem]">
                <thead>
                  <tr className="text-[0.72rem] uppercase tracking-[0.16em] text-fg-3">
                    {s.table[0].map((h) => (
                      <th key={h} className="py-2 pr-4 font-semibold">
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/[0.07]">
                  {s.table.slice(1).map((row) => (
                    <tr key={row.join('|')} className="text-fg-2">
                      {row.map((c, i) => (
                        <td key={i} className={`py-2.5 pr-4${i === 0 || i === row.length - 1 ? ' text-fg' : ''}`}>
                          {c}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {s.table &&
            s.paragraphs.slice(1).map((p) => (
              <LegalP key={p.slice(0, 40)}>{inline(p)}</LegalP>
            ))}
        </LegalSection>
      ))}
      {rules.footer && <p className="mk-body text-[0.85rem]">{inline(rules.footer)}</p>}
    </LegalDoc>
  );
}
