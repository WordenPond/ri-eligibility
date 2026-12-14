/** The application being entered. It lives in React state only and is never written anywhere. */
import type {
  CitizenshipStatus,
  ExpenseType,
  Frequency,
  IncomeFrequency,
  IncomeType,
  PersonRef,
  RelationshipKind,
  ResourceType,
  SnapApplicationRequest,
} from '../lib/snapApplications';

export const STEPS = [
  'people',
  'relationships',
  'living',
  'income',
  'expenses',
  'resources',
  'review',
] as const;
export type Step = (typeof STEPS)[number];

export type YesNo = '' | 'yes' | 'no';

// Field names match the contract, so that a server error's location names the field directly.
// Every field starts empty: nothing is assumed about anyone.
export interface Rows {
  people: {
    id: PersonRef;
    given_name: string;
    family_name: string;
    birth_date: string;
    citizenship_status: CitizenshipStatus | '';
    disabled: YesNo;
  };
  relationships: { id: string; kind: RelationshipKind | ''; a: PersonRef; b: PersonRef };
  income: {
    id: string;
    person: PersonRef;
    type: IncomeType | '';
    amount: string;
    frequency: IncomeFrequency | '';
    /** Asked only for hourly pay. What was typed stays here, unsent, if that changes. */
    hours_per_week: string;
  };
  expenses: {
    id: string;
    type: ExpenseType | '';
    amount: string;
    frequency: Frequency | '';
    paid_by: PersonRef;
  };
  resources: { id: string; type: ResourceType | ''; value: string; owner: PersonRef };
}
export type RowSection = keyof Rows;

/** Who lives (or eats) together: everyone, or groups numbered from "1", by person. */
export interface Grouping {
  everyone: YesNo;
  groups: Record<PersonRef, string>;
}
export const GROUPINGS = ['living_together', 'purchase_and_prepare_together'] as const;
export type GroupingName = (typeof GROUPINGS)[number];

type RowLists = { [S in RowSection]: Rows[S][] };
export type Draft = {
  nextPerson: number;
  nextRow: number;
  application_date: string;
  applicant: PersonRef;
  /** A random key made once for this draft and resent on every attempt, so a retry after a
   * dropped connection cannot record the application twice (#127). */
  submission_key: string;
} & Record<GroupingName, Grouping> &
  RowLists;

const BLANK: { [S in RowSection]: Omit<Rows[S], 'id'> } = {
  people: { given_name: '', family_name: '', birth_date: '', citizenship_status: '', disabled: '' },
  relationships: { kind: '', a: '', b: '' },
  income: { person: '', type: '', amount: '', frequency: '', hours_per_week: '' },
  expenses: { type: '', amount: '', frequency: '', paid_by: '' },
  resources: { type: '', value: '', owner: '' },
};

/** The fields of a section's rows, in the order they are shown. */
export const fieldNames = (section: RowSection): string[] => Object.keys(BLANK[section]);

/** The DOM id of a row's field. Ids hold only internal row numbers, never entered data. */
export const fieldId = (section: RowSection, rowId: string, name: string): string =>
  `${section}-${rowId}-${name}`;

/** Today in the user's own time zone, as YYYY-MM-DD. */
export function today(now = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

const unanswered = (): Grouping => ({ everyone: '', groups: {} });

export function emptyDraft(submissionKey: string = crypto.randomUUID()): Draft {
  return {
    nextPerson: 2,
    nextRow: 1,
    application_date: today(),
    applicant: 'p1',
    submission_key: submissionKey,
    people: [{ id: 'p1', ...BLANK.people }],
    relationships: [],
    living_together: unanswered(),
    purchase_and_prepare_together: unanswered(),
    income: [],
    expenses: [],
    resources: [],
  };
}

export const rowsOf = <S extends RowSection>(draft: RowLists, section: S): Rows[S][] =>
  draft[section];

export function updateRow<S extends RowSection>(
  draft: Draft,
  section: S,
  id: string,
  patch: Partial<Rows[S]>,
): Draft {
  const rows = rowsOf(draft, section).map((r) => (r.id === id ? { ...r, ...patch } : r));
  return { ...draft, [section]: rows };
}

/**
 * Adds an empty row and returns its id. A new person makes the answers about who lives and eats
 * together out of date, so those are asked again.
 */
export function addRow(draft: Draft, section: RowSection): [Draft, string] {
  if (section === 'people') {
    const id = `p${draft.nextPerson}`;
    return [
      {
        ...draft,
        nextPerson: draft.nextPerson + 1,
        people: [...draft.people, { id, ...BLANK.people }],
        living_together: unanswered(),
        purchase_and_prepare_together: unanswered(),
      },
      id,
    ];
  }
  const id = `r${draft.nextRow}`;
  const row = { id, ...BLANK[section] };
  return [{ ...draft, nextRow: draft.nextRow + 1, [section]: [...draft[section], row] }, id];
}

/** Removes a row. Removing a person also removes every entry about them. */
export function removeRow(draft: Draft, section: RowSection, id: string): Draft {
  if (section !== 'people') {
    const rows: { id: string }[] = draft[section];
    return { ...draft, [section]: rows.filter((r) => r.id !== id) };
  }
  return {
    ...draft,
    applicant: draft.applicant === id ? '' : draft.applicant,
    people: draft.people.filter((p) => p.id !== id),
    relationships: draft.relationships.filter((r) => r.a !== id && r.b !== id),
    living_together: unanswered(),
    purchase_and_prepare_together: unanswered(),
    income: draft.income.filter((r) => r.person !== id),
    expenses: draft.expenses.filter((r) => r.paid_by !== id),
    resources: draft.resources.filter((r) => r.owner !== id),
  };
}

/** The groups as lists of people. Someone living alone is a group of one. */
export function groupsOf(draft: Draft, name: GroupingName): PersonRef[][] {
  const refs = draft.people.map((p) => p.id);
  const { everyone, groups } = draft[name];
  if (refs.length === 1 || everyone === 'yes') return [refs];
  return refs
    .map((_, i) => refs.filter((r) => groups[r] === String(i + 1)))
    .filter((g) => g.length > 0);
}

/**
 * A dollar amount as a plain decimal string, or null if it isn't one. Accepts "$1,250.50". A comma
 * is only ever a thousands separator, so "1250,50" is refused rather than misread.
 */
export function parseMoney(text: string): string | null {
  const s = text.trim().replace(/^\$\s*/, '');
  if (!/^(\d+|\d{1,3}(,\d{3})+)(\.\d{1,2})?$/.test(s)) return null;
  const plain = s.replaceAll(',', '');
  return /^\d{1,10}(\.|$)/.test(plain) ? plain : null; // the API stores 10 whole digits
}

/** Hours in a week as the API takes them. */
export function parseHours(text: string): string | null {
  return /^\d{1,3}(\.\d{1,2})?$/.test(text) && Number(text) <= 168 ? text : null;
}

/** The request body for a draft that has passed validation. */
export function toRequest(draft: Draft): SnapApplicationRequest {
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
    })),
    relationships: draft.relationships.map(({ kind, a, b }) => ({ kind, a, b })),
    living_together: groupsOf(draft, 'living_together'),
    purchase_and_prepare_together: groupsOf(draft, 'purchase_and_prepare_together'),
    income: draft.income.map(({ person, type, amount, frequency, hours_per_week }) => ({
      person,
      type,
      amount: parseMoney(amount),
      frequency,
      ...(frequency === 'hourly' && { hours_per_week: parseHours(hours_per_week.trim()) }),
    })),
    expenses: draft.expenses.map(({ type, amount, frequency, paid_by }) => ({
      type,
      amount: parseMoney(amount),
      frequency,
      paid_by,
    })),
    resources: draft.resources.map(({ owner, type, value }) => ({
      owner,
      type,
      value: parseMoney(value),
    })),
  };
  return body as SnapApplicationRequest; // validation has ruled out the empty choices
}
