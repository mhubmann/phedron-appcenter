import React, { useMemo, useState } from 'react';
import { BookOpen, Search, X } from 'lucide-react';
import userManualDeAT from '../content/user_manual.de-AT.md?raw';
import userManualEnUS from '../content/user_manual.en-US.md?raw';
import userManualEsES from '../content/user_manual.es-ES.md?raw';
import userManualHeIL from '../content/user_manual.he-IL.md?raw';
import userManualJaJP from '../content/user_manual.ja-JP.md?raw';
import { usePreferences } from '../contexts/PreferencesContext';
import { matchesSearchQuery } from '../i18n/search';
import type { LocaleCode } from '../i18n/types';

const USER_MANUAL_BY_LOCALE: Record<LocaleCode, string> = {
  'en-US': userManualEnUS,
  'es-ES': userManualEsES,
  'de-AT': userManualDeAT,
  'ja-JP': userManualJaJP,
  'he-IL': userManualHeIL,
};

interface ManualSection {
  index: number;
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
  | { type: 'table'; headers: string[]; rows: string[][] }
  | { type: 'code'; language: string; code: string };

function slugify(text: string, index: number): string {
  const slug = text
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, '-')
    .replace(/^-+|-+$/g, '');
  return slug ? `section-${index + 1}-${slug}` : `section-${index + 1}`;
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
          className="rounded bg-slate-100 dark:bg-[#101b27] px-1.5 py-0.5 font-mono text-[12px] text-[#070c12] dark:text-cyan-200 border border-transparent dark:border-[#1a2b3c]"
        >
          {token.slice(1, -1)}
        </code>
      );
    } else if (token.startsWith('**') && token.endsWith('**')) {
      nodes.push(
        <strong key={`${keyPrefix}-b-${idx++}`} className="font-semibold text-[#070c12] dark:text-white">
          {renderInline(token.slice(2, -2), `${keyPrefix}-bi-${idx}`)}
        </strong>
      );
    } else if (token.startsWith('*') && token.endsWith('*')) {
      nodes.push(
        <em key={`${keyPrefix}-em-${idx++}`} className="italic text-slate-700 dark:text-slate-300">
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

    if (trimmed.startsWith('```')) {
      const language = trimmed.slice(3).trim();
      i++;
      const codeLines: string[] = [];
      while (i < lines.length && !lines[i].trim().startsWith('```')) {
        codeLines.push(lines[i]);
        i++;
      }
      if (i < lines.length && lines[i].trim().startsWith('```')) {
        i++;
      }
      blocks.push({ type: 'code', language, code: codeLines.join('\n') });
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

    const paraLines: string[] = [trimmed];
    i++;
    while (i < lines.length) {
      const next = lines[i].trim();
      if (
        !next ||
        next === '---' ||
        next.startsWith('```') ||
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
      const index = sections.length;
      current = {
        index,
        id: slugify(title, index),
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
  const { locale, dir, t, formatNumber } = usePreferences();
  const [query, setQuery] = useState('');
  const [activeSectionIndex, setActiveSectionIndex] = useState<number | null>(null);

  const manualMarkdown = USER_MANUAL_BY_LOCALE[locale] ?? USER_MANUAL_BY_LOCALE['en-US'];
  const { introLines, sections } = useMemo(() => parseDocument(manualMarkdown), [manualMarkdown]);

  const introBlocks = useMemo(
    () => parseBlocks(introLines).filter((b) => b.type !== 'hr'),
    [introLines]
  );

  const visibleSections = useMemo(() => {
    return sections.filter((sec) => {
      if (activeSectionIndex !== null && sec.index !== activeSectionIndex) {
        return false;
      }
      if (!query.trim()) return true;
      return matchesSearchQuery(sec.rawLines.join('\n'), query, locale);
    });
  }, [sections, activeSectionIndex, query, locale]);

  const renderBlocks = (blocks: Block[], scopeKey: string) =>
    blocks.map((block, bIdx) => {
      const key = `${scopeKey}-${bIdx}`;
      switch (block.type) {
        case 'h1':
          return (
            <h2 key={key} className="text-xl font-bold tracking-tight text-[#070c12] dark:text-white">
              {block.text}
            </h2>
          );
        case 'h2':
          return (
            <h2
              key={key}
              className="text-lg font-bold tracking-tight text-[#070c12] dark:text-white pb-2 border-b border-slate-100 dark:border-[#1a2b3c]"
            >
              {block.text}
            </h2>
          );
        case 'h3':
          return (
            <h3 key={key} className="pt-2 text-sm font-semibold text-[#070c12] dark:text-white">
              {block.text}
            </h3>
          );
        case 'hr':
          return <hr key={key} className="border-slate-200 dark:border-[#1a2b3c]" />;
        case 'paragraph':
          return (
            <p key={key} className="text-sm leading-relaxed text-slate-600 dark:text-slate-300">
              {renderInline(block.text, key)}
            </p>
          );
        case 'ul':
          return (
            <ul key={key} className="list-disc ps-5 space-y-1.5 text-sm leading-relaxed text-slate-600 dark:text-slate-300">
              {block.items.map((item, itemIdx) => (
                <li key={`${key}-li-${itemIdx}`}>
                  {renderInline(item.text, `${key}-li-${itemIdx}`)}
                  {item.subItems.length > 0 && (
                    <ul className="mt-1.5 list-disc ps-5 space-y-1 text-slate-600 dark:text-slate-300">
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
            <ol key={key} className="list-decimal ps-5 space-y-1.5 text-sm leading-relaxed text-slate-600 dark:text-slate-300">
              {block.items.map((item, itemIdx) => (
                <li key={`${key}-oli-${itemIdx}`}>
                  {renderInline(item.text, `${key}-oli-${itemIdx}`)}
                  {item.subItems.length > 0 && (
                    <ul className="mt-1.5 list-disc ps-5 space-y-1 text-slate-600 dark:text-slate-300">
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
            <div key={key} className="overflow-x-auto rounded-lg border border-slate-200 dark:border-[#1a2b3c]">
              <table className="w-full text-start text-xs">
                <thead className="border-b border-slate-200 dark:border-[#1a2b3c] bg-slate-50 dark:bg-[#101b27] text-slate-600 dark:text-slate-200">
                  <tr>
                    {block.headers.map((header, hIdx) => (
                      <th key={`${key}-th-${hIdx}`} className="px-3.5 py-2.5 font-semibold whitespace-nowrap">
                        {renderInline(header, `${key}-th-${hIdx}`)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-[#1a2b3c] bg-white dark:bg-[#0b121b] text-slate-600 dark:text-slate-300">
                  {block.rows.map((row, rIdx) => (
                    <tr key={`${key}-tr-${rIdx}`} className="hover:bg-slate-50 dark:hover:bg-[#101b27]/70 align-top">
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
        case 'code':
          return (
            <pre
              key={key}
              dir="ltr"
              className="overflow-x-auto rounded-lg border border-slate-200 dark:border-[#1a2b3c] bg-slate-50 dark:bg-[#070c12] px-4 py-3 text-xs font-mono text-[#070c12] dark:text-cyan-200 leading-relaxed"
            >
              <code data-lang={block.language || undefined}>{block.code}</code>
            </pre>
          );
      }
    });

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 border-b border-slate-200 dark:border-[#1a2b3c] pb-5 md:flex-row md:items-end md:justify-between">
        <div>
          <p className="text-xs font-medium text-cyan-700 dark:text-cyan-300">
            {t('man.kicker')}
          </p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-[#070c12] dark:text-white">
            {t('man.title')}
          </h1>
        </div>

        <div className="relative w-full md:w-80">
          <Search
            className="pointer-events-none absolute start-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400"
            aria-hidden="true"
          />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={t('man.searchPlaceholder')}
            aria-label={t('man.searchAria')}
            className="w-full rounded-lg border border-slate-300 dark:border-[#1f3448] bg-white dark:bg-[#0b121b] py-2 ps-9 pe-8 text-xs text-[#070c12] dark:text-white placeholder:text-slate-400 focus:border-cyan-600 dark:focus:border-cyan-400 focus:outline-none"
          />
          {query && (
            <button
              type="button"
              onClick={() => setQuery('')}
              aria-label={t('man.clearFilter')}
              className="absolute end-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-[#070c12] dark:hover:text-white"
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          )}
        </div>
      </div>

      <div className="grid grid-cols-1 gap-8 lg:grid-cols-12 items-start">
        <aside className="lg:col-span-3 lg:sticky lg:top-20 rounded-xl border border-slate-200 dark:border-[#1a2b3c] bg-white dark:bg-[#0b121b] p-4 space-y-3">
          <div className="flex items-center justify-between border-b border-slate-100 dark:border-[#1a2b3c] pb-2.5">
            <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#070c12] dark:text-white">
              <BookOpen className="h-3.5 w-3.5 text-cyan-700 dark:text-cyan-400" aria-hidden="true" />
              {t('man.sections')}
            </span>
            {activeSectionIndex !== null && (
              <button
                type="button"
                onClick={() => setActiveSectionIndex(null)}
                className="text-[11px] font-medium text-cyan-700 dark:text-cyan-300 hover:text-cyan-900 dark:hover:text-cyan-200"
              >
                {t('man.showAll')}
              </button>
            )}
          </div>

          <nav aria-label={t('man.sections')} className="space-y-1">
            <button
              type="button"
              onClick={() => setActiveSectionIndex(null)}
              className={`w-full text-start rounded-lg px-2.5 py-2 text-xs transition-colors ${
                activeSectionIndex === null
                  ? 'bg-slate-100 dark:bg-[#132232] font-semibold text-[#070c12] dark:text-white dark:border dark:border-cyan-400/25'
                  : 'text-slate-600 dark:text-slate-400 hover:bg-slate-50 dark:hover:bg-[#101b27] hover:text-[#070c12] dark:hover:text-white'
              }`}
            >
              {t('man.allSectionsCount', { count: formatNumber(sections.length) })}
            </button>
            {sections.map((section) => {
              const isSelected = activeSectionIndex === section.index;
              return (
                <button
                  key={section.id}
                  type="button"
                  onClick={() => setActiveSectionIndex(isSelected ? null : section.index)}
                  className={`w-full text-start rounded-lg px-2.5 py-2 text-xs leading-snug transition-colors ${
                    isSelected
                      ? 'bg-cyan-50 dark:bg-[#132232] font-semibold text-cyan-800 dark:text-cyan-300 border border-cyan-200 dark:border-cyan-400/30'
                      : 'text-slate-600 dark:text-slate-400 hover:bg-slate-50 dark:hover:bg-[#101b27] hover:text-[#070c12] dark:hover:text-white'
                  }`}
                >
                  {section.title}
                </button>
              );
            })}
          </nav>
        </aside>

        <div className="lg:col-span-9 space-y-6">
          {activeSectionIndex === null && !query.trim() && introBlocks.length > 0 && (
            <section
              dir={dir}
              className="rounded-xl border border-slate-200 dark:border-[#1a2b3c] bg-white dark:bg-[#0b121b] p-6 space-y-3 text-start"
            >
              {renderBlocks(introBlocks, 'intro')}
            </section>
          )}

          {visibleSections.length === 0 ? (
            <div className="rounded-xl border border-slate-200 dark:border-[#1a2b3c] bg-white dark:bg-[#0b121b] p-8 text-center text-sm text-slate-500 dark:text-slate-400">
              {t('man.emptyMatch', { query })}
            </div>
          ) : (
            visibleSections.map((section) => {
              const blocks = parseBlocks(section.rawLines).filter((b) => b.type !== 'hr');
              return (
                <section
                  key={section.id}
                  id={section.id}
                  dir={dir}
                  className="rounded-xl border border-slate-200 dark:border-[#1a2b3c] bg-white dark:bg-[#0b121b] p-6 space-y-4 text-start"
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
