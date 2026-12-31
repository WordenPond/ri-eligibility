/**
 * The app's own words, from its locale files, so a test finds things by what a person reads, in
 * either language, and a changed wording doesn't break it.
 */
import en from '../../frontend/src/i18n/locales/en.json' with { type: 'json' };
import es from '../../frontend/src/i18n/locales/es.json' with { type: 'json' };

const LOCALES = { en, es };
export type Language = keyof typeof LOCALES;
export type Words = (key: string, values?: Record<string, string | number>) => string;

export function wordsOf(language: Language): Words {
  return (key, values = {}) => {
    const found = key
      .split('.')
      .reduce<unknown>((at, part) => (at as Record<string, unknown>)?.[part], LOCALES[language]);
    if (typeof found !== 'string') throw new Error(`no words for ${key} in ${language}`);
    return found.replace(/{{(\w+)}}/g, (_, name: string) => {
      if (!(name in values)) throw new Error(`${key} needs ${name}`);
      return String(values[name]);
    });
  };
}
