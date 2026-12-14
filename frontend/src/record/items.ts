/**
 * Open facts by their place in a decision's lists, such as `needed-1`. A decision never changes, so
 * neither does the place, and an address with it says nothing about anyone.
 */
import type { Determination, OpenFact } from '../lib/determinations';
import type { AnswerWith } from '../lib/snapAnswers';
import type { Task } from './task';

export const OPEN_LISTS = ['needed', 'verify'] as const;
export type OpenListName = (typeof OPEN_LISTS)[number];

export const itemId = (list: OpenListName, index: number) => `${list}-${index + 1}`;

/** Where an open fact is recorded. */
export const pathOfItem = (determinationId: string, list: OpenListName, index: number) =>
  `/determinations/${determinationId}/answers/${itemId(list, index)}`;

/** The facts that one request answers, so that its form asks all of them at once. */
export const factsFor = (to: AnswerWith, { facts_needed, facts_to_verify }: Determination) => [
  ...new Set(
    [...facts_needed, ...facts_to_verify]
      .filter((f) =>
        f.answer_with.some(
          (a) =>
            a.request === to.request &&
            a.person_id === to.person_id &&
            (a.record_id === to.record_id || a.record_id === null || to.record_id === null),
        ),
      )
      .map((f) => f.fact),
  ),
];

/** The form to open for a fact that somebody followed here: for a missing answer, where to give it. */
export function taskOf(item: string, determination: Determination): Task | null {
  const [list, number] = item.split('-');
  const fact: OpenFact | undefined =
    list === 'needed' ? determination.facts_needed[Number(number) - 1] : undefined;
  const to = fact?.answer_with[0];
  return to ? { to, facts: factsFor(to, determination) } : null;
}
