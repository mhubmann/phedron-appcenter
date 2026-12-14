import type { LocaleCode } from './types';

const SPECIAL_CHARACTER_MAP: Record<string, string> = {
  ß: 'ss',
  ẞ: 'ss',
  æ: 'ae',
  Æ: 'ae',
  œ: 'oe',
  Œ: 'oe',
  ø: 'o',
  Ø: 'o',
  ł: 'l',
  Ł: 'l',
  đ: 'd',
  Đ: 'd',
  ð: 'd',
  Ð: 'd',
  þ: 'th',
  Þ: 'th',
  '’': "'",
  '‘': "'",
  '“': '"',
  '”': '"',
  '–': '-',
  '—': '-',
};

const SPECIAL_CHARACTER_REGEX = new RegExp(
  `[${Object.keys(SPECIAL_CHARACTER_MAP).join('')}]`,
  'g'
);

/**
 * Normalizes user input and searchable text with Unicode UTF-8 locale resilience:
 * - NFKC converts full-width Latin/digits (Japanese IME) to canonical characters
 * - Folds ligatures/esoteric letters (ß -> ss, æ -> ae, ø -> o, ł -> l)
 * - Folds Japanese Katakana into Hiragana so kana searches match across scripts
 * - NFD strips combining diacritics (Í/ï -> i, ü -> u, á -> a, ñ -> n) and Hebrew niqqud
 * - Case-folds using the active locale
 */
export function normalizeSearchText(
  value: string | null | undefined,
  locale: LocaleCode = 'en-US'
): string {
  if (!value) return '';

  // 1. Compatibility normalization (full-width -> ASCII, composed forms)
  let text = value.normalize('NFKC');

  // 2. Replace special Latin ligatures & punctuation
  text = text.replace(SPECIAL_CHARACTER_REGEX, (ch) => SPECIAL_CHARACTER_MAP[ch] ?? ch);

  // 3. Convert Katakana (U+30A1..U+30F6) to Hiragana (U+3041..U+3096) for kana resilience
  text = text.replace(/[\u30a1-\u30f6]/g, (ch) =>
    String.fromCharCode(ch.charCodeAt(0) - 0x60)
  );

  // 4. Canonical decomposition + strip combining diacritical marks & Hebrew niqqud/cantillation
  text = text
    .normalize('NFD')
    .replace(/[\u0300-\u036f\u0591-\u05c7]/g, '');

  // 5. Locale-aware lowercasing
  try {
    return text.toLocaleLowerCase(locale);
  } catch {
    return text.toLowerCase();
  }
}

/**
 * Checks whether `haystack` matches `query` regardless of diacritics, case,
 * width, or kana script differences (e.g. typing "i" matches "Í"/"ï",
 * "Alcala" matches "Alcalá de Henares", "strasse" matches "Straße").
 */
export function matchesSearchQuery(
  haystack: string | null | undefined,
  query: string,
  locale: LocaleCode = 'en-US'
): boolean {
  const normalizedQuery = normalizeSearchText(query.trim(), locale);
  if (!normalizedQuery) return true;
  if (!haystack) return false;

  const normalizedHaystack = normalizeSearchText(haystack, locale);
  if (normalizedHaystack.includes(normalizedQuery)) {
    return true;
  }

  // Fallback: when multiple whitespace-separated terms are typed, allow matching all tokens
  const tokens = normalizedQuery.split(/\s+/).filter(Boolean);
  if (tokens.length > 1) {
    return tokens.every((token) => normalizedHaystack.includes(token));
  }

  return false;
}

/**
 * Parses numeric input tolerating locale-specific decimal commas or full-width digits.
 */
export function parseLocaleNumberInput(raw: string): number {
  const normalized = raw.normalize('NFKC').trim().replace(/\s+/g, '').replace(',', '.');
  return Number(normalized);
}
