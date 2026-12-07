import React, { useMemo, useState } from 'react';
import { BookOpen, Search, X } from 'lucide-react';
import manualMarkdown from '../content/manual.md?raw';

interface ManualSection {
  id: string;
  title: string;
  rawLines: string[];
}

type Block =
  | { type: 'h1'; text: string }
  | { type: 'h2'; text: string }
  | { type: 'h3'; text: string }
  | { type: 'hr' }
  | { type: 'paragraph'; text: string }
  | { type: 'ul'; items: { text: string; subItems: string[] }[] }
  | { type: 'ol'; items: { text: string; subItems: string[] }[] }
  | { type: 'table'; headers: string[]; rows: string[][] };

function slugify(text: string): string {
  return text
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '');
}

function renderInline(text: string, keyPrefix: string): React.ReactNode[] {
  const nodes: React.ReactNode[] = [];
  const tokenRegex = /(`[^`]+`|\*\*[^*]+\*\*|\*[^*]+\*)/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let idx = 0;

  while ((match = tokenRegex.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index));
    }
    const token = match[0];
    if (token.startsWith('`') && token.endsWith('`')) {
      nodes.push(
        <code
          key={`${keyPrefix}-code-${idx++}`}
          className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[12px] text-slate-800"
        >
          {token.slice(1, -1)}
        </code>
      );
    } else if (token.startsWith('**') && token.endsWith('**')) {
      nodes.push(
        <strong key={`${keyPrefix}-b-${idx++}`} className="font-semibold text-slate-900">
          {renderInline(token.slice(2, -2), `${keyPrefix}-bi-${idx}`)}
        </strong>
      );
    } else if (token.startsWith('*') && token.endsWith('*')) {
      nodes.push(
        <em key={`${keyPrefix}-em-${idx++}`} className="italic text-slate-700">
          {token.slice(1, -1)}
        </em>
      );
    }
    lastIndex = match.index + token.length;
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }
  return nodes;
}

function splitTableRow(line: string): string[] {
  const trimmed = line.trim().replace(/^\|/, '').replace(/\|$/, '');
  return trimmed.split('|').map((cell) => cell.trim());
}

function isSeparatorRow(line: string): boolean {
  const cells = splitTableRow(line);
  return cells.length > 0 && cells.every((c) => /^:?-{3,}:?$/.test(c));
}

function parseBlocks(lines: string[]): Block[] {
  const blocks: Block[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i++;
      continue;
    }

    if (trimmed === '---') {
      blocks.push({ type: 'hr' });
      i++;
      continue;
    }

    if (trimmed.startsWith('# ')) {
      blocks.push({ type: 'h1', text: trimmed.slice(2).trim() });
      i++;
      continue;
    }

    if (trimmed.startsWith('## ')) {
      blocks.push({ type: 'h2', text: trimmed.slice(3).trim() });
      i++;
      continue;
    }

    if (trimmed.startsWith('### ')) {
      blocks.push({ type: 'h3', text: trimmed.slice(4).trim() });
      i++;
      continue;
    }

    // Markdown table
    if (
      trimmed.startsWith('|') &&
      i + 1 < lines.length &&
      lines[i + 1].trim().startsWith('|') &&
      isSeparatorRow(lines[i + 1])
    ) {
      const headers = splitTableRow(trimmed);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && lines[i].trim().startsWith('|')) {
        rows.push(splitTableRow(lines[i]));
        i++;
      }
      blocks.push({ type: 'table', headers, rows });
      continue;
    }

    // Unordered list
    if (/^-\s+/.test(trimmed)) {
      const items: { text: string; subItems: string[] }[] = [];
      while (i < lines.length) {
        const cur = lines[i];
        const curTrim = cur.trim();
        if (/^-\s+/.test(curTrim) && !cur.startsWith('  ')) {
          items.push({ text: curTrim.replace(/^-\s+/, ''), subItems: [] });
          i++;
        } else if (/^\s{2,}-\s+/.test(cur) && items.length > 0) {
          items[items.length - 1].subItems.push(curTrim.replace(/^-\s+/, ''));
          i++;
        } else {
          break;
        }
      }
      blocks.push({ type: 'ul', items });
      continue;
    }

    // Ordered list
    if (/^\d+\.\s+/.test(trimmed)) {
      const items: { text: string; subItems: string[] }[] = [];
      while (i < lines.length) {
        const cur = lines[i];
        const curTrim = cur.trim();
        if (/^\d+\.\s+/.test(curTrim) && !cur.startsWith('  ')) {
          items.push({ text: curTrim.replace(/^\d+\.\s+/, ''), subItems: [] });
          i++;
        } else if (/^\s{2,}-\s+/.test(cur) && items.length > 0) {
          items[items.length - 1].subItems.push(curTrim.replace(/^-\s+/, ''));
          i++;
        } else {
          break;
        }
      }
      blocks.push({ type: 'ol', items });
      continue;
    }

    // Paragraph (gather contiguous text lines)
    const paraLines: string[] = [trimmed];
    i++;
    while (i < lines.length) {
      const next = lines[i].trim();
      if (
        !next ||
        next === '---' ||
        next.startsWith('#') ||
        next.startsWith('|') ||
        /^-\s+/.test(next) ||
        /^\d+\.\s+/.test(next)
      ) {
        break;
      }
      paraLines.push(next);
      i++;
    }
    blocks.push({ type: 'paragraph', text: paraLines.join(' ') });
  }

  return blocks;
}

function parseDocument(markdown: string): {
  introLines: string[];
  sections: ManualSection[];
} {
  const lines = markdown.split(/\r?\n/);
  const introLines: string[] = [];
  const sections: ManualSection[] = [];
  let current: ManualSection | null = null;

  for (const line of lines) {
    if (line.startsWith('## ')) {
      const title = line.slice(3).trim();
      current = {
        id: slugify(title),
        title,
        rawLines: [line],
      };
      sections.push(current);
    } else if (current) {
      current.rawLines.push(line);
    } else {
      introLines.push(line);
    }
  }

  return { introLines, sections };
}

export const ManualView: React.FC = () => {
  const [query, setQuery] = useState('');
  const [activeSectionId, setActiveSectionId] = useState<string | null>(null);

  const { introLines, sections } = useMemo(() => parseDocument(manualMarkdown), []);

  const introBlocks = useMemo(
    () => parseBlocks(introLines).filter((b) => b.type !== 'hr'),
    [introLines]
  );

  const normalizedQuery = query.trim().toLowerCase();

  const visibleSections = useMemo(() => {
    return sections.filter((sec) => {
      if (activeSectionId && sec.id !== activeSectionId) {
        return false;
      }
      if (!normalizedQuery) return true;
      return sec.rawLines.join('\n').toLowerCase().includes(normalizedQuery);
    });
  }, [sections, activeSectionId, normalizedQuery]);

  const renderBlocks = (blocks: Block[], scopeKey: string) =>
    blocks.map((block, bIdx) => {
      const key = `${scopeKey}-${bIdx}`;
      switch (block.type) {
        case 'h1':
          return (
            <h2 key={key} className="text-xl font-bold tracking-tight text-slate-900">
              {block.text}
            </h2>
          );
        case 'h2':
          return (
            <h2 key={key} className="text-lg font-bold tracking-tight text-slate-900 pb-2 border-b border-slate-100">
              {block.text}
            </h2>
          );
        case 'h3':
          return (
            <h3 key={key} className="pt-2 text-sm font-semibold text-slate-900">
              {block.text}
            </h3>
          );
        case 'hr':
          return <hr key={key} className="border-slate-200" />;
        case 'paragraph':
          return (
            <p key={key} className="text-sm leading-relaxed text-slate-600">
              {renderInline(block.text, key)}
            </p>
          );
        case 'ul':
          return (
            <ul key={key} className="list-disc pl-5 space-y-1.5 text-sm leading-relaxed text-slate-600">
              {block.items.map((item, itemIdx) => (
                <li key={`${key}-li-${itemIdx}`}>
                  {renderInline(item.text, `${key}-li-${itemIdx}`)}
                  {item.subItems.length > 0 && (
                    <ul className="mt-1.5 list-disc pl-5 space-y-1 text-slate-600">
                      {item.subItems.map((sub, subIdx) => (
                        <li key={`${key}-li-${itemIdx}-sub-${subIdx}`}>
                          {renderInline(sub, `${key}-li-${itemIdx}-sub-${subIdx}`)}
                        </li>
                      ))}
                    </ul>
                  )}
                </li>
              ))}
            </ul>
          );
        case 'ol':
          return (
            <ol key={key} className="list-decimal pl-5 space-y-1.5 text-sm leading-relaxed text-slate-600">
              {block.items.map((item, itemIdx) => (
                <li key={`${key}-oli-${itemIdx}`}>
                  {renderInline(item.text, `${key}-oli-${itemIdx}`)}
                  {item.subItems.length > 0 && (
                    <ul className="mt-1.5 list-disc pl-5 space-y-1 text-slate-600">
                      {item.subItems.map((sub, subIdx) => (
                        <li key={`${key}-oli-${itemIdx}-sub-${subIdx}`}>
                          {renderInline(sub, `${key}-oli-${itemIdx}-sub-${subIdx}`)}
                        </li>
                      ))}
                    </ul>
                  )}
                </li>
              ))}
            </ol>
          );
        case 'table':
          return (
            <div key={key} className="overflow-x-auto rounded-lg border border-slate-200">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-200 bg-slate-50 text-slate-600">
                  <tr>
                    {block.headers.map((header, hIdx) => (
                      <th key={`${key}-th-${hIdx}`} className="px-3.5 py-2.5 font-semibold whitespace-nowrap">
                        {renderInline(header, `${key}-th-${hIdx}`)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white text-slate-600">
                  {block.rows.map((row, rIdx) => (
                    <tr key={`${key}-tr-${rIdx}`} className="hover:bg-slate-50 align-top">
                      {row.map((cell, cIdx) => (
                        <td key={`${key}-td-${rIdx}-${cIdx}`} className="px-3.5 py-2.5 leading-relaxed">
                          {renderInline(cell, `${key}-td-${rIdx}-${cIdx}`)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
      }
    });

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 border-b border-slate-200 pb-5 md:flex-row md:items-end md:justify-between">
        <div>
          <p className="text-xs font-medium text-slate-500">
            Self-Service Reference · Synced with Repository MANUAL.md
          </p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-slate-900">
            Operations &amp; Container Manual
          </h1>
        </div>

        <div className="relative w-full md:w-80">
          <Search
            className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400"
            aria-hidden="true"
          />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Filter headers, env vars, or controls..."
            aria-label="Filter manual sections"
            className="w-full rounded-lg border border-slate-300 bg-white py-2 pl-9 pr-8 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none"
          />
          {query && (
            <button
              type="button"
              onClick={() => setQuery('')}
              aria-label="Clear search filter"
              className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-700"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          )}
        </div>
      </div>

      <div className="grid grid-cols-1 gap-8 lg:grid-cols-12 items-start">
        <aside className="lg:col-span-3 lg:sticky lg:top-20 rounded-xl border border-slate-200 bg-white p-4 space-y-3">
          <div className="flex items-center justify-between border-b border-slate-100 pb-2.5">
            <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-900">
              <BookOpen className="h-3.5 w-3.5 text-blue-600" aria-hidden="true" />
              Sections
            </span>
            {activeSectionId && (
              <button
                type="button"
                onClick={() => setActiveSectionId(null)}
                className="text-[11px] font-medium text-blue-600 hover:text-blue-700"
              >
                Show all
              </button>
            )}
          </div>

          <nav aria-label="Manual sections" className="space-y-1">
            <button
              type="button"
              onClick={() => setActiveSectionId(null)}
              className={`w-full text-left rounded-lg px-2.5 py-2 text-xs transition-colors ${
                activeSectionId === null
                  ? 'bg-slate-100 font-semibold text-slate-900'
                  : 'text-slate-600 hover:bg-slate-50 hover:text-slate-900'
              }`}
            >
              All Sections ({sections.length})
            </button>
            {sections.map((section) => {
              const isSelected = activeSectionId === section.id;
              return (
                <button
                  key={section.id}
                  type="button"
                  onClick={() => setActiveSectionId(isSelected ? null : section.id)}
                  className={`w-full text-left rounded-lg px-2.5 py-2 text-xs leading-snug transition-colors ${
                    isSelected
                      ? 'bg-blue-50 font-semibold text-blue-700'
                      : 'text-slate-600 hover:bg-slate-50 hover:text-slate-900'
                  }`}
                >
                  {section.title}
                </button>
              );
            })}
          </nav>
        </aside>

        <div className="lg:col-span-9 space-y-6">
          {!activeSectionId && !normalizedQuery && introBlocks.length > 0 && (
            <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-3">
              {renderBlocks(introBlocks, 'intro')}
            </section>
          )}

          {visibleSections.length === 0 ? (
            <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
              No manual sections matched &ldquo;{query}&rdquo;. Clear the filter or select a section on the left.
            </div>
          ) : (
            visibleSections.map((section) => {
              const blocks = parseBlocks(section.rawLines).filter((b) => b.type !== 'hr');
              return (
                <section
                  key={section.id}
                  id={section.id}
                  className="rounded-xl border border-slate-200 bg-white p-6 space-y-4"
                >
                  {renderBlocks(blocks, section.id)}
                </section>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
};
