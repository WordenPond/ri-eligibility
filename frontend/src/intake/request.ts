import { fitsUse, type SnapApplicationRequest, type SnapIntakeAges } from '../lib/snapApplications';
import { groupsOf, parseHours, parseMoney, type Answers, type Draft } from './draft';
import {
  HAS_NUMBER,
  householdQuestions,
  personQuestions,
  UNKNOWN,
  type Question,
} from './questions';

type Sent = { [key: string]: string | boolean | null | Sent };

function valueOf({ kind }: Question, text: string): string | boolean | null {
  if (kind === 'yesNo') return text === 'yes';
  if (kind === 'hours') return parseHours(text);
  return kind === 'state' ? text.toUpperCase() : text;
}

/** The answers to the questions that are asked now. What nobody knows is left out. */
function answered(questions: Question[], answers: Answers): Sent {
  const sent: Sent = {};
  for (const question of questions) {
    const text = (answers[question.name] ?? '').trim();
    if (!text || text === UNKNOWN || text === HAS_NUMBER) continue;
    let at = sent;
    for (const step of question.path.slice(0, -1)) at = (at[step] ??= {}) as Sent;
    at[question.path.at(-1) as string] = valueOf(question, text);
  }
  return sent;
}

/** The request body for a draft that has passed validation. */
export function toRequest(draft: Draft, ages: SnapIntakeAges | null): SnapApplicationRequest {
  const { ri_works, ...household } = answered(householdQuestions(draft, ages), draft.household);
  const body = {
    submission_key: draft.submission_key,
    application_date: draft.application_date,
    applicant: draft.applicant,
    people: draft.people.map(({ id, ...p }) => ({
      ref: id,
      ...p,
      given_name: p.given_name.trim(),
      family_name: p.family_name.trim(),
      disabled: p.disabled === 'yes',
      // A household without a grant has nobody whom one covers.
      ...(ri_works === false && { receives_ri_works: false }),
      ...answered(personQuestions(draft, id, ages), draft.about[id] ?? {}),
    })),
    household,
    relationships: draft.relationships.map(({ kind, a, b }) => ({ kind, a, b })),
    living_together: groupsOf(draft, 'living_together'),
    purchase_and_prepare_together: groupsOf(draft, 'purchase_and_prepare_together'),
    income: draft.income.map(({ person, type, amount, frequency, hours_per_week, for_person }) => ({
      person,
      type,
      amount: parseMoney(amount),
      frequency,
      ...(frequency === 'hourly' && { hours_per_week: parseHours(hours_per_week.trim()) }),
      ...(type === 'foster_care' && { for_person }),
    })),
    expenses: draft.expenses.map(({ type, amount, frequency, paid_by }) => ({
      type,
      amount: parseMoney(amount),
      frequency,
      paid_by,
    })),
    resources: draft.resources.map(({ owner, type, value, use, licensed }) => ({
      owner,
      type,
      value: parseMoney(value),
      // Only what fits the kind it is now: the kind may have changed after (#183).
      ...(use && fitsUse(type, use) && { use }),
      ...(licensed && type === 'vehicle' && { licensed: licensed === 'yes' }),
    })),
  };
  return body as SnapApplicationRequest; // validation has ruled out the empty choices
}
