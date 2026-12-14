import type { TFunction } from 'i18next';

import type { Draft, GroupingName, Rows } from './draft';

export type Named = Pick<Rows['people'], 'id' | 'given_name' | 'family_name'>;

/**
 * How a person is named on screen. People with the same name (a parent and child often share one)
 * are told apart by their number, so a choice is never ambiguous.
 */
export function personLabel({ people }: { people: Named[] }, ref: string, t: TFunction): string {
  const index = people.findIndex((p) => p.id === ref);
  const nameOf = (p: Named) => `${p.given_name.trim()} ${p.family_name.trim()}`.trim();
  const number = t('intake.rows.people', { n: index + 1 });
  const person = people[index];
  const name = person ? nameOf(person) : '';
  if (!name) return number;
  return people.filter((p) => nameOf(p) === name).length > 1 ? `${name} (${number})` : name;
}

/** "Ana Prueba is the parent of Luis Prueba": the direction in words. */
export const relationshipSentence = (
  draft: { people: Named[] },
  { kind, a, b }: Pick<Rows['relationships'], 'kind' | 'a' | 'b'>,
  t: TFunction,
): string =>
  t(`intake.sentence.${kind}`, { a: personLabel(draft, a, t), b: personLabel(draft, b, t) });

export function groupSentence(
  draft: Draft,
  name: GroupingName,
  group: string[],
  t: TFunction,
): string {
  const key = group.length === 1 ? 'alone' : 'together';
  const people = group.map((r) => personLabel(draft, r, t)).join(', ');
  return t(`intake.grouping.${name}.${key}`, { people });
}
