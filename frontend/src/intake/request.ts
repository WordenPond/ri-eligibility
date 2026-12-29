import { fitsUse, type SnapApplicationRequest, type SnapIntakeAges } from '../lib/snapApplications';
import type { OneApplicationRequest } from '../lib/oneApplication';
import { toSigned } from '../lib/signedForms';
import { POWERS, type RepresentativeProgram } from '../lib/representatives';
import { applies, asksResources, asksSnap, groupsOf, parseHours, parseMoney } from './draft';
import type { Answers, Draft } from './draft';
import {
  HAS_NUMBER,
  householdQuestions,
  personQuestions,
  UNKNOWN,
  type Question,
} from './questions';
import { careQuestions, costsOf, isSpecial, transfersOf } from './care';
import { chosen } from './question';

type Sent = { [key: string]: string | string[] | number | boolean | null | Sent | Sent[] };

function valueOf({ kind }: Question, text: string): string | string[] | number | boolean | null {
  if (kind === 'yesNo') return text === 'yes';
  if (kind === 'many') return chosen(text);
  if (kind === 'phone') return text.replace(/\D/g, '');
  if (kind === 'hours') return parseHours(text);
  if (kind === 'money') return parseMoney(text);
  if (kind === 'number') return Number(text);
  if (kind === 'ssn') return text.replace(/[\s-]/g, '');
  return kind === 'state' ? text.toUpperCase() : text;
}

/** The answers to the questions that are asked now. What nobody knows is left out. */
function answered(questions: Question[], answers: Answers): Sent {
  const sent: Sent = {};
  for (const question of questions) {
    if (question.unsent) continue;
    const text = (answers[question.name] ?? '').trim();
    if (!text || text === UNKNOWN || text === HAS_NUMBER) continue;
    let at = sent;
    for (const step of question.path.slice(0, -1)) at = (at[step] ??= {}) as Sent;
    at[question.path.at(-1) as string] = valueOf(question, text);
  }
  return sent;
}

/** What both forms send the same way. */
function shared(draft: Draft, ages: SnapIntakeAges | null) {
  const { ri_works, ...household } = answered(householdQuestions(draft, ages), draft.household);
  return {
    household,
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
    resources: draft.resources.map(({ type, value, use, licensed }) => ({
      type,
      value: parseMoney(value),
      // Only what fits the kind it is now: the kind may have changed after (#183).
      ...(asksSnap(draft) && use && fitsUse(type, use) && { use }),
      ...(asksSnap(draft) && licensed && type === 'vehicle' && { licensed: licensed === 'yes' }),
    })),
    household_facts: {
      submission_key: draft.submission_key,
      application_date: draft.application_date,
      applicant: draft.applicant,
      relationships: draft.relationships.map(({ kind, a, b }) => ({ kind, a, b })),
      living_together: groupsOf(draft, 'living_together'),
    },
  };
}

/** The request body for a draft that has passed validation. */
export function toRequest(draft: Draft, ages: SnapIntakeAges | null): SnapApplicationRequest {
  const { household_facts, resources, ...said } = shared(draft, ages);
  const signed = toSigned(draft.signed);
  const body = {
    ...household_facts,
    ...(signed && { signed }),
    ...said,
    purchase_and_prepare_together: groupsOf(draft, 'purchase_and_prepare_together'),
    resources: resources.map((r, n) => ({ owner: draft.resources[n]?.owner, ...r })),
  };
  return body as SnapApplicationRequest; // validation has ruled out the empty choices
}

/** Whether what an income costs to earn is asked: pay by the hour has no such costs. */
export const asksBusiness = ({ type, frequency }: Draft['income'][number]): boolean =>
  type === 'self_employment' && frequency !== 'hourly';

/** What someone who asks for long-term care said about it (`OneLtssIn`). What nobody knows is left
 * out, or null within the patient share's answers: the rest of them is kept. */
export function toCare(draft: Draft, ref: string): Sent {
  const answers = draft.care[ref] ?? {};
  const { share: said, ...rest } = answered(careQuestions(draft, ref), answers);
  const { home, ...share } = (said ?? {}) as { [key: string]: Sent };
  const costs = costsOf(draft, ref);
  const special: Record<string, number> = {};
  for (const { type, amount } of costs.filter((c) => isSpecial(c.type))) {
    // In cents, so that two of a kind add up exactly.
    special[type] = (special[type] ?? 0) + Math.round(Number(parseMoney(amount)) * 100);
  }
  const optional = (name: string, text: string) =>
    text.trim() ? { [name]: parseMoney(text) } : {};
  return {
    ...rest,
    ...(['yes', 'no'].includes(answers.gave_away ?? '') && {
      transfers: transfersOf(draft, ref).map((r) => ({
        by: r.by,
        transferred_on: r.transferred_on,
        equity_value: parseMoney(r.equity_value),
        ...optional('received', r.received),
        ...optional('returned', r.returned),
        ...(r.exemption && { exemption: r.exemption }),
      })),
    }),
    share: {
      ssi_1619b: null,
      dependent_family: null,
      ...share,
      expenses: costs
        .filter((c) => !isSpecial(c.type))
        .map(({ person, type, amount }) => ({ person, type, amount: parseMoney(amount) })),
      ...(Object.keys(special).length > 0 && {
        special: Object.fromEntries(
          Object.entries(special).map(([type, cents]) => [type, (cents / 100).toFixed(2)]),
        ),
      }),
      // Asked only while a return home is certified or nobody knows; a "no" keeps no home.
      ...(home && 'someone_at_home' in home && { home: { return_certified: null, ...home } }),
    },
  };
}

/** The same for the application for several programs. */
export function toOneRequest(draft: Draft, ages: SnapIntakeAges | null): OneApplicationRequest {
  const { household_facts, people, income, resources, expenses, household } = shared(draft, ages);
  const signed = toSigned(draft.signed);
  const body = {
    ...household_facts,
    people: people.map((person) => {
      const { findings, ...answers } = person as typeof person & { findings?: Sent };
      return {
        ...answers,
        applying_for: draft.programs.people[person.ref] ?? [],
        ...(applies(draft, person.ref, 'ltss') && { ltss: toCare(draft, person.ref) }),
        ...(findings && {
          findings: Object.entries(findings).map(([type, found_by]) => ({ type, found_by })),
        }),
      };
    }),
    income: income.map((item, n) => {
      const row = draft.income[n] as Draft['income'][number];
      const costs = asksBusiness(row) && parseMoney(row.business_expenses);
      return { ...item, ...(costs && { business_expenses: costs }) };
    }),
    ...(asksResources(draft) && {
      resources: resources.map((item, n) => {
        const { owner, owner2, owed } = draft.resources[n] as Draft['resources'][number];
        const debt = parseMoney(owed);
        return {
          ...item,
          owners: owner2 ? [owner, owner2] : [owner],
          ...(debt && { owed: debt }),
        };
      }),
    }),
    ...(asksSnap(draft) && {
      snap: {
        purchase_and_prepare_together: groupsOf(draft, 'purchase_and_prepare_together'),
        expenses,
        household,
      },
    }),
    ...(draft.representatives.length > 0 && {
      representatives: draft.representatives.map(toRepresentative),
    }),
    ...(signed && { signed }),
  };
  return body as unknown as OneApplicationRequest; // validation has ruled out the empty choices
}

const MEDICAID_ONLY = ['provider_or_staff', 'confidentiality_affirmed'] as const;
const SNAP_ONLY = [
  'agency_employee_or_retailer',
  'written_approval',
  'disqualified_for_fraud',
] as const;

/** A representative as the contract takes them: only the boxes of the program chosen. */
export function toRepresentative(row: Draft['representatives'][number]) {
  const program = row.program as RepresentativeProgram;
  const boxes = [...POWERS[program], ...(program === 'medicaid' ? MEDICAID_ONLY : SNAP_ONLY)];
  const organization = row.organization.trim();
  const line1 = row.line1.trim();
  return {
    person: row.person,
    program,
    name: row.name.trim(),
    ...(organization && { organization }),
    ...(line1 && {
      address: {
        line1,
        city: row.city.trim(),
        state: row.state.trim().toUpperCase(),
        zip5: row.zip5.trim(),
      },
    }),
    basis: row.basis,
    signed_on: row.signed_on,
    ...Object.fromEntries(boxes.map((box) => [box, row[box] === 'yes'])),
  };
}
