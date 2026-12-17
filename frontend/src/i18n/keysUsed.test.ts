/**
 * Every word the code asks for by a fixed key exists. A missing key shows the key itself on the
 * page, as `msp.apply.disabledHint` once did. Keys built from a value (`${kind}.list.title`) are
 * checked by the tests of their pages.
 */
import { describe, expect, it } from 'vitest';

import en from './locales/en.json';

const sources = import.meta.glob<string>(['../**/*.{ts,tsx}', '!../**/*.test.{ts,tsx}'], {
  query: '?raw',
  import: 'default',
  eager: true,
});

/** `t('a.b')`, `t("a.b")` and the keys of `t(['a.b', 'c.d'])`, as long as they are fixed. */
function keysIn(source: string): string[] {
  const keys: string[] = [];
  for (const call of source.matchAll(/\bt\(\s*(\[[^\]]*\]|'[^']*'|"[^"]*")/g)) {
    for (const key of (call[1] as string).matchAll(/['"]([A-Za-z0-9_.]+)['"]/g))
      keys.push(key[1] as string);
  }
  return keys.filter((key) => key.includes('.'));
}

function has(key: string): boolean {
  let at: unknown = en;
  for (const part of key.split('.')) {
    if (typeof at !== 'object' || at === null || !(part in at)) return false;
    at = (at as Record<string, unknown>)[part];
  }
  return typeof at === 'string' || typeof at === 'object';
}

describe('the words the code asks for', () => {
  it('finds the sources', () => {
    expect(Object.keys(sources).length).toBeGreaterThan(20);
  });

  it('are all there', () => {
    const missing = Object.entries(sources).flatMap(([file, source]) =>
      keysIn(source)
        .filter((key) => !has(key) && !has(`${key}_one`))
        .map((key) => `${file}: ${key}`),
    );
    expect(missing).toEqual([]);
  });
});
