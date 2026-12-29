/** Puts what a determination says into the words of the page's language. */
import { useTranslation } from 'react-i18next';

import { personLabel, type Named as Person } from '../intake/labels';
import type { TraceInput, Value } from '../lib/determinations';
import { longDate, money, monthOf } from '../lib/format';
import { parseAbout, type Detail } from './explain';

/** The key of a text the API writes in English: "Heat or air conditioning" is `heat_or_air_…`. */
export const slug = (text: string): string =>
  text
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_|_$/g, '');

// Where the words of a field's choices are, when the intake form has them already or they have
// their own.
const CHOICES: Record<string, string> = {
  arrangement: 'explain.arrangements',
  'income.type': 'intake.incomeTypes',
  'income.kind': 'intake.incomeTypes',
  'expense.type': 'intake.expenseTypes',
  'resource.type': 'intake.resourceTypes',
  'income.frequency': 'intake.frequencies',
  'expense.frequency': 'intake.frequencies',
  coverage_group: 'ssi.groups',
  eligible_groups: 'ssi.groups',
  community_engagement_assessment: 'explain.assessments',
  reasonable_explanation: 'explain.explanations',
};

// The fields that need no name beside them, in the order they are read out.
const PLAIN = ['person', 'type', 'kind', 'amount', 'frequency'];

// These list everything a household could deduct, so only what it does deduct is shown.
const SPARSE = ['expenses', 'deductible_expenses'];
const isEmpty = (value: Value) => value === false || Number(value) === 0;

/** One of several things the rules number, such as `income_2_wages` (the second income, wages) or
 * `income_2_monthly` (its month's worth): words of its own for what follows the number, or else
 * words for the list with the kind in them. */
const NUMBERED = /^(income|spouse_income|family|expense|transfer)_(\d+)_(.+)$/;

/** A reason code, such as SNAP-INCOME-GROSS or MSP-INCOME-OVER, is its own key. */
const REASON_CODE = /^[A-Z]+(-[A-Z0-9]+)+$/;

const PERSON_ID = /[0-9a-f]{8}-[0-9a-f-]{27}/g;

const SETTLED = ['verified', 'reasonably_compatible', 'not_required'];

export type Words = ReturnType<typeof useWords>;

export function useWords(people: Person[]) {
  const { t, i18n } = useTranslation();
  const language = i18n.language;
  const isPerson = (id: string) => people.some((p) => p.id === id);
  const person = (id: string) => personLabel({ people }, id, t);
  const field = (name: string) => {
    const [, list, n, rest] = NUMBERED.exec(name) ?? [];
    if (list && n && rest)
      return t([`explain.names.${list}_n_${rest}`, `explain.names.${list}_n`], {
        n,
        kind: choice(rest, list.endsWith('income') ? 'income.type' : list),
        defaultValue: name.replaceAll('_', ' '),
      });
    return t([`explain.names.${name}`, `explain.facts.${name}`], {
      defaultValue: name.replaceAll('_', ' '),
    });
  };
  /** What somebody has to find out or verify. */
  const fact = (name: string) =>
    t([`explain.facts.${name}`, `explain.names.${name}`], {
      defaultValue: name.replaceAll('_', ' '),
    });

  function text(value: string, name: string): string {
    if (isPerson(value)) return person(value);
    if (/^\d{4}-\d\d-\d\d$/.test(value))
      return (/_months?$/.test(name) ? monthOf : longDate)(value, language);
    const [, from, to] = /^(\d{4}-\d\d-\d\d) to (\d{4}-\d\d-\d\d)$/.exec(value) ?? [];
    if (from && to)
      return t('explain.period', { from: longDate(from, language), to: longDate(to, language) });
    if (!Number.isNaN(Number(value))) {
      if (name.includes('hours')) return Number(value).toLocaleString(language);
      if (name.startsWith('percent_')) return `${Number(value).toLocaleString(language)}%`;
      if (name === 'share') return Number(value).toLocaleString(language, { style: 'percent' });
      return money(value);
    }
    // A note about someone, in English, names them by their record.
    const named = value.replace(PERSON_ID, (id) => (isPerson(id) ? person(id) : id));
    const note = parseAbout(value);
    if (note.person) return `${person(note.person)}: ${choice(note.text, name)}`;
    return named === value ? choice(value, name) : named;
  }

  function choice(value: string, name: string): string {
    const places = [CHOICES[name], 'explain.choices', 'explain.reasons'].filter(Boolean);
    return t(
      places.map((place) => `${place}.${REASON_CODE.test(value) ? value : slug(value)}`),
      { defaultValue: value.replaceAll('_', ' ') },
    );
  }

  /** A value in words. Its name in the trace tells money from hours, and which choices it has. */
  function value(given: Value, name: string): string {
    if (given === null) return t('explain.none');
    if (typeof given === 'boolean') return t(given ? 'intake.yes' : 'intake.no');
    if (typeof given === 'number') return given.toLocaleString(language);
    if (typeof given === 'string') return text(given, name);
    if (Array.isArray(given))
      return given.map((v) => value(v, name)).join(', ') || t('explain.none');
    const order = (key: string) => (PLAIN.includes(key) ? PLAIN.indexOf(key) : PLAIN.length);
    const parts = Object.entries(given)
      .filter(([, v]) => v !== null && !(SPARSE.includes(name) && isEmpty(v)))
      .sort(([a], [b]) => order(a) - order(b))
      .map(([key, v]) => {
        if (PLAIN.includes(key)) return value(v, `${name}.${key}`);
        return isPerson(key)
          ? `${person(key)}: ${value(v, name)}`
          : `${field(key)}: ${value(v, key)}`;
      });
    return parts.join('; ') || t('explain.none');
  }

  /** How far a value is verified and, when it isn't, whether the rule needs it to be. */
  function standing({ verification, verify }: TraceInput): string {
    if (!verification) return '';
    const said = t(`explain.verification.${verification}`);
    const enough = verify || SETTLED.includes(verification);
    return ` (${enough ? said : t('explain.notNeeded', { standing: said })})`;
  }

  function detail(given: Detail): string {
    if (given.kind === 'note') return t(`explain.notes.${slug(given.text)}`, given.text);
    if (given.kind === 'comparison') {
      const amount = {
        money,
        number: (n: string) => n,
        date: (day: string) => longDate(day, language),
      }[given.as];
      return `${amount(given.left)} ${given.sign} ${amount(given.right)}`;
    }
    const names = given.names.map((n) =>
      n.person ? `${fact(n.name)} (${person(n.person)})` : fact(n.name),
    );
    return t('explain.missing', { names: names.join('; ') });
  }

  return { t, language, person, field, fact, value, standing, detail };
}
